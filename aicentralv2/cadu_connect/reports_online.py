"""Visão geral → online agora: who is on the client's sites now and how many people were there along the last 6 hours.

"Online agora" is the number of Ao vivo (a person with an event in the last ACTIVE_SECONDS). On a small site it goes
from 5 to 0 and back within minutes, so the card shows it next to a line of the last hours: people seen in each
5 minutes, counted back from now, so the last point is always complete. Robots and the site's own team are left out by the same
rules as Ao vivo.
"""
from datetime import datetime, timedelta, timezone

from flask import jsonify

from ..auth import login_required_api
from .reports_campaign_sites import site_param
from .reports_pages import EVENT_TABLE
from .reports_site_live import ACTIVE_SECONDS, HUMAN_SIGNALS, SUSPECT_AFTER_SECONDS, SUSPECT_MIN_PAGES
from .reports_v1 import _customer_scope, _rows, _selection

HOURS = 6
SLOT_SECONDS = 300
SLOTS = HOURS * 3600 // SLOT_SECONDS
READ_HOURS = 12   # as Ao vivo: a session is judged person or robot by all it did, not only by what is inside the window

# One row per session and slot. Slot 0 is the 5 minutes that end now; a browser clock slightly ahead falls there too.
_SQL = f'''SELECT e.site_id,e.session_id,
        GREATEST(0,FLOOR(EXTRACT(EPOCH FROM (%(now)s-e.occurred_at))/{SLOT_SECONDS}))::int AS slot,
        MIN(e.occurred_at) AS first_at,MAX(e.occurred_at) AS last_at,
        BOOL_OR(COALESCE(e.event_data->>'bot','')<>'') AS bot,
        BOOL_OR(e.page_path ~* '^/(wp-admin|wp-login|admin|cpanel)(/|$|\\.)') AS internal,
        BOOL_OR(e.event_kind=ANY(%(human)s)) AS human,
        ARRAY_AGG(DISTINCT e.page_path) FILTER (WHERE e.event_kind='page_view') AS pages
    FROM {EVENT_TABLE} e JOIN cadu_reports_supertag_sites s ON s.id=e.site_id
    WHERE s.client_id=%(client)s AND s.revoked_at IS NULL AND e.expires_at>NOW(){{filters}}
        AND e.occurred_at>=%(since)s AND e.occurred_at<%(until)s
    GROUP BY 1,2,3'''


def is_person(rows, now):
    """The rule of reports_site_live.bot_kind over the summed rows of one session."""
    if any(row['bot'] or row['internal'] for row in rows):
        return False
    if any(row['human'] for row in rows):
        return True
    pages = {page for row in rows for page in row['pages'] or []}
    age = (now - min(row['first_at'] for row in rows)).total_seconds()
    return not (age >= SUSPECT_AFTER_SECONDS and len(pages) >= SUSPECT_MIN_PAGES)


def summarize(rows, now):
    """{online, people, peak, points}: points go from the oldest slot to the one that ends now."""
    sessions = {}
    for row in rows:
        sessions.setdefault((str(row['site_id']), str(row['session_id'])), []).append(row)
    counts, online, people = [0] * SLOTS, 0, 0
    for items in sessions.values():
        if not is_person(items, now):
            continue
        seen = {row['slot'] for row in items if row['slot'] < SLOTS}
        for slot in seen:
            counts[slot] += 1
        people += bool(seen)
        online += (now - max(row['last_at'] for row in items)).total_seconds() <= ACTIVE_SECONDS
    points = [{'at': (now - timedelta(seconds=slot * SLOT_SECONDS)).isoformat(), 'people': counts[slot]}
              for slot in range(SLOTS - 1, -1, -1)]
    return {'online': online, 'people': people, 'peak': max(counts), 'points': points}


def register(bp):
    @bp.get('/api/v2/reports/overview/online')
    @login_required_api
    def reports_overview_online():
        selected = _selection()
        customer = _customer_scope(selected)
        site_id = site_param(selected)
        now = datetime.now(timezone.utc)
        body = {'generated_at': now.isoformat(), 'hours': HOURS, 'slot_minutes': SLOT_SECONDS // 60, 'active_seconds': ACTIVE_SECONDS}
        if not _rows("SELECT to_regclass('public.cadu_reports_supertag_sites') IS NOT NULL AS ready")[0]['ready']:
            return jsonify(**body, **summarize([], now))
        filters = (' AND s.customer_id=%(customer)s' if customer and not site_id else '') + (' AND s.id=%(site)s::uuid' if site_id else '')
        rows = _rows(_SQL.format(filters=filters), {
            'client': selected['client_id'], 'customer': customer, 'site': site_id, 'now': now, 'human': list(HUMAN_SIGNALS),
            'since': now - timedelta(hours=READ_HOURS), 'until': now + timedelta(minutes=5)})
        return jsonify(**body, **summarize(rows, now))
