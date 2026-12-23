"""Ao vivo: who is on a site now, the path each session took and its conversions; robots grouped apart.

Reads the site's own Super Tag events, so it works for any site with the tag, with or without a flow. Sessions that
converted (WhatsApp, an exit to the sign-up site, a form, a click to call or e-mail) come first: those are the people
to look at. What counts as a conversion is the rule of the Visão geral (reports_conversion_panel.action_type).
"""
from datetime import datetime, timedelta, timezone

from flask import abort, jsonify, request, send_file

from ..auth import login_required, login_required_api
import re

from .reports_conversion_panel import action_type
from .reports_flow_live import _event_origin
from .reports_flow_matching import normalize_host
from .reports_flow_metrics import PLATFORM_LABELS, origin_platform
from .reports_remarketing import is_remarketing
from .reports_v1 import _rows, _selection

ACTIVE_SECONDS = 90          # "on the site now": same window as the flow monitor
WINDOWS = {5: 5, 15: 15, 30: 30, 60: 60}   # minutes of recent sessions the list can show
# Longer windows: the sessions of the period, paged, for the list and the replay (presence "online" only means something
# in the minute windows). 'yesterday' is the São Paulo calendar day before today.
LONG_WINDOWS = {'6h': 'Últimas 6 horas', 'today': 'Hoje', '1d': 'Último dia', 'yesterday': 'Ontem', '7d': 'Última semana',
                '30d': 'Último mês'}
PAGE_SIZE = 300


