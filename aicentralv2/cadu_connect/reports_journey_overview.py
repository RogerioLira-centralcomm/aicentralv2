"""Comportamento do site → Visão geral: every number of the screen from one reading of the page views per period.

The screen used to add up three endpoints of other tabs (17 queries over the same events). Here the visits of the period
are built once and counted by day, origin, device, entry page, depth, returning visitor and hour in the same pass.
"""
from datetime import datetime, timedelta
from statistics import median

from flask import abort, jsonify

from ..auth import login_required_api
from .reports_journey import (_PATH, _SCOPE, _change, _lead_params, _narrowing, _rate, _site_param, _window_json, CHANNEL_DEVICES, DEVICE_LABELS,
                              DEVICE_SQL, MIN_SESSIONS, RATE_MIN_BASE, channel_changes, collection_gaps, origin_group_sql, origin_groups, previous_window,
                              service_gaps)
from .reports_page_metrics import RETENTION_DAYS, pct
from .reports_pages import _window
from .reports_swr import remembered
from .reports_v1 import _customer_scope, _rows, _selection

ENTRIES_LIMIT = 6
RETURN_DAYS = 30       # as in Ao vivo
DEPTHS = ((1, '1 página'), (2, '2 páginas'), (3, '3 páginas'), (4, '4 ou mais'))

# `came_back`: the same browser opened another visit in the 30 days before this one (the rule of Ao vivo). A fixed look back:
# with the whole history, the later period would always find more returns than the one before it.
# `lost`: entered, saw nothing else and did not convert; a WhatsApp click on the landing page is not a visit lost.
_OVERVIEW_SQL = f'''WITH ev AS MATERIALIZED (
    SELECT e.id,e.session_id,e.visitor_id,{_PATH} AS path,e.occurred_at,e.referrer_host,e.attribution,e.viewport_width,s.allowed_host AS site_host
    {_SCOPE} AND e.event_kind='page_view' {{site}}
), firsts AS (
    SELECT DISTINCT ON (session_id) * FROM ev ORDER BY session_id,occurred_at,id
), lengths AS (
    SELECT session_id,COUNT(*) AS length FROM ev GROUP BY session_id
), seen AS (
    SELECT session_id,started_at-LAG(started_at) OVER (PARTITION BY visitor_id ORDER BY started_at,session_id) AS since_last
    FROM cadu_reports_supertag_sessions
    WHERE site_id=%(site)s::uuid AND started_at>=%(since)s-INTERVAL '{RETURN_DAYS} days' AND started_at<%(until)s
), sess AS MATERIALIZED (
    SELECT f.visitor_id,f.path,(f.occurred_at AT TIME ZONE 'America/Sao_Paulo')::date AS local_day,
        EXTRACT(HOUR FROM f.occurred_at AT TIME ZONE 'America/Sao_Paulo')::int AS local_hour,
        {origin_group_sql()} AS origin,{DEVICE_SQL.format(width='viewport_width')} AS device,
        l.length,LEAST(l.length,{DEPTHS[-1][0]})::int AS depth,
        COALESCE(p.since_last<=INTERVAL '{RETURN_DAYS} days',FALSE) AS came_back,
        (f.session_id IN (SELECT UNNEST(%(leads)s::uuid[]))) AS converted
    FROM firsts f JOIN lengths l ON l.session_id=f.session_id LEFT JOIN seen p ON p.session_id=f.session_id
)
SELECT CASE WHEN GROUPING(local_hour)=0 THEN 'hour' WHEN GROUPING(local_day)=0 THEN 'day' WHEN GROUPING(origin)=0 THEN 'origin' WHEN GROUPING(device)=0 THEN 'device'
        WHEN GROUPING(path)=0 THEN 'entry' WHEN GROUPING(depth)=0 THEN 'depth' WHEN GROUPING(came_back)=0 THEN 'came_back'
        ELSE 'total' END AS block,
    local_day,origin,device,path,depth,came_back,local_hour,
    COUNT(*)::bigint AS sessions,SUM(length)::bigint AS views,COUNT(*) FILTER (WHERE converted)::bigint AS converted_sessions,
    COUNT(*) FILTER (WHERE length=1 AND NOT converted)::bigint AS lost,
    CASE WHEN GROUPING(local_day,origin,device,path,depth,came_back)=63 THEN (SELECT COUNT(DISTINCT visitor_id) FROM sess) END::bigint AS visitors,
    CASE WHEN GROUPING(local_day,origin,device,path,depth,came_back)=63 THEN
        (SELECT MIN(started_at) FROM cadu_reports_supertag_sessions WHERE site_id=%(site)s::uuid) END AS measured_since
FROM sess GROUP BY GROUPING SETS ((),(local_day),(origin),(device),(path),(depth),(came_back),(local_day,local_hour))'''


def _blocks(rows):
    out = {}
    for row in rows:
        out.setdefault(row['block'], []).append(row)
    return out


def _totals(blocks, conversions):
    """``conversions`` comes from the lead actions, like in Visão geral: it also has the visits that began before the period."""
    row = (blocks.get('total') or [{}])[0]
    sessions = int(row.get('sessions') or 0)
    returning = sum(int(item['sessions']) for item in blocks.get('came_back', []) if item['came_back'])
    return {'visitors': int(row.get('visitors') or 0), 'sessions': sessions, 'views': int(row.get('views') or 0), 'conversions': conversions,
            'returning_sessions': returning, 'conversion_rate': pct(conversions, sessions), 'returning_rate': pct(returning, sessions),
            'views_per_session': round(int(row.get('views') or 0) / sessions, 1) if sessions else None}


