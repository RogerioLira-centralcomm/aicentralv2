"""First 24 hours of a new site: the signals are counted live, next to what is already known: the reading made when the site
was registered and the pages, origins and devices of the first visits. Plain counts only, no rates and no conclusions.

The clock starts at the first signal received. Only time opens the screens, never a volume: one visit sends many signals
and a small site might take weeks to reach any fixed number. After the 24 hours, a site with little data opens with the
strip of the stages `first` and `low` (reports_site_setup.site_stage).
"""
from datetime import datetime, timedelta, timezone

from flask import jsonify

from ..auth import login_required_api
from .reports_v1 import _rows, _selection

HOURS = 24
WAIT = timedelta(hours=HOURS)
# What a person does on the site, in the words of the screen. The heartbeat only says the page is still open: not a signal.
KINDS = {'page_view': 'pages', 'scroll_depth': 'scroll', 'visibility': 'scroll', 'click': 'clicks', 'outbound_click': 'clicks', 'file_download': 'clicks',
         'whatsapp_click': 'contacts', 'contact_click': 'contacts', 'form_submit': 'contacts', 'conversion': 'contacts'}
PERIOD_HOURS = 6
READING_GRACE = timedelta(minutes=2)   # the reading made after saving takes seconds; past this it did not work
GROUPS = ('pages', 'clicks', 'scroll', 'contacts', 'others')


def is_collecting(first_at, now=None):
    return bool(first_at) and (now or datetime.now(timezone.utc)) < first_at + WAIT


def first_signals(client_id, site_id=None):
    """{site id: first signal} of the sites that may still be in their first 24 hours. A site connected over 30 days ago
    without the form's record already had its first signals, even if the oldest of them have expired."""
    from .reports_site_setup import setup_ready
    recorded = setup_ready()
    rows = _rows(f'''SELECT s.id,COALESCE({'p.first_event_at,' if recorded else ''}(SELECT MIN(e.occurred_at) FROM cadu_reports_supertag_events e
                WHERE e.site_id=s.id AND e.expires_at>NOW())) AS first_at
        FROM cadu_reports_supertag_sites s {'LEFT JOIN cadu_reports_site_setup p ON p.site_id=s.id' if recorded else ''}
        WHERE s.client_id=%(client)s AND (%(site)s::uuid IS NULL OR s.id=%(site)s::uuid) AND s.enabled AND s.revoked_at IS NULL
          AND ({'p.first_event_at>NOW()-%(recent)s::interval OR (p.first_event_at IS NULL AND (p.site_id IS NOT NULL OR s.created_at>NOW()-%(month)s::interval))'
               if recorded else 's.created_at>NOW()-%(month)s::interval'})''',
                 {'client': client_id, 'site': str(site_id) if site_id else None, 'recent': '2 days', 'month': '30 days'})
    return {str(row['id']): row['first_at'] for row in rows if row['first_at']}


def mark_collecting(sites, client_id, now=None):
    """Sets stage='collecting' and `opens_at` on the sites still in their first 24 hours."""
    if not any(site.get('last_event_at') for site in sites):
        return sites
    first = first_signals(client_id)
    for site in sites:
        at = first.get(str(site['id']))
        if site.get('last_event_at') and is_collecting(at, now):
            site['stage'], site['opens_at'] = 'collecting', (at + WAIT).isoformat()
    return sites


def summarize(rows):
    kinds, hours = dict.fromkeys(GROUPS, 0), [0] * HOURS
    for row in rows:
        kinds[KINDS.get(row['event_kind'], 'others')] += row['total']
        hours[min(HOURS - 1, max(0, row['hour']))] += row['total']
    return {'signals': sum(hours), 'kinds': kinds, 'hours': hours}



def first_reading(setup, now):
    """What was read of the site when it was registered: done, reading, failed, or none (registered before the form;
    editing such a site creates its record with the reminder already marked, at the same instant)."""
    if not setup or (not setup['reading'] and setup['reminder_email_at'] == setup['created_at']):
        return {'state': 'none', 'items': None, 'read_at': None}
    reading = setup['reading'] or {}
    state = 'done' if reading.get('items') else 'reading' if now - setup['created_at'] < READING_GRACE else 'failed'
    return {'state': state, 'items': reading.get('items'), 'read_at': setup['read_at'].isoformat() if setup['read_at'] else None}


