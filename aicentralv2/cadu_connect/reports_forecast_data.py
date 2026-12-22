"""What the Previsão screen reads: one row per visit, by the rules of the Conversions panel, turned into daily series.

Also the permanent daily summary (cadu_reports_supertag_daily): events expire after 90 days, the counts by day, origin,
device and landing page stay. It holds no visitor, session, address or contact.
"""
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta

from .reports_conversion_panel import (_ACTIONS_SQL, _VISITS_SQL, SAO_PAULO, action_type, page_pattern)
from .reports_flow_matching import normalize_host
from .reports_journey import _PATH, _SCOPE, _narrowing

WINDOW_DAYS = 84            # twelve whole weeks, inside the 90 days the events last
HISTORY_DAYS = 180          # the summary goes further back; older days add nothing to the next month
EDGE = timedelta(hours=6)   # a visit that began before midnight is recognised as yesterday's
DAYTIME = range(8, 22)      # hours in which a site with traffic always has events
_NARROW = _narrowing(True)

# Per visit: screen width, the first load time measured, and whether the person did anything besides reading.
_DETAIL_SQL = f'''SELECT e.session_id,
        (ARRAY_AGG(e.viewport_width ORDER BY e.occurred_at,e.id) FILTER (WHERE e.viewport_width>0))[1] AS width,
        (ARRAY_AGG((e.event_data->>'lcp')::numeric ORDER BY e.occurred_at,e.id) FILTER (WHERE e.event_kind='page_leave' AND e.event_data ? 'lcp'))[1] AS lcp,
        BOOL_OR(e.event_kind IN ('click','whatsapp_click','form_submit','conversion','contact_click','outbound_click','file_download')) AS acted
    {_SCOPE} {_NARROW} GROUP BY e.session_id'''
_HOURS_SQL = f'''SELECT (e.occurred_at AT TIME ZONE 'America/Sao_Paulo')::date AS day,
        ARRAY_AGG(DISTINCT EXTRACT(HOUR FROM e.occurred_at AT TIME ZONE 'America/Sao_Paulo')::int) AS hours
    {_SCOPE} {_NARROW} GROUP BY 1'''


def midnight(day):
    return datetime.combine(day, time.min, tzinfo=SAO_PAULO)


def device_of(width):
    return 'unknown' if not width or width <= 0 else 'mobile' if width < 768 else 'tablet' if width < 1024 else 'desktop'


# The panel keeps the latest 50,000 actions; here a cut would turn the oldest visits into visits that did not convert.
_ALL_ACTIONS_SQL = _ACTIONS_SQL.rsplit('ORDER BY', 1)[0]


def visits_from(visit_rows, action_rows, detail_rows):
    """[one dict per visit]: robots and admin visits left out, origin and conversion exactly as in Conversões."""
    from .reports_flow_base import left_out_reason, visit_platform      # that module reads the panel's: imported when used
    details = {str(row['session_id']): row for row in detail_rows}
    leads = {}
    for row in action_rows:
        found = action_type(row)
        if found and found[0] == 'lead':
            leads.setdefault(str(row['session_id']), set()).add(found[1])
    out = []
    for row in visit_rows:
        if left_out_reason(row):
            continue
        key = str(row['session_id'])
        detail = details.get(key) or {}
        out.append({'day': row['started'].astimezone(SAO_PAULO).date(), 'origin': visit_platform(row, normalize_host(row.get('site_host') or '')),
                    'device': device_of(detail.get('width')), 'landing': page_pattern(row['landing'])[:500], 'types': leads.get(key, set()),
                    'converted': key in leads, 'lcp': float(detail['lcp']) if detail.get('lcp') is not None else None,
                    'moved': len(set(row.get('paths') or [])) > 1 or bool(detail.get('acted'))})
    return out