def _split(rows, key, labels):
    """One line per known value, in the order of ``labels``, only the ones that happened."""
    found = {row[key]: row for row in rows}
    total = sum(int(row['sessions']) for row in rows)
    return [{'key': value, 'label': label, 'sessions': int(found[value]['sessions']), 'share': pct(int(found[value]['sessions']), total),
             'converted_sessions': int(found[value]['converted_sessions']),
             'conversion_rate': _rate(int(found[value]['converted_sessions']), int(found[value]['sessions']))}
            for value, label in labels if value in found]


def _daily(rows, since, until, unread=()):
    """Visits of every day, zeros kept; the ``unread`` days (the service was down) are None, which the chart leaves blank."""
    found = {row['local_day']: int(row['sessions']) for row in rows}
    days = [since.date() + timedelta(days=index) for index in range((until - since).days)]
    return [{'date': day.isoformat(), 'sessions': None if day.isoformat() in unread else found.get(day, 0)} for day in days]


def _hours(rows, since, until, today, unread=()):
    """Visits of a usual weekday at each hour: the median of those days, so one day with a burst does not become the
    habit of its weekday. Today is still running and stays out, unless it is the whole period; so do the ``unread`` days."""
    days = [since.date() + timedelta(days=index) for index in range((until - since).days)]
    days = [day for day in days if day < today and day.isoformat() not in unread] or days
    found = {(row['local_day'], row['local_hour']): int(row['sessions']) for row in rows}
    out = []
    for weekday in range(1, 8):
        same = [day for day in days if day.isoweekday() == weekday]
        out += [{'weekday': weekday, 'hour': hour, 'sessions': median([found.get((day, hour), 0) for day in same])} for hour in range(24) if same]
    return out


def _entries(rows, sessions):
    top = sorted(rows, key=lambda row: (-int(row['sessions']), row['path']))[:ENTRIES_LIMIT]
    return [{'path': row['path'], 'entries': int(row['sessions']), 'share': pct(int(row['sessions']), sessions), 'lost': int(row['lost']),
             'lost_rate': _rate(int(row['lost']), int(row['sessions'])), 'converted_sessions': int(row['converted_sessions']),
             'conversion_rate': _rate(int(row['converted_sessions']), int(row['sessions']))} for row in top]


def _changes(totals, previous, returns_known=True):
    """Percent change of each total; None when either period has too few visits to compare. ``returns_known``: the site was
    already measured 30 days before the previous period; otherwise that period could not see who was coming back."""
    if not previous or min(totals['sessions'], previous['sessions']) < MIN_SESSIONS:
        return None
    keys = ('visitors', 'sessions', 'views', 'conversions') + (('returning_sessions',) if returns_known else ())
    return {key: _change(totals[key], previous[key]) for key in keys}


def register(bp):
    @bp.get('/api/v2/reports/journey/overview')
    @login_required_api
    def reports_journey_overview():
        """How the visits of one site behave in the period, against the period before it."""
        selected = _selection()
        since, until, days = _window()
        site = _site_param()
        if not site:
            abort(400, description='Informe o site.')
        customer = _customer_scope(selected)
        client_id = selected['client_id']

        def read(start, end):
            leads = _lead_params(client_id, start, end, customer, site)['leads']
            rows = _rows(_OVERVIEW_SQL.replace('{site}', _narrowing(site, customer)),
                         {'client': client_id, 'since': start, 'until': end, 'site': site, 'customer': customer, 'leads': leads})
            return _blocks(rows), len(set(leads))

        def compute():
            blocks, conversions = read(since, until)
            totals = _totals(blocks, conversions)
            origins = origin_groups(blocks.get('origin', []))
            now = datetime.now(since.tzinfo)
            before_since, before_until = previous_window(since, until)
            previous, before = None, {}
            if before_since >= now - timedelta(days=RETENTION_DAYS):
                before, before_conversions = read(before_since, before_until)
                previous = _totals(before, before_conversions)
                channel_changes(origins, before.get('origin', []))
            days_read = [{'day': row['local_day'], 'sessions': row['sessions']} for row in before.get('day', []) + blocks.get('day', [])]
            read_from = before_since if previous else since
            unread = service_gaps(collection_gaps(days_read, read_from, until, now.date()), site, read_from, until, now.date())
            measured = (blocks.get('total') or [{}])[0].get('measured_since')
            returns_known = bool(measured) and measured <= before_since - timedelta(days=RETURN_DAYS)
            return dict(site_id=site, window=_window_json(since, until, days),
                        previous_window=_window_json(before_since, before_until, days) if previous else None,
                        totals=totals, previous=previous, changes=_changes(totals, previous, returns_known),
                        daily=_daily(blocks.get('day', []), since, until, unread),
                        previous_daily=_daily(before['day'], before_since, before_until, unread) if before.get('day') else [],
                        origins=sorted((item for item in origins if item['sessions']), key=lambda item: -item['sessions']),
                        devices=sorted(_split(blocks.get('device', []), 'device', [(key, DEVICE_LABELS[key]) for key in CHANNEL_DEVICES]), key=lambda item: -item['sessions']),
                        depth=_split(blocks.get('depth', []), 'depth', DEPTHS),
                        visitors=_split(blocks.get('came_back', []), 'came_back', ((False, 'Primeira em 30 dias'), (True, 'Voltaram em 30 dias'))),
                        entries=_entries(blocks.get('entry', []), totals['sessions']),
                        hours=_hours(blocks.get('hour', []), since, until, now.date(), unread),
                        quality={'min_sessions': MIN_SESSIONS, 'rate_min_base': RATE_MIN_BASE})

        return jsonify(remembered(('journey-overview', client_id, since.isoformat(), until.isoformat(), site, customer), compute))
