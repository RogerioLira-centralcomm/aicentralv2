"""Ao vivo: who is on a site now, the path each session took and its conversion signals; robots grouped apart.

Reads the site's own Super Tag events, so it works for any site with the tag, with or without a flow. Sessions that
show a conversion signal (WhatsApp, a sign-up site, a form, a contact click, a conversion) come first: those are the
people to look at.
"""
from datetime import datetime, timedelta, timezone

from flask import abort, jsonify, request, send_file

from ..auth import login_required_api
import re

from .reports_flow_generator import exit_role
from .reports_flow_live import _event_origin
from .reports_flow_matching import normalize_host
from .reports_flow_metrics import PLATFORM_LABELS, origin_platform
from .reports_v1 import _rows, _selection

ACTIVE_SECONDS = 90          # "on the site now": same window as the flow monitor
WINDOWS = {5: 5, 15: 15, 30: 30, 60: 60}   # minutes of recent sessions the list can show
MAX_SESSIONS = 300
MAX_STEPS = 40
# A session that loads several pages for this long with no sign of a person (heartbeat, scroll, click, leave) is suspect.
# A single silent page is not: in-app browsers (Instagram, Facebook) often close before sending anything else.
SUSPECT_AFTER_SECONDS = 30
SUSPECT_MIN_PAGES = 3
HUMAN_SIGNALS = ('heartbeat', 'scroll_depth', 'click', 'whatsapp_click', 'page_leave', 'visibility', 'form_submit',
                 'outbound_click', 'contact_click', 'file_download', 'video')
STEP_KINDS = ('page_view', 'form_submit', 'conversion', 'custom_event', 'whatsapp_click', 'outbound_click', 'contact_click')
BOT_LABELS = {'crawler': 'Robô declarado', 'automation': 'Navegador automatizado', 'suspect': 'Sem sinais de pessoa',
              'internal': 'Acesso interno (admin)'}
# Only the site's own admin area: a visitor's /login (parents' portal, customer account) is still a person.
INTERNAL = re.compile(r'^/(wp-admin|wp-login|admin|cpanel)(/|$|\.)', re.I)
# Conversion signals, strongest first: the list and the badges follow this order.
SIGNALS = {'conversion': 'Converteu', 'signup': 'Foi se inscrever', 'whatsapp': 'Chamou no WhatsApp',
           'form': 'Enviou formulário', 'contact': 'Clicou para contato'}
SIGNAL_ORDER = list(SIGNALS)


def bot_kind(events, now):
    """Why a session is a robot, or '' for a person: the collector's mark first, then the absence of human signals."""
    marks = [event['bot'] for event in events if event.get('bot')]
    # The site's own team in the admin area is not a visitor: grouped apart like robots, never prioritized.
    if any(INTERNAL.search(str(event.get('page_path') or '')) for event in events):
        return 'internal'
    if marks:
        return 'automation' if 'automation' in marks else 'crawler'
    if any(event['event_kind'] in HUMAN_SIGNALS for event in events):
        return ''
    first = min(event['occurred_at'] for event in events)
    pages = len({event['page_path'] for event in events if event['event_kind'] == 'page_view'})
    if (now - first).total_seconds() >= SUSPECT_AFTER_SECONDS and pages >= SUSPECT_MIN_PAGES:
        return 'suspect'
    return ''


def step_signal(step, site_host):
    """The conversion signal a step carries, or None. Exits count only toward a sign-up or checkout domain."""
    kind = step['kind']
    if kind == 'conversion':
        return 'conversion'
    if kind == 'whatsapp_click':
        return 'whatsapp'
    if kind == 'form_submit':
        return 'form'
    if kind == 'contact_click':
        return 'contact'
    if kind == 'outbound_click' and step.get('target_host') and exit_role(step['target_host'], site_host) == 'goal':
        return 'signup'
    return None


