"""Availability monitor of a whole site (Super Tag), replacing the per-flow monitor step by step.

The pages come from the site's base flow (home plus the pages that carry most visits). Each check is stored with the
same shape as the flow monitor, so the history screens can read both. Functions take an open connection. Only
`process_due_site` opens its own short transactions; the others leave that to the caller. The HTTP checks are the flow
monitor's, and can be replaced in tests. No e-mail is sent here: outage notices stay with the flow monitor for now.
"""
from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from zoneinfo import ZoneInfo

import click
from flask import current_app
from flask.cli import with_appcontext
from psycopg.rows import tuple_row

from ..db import get_db
from .reports_flow import _host_allowed, _safe_path

ALERT_TZ = ZoneInfo("America/Sao_Paulo")  # the day of a check is the Brasília day, as in the flow monitor
MAX_MONITORED_PAGES = 201
HISTORY_LIMIT = 200
REDACTED_SEGMENTS = {":id", ":redacted"}  # what _safe_path writes in place of an identifier or contact detail
logger = logging.getLogger(__name__)


def _reader(connection):
    """A cursor whose rows are tuples. The app's connection (get_db) returns dicts, which would unpack into column names."""
    return connection.cursor(row_factory=tuple_row)


def ensure_monitor(cursor, site_id, client_id):
    """One monitor row per site; created on first use with the defaults of the migration (enabled, 15 minutes, auto pages)."""
    cursor.execute("""INSERT INTO cadu_reports_site_monitor (site_id, client_id) VALUES (%s, %s)
        ON CONFLICT (site_id) DO NOTHING""", (site_id, client_id))


def sync_auto_pages(cursor, site_id, client_id, allowed_host, pages):
    """Make the automatic pages of the site match `pages` ([{host, path, label}], base order).

    Only hosts inside the site's domain are kept (the checker must never request another host). Paths go through the
    same redaction as the flow monitor, and a redacted one is left out: '/curso/:id' is not a real address, so checking
    it would always report the page as down. New pages are inserted as active; automatic pages that left the base are
    deactivated, not deleted, so their history stays readable. Manual pages are never touched here.
    """
    ensure_monitor(cursor, site_id, client_id)
    wanted = []
    for page in pages:
        host = str(page.get("host") or "").strip().lower()[:255]
        if not host or not _host_allowed(host, allowed_host):
            continue
        path = _safe_path(str(page.get("path") or "/"))[:500]
        if not path.startswith("/") or REDACTED_SEGMENTS.intersection(path.split("/")):
            continue
        if (host, path) in [(h, p) for h, p, _ in wanted]:
            continue
        wanted.append((host, path, str(page.get("label") or path)[:120]))
        if len(wanted) == MAX_MONITORED_PAGES:
            break
    for position, (host, path, label) in enumerate(wanted):
        cursor.execute("""INSERT INTO cadu_reports_site_monitor_pages (site_id, host, path, label, source, active, position)
            VALUES (%s, %s, %s, %s, 'auto', TRUE, %s)
            ON CONFLICT (site_id, host, path) DO UPDATE SET label = EXCLUDED.label, position = EXCLUDED.position,
                active = TRUE WHERE cadu_reports_site_monitor_pages.source = 'auto'""",
            (site_id, host, path, label, position))
    cursor.execute("""UPDATE cadu_reports_site_monitor_pages SET active = FALSE
        WHERE site_id = %s AND source = 'auto' AND active
          AND (host, path) NOT IN (SELECT unnest(%s::text[]), unnest(%s::text[]))""",
        (site_id, [host for host, _, _ in wanted] or [""], [path for _, path, _ in wanted] or [""]))


def active_targets(cursor, site_id):
    """Pages to check now, in their saved order: [{host, path, label}]."""
    with _reader(cursor.connection) as reader:
        reader.execute("""SELECT host, path, label FROM cadu_reports_site_monitor_pages
            WHERE site_id = %s AND active ORDER BY position, path, host""", (site_id,))
        return [{"host": host, "path": path, "label": label} for host, path, label in reader.fetchall()]


