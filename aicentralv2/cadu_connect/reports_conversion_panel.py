"""Conversions panel: one conversion is one visit with a lead action, counted once, read by origin and campaign.

Lead actions: a form sent (or the thank-you page after it: same lead), a WhatsApp click, an exit to the sign-up or
checkout site, a click to call or to e-mail. Not leads, and shown apart so nothing disappears silently: login and
admin forms, job applications, exits to the client area or to the brand's other sites.
"""
import re
import threading
import time
from datetime import date, timedelta, timezone

from flask import jsonify

from ..auth import login_required_api
from .reports_flow_generator import GOAL_HOST, exit_role
from .reports_flow_matching import normalize_host
from .reports_journey import (_CRM_SQL, _PATH, _SCOPE, _customer_scope, _narrowing, _rows, _selection, _site_param,
                              _window, _window_json, previous_window)
from .reports_page_identity import normalize_path
from .reports_remarketing import remarketing_sql

TYPES = {'form': 'Formulário', 'whatsapp': 'WhatsApp', 'signup': 'Inscrição', 'phone': 'Ligação', 'email': 'E-mail'}
TYPE_ORDER = list(TYPES)
EXCLUDED = {'login': 'Login e área administrativa', 'jobs': 'Trabalhe conosco e vagas',
            'portal': 'Saída para área de clientes ou outro site da marca'}
LOGIN = re.compile(r'(^|/)(wp-admin|wp-login(\.php)?|admin|administrator|cpanel|login|logon|entrar|signin|sign-in|'
                   r'minha-conta|my-account|area-do-aluno|area-do-cliente|area-restrita|portal|perfil|meu-perfil|profile|senha|password|'
                   r'esqueci-a-senha)(/|$|\.|\?)', re.I)
JOBS = re.compile(r'(^|/)(trabalhe-conosco|trabalhe-na-[a-z-]+|carreiras|careers|jobs|vagas-de-emprego|banco-de-talentos)(/|$)', re.I)
WHATSAPP_HOST = re.compile(r'(^|\.)(wa\.me|whatsapp\.com|api\.whatsapp\.com|web\.whatsapp\.com)$', re.I)
ID_SEGMENT = re.compile(r'/([0-9]+|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{16,})(?=/|$)', re.I)
SAO_PAULO = timezone(timedelta(hours=-3))
MAX_ACTIONS = 50000

# One row per visit with a page view, with what Fluxos reads to leave robots out and to name the origin (VISIT_COLUMNS).
_VISITS_SQL = f'''WITH ev AS (
    SELECT e.id,e.site_id,e.session_id,e.event_kind,e.page_path,{_PATH} AS path,e.occurred_at,e.referrer_host,e.attribution,e.event_data,
        s.allowed_host AS site_host
    {_SCOPE} @NARROW@
), first_view AS (
    SELECT site_id,session_id,page_path,MIN(occurred_at) AS at FROM ev WHERE event_kind='page_view' GROUP BY site_id,session_id,page_path
), paths AS (
    SELECT site_id,session_id,(ARRAY_AGG(page_path ORDER BY at))[1:8] AS paths FROM first_view GROUP BY site_id,session_id
), landings AS (
    SELECT DISTINCT ON (site_id,session_id) site_id,session_id,path AS landing,{remarketing_sql()} AS remarketing
    FROM ev WHERE event_kind='page_view' ORDER BY site_id,session_id,occurred_at,id
), visits AS (
    SELECT site_id,session_id,MIN(site_host) AS site_host,@VISIT@
    FROM ev GROUP BY site_id,session_id
)
    SELECT v.*,p.paths,l.landing,l.remarketing
    FROM visits v JOIN paths p USING (site_id,session_id) JOIN landings l USING (site_id,session_id)'''