def session_steps(events, site_host):
    """The visible steps of a session: pages and actions in order, repeated views of one page folded together."""
    steps = []
    for event in events:
        kind = event['event_kind']
        if kind not in STEP_KINDS:
            if kind == 'page_leave' and steps and steps[-1]['path'] == event['page_path'] and event.get('duration_ms'):
                steps[-1]['seconds'] = round((steps[-1].get('seconds') or 0) + int(event['duration_ms']) / 1000)
            continue
        if steps and kind == 'page_view' and steps[-1]['kind'] == 'page_view' and steps[-1]['path'] == event['page_path']:
            continue
        step = {'kind': kind, 'path': event['page_path'], 'at': event['occurred_at'].isoformat()}
        if kind == 'outbound_click' and event.get('link_host'):
            step['target_host'] = normalize_host(event['link_host'])
        if kind == 'contact_click' and event.get('channel'):
            step['channel'] = event['channel']
        if event.get('event_name') and kind in ('custom_event', 'conversion'):
            step['event_name'] = event['event_name']
        signal = step_signal(step, site_host)
        if signal:
            step['signal'] = signal
        steps.append(step)
    return steps[-MAX_STEPS:]


def summarize(sessions_events, site_host, now):
    """One row per session. People with a conversion signal first, then who is online, then the newest."""
    rows = []
    for session_id, events in sessions_events.items():
        events.sort(key=lambda event: (event['occurred_at'], event['id']))
        first, last = events[0], events[-1]
        landing = next((event for event in events if event['event_kind'] == 'page_view'), first)
        platform = origin_platform(_event_origin(landing))
        device = next((event for event in events if event.get('os')), {})
        steps = session_steps(events, site_host)
        found = {step['signal'] for step in steps if step.get('signal')}
        signals = [{'kind': kind, 'label': SIGNALS[kind]} for kind in SIGNAL_ORDER if kind in found]
        bot = bot_kind(events, now)
        rows.append({
            'session_id': str(session_id), 'visitor_id': str(first.get('visitor_id') or session_id),
            'started_at': first['occurred_at'].isoformat(), 'last_seen_at': last['occurred_at'].isoformat(),
            'active': (now - last['occurred_at']).total_seconds() <= ACTIVE_SECONDS,
            'current_path': next((event['page_path'] for event in reversed(events) if event['event_kind'] == 'page_view'), last['page_path']),
            'origin': platform, 'origin_label': PLATFORM_LABELS.get(platform, platform),
            'campaign': landing.get('utm_campaign') or None,
            'device': {'os': device.get('os'), 'browser': device.get('browser'), 'width': first.get('viewport_width') or None},
            'pages': sum(1 for step in steps if step['kind'] == 'page_view'),
            'signals': signals,
            'bot': bot or None, 'bot_label': BOT_LABELS.get(bot),
            'steps': steps,
        })
    strength = lambda row: SIGNAL_ORDER.index(row['signals'][0]['kind']) if row['signals'] else len(SIGNAL_ORDER)
    people = sorted([row for row in rows if not row['bot']],
                    key=lambda row: (strength(row), not row['active'], _neg(row['last_seen_at'])))
    # The site's own team in the admin area is neither a person nor a robot: left out of Ao vivo.
    robots = sorted([row for row in rows if row['bot'] and row['bot'] != 'internal'], key=lambda row: _neg(row['last_seen_at']))
    return people, robots


RETURN_DAYS = 30
RETURN_CACHE_SECONDS = 600
# Whether a visit is a return does not change while it lasts: answered once per session, not on every 10 s refresh.
_returning_cache = {}


def mark_returning(people, earlier):
    """`earlier` has one row per (visitor_id, session_id, started_at) of the last 30 days. A person returns when the same
    browser opened another visit before this one; the row gets how many and when the last one was."""
    by_visitor = {}
    for row in earlier:
        by_visitor.setdefault(str(row['visitor_id']), []).append(row)
    for person in people:
        started = datetime.fromisoformat(person['started_at'])
        before = [row for row in by_visitor.get(person['visitor_id'], [])
                  if str(row['session_id']) != person['session_id'] and row['started_at'] < started]
        person['returning'] = ({'visits': len(before), 'last_at': max(row['started_at'] for row in before).isoformat()}
                               if before else None)
    return people