def discoveries(pages, visits, host):
    """`pages`: path and hour first seen. `visits`: sessions grouped by how they arrived and screen, with the hour of the
    first. Each thing counts once, in the period it appeared for the first time."""
    from .reports_journey import origin_group
    from .reports_page_metrics import device_bucket
    period = lambda hour: min(HOURS - 1, max(0, hour)) // PERIOD_HOURS
    periods = [dict.fromkeys(('pages', 'origins', 'devices'), 0) for _ in range(HOURS // PERIOD_HOURS)]
    for row in pages:
        periods[period(row['hour'])]['pages'] += 1
    found = {'origins': {}, 'devices': {}}
    for row in visits:
        for kind, key in (('origins', origin_group(row['utm_source'], row['utm_medium'], row['click_id'], row['referrer_host'], host)), ('devices', device_bucket(row['width']))):
            total, hour = found[kind].get(key, (0, HOURS))
            found[kind][key] = (total + row['total'], min(hour, row['hour']))
    for kind, items in found.items():
        for key, (_total, hour) in items.items():
            if key != 'unknown':
                periods[period(hour)][kind] += 1
    listed = {kind: [{'key': key, 'visits': total} for key, (total, _hour) in sorted(items.items(), key=lambda item: -item[1][0])] for kind, items in found.items()}
    return {'pages': len(pages), 'visits': sum(row['total'] for row in visits), 'periods': periods, **listed}


# One row per visit (its first page view), then grouped: a busy site is not sent visit by visit.
_VISITS_SQL = '''SELECT referrer_host,utm_source,utm_medium,click_id,width,MIN(hour)::int AS hour,COUNT(*)::int AS total FROM (
        SELECT DISTINCT ON (session_id) referrer_host,attribution->>'utm_source' AS utm_source,attribution->>'utm_medium' AS utm_medium,
            LEFT(attribution->>'click_id',2) AS click_id,CASE WHEN viewport_width<768 THEN 767 WHEN viewport_width<1024 THEN 1023 WHEN viewport_width>=1024 THEN 1024 END AS width,
            FLOOR(EXTRACT(EPOCH FROM (occurred_at-%(first)s))/3600) AS hour
        FROM cadu_reports_supertag_events WHERE site_id=%(site)s AND expires_at>NOW() AND occurred_at>=%(first)s AND event_kind='page_view'
            AND COALESCE(event_data->>'bot','')='' ORDER BY session_id,occurred_at) v GROUP BY 1,2,3,4,5'''
_PAGES_SQL = '''SELECT COALESCE(NULLIF(RTRIM(SPLIT_PART(page_path,'?',1),'/'),''),'/') AS path,
        FLOOR(EXTRACT(EPOCH FROM (MIN(occurred_at)-%(first)s))/3600)::int AS hour
    FROM cadu_reports_supertag_events WHERE site_id=%(site)s AND expires_at>NOW() AND occurred_at>=%(first)s AND event_kind='page_view'
        AND COALESCE(event_data->>'bot','')='' GROUP BY 1'''


def register(bp):
    @bp.get('/api/v2/reports/supertag/sites/<uuid:site_id>/collecting')
    @login_required_api
    def supertag_site_collecting(site_id):
        from .reports_site_setup import _site_or_404, setup_row
        site = _site_or_404(_selection(), site_id)
        now = datetime.now(timezone.utc)
        first = first_signals(site['client_id'], site['id']).get(str(site['id']))
        if not is_collecting(first, now):
            return jsonify(collecting=False, now=now.isoformat())
        scope = {'first': first, 'site': str(site['id'])}
        # Robots are left out: they are not the site's public.
        rows = _rows('''SELECT event_kind,FLOOR(EXTRACT(EPOCH FROM (occurred_at-%(first)s))/3600)::int AS hour,COUNT(*)::int AS total,MAX(occurred_at) AS last_at
            FROM cadu_reports_supertag_events
            WHERE site_id=%(site)s AND expires_at>NOW() AND occurred_at>=%(first)s AND event_kind NOT IN ('heartbeat','page_leave')
              AND COALESCE(event_data->>'bot','')='' GROUP BY 1,2''', scope)
        last = max((row['last_at'] for row in rows), default=None)
        return jsonify(collecting=True, now=now.isoformat(), first_at=first.isoformat(), opens_at=(first + WAIT).isoformat(),
                       last_at=last.isoformat() if last else None, reading=first_reading(setup_row(site['id'], site['client_id']), now),
                       learned=discoveries(_rows(_PAGES_SQL, scope), _rows(_VISITS_SQL, scope), site['allowed_host']), **summarize(rows))