# Every candidate action; Python decides what is a lead and joins it to its visit.
_ACTIONS_SQL = f'''SELECT e.site_id,e.session_id,e.event_kind,{_PATH} AS path,e.occurred_at,s.allowed_host AS site_host,
        e.event_data->>'channel' AS channel,e.event_data->>'link_host' AS link_host
    {_SCOPE} @NARROW@
        AND e.event_kind IN ('conversion','form_submit','whatsapp_click','contact_click','outbound_click')
    ORDER BY e.occurred_at DESC LIMIT {MAX_ACTIONS}'''
MARKED_SINCE = date(2026, 12, 17)      # the collector started marking robots on this day; older visits carry no mark

# Core Web Vitals measured on the visitors' own pages (the Super Tag sends them with the page_leave of the loaded page).
_VITALS_SQL = f'''SELECT {_PATH} AS path,e.viewport_width AS width,(e.event_data->>'lcp')::numeric AS lcp,
        (e.event_data->>'inp')::numeric AS inp,(e.event_data->>'cls')::numeric AS cls
    {_SCOPE} @NARROW@ AND e.event_kind='page_leave' AND e.event_data ? 'lcp'
        AND NOT EXISTS (SELECT 1 FROM cadu_reports_supertag_events b WHERE b.site_id=e.site_id AND b.session_id=e.session_id
            AND b.event_kind='page_view' AND COALESCE(b.event_data->>'bot','')<>'')   -- robot visits are not visitors
    ORDER BY e.occurred_at DESC LIMIT {MAX_ACTIONS}'''
# Google's limits: up to the first value is good, above the second is poor.
VITAL_RANGES = {'lcp': (2500, 4000), 'inp': (200, 500), 'cls': (0.1, 0.25)}
VITAL_MIN_SAMPLES = 10      # fewer page loads than this are shown as too few to grade
_GRADES = ('good', 'improve', 'poor')


def metric_score(key, value):
    """0 to 10 for one metric, in step with Google's bands: good is 8 to 10, to improve 5 to 7.9, poor below 5."""
    good, poor = VITAL_RANGES[key]
    if value <= good:
        return round(10 - 2 * value / good, 1)
    if value <= poor:
        return min(7.9, round(8 - 3 * (value - good) / (poor - good), 1))
    return min(4.9, round(5 * poor / value, 1))


def _device(width):
    """'mobile' for a phone, 'desktop' for a computer, None for tablets and unknown widths."""
    if not width or width <= 0:
        return None
    return 'mobile' if width < 768 else 'desktop' if width >= 1024 else None