_DAILY_SQL = """INSERT INTO cadu_reports_site_monitor_daily (site_id, host, path, day, checks, online, duration_ms_sum, duration_ms_max)
    SELECT %s, left(p.host, 255), left(p.path, 500), %s, 1, (p.status = 'online')::int, COALESCE(p.duration_ms, 0), COALESCE(p.duration_ms, 0)
    FROM jsonb_to_recordset(%s::jsonb) AS p (host text, path text, status text, duration_ms int)
    ON CONFLICT (site_id, host, path, day) DO UPDATE SET checks = cadu_reports_site_monitor_daily.checks + 1,
        online = cadu_reports_site_monitor_daily.online + EXCLUDED.online,
        duration_ms_sum = cadu_reports_site_monitor_daily.duration_ms_sum + EXCLUDED.duration_ms_sum,
        duration_ms_max = GREATEST(cadu_reports_site_monitor_daily.duration_ms_max, EXCLUDED.duration_ms_max)"""


def record_check(cursor, site_id, client_id, status, pages, duration_ms, enabled, interval_minutes):
    """Store one check: history row, monitor status, next check time and the daily summary per page.

    `pages` is the list the checker produced ({host, path, status, duration_ms, ...}). The history keeps the last
    HISTORY_LIMIT checks of the site. The daily summary runs in its own savepoint, so a failure there never loses the check.
    Returns the id and the time of the stored check.
    """
    with _reader(cursor.connection) as reader:
        reader.execute("""INSERT INTO cadu_reports_site_monitor_checks (site_id, client_id, status, duration_ms, pages)
            VALUES (%s, %s, %s, %s, %s::jsonb) RETURNING id, checked_at""",
            (site_id, client_id, status, duration_ms, json.dumps(pages, ensure_ascii=False)))
        check_id, checked_at = reader.fetchone()
    delay = interval_minutes if status == "online" else min(interval_minutes, 5)
    cursor.execute("""UPDATE cadu_reports_site_monitor SET status = %s, checked_at = %s, updated_at = NOW(),
            next_check_at = CASE WHEN enabled THEN %s + (%s * INTERVAL '1 minute') ELSE NULL END
        WHERE site_id = %s""", (status, checked_at, checked_at, delay, site_id))
    cursor.execute("""DELETE FROM cadu_reports_site_monitor_checks WHERE site_id = %s AND id NOT IN (
        SELECT id FROM cadu_reports_site_monitor_checks WHERE site_id = %s ORDER BY checked_at DESC, id DESC LIMIT %s)""",
        (site_id, site_id, HISTORY_LIMIT))
    try:
        with cursor.connection.transaction():
            cursor.execute(_DAILY_SQL, (site_id, checked_at.astimezone(ALERT_TZ).date(), json.dumps(pages, ensure_ascii=False)))
    except Exception:
        logger.exception("Resumo diário do monitor do site %s não gravado", site_id)
    return check_id, checked_at


_CLAIM_SQL = """WITH due AS (
        SELECT m.site_id FROM cadu_reports_site_monitor m
        JOIN cadu_reports_supertag_sites s ON s.id = m.site_id
        WHERE m.enabled AND s.enabled AND s.revoked_at IS NULL
          AND (m.next_check_at IS NULL OR m.next_check_at <= NOW())
        ORDER BY m.next_check_at NULLS FIRST
        FOR UPDATE OF m SKIP LOCKED LIMIT 1)
    UPDATE cadu_reports_site_monitor m SET status = 'checking',
        next_check_at = NOW() + (m.interval_minutes * INTERVAL '1 minute')
    FROM due WHERE m.site_id = due.site_id
    RETURNING m.site_id, m.client_id, m.interval_minutes"""