def page_key(path):
    """/cbm and /cbm/ are one page on screen."""
    return (str(path or '/').split('?')[0].rstrip('/') or '/').lower()


def screen_file(client_id, host, site_id, path):
    """A screenshot already taken of the page, cheapest first and never a new one: the Página 360 capture (phone, then
    computer) or the picture on the page's card in Fluxos. Tries the address with and without the trailing slash."""
    from .reports_page_captures import _safe_path as capture_path, capture_key, current_state, get_store
    from .reports_flow import _safe_path as flow_path
    from .reports_flow_previews import _key as preview_key, _root as preview_root
    key_path = page_key(path)
    variants = list(dict.fromkeys([key_path, key_path if key_path == '/' else key_path + '/']))
    store = get_store()
    for device in ('mobile', 'desktop'):
        for variant in variants:
            try:
                key = capture_key(client_id, host, capture_path(variant), device)
                if current_state(store, key).get('status') in ('ready', 'failed'):
                    found = store.image_file(key)
                    if found is not None:
                        return found
            except Exception:
                continue
    root = preview_root()
    for variant in variants:
        try:
            found = root / f"{preview_key({'client_id': client_id, 'site_id': site_id}, f'https://{host}{flow_path(variant)}')}.webp"
            if found.exists() and found.stat().st_size > 0:
                return found
        except Exception:
            continue
    return None


def page_cards(events, paths, client_id, host, site_id):
    """For each page someone is on: the newest <title> the tag saw and, when a screenshot already exists, the address
    of its small version. Reading what is on disk costs nothing; new captures are only made when someone asks."""
    from urllib.parse import urlencode
    titles = {}
    for event in events:
        if event.get('event_kind') == 'page_view' and event.get('title'):
            titles[page_key(event['page_path'])] = event['title']   # events come oldest first: the newest wins
    cards = {}
    for path in dict.fromkeys(page_key(path) for path in paths):
        found = screen_file(client_id, host, site_id, path)
        version = int(found.stat().st_mtime) if hasattr(found, 'stat') else 0
        cards[path] = {'title': titles.get(path), 'image_url': (
            f"/connect/api/v2/reports/supertag/sites/{site_id}/live/screen?{urlencode({'path': path, 'v': version})}" if found else None)}
    return cards


def _neg(iso):
    """Sort key for newest first on ISO timestamps."""
    return -datetime.fromisoformat(iso).timestamp()