def window_bounds(key, now):
    """(start, end, label, minutes) of a window key: '60' (minutes) or one of LONG_WINDOWS."""
    if key in LONG_WINDOWS:
        if key == 'yesterday':
            from zoneinfo import ZoneInfo
            local = now.astimezone(ZoneInfo('America/Sao_Paulo'))
            end = local.replace(hour=0, minute=0, second=0, microsecond=0)
            start = end - timedelta(days=1)
            return start.astimezone(timezone.utc), end.astimezone(timezone.utc), LONG_WINDOWS[key], 1440
        if key == '6h':
            return now - timedelta(hours=6), now, LONG_WINDOWS[key], 360
        if key == 'today':
            start = day_start(now)
            return start, now, LONG_WINDOWS[key], max(61, int((now - start).total_seconds() // 60))
        days = {'1d': 1, '7d': 7, '30d': 30}[key]
        return now - timedelta(days=days), now, LONG_WINDOWS[key], days * 1440
    minutes = WINDOWS[int(key)]
    # A few minutes past now: a browser clock slightly ahead must not hide the latest step.
    return now - timedelta(minutes=minutes), now + timedelta(minutes=5), f'{minutes} min', minutes
MAX_SESSIONS = 300
# Beside a page of people: the latest robots, and the visits that converted but are not on the page.
MAX_BESIDE = 60
# The replay covers at most the last week, with visits spread over it: on a busy site one page is only a few hours.
REPLAY = timedelta(days=7)
MAX_REPLAY = 240
MAX_STEPS = 40
# A session that loads several pages for this long with no sign of a person (heartbeat, scroll, click, leave) is suspect.
# A single silent page is not: in-app browsers (Instagram, Facebook) often close before sending anything else.
SUSPECT_AFTER_SECONDS = 30
SUSPECT_MIN_PAGES = 3
HUMAN_SIGNALS = ('heartbeat', 'scroll_depth', 'click', 'whatsapp_click', 'page_leave', 'visibility', 'form_submit',
                 'outbound_click', 'contact_click', 'file_download', 'video')
STEP_KINDS = ('page_view', 'form_submit', 'conversion', 'custom_event', 'whatsapp_click', 'outbound_click', 'contact_click',
              'file_download')
MAX_CLICKS_PER_PAGE = 6
CLICK_LABEL_CHARS = 60
# Clicks that say nothing about what the person wants: the cookie banner and the site's own controls.
NOISE_CLICK = re.compile(r'^(estou ciente|li e aceito|aceit|concordo|ok$|entendi|fechar|close|menu|mobile menu|abrir menu|'
                         r'pr[oó]xim[oa]|anterior|next|prev|previous|voltar ao topo|logo)', re.I)
# Sites that send visits, in words: the raw host of an ad frame or a search partner means nothing to the reader.
REFERRER_NAMES = ((re.compile(r'(^|\.)instagram\.com$'), 'Instagram'),
                  (re.compile(r'(^|\.)facebook\.com$'), 'Facebook'),
                  (re.compile(r'^syndicatedsearch\.goog$'), 'parceiros de busca do Google'),
                  (re.compile(r'(googlesyndication\.com|doubleclick\.net)$'), 'anúncio em site parceiro do Google'),
                  (re.compile(r'(^|\.)google\.[a-z.]+$|googlequicksearchbox'), 'busca do Google'),
                  (re.compile(r'(^|\.)bing\.com$'), 'busca do Bing'),
                  (re.compile(r'(^|\.)(youtube\.com|youtu\.be)$'), 'YouTube'),
                  (re.compile(r'(^|\.)tiktok\.com$'), 'TikTok'),
                  (re.compile(r'(^|\.)linkedin\.com$'), 'LinkedIn'),
                  (re.compile(r'(^|\.)chatgpt\.com$'), 'ChatGPT'),
                  (re.compile(r'taboola'), 'Taboola'))
# Browsers that are an app's own webview: the visit was opened inside that app, usually from a post or an ad.
IN_APP = {'instagram': 'Instagram', 'facebook': 'Facebook', 'fban': 'Facebook', 'fbav': 'Facebook', 'tiktok': 'TikTok',
          'linkedin': 'LinkedIn', 'twitter': 'X', 'snapchat': 'Snapchat', 'pinterest': 'Pinterest', 'line': 'LINE',
          'whatsapp': 'WhatsApp', 'telegram': 'Telegram', 'gsa': 'app do Google'}
BOT_LABELS = {'crawler': 'Robô declarado', 'automation': 'Navegador automatizado', 'suspect': 'Sem sinais de pessoa',
              'internal': 'Acesso interno (admin)'}
# Only the site's own admin area: a visitor's /login (parents' portal, customer account) is still a person.
INTERNAL = re.compile(r'^/(wp-admin|wp-login|admin|cpanel)(/|$|\.)', re.I)
# Conversions by kind, strongest first: the list and the badges follow this order.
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
    """The conversion a step carries, or None, by the same rule as the Visão geral: login and job forms are not leads,
    exits count only toward a sign-up or checkout domain (or WhatsApp)."""
    found = action_type({'event_kind': step['kind'], 'path': step.get('path'), 'channel': step.get('channel'),
                         'link_host': step.get('target_host'), 'site_host': site_host})
    if not found or found[0] != 'lead':
        return None
    if step['kind'] == 'conversion':
        return 'conversion'
    return 'contact' if found[1] in ('phone', 'email') else found[1]


def _page_step(steps, path):
    """The latest page step of `path`, where what happened on that page (scroll, clicks, time) is written."""
    for step in reversed(steps):
        if step['kind'] == 'page_view':
            return step if step['path'] == path else None
    return None


def session_steps(events, site_host):
    """The visible steps of a session: pages and actions in order, repeated views of one page folded together.

    Each page step also carries what the person did there: how long they stayed, how far they scrolled and the
    labels of what they clicked, so the journey reads as what they looked for and not only where they went.
    """
    steps = []
    for event in events:
        kind = event['event_kind']
        if kind not in STEP_KINDS:
            page = _page_step(steps, event['page_path'])
            if page is None:
                continue
            if kind == 'page_leave' and event.get('duration_ms'):
                page['seconds'] = round((page.get('seconds') or 0) + int(event['duration_ms']) / 1000)
            elif kind == 'scroll_depth' and str(event.get('depth') or '').isdigit():
                page['scroll'] = max(page.get('scroll') or 0, min(100, int(event['depth'])))
            elif kind == 'click' and (event.get('el_label') or '').strip():
                label = ' '.join(event['el_label'].split())[:CLICK_LABEL_CHARS]
                clicks = page.setdefault('clicks', [])
                if (not NOISE_CLICK.match(label) and label.casefold() not in {item.casefold() for item in clicks}
                        and len(clicks) < MAX_CLICKS_PER_PAGE):
                    clicks.append(label)
                if not clicks:
                    page.pop('clicks')
            continue
        if steps and kind == 'page_view' and steps[-1]['kind'] == 'page_view' and steps[-1]['path'] == event['page_path']:
            continue
        step = {'kind': kind, 'path': event['page_path'], 'at': event['occurred_at'].isoformat()}
        if kind == 'outbound_click' and event.get('link_host'):
            step['target_host'] = normalize_host(event['link_host'])
        if kind == 'contact_click' and event.get('channel'):
            step['channel'] = event['channel']
        if kind == 'file_download' and event.get('file_ext'):
            step['file_ext'] = str(event['file_ext'])[:8].lower()
        if event.get('event_name') and kind in ('custom_event', 'conversion'):
            step['event_name'] = event['event_name']
        signal = step_signal(step, site_host)
        if signal:
            step['signal'] = signal
        steps.append(step)
    # A long visit is cut to its latest steps, but never loses the ones that make it a conversion.
    latest = len(steps) - MAX_STEPS
    return [step for index, step in enumerate(steps) if index >= latest or step.get('signal')]


def in_app(browser):
    """The app whose webview opened the visit (Instagram, Facebook, TikTok...), or None for a regular browser."""
    name = (browser or '').strip().lower()
    return next((label for key, label in IN_APP.items() if name == key or name.startswith(key + ' ')), None)


def referrer_name(host):
    """The site that sent the visit, by name when known (Instagram, busca do Google), else its host."""
    return next((name for pattern, name in REFERRER_NAMES if pattern.search(host)), host)


def session_context(events, site_host):
    """How the visit arrived and on what: the site that sent it, a paid ad click, the app it opened in, phone or computer."""
    landing = next((event for event in events if event['event_kind'] == 'page_view'), events[0])
    referrer = normalize_host(landing.get('referrer_host') or '') or None
    if referrer and site_host and (referrer == site_host or referrer.endswith('.' + site_host)):
        referrer = None
    device = next((event for event in events if event.get('os') or event.get('browser')), {})
    # The system says phone or computer; a narrow window on Windows is still a computer. Width only decides when no system is known.
    system = (device.get('os') or '').lower()
    width = next((event.get('viewport_width') for event in events if event.get('viewport_width')), None)
    screen = ('tablet' if 'ipad' in system else 'celular' if system in ('ios', 'android') or 'phone' in system
              else 'computador' if system in ('windows', 'macos', 'mac os', 'linux', 'chrome os', 'chromeos')
              else None if not width else 'celular' if width < 768 else 'tablet' if width < 1024 else 'computador')
    return {'referrer': referrer and referrer_name(referrer), 'paid_click': any(event.get('click_id') for event in events),
            'in_app': in_app(device.get('browser')),
            'screen': screen}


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
            'remarketing': is_remarketing(landing.get('utm_source'), landing.get('utm_medium'), landing.get('utm_campaign')),
            'device': {'os': device.get('os'), 'browser': device.get('browser'), 'width': first.get('viewport_width') or None},
            'pages': sum(1 for step in steps if step['kind'] == 'page_view'),
            'signals': signals,
            'bot': bot or None, 'bot_label': BOT_LABELS.get(bot),
            'steps': steps,
            'context': session_context(events, site_host),
            'engaged_seconds': sum(step.get('seconds') or 0 for step in steps),
            'max_scroll': max((step.get('scroll') or 0 for step in steps), default=0) or None,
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


def page_cards(events, paths, client_id, host, site_id, screen_url=None):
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
        query = urlencode({'path': path, 'v': version})
        cards[path] = {'title': titles.get(path), 'image_url': (
            (screen_url(query) if screen_url else f"/connect/api/v2/reports/supertag/sites/{site_id}/live/screen?{query}")
            if found else None)}
    return cards


def screen_response(client_id, host, site_id, path):
    """The top of a page's existing screenshot, small (260 px wide): the screens on the Ao vivo board."""
    import io
    from PIL import Image
    found = screen_file(client_id, host, site_id, path)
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


def _neg(iso):
    """Sort key for newest first on ISO timestamps."""
    return -datetime.fromisoformat(iso).timestamp()


_CENSUS_SQL = """SELECT session_id,(ARRAY_AGG(visitor_id ORDER BY occurred_at,id))[1] AS visitor_id,MIN(occurred_at) AS started_at,
        MAX(occurred_at) AS last_at,BOOL_OR(COALESCE(event_data->>'bot','')<>'') AS bot,BOOL_OR(event_kind = ANY(%s)) AS human,
        COUNT(DISTINCT page_path) FILTER (WHERE event_kind='page_view') AS pages,
        BOOL_OR(page_path ~* '^/(wp-admin|wp-login|admin|cpanel)(/|$|\\.)') AS internal,
        (ARRAY_AGG(attribution->>'utm_source' ORDER BY (event_kind='page_view') DESC,occurred_at,id))[1] AS utm_source,
        (ARRAY_AGG(attribution->>'utm_medium' ORDER BY (event_kind='page_view') DESC,occurred_at,id))[1] AS utm_medium,
        (ARRAY_AGG(attribution->>'utm_campaign' ORDER BY (event_kind='page_view') DESC,occurred_at,id))[1] AS utm_campaign,
        (ARRAY_AGG(attribution->>'click_id' ORDER BY (event_kind='page_view') DESC,occurred_at,id))[1] AS click_id,
        (ARRAY_AGG(referrer_host ORDER BY (event_kind='page_view') DESC,occurred_at,id))[1] AS referrer_host
    FROM cadu_reports_supertag_events WHERE site_id=%s AND occurred_at>=%s AND occurred_at<%s AND expires_at>NOW()
    GROUP BY session_id HAVING MAX(occurred_at)>=%s"""


def count_window(sessions, actions, first_visits, site_host, now, views=()):
    """Every visit of a window, by the same rules as the list (bot_kind, step_signal, mark_returning) but without its paths.
    `first_visits`: {visitor_id: (session_id, started_at)} of each browser's first visit in the last 30 days.
    The ids come newest first: the list is a page of `people_ids`, so robots never take the place of a person."""
    people, robots = [], []
    for row in sorted(sessions, key=lambda row: (row['last_at'], str(row['session_id'])), reverse=True):
        if row['internal']:
            continue
        silent = (not row['human'] and row['pages'] >= SUSPECT_MIN_PAGES
                  and (now - row['started_at']).total_seconds() >= SUSPECT_AFTER_SECONDS)
        (robots if row['bot'] or silent else people).append(row)
    ids = [str(row['session_id']) for row in people]
    known, done = set(ids), {}
    for row in sorted(actions, key=lambda row: row['at']):
        if str(row['session_id']) in known:
            signal = step_signal({'kind': row['event_kind'], 'path': row.get('page_path'), 'channel': row.get('channel'),
                                  'target_host': normalize_host(row['link_host']) if row.get('link_host') else None}, site_host)
            done.setdefault(str(row['session_id']), []).append((row['event_kind'], page_key(row.get('page_path')), signal))
    returning = 0
    for row in people:
        first = first_visits.get(str(row['visitor_id']))
        returning += bool(first and first[0] != str(row['session_id']) and first[1] < row['started_at'])
    return {'sessions': len(sessions), 'people': len(people), 'robots': len(robots), 'returning': returning,
            'converted': [item for item in ids if any(signal for _, _, signal in done.get(item, ()))],
            'remarketing': sum(is_remarketing(row['utm_source'], row['utm_medium'], row['utm_campaign']) for row in people),
            'replayed': sum(row['last_at'] >= now - REPLAY for row in people), 'people_ids': ids, 'robot_ids': [str(row['session_id']) for row in robots], 'funnel': window_funnel(people, views, done, now)}


def spread(items, limit):
    """Up to `limit` of the items, evenly spaced."""
    return items if len(items) <= limit else [items[index * len(items) // limit] for index in range(limit)]


def window_funnel(people, views, actions, now):
    """What the funnel of the screen needs from every visit of the window, equal visits together. The stages are decided by
    the screen (liveFunnel.js), by the same rule it uses for the visits of the list.
    {paths, origins: {id: name}, visits: [[how many, origin, online, [[path, engaged]], [[action, path, signal]]]]}; `path` is an index."""
    pages = {}
    for row in sorted(views, key=lambda row: row['first_at']):
        seen = pages.setdefault(str(row['session_id']), {})
        entry = seen.setdefault(page_key(row['page_path']), [False, row['last_at']])
        entry[0], entry[1] = entry[0] or bool(row['engaged']), max(entry[1], row['last_at'])
    paths, groups, origins = {}, {}, {}
    index = lambda path: paths.setdefault(path, len(paths))
    for row in people:
        session = str(row['session_id'])
        seen = pages.get(session, {})
        steps = [(index(path), int(engaged)) for path, (engaged, _) in seen.items()]
        last = max(seen, key=lambda path: seen[path][1]) if seen else None
        if last is not None and steps[-1][0] != index(last):
            steps.append((index(last), 0))         # the visit ended on a page it had already seen
        origin = origin_platform(_event_origin(row))
        origins[origin] = PLATFORM_LABELS.get(origin, origin)
        acts = tuple(dict.fromkeys((kind, index(path), signal) for kind, path, signal in actions.get(session, ())))
        key = (origin, int((now - row['last_at']).total_seconds() <= ACTIVE_SECONDS), tuple(steps), acts)
        groups[key] = groups.get(key, 0) + 1
    return {'paths': list(paths), 'origins': origins, 'visits': [[count, *key] for key, count in groups.items()]}


def window_census(site, start, end, since, now):
    """count_window over the database. `since` is where the list starts reading, so both see the same events."""
    site_id = str(site['id'])
    sessions = _rows(_CENSUS_SQL, (list(HUMAN_SIGNALS), site_id, since, end, start))
    actions = _rows('''SELECT session_id,event_kind,page_path,event_data->>'link_host' AS link_host,event_data->>'channel' AS channel,
            MIN(occurred_at) AS at
        FROM cadu_reports_supertag_events WHERE site_id=%s AND occurred_at>=%s AND occurred_at<%s AND expires_at>NOW()
          AND event_kind IN ('conversion','form_submit','whatsapp_click','contact_click','outbound_click','file_download')
        GROUP BY 1,2,3,4,5''', (site_id, since, end))
    # Engaged: scrolled half of the page or clicked on something with a name (the rule of visitStage in liveFunnel.js).
    views = _rows('''SELECT session_id,page_path,MIN(occurred_at) FILTER (WHERE event_kind='page_view') AS first_at,
            MAX(occurred_at) FILTER (WHERE event_kind='page_view') AS last_at,
            BOOL_OR(CASE WHEN event_kind='scroll_depth' THEN COALESCE(event_data->>'depth','') ~ '^([5-9][0-9]|[1-9][0-9][0-9]+)$'
                WHEN event_kind='click' THEN BTRIM(COALESCE(event_data->>'el_label',''))<>'' AND BTRIM(event_data->>'el_label') !~* %s
                ELSE FALSE END) AS engaged
        FROM cadu_reports_supertag_events WHERE site_id=%s AND occurred_at>=%s AND occurred_at<%s AND expires_at>NOW()
          AND event_kind IN ('page_view','scroll_depth','click')
        GROUP BY session_id,page_path HAVING BOOL_OR(event_kind='page_view')''', (NOISE_CLICK.pattern, site_id, since, end))
    first = _rows('''SELECT DISTINCT ON (visitor_id) visitor_id,session_id,occurred_at AS started_at FROM cadu_reports_supertag_events
        WHERE site_id=%s AND event_kind='page_view' AND occurred_at>=%s AND expires_at>NOW()
        ORDER BY visitor_id,occurred_at,id''', (site_id, now - timedelta(days=RETURN_DAYS)))
    return count_window(sessions, actions, {str(row['visitor_id']): (str(row['session_id']), row['started_at']) for row in first},
                        normalize_host(site['allowed_host']), now, views)


# The latest sessions of a window that fits in one page.
RECENT_SQL = '''SELECT session_id FROM cadu_reports_supertag_events
            WHERE site_id=%s AND occurred_at>=%s AND occurred_at<%s AND expires_at>NOW()
            GROUP BY session_id ORDER BY MAX(occurred_at) DESC LIMIT %s'''


def live_snapshot(site, client_id, minutes, screen_url=None, window=None, offset=0, converted=False):
    """Who is on the site in the last `minutes`: people and robots with their paths, and the pages they are on.

    `screen_url(query)` builds the address of a page's small screenshot; the public view passes its own.
    `converted`: list only the visits of the window that converted, wherever they are in it.
    A window with more visits than a page is listed by people (`window_census`), with the funnel of the whole window and, on
    the first page, the conversions that are not on it and a sample of the last week for the replay (`highlights`).
    """
    now = datetime.now(timezone.utc)
    start, end, label, minutes = window_bounds(window or str(minutes), now)
    offset = max(0, int(offset or 0))
    since = min(start, now - timedelta(hours=12)) if minutes <= 60 else start - timedelta(hours=12)

    def read_census():
        from .reports_swr import remembered
        # Every screen and page of one window share this reading; a busy minute window is refreshed every 10 s by each screen.
        fresh, stale = (10, 20) if minutes <= 60 else (60, 300)
        return remembered(('live-census', str(site['id']), window or str(minutes)), lambda: window_census(site, start, end, since, now),
                          fresh=fresh, stale=stale)
    def busy():
        found = _rows('''SELECT COUNT(*) AS total FROM (SELECT 1 FROM cadu_reports_supertag_events
            WHERE site_id=%s AND occurred_at>=%s AND occurred_at<%s AND expires_at>NOW() GROUP BY session_id LIMIT %s) seen''',
                      (str(site['id']), start, end, MAX_SESSIONS + 1))
        return bool(found) and found[0]['total'] > MAX_SESSIONS
    census = read_census() if minutes > 60 or converted or offset or busy() else None
    listed, highlighted, wanted = [], [], []
    if census:
        listed = census['converted'] if converted else census['people_ids']
        wanted = listed[offset:offset + MAX_SESSIONS]
        if not offset and not converted:
            shown = set(wanted)
            highlighted = [item for item in census['converted'] if item not in shown][:MAX_BESIDE]
            if minutes > 60:
                shown.update(highlighted)
                highlighted += [item for item in spread(listed[MAX_SESSIONS:census['replayed']], MAX_REPLAY) if item not in shown]
            wanted = wanted + highlighted + census['robot_ids'][:MAX_BESIDE]
    # Sessions seen in the window, read whole (up to 12 hours back) so each path starts at the landing page.
    events = _rows(f'''WITH recent AS (
            {'SELECT UNNEST(%s::uuid[]) AS session_id' if census else RECENT_SQL}
        )
        SELECT e.id,e.session_id,e.visitor_id,e.event_kind,e.event_name,e.page_path,e.referrer_host,e.occurred_at,
            e.viewport_width,e.attribution->>'utm_source' AS utm_source,e.attribution->>'utm_campaign' AS utm_campaign,
            e.attribution->>'utm_medium' AS utm_medium,e.attribution->>'click_id' AS click_id,e.event_data->>'bot' AS bot,e.event_data->>'os' AS os,
            e.event_data->>'browser' AS browser,e.event_data->>'link_host' AS link_host,
            e.event_data->>'channel' AS channel,e.event_data->>'title' AS title,NULLIF(e.event_data->>'duration_ms','')::int AS duration_ms,
            e.event_data->>'depth' AS depth,e.event_data->>'el_label' AS el_label,e.event_data->>'file_ext' AS file_ext
        FROM cadu_reports_supertag_events e JOIN recent r USING (session_id)
        WHERE e.site_id=%s AND e.occurred_at>=%s AND e.occurred_at<%s AND e.expires_at>NOW()
        ORDER BY e.session_id,e.occurred_at,e.id''',
        (*([wanted] if census else [str(site['id']), start, end, MAX_SESSIONS]), str(site['id']), since, end))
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
    beside = set(highlighted)
    highlights = [row for row in people if row['session_id'] in beside]
    people = [row for row in people if row['session_id'] not in beside]
    # Screens for where people are now and for the most visited pages (the rooms of the 3D view).
    visited = {}
    for row in people:
        for step in row['steps']:
            if step['kind'] == 'page_view':
                visited[page_key(step['path'])] = visited.get(page_key(step['path']), 0) + 1
    busiest = sorted(visited, key=lambda path: -visited[path])[:14]
    pages = page_cards(events, [row['current_path'] for row in people] + busiest, client_id, site['allowed_host'],
                       str(site['id']), screen_url)
    long_window = minutes > 60
    # With a census every total is of the whole window: the list holds one page of it.
    totals = {'people': len(people), 'people_active': sum(row['active'] for row in people),
              'people_with_signal': sum(bool(row['signals']) for row in people),
              'people_remarketing': sum(row['remarketing'] for row in people),
              'people_returning': sum(bool(row.get('returning')) for row in people),
              'robots': len(robots), 'robots_active': sum(row['active'] for row in robots)}
    if census:
        totals.update(people_with_signal=len(census['converted']), people_remarketing=census['remarketing'],
                      people_returning=census['returning'], robots=census['robots'])
    return dict(
        generated_at=now.isoformat(), window_minutes=minutes, window_label=label, window_start=start.isoformat(),
        window_end=end.isoformat(), long_window=long_window, offset=offset, page_size=MAX_SESSIONS,
        window_totals={'sessions': census['sessions'], 'people': census['people']} if census else None, only_converted=converted,
        active_seconds=ACTIVE_SECONDS,
        site={'id': str(site['id']), 'host': site['allowed_host']},
        totals=totals,
        pages=pages, sessions=people, robots=robots, highlights=highlights, truncated=len(listed) > offset + MAX_SESSIONS,
        # Only when the list is a part of the window; with everything loaded the screen counts from the list itself.
        funnel=census['funnel'] if census and not converted and len(listed) > MAX_SESSIONS else None)


FLOW_NODE_FIELDS = ('id', 'type', 'kind', 'stage', 'title', 'path', 'host', 'x', 'y', 'isEntry', 'status', 'event_name')


def _flow_body(row):
    config = row.get('config') or {}
    nodes = [{key: node[key] for key in FLOW_NODE_FIELDS if key in node} for node in config.get('nodes', [])
             if node.get('id') and node.get('type')]
    known = {node['id'] for node in nodes}
    edges = [{'from': edge['from'], 'to': edge['to']} for edge in config.get('edges', [])
             if edge.get('from') in known and edge.get('to') in known]
    observed = str(row['name']).startswith('Jornada observada')
    return {'id': str(row['id']), 'name': row['name'], 'revision': row['published_revision'], 'observed': observed,
            'nodes': nodes, 'edges': edges}


def flow_payload(rows):
    """Every published flow of a site, as the Supervisão screen draws them: pages, goals and the paths between them.
    `rows` come newest first; the default is the newest flow someone built, before the automatic "Jornada observada".
    `flow`, `nodes` and `edges` repeat the default one."""
    flows = [_flow_body(row) for row in rows]
    flows.sort(key=lambda item: item['observed'])   # stable: newest first inside each group
    chosen = flows[0] if flows else None
    if not chosen:
        return {'flows': [], 'flow': None, 'nodes': [], 'edges': []}
    return {'flows': flows, 'flow': {key: chosen[key] for key in ('id', 'name', 'revision')},
            'nodes': chosen['nodes'], 'edges': chosen['edges']}


def site_flow(site_id, client_id):
    rows = _rows('''SELECT f.id,f.name,f.published_revision,v.config FROM cadu_reports_flow_registry f
        JOIN cadu_reports_flow_versions v ON v.flow_id=f.id AND v.revision=f.published_revision
        WHERE f.client_id=%s AND f.site_id=%s AND f.status='published'
        ORDER BY f.published_at DESC NULLS LAST,f.updated_at DESC LIMIT 20''', (client_id, str(site_id)))
    return flow_payload(rows)


def day_start(now):
    """Midnight of today in São Paulo, as UTC: the "hoje" of the day totals."""
    from zoneinfo import ZoneInfo
    local = now.astimezone(ZoneInfo('America/Sao_Paulo'))
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


def count_day(sessions, actions, site_host):
    """`sessions`: one row per session of the day with `bot` and `internal`; `actions`: (session_id, event_kind,
    page_path, link_host, channel) of the candidate events. Visits of people and how many of them converted."""
    people = {str(row['session_id']) for row in sessions if not row.get('bot') and not row.get('internal')}
    converted = set()
    for row in actions:
        session_id = str(row['session_id'])
        if session_id not in people:
            continue
        step = {'kind': row['event_kind'], 'path': row.get('page_path'), 'channel': row.get('channel')}
        if row.get('link_host'):
            step['target_host'] = normalize_host(row['link_host'])
        if step_signal(step, site_host):
            converted.add(session_id)
    return {'sessions': len(people), 'confirmed': len(converted)}


def day_totals(site, now=None):
    """Today's visits (people only) and conversions, São Paulo day. Robots marked by the
    collector and the site's admin area are left out; a robot without the mark still counts until it is recognised."""
    now = now or datetime.now(timezone.utc)
    start = day_start(now)
    sessions = _rows('''SELECT session_id,BOOL_OR(COALESCE(event_data->>'bot','')<>'') AS bot,
            BOOL_OR(page_path ~* '^/(wp-admin|wp-login|admin|cpanel)(/|$|\\.)') AS internal
        FROM cadu_reports_supertag_events WHERE site_id=%s AND occurred_at>=%s AND expires_at>NOW()
        GROUP BY session_id''', (str(site['id']), start))
    actions = _rows('''SELECT DISTINCT session_id,event_kind,page_path,event_data->>'link_host' AS link_host,
            event_data->>'channel' AS channel
        FROM cadu_reports_supertag_events WHERE site_id=%s AND occurred_at>=%s AND expires_at>NOW()
          AND event_kind IN ('conversion','form_submit','whatsapp_click','contact_click','outbound_click')''',
        (str(site['id']), start))
    return dict(count_day(sessions, actions, normalize_host(site['allowed_host'])), day_start=start.isoformat())


def bundle_version(bundle='ao_vivo/app.js'):
    """The date of a build names its version, so a new deploy is never cached. By default, the Vue Ao vivo."""
    from pathlib import Path
    from flask import current_app
    file = Path(current_app.static_folder) / 'cadu_connect' / bundle
    return int(file.stat().st_mtime) if file.exists() else 0


def register(bp):
    @bp.get('/ao-vivo')
    @bp.get('/ao-vivo/<uuid:site_id>')
    @login_required
    def supertag_live_room(site_id=None):
        """Ao vivo as its own screen (Vue), meant to stay open for monitoring; the rest of Reports is the React app."""
        from flask import make_response, redirect, render_template, session
        import secrets
        from . import reports_access
        selected = reports_access.resolve(request.args.get('client_id'))
        if request.args.get('client_id'):
            session['reports_client_id'] = selected['client_id']
        sites = _rows('''SELECT id,label,allowed_host FROM cadu_reports_supertag_sites
            WHERE client_id=%s AND revoked_at IS NULL ORDER BY created_at DESC''', (selected['client_id'],))
        if site_id is None:
            if not sites:
                return redirect('/connect/app/supertag')
            return redirect(f"/connect/ao-vivo/{sites[0]['id']}")
        site = next((row for row in sites if str(row['id']) == str(site_id)), None)
        if not site:
            abort(404)
        session.setdefault('family_csrf', secrets.token_urlsafe(32))
        response = make_response(render_template(
            'cadu_connect/ao_vivo.html', site=site, client_id=selected['client_id'], asset_version=bundle_version(),
            csrf=session['family_csrf'], can_edit=selected['role'] != 'viewer',
            sites=[{'id': str(row['id']), 'name': row['label'] or row['allowed_host'], 'domain': row['allowed_host']}
                   for row in sites]))
        response.headers['Cache-Control'] = 'no-store'
        return response

    @bp.get('/api/v2/reports/supertag/sites/<uuid:site_id>/live/flow')
    @login_required_api
    def supertag_site_live_flow(site_id):
        """The site's published flow (pages, goals, paths): what the funnel and the map of Ao vivo are drawn from."""
        selected = _selection()
        if not _rows('SELECT 1 FROM cadu_reports_supertag_sites WHERE id=%s AND client_id=%s', (str(site_id), selected['client_id'])):
            abort(404)
        return jsonify(site_flow(site_id, selected['client_id']))

    @bp.get('/api/v2/reports/supertag/sites/<uuid:site_id>/live/day')
    @login_required_api
    def supertag_site_live_day(site_id):
        """Today's totals for the Ao vivo header; one reading per site for a minute."""
        selected = _selection()
        site = _rows('SELECT id,allowed_host FROM cadu_reports_supertag_sites WHERE id=%s AND client_id=%s',
                     (str(site_id), selected['client_id']))
        if not site:
            abort(404)
        from .reports_swr import remembered
        return jsonify(remembered(('live-day', str(site[0]['id'])), lambda: day_totals(site[0]), fresh=60, stale=300))

    @bp.get('/api/v2/reports/supertag/sites/<uuid:site_id>/live/screen')
    @login_required_api
    def supertag_site_live_screen(site_id):
        """The top of a page's existing screenshot, small (260 px wide), for the screens on the Ao vivo board."""
        selected = _selection()
        site = _rows('SELECT id,allowed_host FROM cadu_reports_supertag_sites WHERE id=%s AND client_id=%s',
                     (str(site_id), selected['client_id']))
        path = request.args.get('path', '')
        if not site or not path.startswith('/') or len(path) > 500:
            abort(404)
        return screen_response(selected['client_id'], site[0]['allowed_host'], str(site_id), path)

    @bp.get('/api/v2/reports/supertag/sites/<uuid:site_id>/live')
    @login_required_api
    def supertag_site_live(site_id):
        selected = _selection()
        site = _rows('''SELECT id,allowed_host FROM cadu_reports_supertag_sites WHERE id=%s AND client_id=%s''',
                     (str(site_id), selected['client_id']))
        if not site:
            abort(404)
        site = site[0]
        window = request.args.get('window', '').strip()
        try:
            offset = max(0, min(int(request.args.get('offset', 0)), 30000))
        except ValueError:
            offset = 0
        converted = request.args.get('converted') == '1'
        if window in LONG_WINDOWS:
            # Long windows read a lot and change slowly: one reading per site, window and page for a minute.
            from .reports_swr import remembered
            client_id = selected['client_id']
            return jsonify(remembered(('live', str(site['id']), window, offset, converted),
                                      lambda: live_snapshot(site, client_id, 1440, window=window, offset=offset, converted=converted),
                                      fresh=60, stale=300))
        try:
            minutes = WINDOWS[int(window or request.args.get('minutes', 60))]
        except (TypeError, ValueError, KeyError):
            abort(400, description='Use uma janela de 5, 15, 30 ou 60 minutos, 1 dia, ontem, 1 semana ou 1 mês.')
        return jsonify(live_snapshot(site, selected['client_id'], minutes, offset=offset, converted=converted))