def _p75(values):
    ordered = sorted(values)
    return ordered[max(0, -(-len(ordered) * 3 // 4) - 1)] if ordered else None


def page_vitals(rows, places, min_samples=VITAL_MIN_SAMPLES):
    """{place: {'mobile': ..., 'desktop': ...}} for the pages listed: the 75th percentile of each metric (the figure
    Google grades) and the grade, which is the worst of the metrics listed in `graded`: each one needs min_samples values
    of its own, since not every load has an interaction (INP) or reports layout shifts (CLS). `score` is the same reading
    from 0 to 10: the lowest score of the graded metrics."""
    wanted, found = set(places), {}
    for row in rows:
        place, device = page_pattern(row['path']), _device(row.get('width'))
        if place not in wanted or not device:
            continue
        bucket = found.setdefault((place, device), {'samples': 0, 'lcp': [], 'inp': [], 'cls': []})
        bucket['samples'] += 1
        for key in VITAL_RANGES:
            if row.get(key) is not None:
                bucket[key].append(float(row[key]))
    result = {}
    for (place, device), bucket in found.items():
        values = {key: _p75(bucket[key]) for key in VITAL_RANGES}
        graded = [key for key in VITAL_RANGES if len(bucket[key]) >= min_samples]
        grades = [0 if values[key] <= VITAL_RANGES[key][0] else 2 if values[key] > VITAL_RANGES[key][1] else 1 for key in graded]
        result.setdefault(place, {})[device] = {'samples': bucket['samples'], **values, 'graded': graded,
                                                'grade': _GRADES[max(grades)] if grades else None,
                                                'score': min(metric_score(key, values[key]) for key in graded) if graded else None}
    return result


def page_speeds(rows_fn, narrow, scope, paths):
    """{path: page_vitals of its place} for the pages of one site; `scope` has the client, the period and the site."""
    places = {path: page_pattern(path) for path in paths}
    if not places:
        return {}
    vitals = page_vitals(rows_fn(_VITALS_SQL.replace('@NARROW@', narrow), scope), places.values())
    return {path: vitals.get(place, {}) for path, place in places.items()}


def action_type(row):
    """('lead', type) for a lead action, ('excluded', reason) for one that looks like a conversion but is not, or None."""
    kind, path = row['event_kind'], str(row.get('path') or '/')
    if kind in ('form_submit', 'conversion'):
        if LOGIN.search(path):
            return 'excluded', 'login'
        if JOBS.search(path):
            return 'excluded', 'jobs'
        return 'lead', 'form'      # a thank-you page after a form is the same lead: deduplicated per visit
    if kind == 'whatsapp_click':
        return 'lead', 'whatsapp'
    if kind == 'contact_click':
        channel = (row.get('channel') or '').lower()
        return ('lead', 'email') if channel == 'email' else ('lead', 'phone') if channel in ('phone', 'tel', 'sms') else None
    if kind == 'outbound_click':
        host = normalize_host(row.get('link_host') or '')
        if not host:
            return None
        if WHATSAPP_HOST.search(host):
            return 'lead', 'whatsapp'
        role = exit_role(host, normalize_host(row.get('site_host') or ''))
        if role == 'goal':
            return 'lead', 'signup'
        if role == 'related':
            return 'excluded', 'portal'
    return None


def page_pattern(path):
    """/pedido/123/obrigado and /pedido/456/obrigado are one place."""
    return ID_SEGMENT.sub('/*', str(path or '/').lower().rstrip('/') or '/') or '/'


def _empty_types():
    return {kind: 0 for kind in TYPE_ORDER}


def split_visits(visit_rows, action_rows):
    """(visits grouped by origin, campaign and landing page; actions with their visit's origin; visits left out by reason).
    Robots, admin visits and origins follow Fluxos, so both screens give the same rate for the same site and period."""
    from .reports_flow_base import left_out_reason, visit_platform      # that module reads this one: imported when used
    visits, groups, left_out = {}, {}, {'marked': 0, 'internal': 0, 'silent': 0}
    for row in visit_rows:
        reason = left_out_reason(row)
        if reason:
            left_out[reason] += 1
            continue
        visit = {'origin': visit_platform(row, normalize_host(row.get('site_host') or '')),
                 'campaign': str(row.get('utm_campaign') or '').strip().lower(), 'landing': row['landing'], 'remarketing': bool(row.get('remarketing'))}
        visits[(str(row['site_id']), str(row['session_id']))] = visit
        key = tuple(visit.values())
        groups[key] = groups.get(key, 0) + 1
    sessions = [{'origin': origin, 'campaign': campaign, 'landing': landing, 'remarketing': remarketing, 'sessions': count}
                for (origin, campaign, landing, remarketing), count in groups.items()]
    actions = [{**row, **visit} for row in action_rows if (visit := visits.get((str(row['site_id']), str(row['session_id']))))]
    return sessions, actions, {**left_out, 'total': sum(left_out.values())}


def conversion_panel(session_rows, action_rows):
    """Conversions per visit, by type, origin, campaign, landing page, place on the site and day."""
    from .reports_flow_base import PLATFORM_LABELS      # that module reads this one: imported when used
    sessions_by_origin, sessions_by_campaign, sessions_by_landing = {}, {}, {}
    total_sessions = 0
    remarketing_sessions, remarketing_campaigns = {}, {}     # visits by origin and by (origin, campaign)
    for row in session_rows:
        count = int(row['sessions'])
        total_sessions += count
        sessions_by_origin[row['origin']] = sessions_by_origin.get(row['origin'], 0) + count
        key = (row['origin'], row['campaign'] or '')
        sessions_by_campaign[key] = sessions_by_campaign.get(key, 0) + count
        sessions_by_landing[row['landing']] = sessions_by_landing.get(row['landing'], 0) + count
        if row.get('remarketing'):
            remarketing_sessions[row['origin']] = remarketing_sessions.get(row['origin'], 0) + count
            remarketing_campaigns[key] = remarketing_campaigns.get(key, 0) + count
    visits, excluded = {}, {}
    for row in action_rows:
        found = action_type(row)
        if not found:
            continue
        outcome, kind = found
        if outcome == 'excluded':
            item = excluded.setdefault(kind, {'reason': kind, 'label': EXCLUDED[kind], 'events': 0, 'sessions': set(), 'examples': {}})
            item['events'] += 1
            item['sessions'].add((str(row['site_id']), str(row['session_id'])))
            example = row.get('link_host') if kind == 'portal' else row.get('path')
            item['examples'][example] = item['examples'].get(example, 0) + 1
            continue
        key = (str(row['site_id']), str(row['session_id']))
        visit = visits.setdefault(key, {'types': {}, 'origin': row['origin'], 'campaign': row['campaign'] or '',
                                        'remarketing': bool(row.get('remarketing')), 'landing': row['landing'], 'first_at': row['occurred_at'], 'places': {}})
        visit['types'].setdefault(kind, row['occurred_at'])
        visit['places'].setdefault(kind, page_pattern(row['path']))
        visit['first_at'] = min(visit['first_at'], row['occurred_at'])
    totals_by_type = _empty_types()
    origins, campaigns, landings, places, daily = {}, {}, {}, {}, {}
    remarketing_conversions, campaign_remarketing = {}, {}
    for visit in visits.values():
        kinds = [kind for kind in TYPE_ORDER if kind in visit['types']]
        main = kinds[0]
        if visit['remarketing']:
            remarketing_conversions[visit['origin']] = remarketing_conversions.get(visit['origin'], 0) + 1
            named = (visit['origin'], visit['campaign'])
            campaign_remarketing[named] = campaign_remarketing.get(named, 0) + 1
        for kind in kinds:
            totals_by_type[kind] += 1
        origin = origins.setdefault(visit['origin'], {'conversions': 0, 'types': _empty_types()})
        campaign = campaigns.setdefault((visit['origin'], visit['campaign']), {'conversions': 0, 'types': _empty_types()})
        landing = landings.setdefault(visit['landing'], {'conversions': 0, 'types': _empty_types()})
        for bucket in (origin, campaign, landing):
            bucket['conversions'] += 1
            for kind in kinds:
                bucket['types'][kind] += 1
        # One row per page: the same page with a WhatsApp click and a sign-up is one place with two types.
        place = places.setdefault(visit['places'][main], {'conversions': 0, 'types': _empty_types()})
        place['conversions'] += 1
        place['types'][main] += 1
        day = visit['first_at'].astimezone(SAO_PAULO).date().isoformat()
        entry = daily.setdefault(day, {'day': day, 'conversions': 0, **_empty_types(), 'main': _empty_types()})
        entry['conversions'] += 1
        entry['main'][main] += 1
        for kind in kinds:
            entry[kind] += 1
    rate = lambda part, whole: round(part * 100 / whole, 2) if whole else None
    conversions = len(visits)
    from_remarketing, converted_remarketing = sum(remarketing_sessions.values()), sum(remarketing_conversions.values())
    origin_rows = []
    for key in set(sessions_by_origin) | set(origins):
        data = origins.get(key, {'conversions': 0, 'types': _empty_types()})
        sessions = sessions_by_origin.get(key, 0)
        campaign_rows = []
        for (origin_key, name), sessions_in in sessions_by_campaign.items():
            if origin_key != key or not name:
                continue
            info = campaigns.get((key, name), {'conversions': 0, 'types': _empty_types()})
            if info['conversions'] or sessions_in >= 20:
                campaign_rows.append({'campaign': name, 'sessions': sessions_in, 'conversions': info['conversions'],
                                      'rate': rate(info['conversions'], sessions_in), 'types': info['types'],
                                      'remarketing': {'sessions': remarketing_campaigns.get((key, name), 0),
                                                      'conversions': campaign_remarketing.get((key, name), 0)}})
        origin_rows.append({'origin': key, 'label': PLATFORM_LABELS.get(key, key), 'sessions': sessions,
                            'conversions': data['conversions'], 'rate': rate(data['conversions'], sessions),
                            'share': rate(data['conversions'], conversions), 'types': data['types'],
                            'remarketing': {'sessions': remarketing_sessions.get(key, 0), 'conversions': remarketing_conversions.get(key, 0)},
                            'campaigns': sorted(campaign_rows, key=lambda item: (-item['conversions'], -item['sessions']))[:15]})
    landing_rows = [{'landing': key, 'sessions': sessions_by_landing.get(key, 0), 'conversions': data['conversions'],
                     'rate': rate(data['conversions'], sessions_by_landing.get(key, 0)), 'types': data['types']}
                    for key, data in landings.items()]
    return {
        'totals': {'sessions': total_sessions, 'conversions': conversions, 'rate': rate(conversions, total_sessions),
                   'types': totals_by_type},
        'remarketing': {'sessions': from_remarketing, 'conversions': converted_remarketing,
                        'rate': rate(converted_remarketing, from_remarketing), 'share': rate(converted_remarketing, conversions)},
        'origins': sorted(origin_rows, key=lambda item: (-item['conversions'], -item['sessions'])),
        'landings': sorted(landing_rows, key=lambda item: -item['conversions'])[:15],
        'places': [{'place': place, 'conversions': data['conversions'], 'types': data['types'],
                    'type': max(data['types'], key=data['types'].get), 'label': TYPES[max(data['types'], key=data['types'].get)]}
                   for place, data in sorted(places.items(), key=lambda item: -item[1]['conversions'])[:20]],
        'daily': [daily[day] for day in sorted(daily)],
        'excluded': [{'reason': item['reason'], 'label': item['label'], 'events': item['events'], 'sessions': len(item['sessions']),
                      'examples': [value for value, _ in sorted(item['examples'].items(), key=lambda pair: -pair[1])[:3] if value]}
                     for item in sorted(excluded.values(), key=lambda item: -item['events'])],
    }


PANEL_CACHE_SECONDS = 300
_panel_cache, _panel_lock = {}, threading.Lock()


def is_restricted_path(path):
    """Login, admin, student/client area or jobs: forms there are never leads."""
    return bool(LOGIN.search(str(path or '')) or JOBS.search(str(path or '')))


_SITE_ACTIONS_SQL = f'''SELECT e.session_id,e.event_kind,{_PATH} AS path,s.allowed_host AS site_host,e.occurred_at,
        e.event_data->>'channel' AS channel,e.event_data->>'link_host' AS link_host
    {_SCOPE} AND e.site_id=%(site)s::uuid
        AND e.event_kind IN ('conversion','form_submit','whatsapp_click','contact_click','outbound_click')
    LIMIT {MAX_ACTIONS}'''
_site_cache = {}


def summarize_site_actions(rows):
    """Converted visits in total, by type, by day (São Paulo, first action of the visit) and by page of the main action."""
    sessions = {}
    for row in rows:
        found = action_type(row)
        if not found or found[0] != 'lead':
            continue
        visit = sessions.setdefault(str(row['session_id']), {'kinds': set(), 'first_at': row['occurred_at'], 'places': {}})
        visit['kinds'].add(found[1])
        visit['places'].setdefault(found[1], page_pattern(row['path']))
        visit['first_at'] = min(visit['first_at'], row['occurred_at'])
    types, daily, places = _empty_types(), {}, {}
    for visit in sessions.values():
        for kind in visit['kinds']:
            types[kind] += 1
        day = visit['first_at'].astimezone(SAO_PAULO).date().isoformat()
        daily[day] = daily.get(day, 0) + 1
        main = next(kind for kind in TYPE_ORDER if kind in visit['kinds'])
        place = visit['places'][main]
        places[place] = places.get(place, 0) + 1
    return {'conversions': len(sessions), 'types': types,
            'daily': [{'day': day, 'conversions': daily[day]} for day in sorted(daily)], 'places': places}


# No row limit: cutting the oldest rows would shrink the previous period and invent growth. Repeats of a visit in a day are
# one row, and exits that can never be a lead (social, maps, partners) stay in the database; action_type still decides.
_CLIENT_ACTIONS_SQL = f'''SELECT e.site_id,e.session_id,e.event_kind,{_PATH} AS path,s.allowed_host AS site_host,MIN(e.occurred_at) AS occurred_at,
        e.event_data->>'channel' AS channel,e.event_data->>'link_host' AS link_host
    {_SCOPE}@ONLY@ AND (e.event_kind IN ('conversion','form_submit','whatsapp_click','contact_click')
        OR (e.event_kind='outbound_click' AND e.event_data->>'link_host' ~* '{WHATSAPP_HOST.pattern}|{GOAL_HOST.pattern}'))
    GROUP BY e.site_id,e.session_id,e.event_kind,{_PATH},s.allowed_host,channel,link_host,(e.occurred_at AT TIME ZONE 'America/Sao_Paulo')::date
    ORDER BY occurred_at DESC'''


def client_actions(rows_fn, client_id, since, until, customer=None, site=None):
    """Candidate actions of every site of the client in the window, optionally of one advertiser or one site."""
    from .reports_swr import remembered_rows
    # Narrowed in the query: the other sites' rows are not even read.
    only = (' AND s.customer_id=%(customer)s' if customer else '') + (' AND s.id=%(site)s::uuid' if site else '')
    scope = {'client': client_id, 'since': since, 'until': until, **({'customer': customer} if customer else {}), **({'site': str(site)} if site else {})}
    return remembered_rows(rows_fn, _CLIENT_ACTIONS_SQL.replace('@ONLY@', only), scope)


def conversions_by_site(rows):
    """{site id: summarize_site_actions(...) plus `session_ids`, the visits that converted, and `pages`, {exact path: visits
    that converted on it} (`places` joins the pages that differ only by an id)}."""
    by_site = {}
    for row in rows:
        by_site.setdefault(str(row['site_id']), []).append(row)
    out = {}
    for site, items in by_site.items():
        leads = [row for row in items if (action_type(row) or ('',))[0] == 'lead']
        pages = {}
        for row in leads:
            pages.setdefault(normalize_path(row['path']), set()).add(str(row['session_id']))
        out[site] = {**summarize_site_actions(items), 'session_ids': sorted({str(row['session_id']) for row in leads}),
                     'pages': {path: len(visits) for path, visits in pages.items()}}
    return out


def site_conversions(client_id, site_id, since, until):
    """Visits of one site that converted in the window, by the same rule as the conversion panel (WhatsApp, form,
    sign-up, call, e-mail; login, jobs and the client area left out). Cached for PANEL_CACHE_SECONDS."""
    key = (client_id, str(site_id), since.isoformat(), until.isoformat())
    with _panel_lock:
        hit = _site_cache.get(key)
        if hit and time.monotonic() - hit[0] < PANEL_CACHE_SECONDS:
            return hit[1]
    from .reports_swr import remembered_rows
    body = summarize_site_actions(remembered_rows(_rows, _SITE_ACTIONS_SQL, {'client': client_id, 'site': str(site_id), 'since': since, 'until': until}))
    with _panel_lock:
        for stale in [item for item, (at, _) in _site_cache.items() if time.monotonic() - at > PANEL_CACHE_SECONDS]:
            _site_cache.pop(stale, None)
        _site_cache[key] = (time.monotonic(), body)
    return body


def _change(current, previous):
    return round((current - previous) * 100 / previous, 1) if previous else None


def register(bp):
    @bp.get('/api/v2/reports/journey/conversion-panel')
    @login_required_api
    def reports_journey_conversion_panel():
        """Conversions per visit by origin, campaign and type, with the previous period of the same length."""
        selected = _selection()
        since, until, days = _window()
        site = _site_param()
        customer = _customer_scope(selected)
        # The panel reads two periods of actions (a few seconds): one reading serves every viewer for five minutes.
        key = (selected['client_id'], str(site), str(customer), since.isoformat(), until.isoformat())
        with _panel_lock:
            hit = _panel_cache.get(key)
            if hit and time.monotonic() - hit[0] < PANEL_CACHE_SECONDS:
                return jsonify(hit[1])
        from .reports_flow_base import HUMAN_SIGNALS, VISIT_COLUMNS      # that module reads this one: imported when used
        narrow = _narrowing(site, customer)
        visits_sql, actions_sql = (sql.replace('@NARROW@', narrow).replace('@VISIT@', VISIT_COLUMNS) for sql in (_VISITS_SQL, _ACTIONS_SQL))
        scope = {'client': selected['client_id'], 'since': since, 'until': until, 'site': site, 'customer': customer, 'human': list(HUMAN_SIGNALS)}
        found = _rows(actions_sql, scope)
        sessions, actions, left_out = split_visits(_rows(visits_sql, scope), found)
        panel = conversion_panel(sessions, actions)
        vitals = page_vitals(_rows(_VITALS_SQL.replace('@NARROW@', narrow), scope) if panel['places'] else [],
                             [item['place'] for item in panel['places']])
        for item in panel['places']:
            item['vitals'] = vitals.get(item['place'], {})
        previous_since, previous_until = previous_window(since, until)
        earlier = {**scope, 'since': previous_since, 'until': previous_until}
        before = conversion_panel(*split_visits(_rows(visits_sql, earlier), _rows(actions_sql, earlier))[:2])['totals']
        now, was = panel['totals'], before
        changes = {'conversions': _change(now['conversions'], was['conversions']), 'sessions': _change(now['sessions'], was['sessions']),
                   'rate': round(now['rate'] - was['rate'], 2) if now['rate'] is not None and was['rate'] is not None else None,
                   'types': {kind: _change(now['types'][kind], was['types'][kind]) for kind in TYPE_ORDER}}
        crm_ready = _rows("SELECT to_regclass('public.cadu_reports_external_conversions') IS NOT NULL AS ready")[0]['ready']
        body = dict(confirmed=_rows(_CRM_SQL, scope) if crm_ready else [], window=_window_json(since, until, days), previous_window=_window_json(previous_since, previous_until, days),
                    truncated=len(found) >= MAX_ACTIONS,
                    left_out={**left_out, 'marked_since': MARKED_SINCE.isoformat(), 'partial': since.astimezone(SAO_PAULO).date() < MARKED_SINCE,
                              'previous_partial': previous_since.astimezone(SAO_PAULO).date() < MARKED_SINCE}, types=[{'key': key, 'label': TYPES[key]} for key in TYPE_ORDER], previous=before, changes=changes, **panel)
        with _panel_lock:
            for stale in [item for item, (at, _) in _panel_cache.items() if time.monotonic() - at > PANEL_CACHE_SECONDS]:
                _panel_cache.pop(stale, None)
            _panel_cache[key] = (time.monotonic(), body)
        return jsonify(body)
