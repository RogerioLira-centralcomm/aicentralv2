"""Conversions Google Ads and Meta Ads say they brought to a site, kept apart from what the Super Tag measured there.

The two are never added up: the same person can be counted by the platform and by the tag. The figures come from what is
stored (the Google Ads script and the imported files), for the campaigns linked to the site. When there is nothing to
show, the answer says why instead of returning a zero that nobody reported:

    reported  numbers inside the period (zero here is a real zero)
    stale     the platform sent numbers before, none of them in the period
    later     the platform only has numbers from after the period
    empty     the account is connected, but no conversion figure ever arrived
    missing   no account or file of this platform for the site
"""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from flask import abort, jsonify, request

from ..auth import login_required_api
from .reports_campaign_sites import load_links, scope_of
from .reports_v1 import _ready, _rows, _selection

PLATFORMS = {'google_ads': 'Google Ads', 'meta_ads': 'Meta Ads'}
ZONE = ZoneInfo('America/Sao_Paulo')

_SCRIPT_SQL = '''SELECT a.platform,c.id AS campaign_id,c.name AS campaign,m.metric_date AS day,SUM(m.conversions)::float AS conversions,
        SUM(m.clicks)::bigint AS clicks,MAX(m.updated_at) AS read_at
    FROM cadu_reports_campaign_daily_metrics m JOIN cadu_reports_campaigns c ON c.id=m.campaign_id AND c.client_id=m.client_id
    JOIN cadu_reports_accounts a ON a.id=c.account_id
    WHERE m.client_id=%(client)s AND c.id=ANY(%(campaigns)s::bigint[]) AND a.platform=ANY(%(platforms)s)
        AND m.conversions IS NOT NULL
    GROUP BY 1,2,3,4'''
_IMPORT_SQL = '''SELECT a.platform,c.id AS campaign_id,c.name AS campaign,m.metric_date AS day,
        SUM(m.value_numeric) FILTER (WHERE m.metric_key='conversions')::float AS conversions,
        COALESCE(SUM(m.value_numeric) FILTER (WHERE m.metric_key='clicks'),0)::bigint AS clicks,NULL::timestamptz AS read_at
    FROM cadu_reports_import_metric_projection m JOIN cadu_reports_campaigns c ON c.id=m.campaign_id AND c.client_id=m.client_id
    JOIN cadu_reports_accounts a ON a.id=c.account_id
    WHERE m.client_id=%(client)s AND c.id=ANY(%(campaigns)s::bigint[]) AND a.platform=ANY(%(platforms)s)
        AND m.metric_key IN ('conversions','clicks')
    GROUP BY 1,2,3,4 HAVING COUNT(m.value_numeric) FILTER (WHERE m.metric_key='conversions')>0'''
# Files with one total for the whole period (no day column). A campaign sent twice for the same period counts once: the latest.
_RANGE_SQL = '''SELECT DISTINCT ON (c.id,s.period_start,s.period_end) a.platform,c.id AS campaign_id,s.period_start,s.period_end,
        r.value_numeric::float AS conversions
    FROM cadu_reports_import_range_snapshots s JOIN cadu_reports_import_range_metrics r ON r.snapshot_id=s.id AND r.client_id=s.client_id
    JOIN cadu_reports_campaigns c ON c.id=s.campaign_id AND c.client_id=s.client_id JOIN cadu_reports_accounts a ON a.id=c.account_id
    WHERE s.client_id=%(client)s AND c.id=ANY(%(campaigns)s::bigint[]) AND a.platform=ANY(%(platforms)s)
        AND r.metric_key='conversions' AND r.value_numeric IS NOT NULL
    ORDER BY c.id,s.period_start,s.period_end,s.id DESC'''


def _totals(rows):
    return {'conversions': round(sum(row['conversions'] or 0 for row in rows), 2), 'clicks': sum(int(row['clicks'] or 0) for row in rows)}


