"""Página 360 over time: which visits of a page converted, and the page's numbers per week (or per day).

A conversion here follows the same rule as the Conversions panel (``action_type``): one visit with a lead action
(form, WhatsApp, exit to the sign-up site, call or e-mail) counts once, whatever page of the site it happened on.
"""
from bisect import bisect_right
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from .reports_conversion_panel import (EXCLUDED, MAX_ACTIONS, TYPE_ORDER, TYPES, VITAL_MIN_SAMPLES, VITAL_RANGES, action_type,
                                       page_pattern, page_vitals)
from .reports_flow_metrics import PLATFORM_LABELS, click_origin_sql, origin_platform
from .reports_page_identity import sql_normalized_path
from .reports_page_metrics import MIN_RELIABLE_SESSIONS, pct

EVENT_TABLE = 'cadu_reports_supertag_events'
SAO_PAULO = ZoneInfo('America/Sao_Paulo')
DAILY_UP_TO = 14            # periods up to two weeks read by day, longer ones by week
TREND_SOURCES = 5           # origins drawn on their own; the rest is "Outras origens"
_NORM_E = sql_normalized_path('e.page_path')

# The visits that viewed the page, with the first view: a visit belongs to the week in which it first saw the page.
_VISITS_CTE = f'''ps AS (
        SELECT e.session_id,MIN(e.occurred_at) AS first_view FROM {EVENT_TABLE} e
        WHERE e.site_id=%(site)s AND e.expires_at>NOW() AND e.event_kind='page_view'
            AND e.occurred_at>=%(since)s AND e.occurred_at<%(until)s AND {_NORM_E}=%(path)s GROUP BY e.session_id
    )'''
LEAD_ACTIONS_SQL = f'''
    WITH {_VISITS_CTE}
    SELECT ps.session_id,ps.first_view,e.event_kind,{_NORM_E} AS path,e.occurred_at,s.allowed_host AS site_host,
        e.event_data->>'channel' AS channel,e.event_data->>'link_host' AS link_host
    FROM {EVENT_TABLE} e JOIN ps ON ps.session_id=e.session_id JOIN cadu_reports_supertag_sites s ON s.id=e.site_id
    WHERE e.site_id=%(site)s AND e.expires_at>NOW()
        AND e.event_kind IN ('conversion','form_submit','whatsapp_click','contact_click','outbound_click')
        AND e.occurred_at>=%(since)s - INTERVAL '1 day' AND e.occurred_at<%(until)s + INTERVAL '1 day'
    ORDER BY e.occurred_at DESC LIMIT {MAX_ACTIONS}'''
TREND_VISITS_SQL = f'''
    WITH {_VISITS_CTE}, pv AS (
        SELECT e.session_id,
            (ARRAY_AGG(COALESCE(NULLIF('utm:'||LOWER(COALESCE(e.attribution->>'utm_source','')),'utm:'),
                {click_origin_sql("e.attribution->>'click_id'")},NULLIF('ref:'||COALESCE(e.referrer_host,''),'ref:')) ORDER BY e.occurred_at,e.id))[1] AS origin,
            (ARRAY_AGG({_NORM_E} ORDER BY e.occurred_at DESC,e.id DESC))[1] AS last_np
        FROM {EVENT_TABLE} e JOIN ps ON ps.session_id=e.session_id
        WHERE e.site_id=%(site)s AND e.expires_at>NOW() AND e.event_kind='page_view'
            AND e.occurred_at>=%(since)s - INTERVAL '1 day' AND e.occurred_at<%(until)s + INTERVAL '1 day'
        GROUP BY e.session_id
    )
    SELECT WIDTH_BUCKET(ps.first_view,%(starts)s::timestamptz[]) AS bucket,pv.origin,COUNT(*)::bigint AS sessions,
        COUNT(*) FILTER (WHERE pv.last_np=%(path)s AND st.last_seen_at<NOW()-INTERVAL '30 minutes')::bigint AS exits
    FROM ps JOIN pv ON pv.session_id=ps.session_id
    LEFT JOIN cadu_reports_supertag_sessions st ON st.site_id=%(site)s AND st.session_id=ps.session_id
    GROUP BY 1,2'''