def missing_days(hour_rows, days):
    """Days the tag recorded nothing for most of the daytime, judged against the site's own normal day."""
    hours = {row['day']: len(set(row['hours']) & set(DAYTIME)) for row in hour_rows}
    counts = sorted(hours.get(day, 0) for day in days)
    normal = counts[len(counts) // 2] if counts else 0
    if normal < 8:          # a site with little traffic has quiet days: silence proves nothing
        return set()
    return {day for day in days if hours.get(day, 0) < normal * 0.6}


def read_visits(rows_fn, client_id, site_id, first, last):
    """(visits that began from `first` to `last`, days without recording)."""
    from .reports_flow_base import HUMAN_SIGNALS, VISIT_COLUMNS
    scope = {'client': client_id, 'site': str(site_id), 'since': midnight(first) - EDGE, 'until': midnight(last + timedelta(days=1)) + EDGE,
             'human': list(HUMAN_SIGNALS)}
    visit_sql, action_sql = (sql.replace('@NARROW@', _NARROW).replace('@VISIT@', VISIT_COLUMNS) for sql in (_VISITS_SQL, _ALL_ACTIONS_SQL))
    found = visits_from(rows_fn(visit_sql, scope), rows_fn(action_sql, scope), rows_fn(_DETAIL_SQL, scope))
    days = [first + timedelta(days=at) for at in range((last - first).days + 1)]
    return [visit for visit in found if first <= visit['day'] <= last], missing_days(rows_fn(_HOURS_SQL, scope), days)


def closed_day():
    """The last day whose visits are surely over: one that began before midnight may still convert in the first hours."""
    return (datetime.now(SAO_PAULO) - EDGE).date() - timedelta(days=1)


def today():
    return datetime.now(SAO_PAULO).date()


# ---- the permanent summary ------------------------------------------------------------------------------------------

def summary_ready(rows_fn):
    return bool(rows_fn("""SELECT to_regclass('public.cadu_reports_supertag_daily') IS NOT NULL
        AND to_regclass('public.cadu_reports_supertag_daily_status') IS NOT NULL AS ready""", {})[0]['ready'])


def summarize(visits):
    """{(day, origin, device, landing): [visits, conversions]}"""
    out = defaultdict(lambda: [0, 0])
    for visit in visits:
        entry = out[visit['day'], visit['origin'], visit['device'], visit['landing']]
        entry[0] += 1
        entry[1] += visit['converted']
    return dict(out)


def roll_up_site(rows_fn, site, yesterday=None):
    """Summarises every whole day of the site that has no summary yet. The caller commits. Returns the days written."""
    yesterday = yesterday or closed_day()
    scope = {'site': str(site['id']), 'client': site['client_id']}
    done = {row['day'] for row in rows_fn('SELECT day FROM cadu_reports_supertag_daily_status WHERE site_id=%(site)s::uuid', scope)}
    begun = rows_fn('''SELECT (MIN(occurred_at) AT TIME ZONE 'America/Sao_Paulo')::date AS day FROM cadu_reports_supertag_events
        WHERE site_id=%(site)s::uuid AND expires_at>NOW()''', scope)[0]['day']
    if not begun:
        return 0
    first = max(begun, yesterday - timedelta(days=WINDOW_DAYS - 1))
    todo = [day for at in range((yesterday - first).days + 1) if (day := first + timedelta(days=at)) not in done]
    if not todo:
        return 0
    visits, missing = read_visits(rows_fn, site['client_id'], site['id'], todo[0], todo[-1])
    if (todo[-1] - todo[0]).days < 13:       # too few days to know the site's normal one: look at the last two weeks
        rows = rows_fn(_HOURS_SQL, {**scope, 'since': midnight(todo[-1] - timedelta(days=13)), 'until': midnight(todo[-1] + timedelta(days=1))})
        missing = missing_days(rows, [todo[-1] - timedelta(days=at) for at in range(14)])
    pending = set(todo)
    for (day, origin, device, landing), (count, converted) in summarize(visits).items():
        if day in pending:
            rows_fn('''INSERT INTO cadu_reports_supertag_daily (site_id,client_id,day,origin,device,landing,visits,conversions)
                VALUES (%(site)s::uuid,%(client)s,%(day)s,%(origin)s,%(device)s,%(landing)s,%(visits)s,%(conversions)s)
                ON CONFLICT (site_id,day,origin,device,landing) DO UPDATE SET visits=EXCLUDED.visits,conversions=EXCLUDED.conversions''',
                    {**scope, 'day': day, 'origin': origin, 'device': device, 'landing': landing, 'visits': count, 'conversions': converted})
    for day in todo:
        rows_fn('''INSERT INTO cadu_reports_supertag_daily_status (site_id,client_id,day,missing) VALUES (%(site)s::uuid,%(client)s,%(day)s,%(missing)s)
            ON CONFLICT (site_id,day) DO NOTHING''', {**scope, 'day': day, 'missing': day in missing})
    return len(todo)


def roll_up_all(rows_fn, commit, rollback, log=print):
    """Every active site, one transaction each: a site that fails does not hold back the others."""
    if not summary_ready(rows_fn):
        return 0
    written = 0
    for site in rows_fn('SELECT id,client_id FROM cadu_reports_supertag_sites WHERE revoked_at IS NULL ORDER BY created_at', {}):
        try:
            written += roll_up_site(rows_fn, site)
            commit()
        except Exception as failure:
            rollback()
            log(f"Resumo diário do site {site['id']} falhou: {type(failure).__name__}: {failure}")
    return written


def older_days(rows_fn, client_id, site_id, before):
    """Daily counts kept from before the events' window: ({(day, origin): [visits, conversions]}, days known, days missing)."""
    if not summary_ready(rows_fn):
        return {}, set(), set()
    scope = {'client': client_id, 'site': str(site_id), 'since': before - timedelta(days=HISTORY_DAYS - WINDOW_DAYS), 'before': before}
    where = 'site_id=%(site)s::uuid AND client_id=%(client)s AND day>=%(since)s AND day<%(before)s'
    counts = {(row['day'], row['origin']): [int(row['visits']), int(row['conversions'])] for row in rows_fn(
        f'SELECT day,origin,SUM(visits) AS visits,SUM(conversions) AS conversions FROM cadu_reports_supertag_daily WHERE {where} GROUP BY 1,2', scope)}
    status = rows_fn(f'SELECT day,missing FROM cadu_reports_supertag_daily_status WHERE {where}', scope)
    return counts, {row['day'] for row in status}, {row['day'] for row in status if row['missing']}


# ---- series ---------------------------------------------------------------------------------------------------------

def daily_series(visits, missing, last, older=({}, set(), set())):
    """{days, missing, visits: {origin: [...]}, conversions: {origin: [...]}} from the first whole day to `last`."""
    counts, known, older_missing = older
    counts = {key: list(value) for key, value in counts.items()}
    # The first day of a new tag began in the middle: it is dropped, unless the summary already covers the days before.
    begun = min((visit['day'] for visit in visits), default=last)
    first = min(known) if known else begun + timedelta(days=1)
    days = [first + timedelta(days=at) for at in range((last - first).days + 1)]
    for visit in visits:
        entry = counts.setdefault((visit['day'], visit['origin']), [0, 0])
        entry[0] += 1
        entry[1] += visit['converted']
    gone = set(missing) | older_missing | {day for day in days if day < begun and day not in known}
    origins = sorted({origin for day, origin in counts if day >= first})
    pick = lambda index: {origin: [None if day in gone else counts.get((day, origin), (0, 0))[index] for day in days] for origin in origins}
    return {'days': days, 'missing': [day in gone for day in days], 'visits': pick(0), 'conversions': pick(1)}


def load(rows_fn, client_id, site_id, last: date):
    first = last - timedelta(days=WINDOW_DAYS - 1)
    visits, missing = read_visits(rows_fn, client_id, site_id, first, last)
    return visits, daily_series(visits, missing, last, older_days(rows_fn, client_id, site_id, first))


# ---- breakdowns of the last four weeks -------------------------------------------------------------------------------

def by_device(visits):
    out = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for visit in visits:
        entry = out[visit['origin']][visit['device']]
        entry[0] += 1
        entry[1] += visit['converted']
    return {origin: {device: tuple(count) for device, count in found.items()} for origin, found in out.items()}


def by_type(visits):
    return dict(Counter(kind for visit in visits for kind in visit['types']))