def platform_reading(rows, start, end, connected, source=None, ranges=()):
    """One platform. `rows` are all its campaign days; `ranges` are file totals without days (one per campaign and
    period), never mixed into them."""
    inside = [row for row in rows if start <= row['day'] <= end]
    periods = {}
    for row in ranges:
        period = (row['period_end'], row['period_start'])
        periods[period] = periods.get(period, 0) + (row['conversions'] or 0)
    files = [{'start': first.isoformat(), 'end': last.isoformat(), 'conversions': round(total, 2)}
             for (last, first), total in sorted(periods.items(), reverse=True)[:5]]
    if not rows:
        return {'status': 'empty' if connected or files else 'missing', 'files': files}
    known = [row for row in rows if row['day'] <= end]
    if not known:
        return {'status': 'later', 'files': files, 'source': source, 'first_day': min(row['day'] for row in rows).isoformat()}
    days = [row['day'] for row in known]
    read_at = max((row['read_at'] for row in rows if row.get('read_at')), default=None)
    out = {'source': source, 'files': files, 'last_day': max(days).isoformat(), 'read_at': read_at.isoformat() if read_at else None}
    if not inside:
        return {**out, 'status': 'stale', 'before': {'start': min(days).isoformat(), 'end': max(days).isoformat(), **_totals(known)}}
    daily, campaigns = {}, {}
    for row in inside:
        daily[row['day']] = daily.get(row['day'], 0) + (row['conversions'] or 0)
        campaign = campaigns.setdefault(row['campaign_id'], {'campaign': row['campaign'], 'conversions': 0, 'clicks': 0})
        campaign['conversions'] += row['conversions'] or 0
        campaign['clicks'] += int(row['clicks'] or 0)
    # A day without a row is a day the platform did not report: null, not zero.
    calendar = [start + timedelta(days=offset) for offset in range((end - start).days + 1)]
    return {**out, 'status': 'reported', **_totals(inside),
            'daily': [{'day': day.isoformat(), 'conversions': round(daily[day], 2) if day in daily else None} for day in calendar],
            'campaigns': sorted(campaigns.values(), key=lambda item: (-item['conversions'], -item['clicks']))[:10]}


def platform_conversions(client_id, site_id, start, end):
    scope = scope_of(load_links(client_id), site_id)
    params = {'client': client_id, 'campaigns': scope.campaigns, 'platforms': list(PLATFORMS)}
    connected = {row['platform'] for row in _rows('SELECT DISTINCT platform FROM cadu_reports_accounts WHERE client_id=%s AND id=ANY(%s::bigint[])',
                                                  (client_id, scope.open_accounts))}
    tables = _rows('''SELECT to_regclass('public.cadu_reports_import_metric_projection') IS NOT NULL AS daily,
        to_regclass('public.cadu_reports_import_range_snapshots') IS NOT NULL
            AND to_regclass('public.cadu_reports_import_range_metrics') IS NOT NULL AS ranges''')[0]
    script = _rows(_SCRIPT_SQL, params) if scope.campaigns else []
    imported = _rows(_IMPORT_SQL, params) if scope.campaigns and tables['daily'] else []
    ranges = _rows(_RANGE_SQL, params) if scope.campaigns and tables['ranges'] else []
    out = []
    for key, label in PLATFORMS.items():
        by_source = {'script': [row for row in script if row['platform'] == key], 'import': [row for row in imported if row['platform'] == key]}
        # Same order as the overview: the script, and files only when the script has nothing in the period. Never both.
        in_period = [name for name, rows in by_source.items() if any(start <= row['day'] <= end for row in rows)]
        # Nothing in the period: numbers from before it say more than the day the others start.
        before = [name for name, rows in by_source.items() if any(row['day'] <= end for row in rows)]
        source = next(iter(in_period or before or [name for name, rows in by_source.items() if rows]), None)
        out.append({'platform': key, 'label': label,
                    **platform_reading(by_source.get(source, []), start, end, key in connected, source, [row for row in ranges if row['platform'] == key])})
    return out


def _period():
    today = datetime.now(ZONE).date()
    try:
        end = date.fromisoformat(request.args.get('end_date') or today.isoformat())
        start = date.fromisoformat(request.args.get('start_date') or (end - timedelta(days=29)).isoformat())
    except ValueError:
        abort(400, description='Informe um intervalo de datas válido.')
    if start > end or (end - start).days > 365:
        abort(400, description='O período deve ter no máximo 366 dias.')
    return start, end


def register(bp):
    @bp.get('/api/v2/reports/sites/<uuid:site_id>/platform-conversions')
    @login_required_api
    def reports_platform_conversions(site_id):
        selected = _selection()
        start, end = _period()
        if not _rows('SELECT 1 FROM cadu_reports_supertag_sites WHERE id=%s AND client_id=%s AND revoked_at IS NULL', (str(site_id), selected['client_id'])):
            abort(404, description='Site não encontrado neste cliente.')
        platforms = platform_conversions(selected['client_id'], str(site_id), start, end) if _ready() else []
        return jsonify(start=start.isoformat(), end=end.isoformat(), platforms=platforms)