def run_site_check(targets, allowed_host, check_page=None):
    """Check the pages in parallel and aggregate: online when all answer, offline when none do, degraded otherwise.

    `check_page(target, allowed_host)` defaults to the flow monitor's checker (same HTTP rules, no redirects out of the domain).
    """
    if check_page is None:
        from .reports_flow_monitor import _check_page as check_page
    started = time.monotonic()
    results = []
    with ThreadPoolExecutor(max_workers=10) as executor:
        futures = [executor.submit(check_page, dict(target), allowed_host) for target in targets]
        for future in as_completed(futures):
            results.append(future.result())
    results.sort(key=lambda page: (page["path"], page["host"]))
    online = sum(page["status"] == "online" for page in results)
    status = "online" if online == len(results) else "offline" if online == 0 else "degraded"
    return status, results, round((time.monotonic() - started) * 1000)


def process_due_site(connection, check_page=None):
    """Claim one due site, check its pages and store the result. Returns a summary, or None when nothing is due.

    Two short transactions: the claim (locks the row, so two workers never check the same site) and the result, so the
    HTTP checks never hold a database transaction open. A check that crashes, or cannot be stored, leaves the site
    'unknown' and is retried in 5 minutes.
    """
    with connection.transaction(), _reader(connection) as cursor:
        cursor.execute(_CLAIM_SQL)
        claimed = cursor.fetchone()
        if not claimed:
            return None
        site_id, client_id, interval = claimed
        cursor.execute("SELECT allowed_host FROM cadu_reports_supertag_sites WHERE id = %s", (site_id,))
        allowed_host = cursor.fetchone()[0]
        targets = active_targets(cursor, site_id)
    if not targets:
        with connection.transaction(), connection.cursor() as cursor:
            cursor.execute("""UPDATE cadu_reports_site_monitor SET status = 'unknown', updated_at = NOW(),
                next_check_at = NOW() + (interval_minutes * INTERVAL '1 minute') WHERE site_id = %s""", (site_id,))
        return {"site_id": str(site_id), "status": "unknown", "pages": 0}
    try:
        status, pages, duration = run_site_check(targets, allowed_host, check_page)
        with connection.transaction(), connection.cursor() as cursor:
            check_id, checked_at = record_check(cursor, site_id, client_id, status, pages, duration, True, interval)
    except Exception:
        logger.exception("Checagem do site %s falhou", site_id)
        with connection.transaction(), connection.cursor() as cursor:
            cursor.execute("""UPDATE cadu_reports_site_monitor SET status = 'unknown', updated_at = NOW(),
                next_check_at = NOW() + INTERVAL '5 minutes' WHERE site_id = %s""", (site_id,))
        return {"site_id": str(site_id), "status": "unknown", "pages": 0}
    return {"site_id": str(site_id), "status": status, "pages": len(pages), "check_id": check_id, "checked_at": checked_at,
            "duration_ms": duration}


def run_loop(step, interval, sleep=time.sleep, max_cycles=None):
    """Call `step()` forever (or `max_cycles` times). Sleeps `interval` seconds when there was nothing due or a cycle failed.

    A failing cycle is logged and never stops the loop, as in the flow monitor's worker. Returns the number of cycles run.
    """
    cycles = 0
    while max_cycles is None or cycles < max_cycles:
        cycles += 1
        try:
            worked = bool(step())
        except KeyboardInterrupt:
            raise
        except Exception:
            logger.exception("Ciclo do monitor de sites falhou")
            worked = False
        if not worked:
            sleep(interval)
    return cycles


@click.command("reports-site-monitor-once")
@with_appcontext
def worker_site_once_command():
    """Check one due site, if any. Useful to test the monitor by hand."""
    result = process_due_site(get_db())
    click.echo(f"Site verificado: {result['status']} ({result['pages']} páginas)." if result else "Nenhum site aguardando verificação.")


@click.command("reports-site-monitor-loop")
@click.option("--interval", type=click.IntRange(10, 300), default=30, show_default=True)
@with_appcontext
def worker_site_loop_command(interval):
    """Poll the site availability monitor from a supervised Python worker (same contract as the flow monitor's loop)."""
    app = current_app._get_current_object()
    click.echo(f"Monitor de sites ativo; consulta a cada {interval}s.")

    def step():
        with app.app_context():
            return process_due_site(get_db()) is not None

    try:
        run_loop(step, interval)
    except KeyboardInterrupt:
        pass