TREND_EVENTS_SQL = f'''
    SELECT WIDTH_BUCKET(e.occurred_at,%(starts)s::timestamptz[]) AS bucket,
        COUNT(DISTINCT e.visitor_id) FILTER (WHERE e.event_kind='page_view')::bigint AS visitors,
        AVG(CASE WHEN e.event_kind='page_leave' AND e.event_data->>'duration_ms' ~ '^[0-9]{{1,9}}$'
            THEN (e.event_data->>'duration_ms')::numeric END) AS avg_active_ms
    FROM {EVENT_TABLE} e
    WHERE e.site_id=%(site)s AND e.expires_at>NOW() AND e.event_kind IN ('page_view','page_leave')
        AND e.occurred_at>=%(since)s AND e.occurred_at<%(until)s AND {_NORM_E}=%(path)s
    GROUP BY 1'''
# Core Web Vitals measured by the visitors' own browsers; robot visits are not visitors.
PAGE_VITALS_SQL = f'''
    SELECT {_NORM_E} AS path,e.occurred_at,e.viewport_width AS width,(e.event_data->>'lcp')::numeric AS lcp,
        (e.event_data->>'inp')::numeric AS inp,(e.event_data->>'cls')::numeric AS cls
    FROM {EVENT_TABLE} e
    WHERE e.site_id=%(site)s AND e.expires_at>NOW() AND e.event_kind='page_leave' AND e.event_data ? 'lcp'
        AND e.occurred_at>=%(since)s AND e.occurred_at<%(until)s AND {_NORM_E}=%(path)s
        AND NOT EXISTS (SELECT 1 FROM {EVENT_TABLE} b WHERE b.site_id=e.site_id AND b.session_id=e.session_id
            AND b.event_kind='page_view' AND COALESCE(b.event_data->>'bot','')<>'')'''


def conversion_rate(converted, sessions):
    """Low rates keep two decimals: 3 conversions in 9,935 visits are 0.03%, not "0%"."""
    if not sessions:
        return None
    rate = 100 * converted / sessions
    return round(rate, 2 if rate < 10 else 1)


def read_leads(rows, path):
    """What the lead actions of the page's visits say.

    ``sessions``: {session id: {'type', 'first_view'}} with the main type of each visit that converted; ``after_view``:
    {session id: (when, type)} of the first action after seeing the page; ``on_page``: the ones that acted on the page itself; ``excluded``: actions
    that look like conversions and are not, so nothing disappears silently.
    """
    visits, excluded = {}, {}
    for row in rows:
        found = action_type(row)
        if not found:
            continue
        outcome, kind = found
        session = str(row['session_id'])
        if outcome == 'excluded':
            item = excluded.setdefault(kind, {'sessions': set(), 'examples': {}})
            item['sessions'].add(session)
            example = row.get('link_host') if kind == 'portal' else row.get('path')
            item['examples'][example] = item['examples'].get(example, 0) + 1
            continue
        visit = visits.setdefault(session, {'kinds': set(), 'first_view': row['first_view'], 'after': None, 'on_page': False})
        visit['kinds'].add(kind)
        if row['occurred_at'] >= row['first_view'] and (visit['after'] is None or row['occurred_at'] < visit['after'][0]):
            visit['after'] = (row['occurred_at'], kind)
        visit['on_page'] = visit['on_page'] or row['path'] == path
    types = {kind: sum(1 for visit in visits.values() if kind in visit['kinds']) for kind in TYPE_ORDER}
    return {
        'sessions': {key: {'type': next(kind for kind in TYPE_ORDER if kind in visit['kinds']), 'first_view': visit['first_view']}
                     for key, visit in visits.items()},
        'after_view': {key: visit['after'] for key, visit in visits.items() if visit['after']},
        'on_page': sum(1 for visit in visits.values() if visit['on_page']),
        'types': [{'key': kind, 'label': TYPES[kind], 'sessions': types[kind]} for kind in TYPE_ORDER if types[kind]],
        'excluded': [{'reason': kind, 'label': EXCLUDED[kind], 'sessions': len(item['sessions']),
                      'examples': [value for value, _ in sorted(item['examples'].items(), key=lambda pair: -pair[1])[:3] if value]}
                     for kind, item in sorted(excluded.items(), key=lambda pair: -len(pair[1]['sessions']))],
    }


def lead_params(leads):
    """Parallel arrays for the conversion map: the visits that converted after seeing the page, how and when."""
    after = leads['after_view']
    return {'leads': list(after), 'lead_kinds': [kind for _, kind in after.values()], 'lead_times': [at for at, _ in after.values()]}


