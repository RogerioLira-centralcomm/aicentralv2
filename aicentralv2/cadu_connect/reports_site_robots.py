"""Robots on a site: which robots come, how often, what they hit and how they arrived (link, campaign, referrer).

Read-only over the Super Tag events. Only robots that run the page are seen (link previews, headless browsers,
some crawlers): most crawlers never execute JavaScript, so they reach the site's server logs, not the tag.
A session is a robot when the collector marked it, when it opened the site's admin area (the site's own team), or
when it loaded several pages with no sign of a person (same rule as the Ao vivo list).
"""
from datetime import datetime, timedelta, timezone

from flask import abort, jsonify, request

from ..auth import login_required_api
from .reports_site_live import HUMAN_SIGNALS, SUSPECT_AFTER_SECONDS, SUSPECT_MIN_PAGES
from .reports_tech import BOT_GROUPS
from .reports_v1 import _rows, _selection

PERIODS = {1, 7, 30}
SAO_PAULO = timezone(timedelta(hours=-3))
MAX_ROBOT_SESSIONS = 5000
INTERNAL_SQL = r'^/(wp-admin|wp-login|admin|cpanel)(/|$|\.)'
GROUP_LABELS = {**BOT_GROUPS, 'internal': 'Acesso interno', 'suspect': 'Sem sinais de pessoa'}
MARK_NAMES = {'crawler': ('Robô declarado', 'other'), 'automation': ('Navegador automatizado', 'automation')}

# One row per session in the period, with what classifies it; the HAVING keeps only robot sessions.
_SESSIONS_SQL = '''
    SELECT session_id,MAX(event_data->>'bot') AS bot,MAX(event_data->>'bot_name') AS bot_name,
        MAX(event_data->>'bot_group') AS bot_group,
        COUNT(*) FILTER (WHERE event_kind='page_view')::int AS views,
        COUNT(DISTINCT page_path) FILTER (WHERE event_kind='page_view')::int AS pages,
        BOOL_OR(event_kind = ANY(%(human)s)) AS human,BOOL_OR(page_path ~* %(internal)s) AS internal,
        MIN(occurred_at) AS first_at,MAX(occurred_at) AS last_at
    FROM cadu_reports_supertag_events
    WHERE site_id=%(site)s AND occurred_at>=%(since)s AND expires_at>NOW()
    GROUP BY session_id
    HAVING MAX(event_data->>'bot') IS NOT NULL OR BOOL_OR(page_path ~* %(internal)s)
        OR (NOT BOOL_OR(event_kind = ANY(%(human)s))
            AND COUNT(DISTINCT page_path) FILTER (WHERE event_kind='page_view')>=%(min_pages)s
            AND MIN(occurred_at) <= %(settled)s)
    ORDER BY MAX(occurred_at) DESC LIMIT %(limit)s'''

_PEOPLE_SQL = '''SELECT COUNT(DISTINCT session_id)::int AS sessions FROM cadu_reports_supertag_events
    WHERE site_id=%(site)s AND occurred_at>=%(since)s AND expires_at>NOW() AND event_kind='page_view' '''

# The first page of each robot session: where it landed and what brought it (referrer, campaign tags, ad click id).
_LANDINGS_SQL = '''
    SELECT DISTINCT ON (session_id) session_id,page_path AS landing,NULLIF(referrer_host,'') AS referrer_host,
        NULLIF(attribution->>'utm_source','') AS utm_source,NULLIF(attribution->>'utm_medium','') AS utm_medium,
        NULLIF(attribution->>'utm_campaign','') AS utm_campaign,(COALESCE(attribution->>'click_id','')<>'') AS ad_click,
        NULLIF(event_data->>'browser','') AS browser,NULLIF(event_data->>'os','') AS os
    FROM cadu_reports_supertag_events
    WHERE site_id=%(site)s AND occurred_at>=%(since)s AND expires_at>NOW() AND event_kind='page_view'
      AND session_id::text = ANY(%(sessions)s)
    ORDER BY session_id,occurred_at,id'''

_HITS_SQL = '''
    SELECT session_id,page_path,COUNT(*)::int AS views,(MIN(occurred_at) AT TIME ZONE 'America/Sao_Paulo')::date AS day
    FROM cadu_reports_supertag_events
    WHERE site_id=%(site)s AND occurred_at>=%(since)s AND expires_at>NOW() AND event_kind='page_view'
      AND session_id::text = ANY(%(sessions)s)
    GROUP BY session_id,page_path'''


def classify(row):
    """(name, group) of a robot session: the robot the collector named, the admin team, or no sign of a person."""
    if row.get('internal'):
        return 'Acesso interno (admin)', 'internal'
    if row.get('bot'):
        if row.get('bot_name'):
            return row['bot_name'], row.get('bot_group') or 'other'
        return MARK_NAMES.get(row['bot'], MARK_NAMES['crawler'])
    return 'Sem sinais de pessoa', 'suspect'


def arrival_of(landing):
    """How a robot session arrived, in words: an ad click, campaign tags, another site or straight to the address."""
    if not landing:
        return 'Desconhecida'
    if landing.get('ad_click'):
        return f"Clique em anúncio{(' · ' + landing['utm_source']) if landing.get('utm_source') else ''}"
    if landing.get('utm_source'):
        return ' · '.join(filter(None, ['Link com campanha', landing['utm_source'], landing.get('utm_campaign')]))
    if landing.get('referrer_host'):
        return f"Veio de {landing['referrer_host']}"
    return 'Direto no endereço'


