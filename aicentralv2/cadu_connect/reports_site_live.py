"""Ao vivo: who is on a site now and the path each session took, with robots grouped apart.

Reads the site's own Super Tag events (not a flow's), so it works for any site with the tag. When the site has a
published flow, each page of a session is also mapped to the flow node it matches, so the screen can walk the
person across the flow drawing.
"""
from datetime import datetime, timedelta, timezone

from flask import abort, jsonify, request

from ..auth import login_required_api
from .reports_flow_live import _event_origin
from .reports_flow_matching import match_flow_node, outbound_event_name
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
STEP_KINDS = ('page_view', 'form_submit', 'conversion', 'custom_event', 'whatsapp_click', 'outbound_click')
BOT_LABELS = {'crawler': 'Robô declarado', 'automation': 'Navegador automatizado', 'suspect': 'Sem sinais de pessoa'}


def bot_kind(events, now):
    """Why a session is a robot, or '' for a person: the collector's mark first, then the absence of human signals."""
    marks = [event['bot'] for event in events if event.get('bot')]
    if marks:
        return 'automation' if 'automation' in marks else 'crawler'
    if any(event['event_kind'] in HUMAN_SIGNALS for event in events):
        return ''
    first = min(event['occurred_at'] for event in events)
    pages = len({event['page_path'] for event in events if event['event_kind'] == 'page_view'})
    if (now - first).total_seconds() >= SUSPECT_AFTER_SECONDS and pages >= SUSPECT_MIN_PAGES:
        return 'suspect'
    return ''


def session_steps(events, nodes, site_host):
    """The visible steps of a session: pages and actions in order, repeated views of one page folded together."""
    steps = []
    for event in events:
        kind = event['event_kind']
        if kind not in STEP_KINDS:
            if kind == 'page_leave' and steps and steps[-1]['path'] == event['page_path'] and event.get('duration_ms'):
                steps[-1]['seconds'] = round((steps[-1].get('seconds') or 0) + int(event['duration_ms']) / 1000)
            continue
        name = event.get('event_name')
        if kind == 'outbound_click':
            match_kind, name = 'click', outbound_event_name(event.get('link_host'))
        else:
            match_kind = kind
        node = match_flow_node(nodes, event['page_path'], site_host, match_kind, name) if nodes else None
        if steps and kind == 'page_view' and steps[-1]['kind'] == 'page_view' and steps[-1]['path'] == event['page_path']:
            continue
        step = {'kind': kind, 'path': event['page_path'], 'at': event['occurred_at'].isoformat(),
                'node_id': node['id'] if node else None}
        if kind == 'outbound_click' and event.get('link_host'):
            step['target_host'] = event['link_host']
        if name and kind in ('custom_event', 'conversion'):
            step['event_name'] = name
        steps.append(step)
    return steps[-MAX_STEPS:]


def summarize(sessions_events, nodes, site_host, now):
    """One row per session, people first and newest activity first; robots carry the reason they were grouped."""
    rows = []
    for session_id, events in sessions_events.items():
        events.sort(key=lambda event: (event['occurred_at'], event['id']))
        first, last = events[0], events[-1]
        landing = next((event for event in events if event['event_kind'] == 'page_view'), first)
        platform = origin_platform(_event_origin(landing))
        device = next((event for event in events if event.get('os')), {})
        steps = session_steps(events, nodes, site_host)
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
            'conversions': sum(1 for event in events if event['event_kind'] == 'conversion'),
            'bot': bot or None, 'bot_label': BOT_LABELS.get(bot),
            'steps': steps,
        })
    people = sorted([row for row in rows if not row['bot']], key=lambda row: (not row['active'], _neg(row['last_seen_at'])))
    robots = sorted([row for row in rows if row['bot']], key=lambda row: _neg(row['last_seen_at']))
    return people, robots


def _neg(iso):
    """Sort key for newest first on ISO timestamps."""
    return -datetime.fromisoformat(iso).timestamp()


def _published_flow(client_id, site_id):
    rows = _rows("""SELECT f.id,f.name,f.config FROM cadu_reports_flow_registry f
        WHERE f.client_id=%s AND f.site_id=%s AND f.status='published'
        ORDER BY f.published_at DESC NULLS LAST LIMIT 1""", (client_id, site_id))
    return rows[0] if rows else None


def register(bp):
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
        # Sessions seen in the window, read whole (from their first event today) so each path starts at the landing page.
        events = _rows('''WITH recent AS (
                SELECT session_id,MAX(occurred_at) AS last_at FROM cadu_reports_supertag_events
                WHERE site_id=%s AND occurred_at>=%s AND expires_at>NOW()
                GROUP BY session_id ORDER BY last_at DESC LIMIT %s
            )
            SELECT e.id,e.session_id,e.visitor_id,e.event_kind,e.event_name,e.page_path,e.referrer_host,e.occurred_at,
                e.viewport_width,e.attribution->>'utm_source' AS utm_source,e.attribution->>'utm_campaign' AS utm_campaign,
                e.attribution->>'click_id' AS click_id,e.event_data->>'bot' AS bot,e.event_data->>'os' AS os,
                e.event_data->>'browser' AS browser,e.event_data->>'link_host' AS link_host,
                NULLIF(e.event_data->>'duration_ms','')::int AS duration_ms
            FROM cadu_reports_supertag_events e JOIN recent r USING (session_id)
            WHERE e.site_id=%s AND e.occurred_at>=%s AND e.expires_at>NOW()
            ORDER BY e.session_id,e.occurred_at,e.id''',
            (str(site['id']), now - timedelta(minutes=minutes), MAX_SESSIONS, str(site['id']), now - timedelta(hours=12)))
        flow = _published_flow(selected['client_id'], str(site['id']))
        nodes = [node for node in ((flow or {}).get('config') or {}).get('nodes', []) if isinstance(node, dict)]
        grouped = {}
        for event in events:
            grouped.setdefault(event['session_id'], []).append(event)
        people, robots = summarize(grouped, nodes, site['allowed_host'], now)
        return jsonify(
            generated_at=now.isoformat(), window_minutes=minutes, active_seconds=ACTIVE_SECONDS,
            site={'id': str(site['id']), 'host': site['allowed_host']},
            totals={'people': len(people), 'people_active': sum(row['active'] for row in people),
                    'robots': len(robots), 'robots_active': sum(row['active'] for row in robots)},
            sessions=people, robots=robots, truncated=len(grouped) >= MAX_SESSIONS,
            flow={'id': str(flow['id']), 'name': flow['name'],
                  'nodes': [{key: node.get(key) for key in ('id', 'type', 'kind', 'title', 'path', 'host', 'x', 'y', 'stage',
                                                            'target_host', 'event_name', 'source')} for node in nodes],
                  'edges': [{'from': edge.get('from'), 'to': edge.get('to')} for edge in (flow['config'] or {}).get('edges', [])
                            if isinstance(edge, dict)]} if flow else None)