def trend_buckets(days, until):
    """('day'|'week', [(start, end)]). Weeks are whole 7-day blocks counted back from now, so every one compares with the
    others; the days that do not fill a week are left out. Days are calendar days in São Paulo, today still running."""
    if days <= DAILY_UP_TO:
        midnight = datetime.combine(until.astimezone(SAO_PAULO).date(), time.min, SAO_PAULO)
        starts = [midnight - timedelta(days=offset) for offset in range(days - 1, -1, -1)]
        return 'day', list(zip(starts, starts[1:] + [until]))
    weeks = days // 7
    return 'week', [(until - timedelta(days=7 * (index + 1)), until - timedelta(days=7 * index)) for index in range(weeks - 1, -1, -1)]


def build_trend(unit, buckets, visit_rows, event_rows, leads, vital_rows, path):
    """One entry per bucket, plus the origins worth a colour of their own."""
    starts = [start for start, _ in buckets]
    items = []
    for start, end in buckets:
        first = start.astimezone(SAO_PAULO).date()
        items.append({'start': (first + timedelta(days=1) if unit == 'week' else first).isoformat(),
                      'end': end.astimezone(SAO_PAULO).date().isoformat(), 'sessions': 0, 'exits': 0, 'visitors': 0,
                      'avg_active_seconds': None, 'conversions': 0, 'types': {kind: 0 for kind in TYPE_ORDER}, 'sources': {}})

    def at(index):
        return items[index - 1] if 1 <= index <= len(items) else None

    totals = {}
    for row in visit_rows:
        item = at(int(row['bucket']))
        if item is None:
            continue
        count, platform = int(row['sessions']), origin_platform(row.get('origin'))
        item['sessions'] += count
        item['exits'] += int(row['exits'])
        item['sources'][platform] = item['sources'].get(platform, 0) + count
        totals[platform] = totals.get(platform, 0) + count
    for row in event_rows:
        item = at(int(row['bucket']))
        if item is not None:
            item['visitors'] = int(row['visitors'])
            item['avg_active_seconds'] = round(float(row['avg_active_ms']) / 1000, 1) if row['avg_active_ms'] is not None else None
    for visit in leads['sessions'].values():
        item = at(bisect_right(starts, visit['first_view']))
        if item is not None:
            item['conversions'] += 1
            item['types'][visit['type']] += 1
    top = sorted(totals, key=lambda key: -totals[key])[:TREND_SOURCES]
    speed = [[] for _ in items]
    for row in vital_rows:
        index = bisect_right(starts, row['occurred_at'])
        if 1 <= index <= len(items):
            speed[index - 1].append(row)
    place = page_pattern(path)
    for item, rows in zip(items, speed):
        item['conversion_rate'] = conversion_rate(item['conversions'], item['sessions'])
        item['exit_rate'] = pct(item.pop('exits'), item['sessions'])
        item['reliable'] = item['sessions'] >= MIN_RELIABLE_SESSIONS
        graded = page_vitals(rows, [place]).get(place, {})
        # A week with too few measures has no point on the chart instead of a misleading one.
        item['lcp'] = {device: data['lcp'] if 'lcp' in data['graded'] else None for device, data in graded.items()}
        item['sources'] = {**{key: item['sources'].get(key, 0) for key in top},
                           'other_sources': sum(count for key, count in item['sources'].items() if key not in top)}
    sources = [{'key': key, 'label': PLATFORM_LABELS.get(key, key)} for key in top]
    if len(totals) > len(top):
        sources.append({'key': 'other_sources', 'label': 'Outras origens'})
    seen = {kind for item in items for kind, count in item['types'].items() if count}
    return {'unit': unit, 'items': items, 'sources': sources,
            'types': [{'key': kind, 'label': TYPES[kind]} for kind in TYPE_ORDER if kind in seen]}


def build_vitals(rows, path):
    """The page's Core Web Vitals per device, each metric with its own grade (None with too few measures)."""
    place = page_pattern(path)
    devices = {}
    for device, data in page_vitals(rows, [place]).get(place, {}).items():
        metrics = {}
        for key, (good, poor) in VITAL_RANGES.items():
            value = data[key]
            grade = None if key not in data['graded'] else 'good' if value <= good else 'poor' if value > poor else 'improve'
            metrics[key] = {'value': value, 'grade': grade}
        devices[device] = {'samples': data['samples'], 'grade': data['grade'], 'score': data['score'], 'metrics': metrics}
    return {'devices': devices, 'min_samples': VITAL_MIN_SAMPLES,
            'ranges': {key: {'good': good, 'poor': poor} for key, (good, poor) in VITAL_RANGES.items()}}