def robots_report(sessions, landings, hits, people_sessions):
    """The robots panel from the robot sessions, their first page and the pages they hit."""
    by_session = {str(row['session_id']): row for row in landings}
    hits_by_session = {}
    for hit in hits:
        hits_by_session.setdefault(str(hit['session_id']), []).append(hit)
    robots, groups, pages, arrivals, daily = {}, {}, {}, {}, {}
    for row in sessions:
        key = str(row['session_id'])
        name, group = classify(row)
        landing = by_session.get(key)
        how = arrival_of(landing)
        robot = robots.setdefault(name, {'name': name, 'group': group, 'group_label': GROUP_LABELS.get(group, group),
                                         'sessions': 0, 'views': 0, 'first_seen': None, 'last_seen': None,
                                         '_pages': {}, '_arrivals': {}, '_landings': {}})
        robot['sessions'] += 1
        robot['views'] += int(row.get('views') or 0)
        first, last = row['first_at'].isoformat(), row['last_at'].isoformat()
        robot['first_seen'] = min(filter(None, [robot['first_seen'], first]))
        robot['last_seen'] = max(filter(None, [robot['last_seen'], last]))
        robot['_arrivals'][how] = robot['_arrivals'].get(how, 0) + 1
        if landing:
            robot['_landings'][landing['landing']] = robot['_landings'].get(landing['landing'], 0) + 1
        bucket = groups.setdefault(group, {'group': group, 'label': GROUP_LABELS.get(group, group), 'sessions': 0, 'views': 0})
        bucket['sessions'] += 1
        bucket['views'] += int(row.get('views') or 0)
        entry = arrivals.setdefault(how, {'arrival': how, 'sessions': 0, 'robots': set(), 'example': None})
        entry['sessions'] += 1
        entry['robots'].add(name)
        if landing and not entry['example']:
            entry['example'] = {'landing': landing['landing'], 'referrer_host': landing.get('referrer_host'),
                                'utm_source': landing.get('utm_source'), 'utm_medium': landing.get('utm_medium'),
                                'utm_campaign': landing.get('utm_campaign'), 'ad_click': bool(landing.get('ad_click'))}
        for hit in hits_by_session.get(key, []):
            path, views = hit['page_path'], int(hit['views'])
            robot['_pages'][path] = robot['_pages'].get(path, 0) + views
            page = pages.setdefault(path, {'path': path, 'views': 0, 'sessions': 0, 'robots': set()})
            page['views'] += views
            page['sessions'] += 1
            page['robots'].add(name)
        day = row['first_at'].astimezone(SAO_PAULO).date().isoformat()
        daily[day] = daily.get(day, 0) + 1
    top = lambda counts, size: [{'value': value, 'count': count} for value, count in sorted(counts.items(), key=lambda item: -item[1])[:size]]
    robot_rows = []
    for robot in sorted(robots.values(), key=lambda item: -item['sessions']):
        robot_rows.append({**{k: v for k, v in robot.items() if not k.startswith('_')},
                           'pages': top(robot['_pages'], 5), 'arrivals': top(robot['_arrivals'], 3),
                           'landings': top(robot['_landings'], 3)})
    total = sum(item['sessions'] for item in robot_rows)
    everyone = max(people_sessions, total)
    return {
        'totals': {'robot_sessions': total, 'robot_views': sum(item['views'] for item in robot_rows),
                   'sessions': everyone, 'share': round(total * 100 / everyone, 1) if everyone else 0,
                   'robots': len(robot_rows)},
        'groups': sorted(groups.values(), key=lambda item: -item['sessions']),
        'robots': robot_rows,
        'pages': [{**page, 'robots': sorted(page['robots'])} for page in sorted(pages.values(), key=lambda item: -item['views'])[:15]],
        'arrivals': [{**item, 'robots': sorted(item['robots'])} for item in sorted(arrivals.values(), key=lambda item: -item['sessions'])[:10]],
        'daily': [{'day': day, 'sessions': count} for day, count in sorted(daily.items())],
    }


def register(bp):
    @bp.get('/api/v2/reports/supertag/sites/<uuid:site_id>/robots')
    @login_required_api
    def supertag_site_robots(site_id):
        selected = _selection()
        site = _rows('SELECT id FROM cadu_reports_supertag_sites WHERE id=%s AND client_id=%s', (str(site_id), selected['client_id']))
        if not site:
            abort(404)
        try:
            days = int(request.args.get('days', 7))
        except (TypeError, ValueError):
            days = 0
        if days not in PERIODS:
            abort(400, description='Use 1, 7 ou 30 dias.')
        now = datetime.now(timezone.utc)
        scope = {'site': str(site_id), 'since': now - timedelta(days=days), 'human': list(HUMAN_SIGNALS),
                 'internal': INTERNAL_SQL, 'min_pages': SUSPECT_MIN_PAGES,
                 'settled': now - timedelta(seconds=SUSPECT_AFTER_SECONDS), 'limit': MAX_ROBOT_SESSIONS}
        sessions = _rows(_SESSIONS_SQL, scope)
        ids = [str(row['session_id']) for row in sessions]
        landings = _rows(_LANDINGS_SQL, {**scope, 'sessions': ids}) if ids else []
        hits = _rows(_HITS_SQL, {**scope, 'sessions': ids}) if ids else []
        people = _rows(_PEOPLE_SQL, scope)[0]['sessions']
        report = robots_report(sessions, landings, hits, people)
        return jsonify(days=days, generated_at=now.isoformat(), truncated=len(sessions) >= MAX_ROBOT_SESSIONS,
                       note='A Super Tag só vê robôs que abrem a página no navegador; a maioria dos rastreadores '
                            'não executa a página e aparece apenas nos registros do servidor do site.', **report)