def register(bp):
    @bp.get('/api/v2/reports/supertag/sites/<uuid:site_id>/live/screen')
    @login_required_api
    def supertag_site_live_screen(site_id):
        """The top of a page's existing screenshot, small (260 px wide), for the screens on the Ao vivo board."""
        import io
        from PIL import Image
        selected = _selection()
        site = _rows('SELECT id,allowed_host FROM cadu_reports_supertag_sites WHERE id=%s AND client_id=%s',
                     (str(site_id), selected['client_id']))
        path = request.args.get('path', '')
        if not site or not path.startswith('/') or len(path) > 500:
            abort(404)
        found = screen_file(selected['client_id'], site[0]['allowed_host'], str(site_id), path)
        if found is None:
            abort(404)
        with Image.open(found) as image:
            width = 260
            height = min(image.height, round(image.width * 16 / 9))   # the first phone screen, not the whole page
            top = image.crop((0, 0, image.width, height))
            top.thumbnail((width, round(width * 16 / 9)))
            buffer = io.BytesIO()
            top.convert('RGB').save(buffer, format='WEBP', quality=78)
        buffer.seek(0)
        response = send_file(buffer, mimetype='image/webp', max_age=0)
        response.headers['Cache-Control'] = 'private, max-age=300'
        return response

    @bp.get('/api/v2/reports/supertag/sites/<uuid:site_id>/live')
    @login_required_api
    def supertag_site_live(site_id):
        selected = _selection()
        site = _rows('''SELECT id,allowed_host FROM cadu_reports_supertag_sites WHERE id=%s AND client_id=%s''',
                     (str(site_id), selected['client_id']))
        if not site:
            abort(404)
        site = site[0]
        try:
            minutes = WINDOWS[int(request.args.get('minutes', 15))]
        except (TypeError, ValueError, KeyError):
            abort(400, description='Use uma janela de 5, 15, 30 ou 60 minutos.')
        now = datetime.now(timezone.utc)
        # Sessions seen in the window, read whole (up to 12 hours back) so each path starts at the landing page.
        events = _rows('''WITH recent AS (
                SELECT session_id,MAX(occurred_at) AS last_at FROM cadu_reports_supertag_events
                WHERE site_id=%s AND occurred_at>=%s AND expires_at>NOW()
                GROUP BY session_id ORDER BY last_at DESC LIMIT %s
            )
            SELECT e.id,e.session_id,e.visitor_id,e.event_kind,e.event_name,e.page_path,e.referrer_host,e.occurred_at,
                e.viewport_width,e.attribution->>'utm_source' AS utm_source,e.attribution->>'utm_campaign' AS utm_campaign,
                e.attribution->>'click_id' AS click_id,e.event_data->>'bot' AS bot,e.event_data->>'os' AS os,
                e.event_data->>'browser' AS browser,e.event_data->>'link_host' AS link_host,
                e.event_data->>'channel' AS channel,e.event_data->>'title' AS title,NULLIF(e.event_data->>'duration_ms','')::int AS duration_ms
            FROM cadu_reports_supertag_events e JOIN recent r USING (session_id)
            WHERE e.site_id=%s AND e.occurred_at>=%s AND e.expires_at>NOW()
            ORDER BY e.session_id,e.occurred_at,e.id''',
            (str(site['id']), now - timedelta(minutes=minutes), MAX_SESSIONS, str(site['id']), now - timedelta(hours=12)))
        grouped = {}
        for event in events:
            grouped.setdefault(event['session_id'], []).append(event)
        host = normalize_host(site['allowed_host'])
        people, robots = summarize(grouped, host, now)
        cutoff = now.timestamp() - RETURN_CACHE_SECONDS
        for key in [key for key, (at, _) in _returning_cache.items() if at < cutoff]:
            _returning_cache.pop(key, None)
        unknown = [row for row in people if row['session_id'] not in _returning_cache]
        visitors = list({row['visitor_id'] for row in unknown})
        earlier = _rows('''SELECT visitor_id,session_id,MIN(occurred_at) AS started_at FROM cadu_reports_supertag_events
            WHERE site_id=%s AND event_kind='page_view' AND occurred_at>=%s AND expires_at>NOW()
              AND visitor_id::text = ANY(%s)
            GROUP BY visitor_id,session_id''', (str(site['id']), now - timedelta(days=RETURN_DAYS), visitors)) if visitors else []
        mark_returning(unknown, earlier)
        for row in unknown:
            _returning_cache[row['session_id']] = (now.timestamp(), row['returning'])
        for row in people:
            row['returning'] = _returning_cache[row['session_id']][1]
        pages = page_cards(events, [row['current_path'] for row in people], selected['client_id'], site['allowed_host'], str(site['id']))
        return jsonify(
            generated_at=now.isoformat(), window_minutes=minutes, active_seconds=ACTIVE_SECONDS,
            site={'id': str(site['id']), 'host': site['allowed_host']},
            totals={'people': len(people), 'people_active': sum(row['active'] for row in people),
                    'people_with_signal': sum(bool(row['signals']) for row in people),
                    'people_returning': sum(bool(row.get('returning')) for row in people),
                    'robots': len(robots), 'robots_active': sum(row['active'] for row in robots)},
            pages=pages, sessions=people, robots=robots, truncated=len(grouped) >= MAX_SESSIONS)
