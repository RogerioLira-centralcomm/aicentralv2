"""Site availability monitor against a real PostgreSQL: the migration, automatic pages, history and daily summary.

Each test runs in one transaction inside a throwaway schema that is rolled back, so nothing persists. Skipped unless
CX_TEST_DATABASE_URL points to a database made for tests (never the .env one, which may be production).
"""
import os
import uuid
from pathlib import Path

import pytest

import psycopg

from aicentralv2.cadu_connect import reports_site_monitor as monitor

ROOT = Path(__file__).resolve().parents[1]
_REAL_CONNECT = psycopg.connect   # the suite blocks psycopg.connect for every test; this one was captured at import
CLIENT = 7
STUB = """CREATE TABLE cadu_reports_supertag_sites (id UUID PRIMARY KEY, allowed_host VARCHAR(255) NOT NULL DEFAULT 'loja.com',
    enabled BOOLEAN NOT NULL DEFAULT TRUE, revoked_at TIMESTAMPTZ);"""


def _connect():
    url = os.getenv("CX_TEST_DATABASE_URL")
    if not url:
        raise RuntimeError("CX_TEST_DATABASE_URL não definida")
    return _REAL_CONNECT(url, connect_timeout=3)


@pytest.fixture
def db():
    try:
        conn = _connect()
    except Exception as failure:
        pytest.skip(f"PostgreSQL indisponível: {type(failure).__name__}")
    schema = f"site_monitor_test_{uuid.uuid4().hex[:8]}"
    conn.execute(f"CREATE SCHEMA {schema}")
    conn.execute(f"SET search_path TO {schema}")
    conn.execute(STUB)
    conn.execute((ROOT / "migrations" / "create_reports_site_monitor.sql").read_text())
    try:
        yield conn
    finally:
        conn.rollback()
        conn.close()


def _site(conn):
    site = str(uuid.uuid4())
    conn.execute("INSERT INTO cadu_reports_supertag_sites VALUES (%s)", (site,))
    return site


def _page(path, host="loja.com", status="online", duration=100):
    return {"host": host, "path": path, "label": path, "status": status, "duration_ms": duration}


def test_migration_can_be_replayed(db):
    db.execute((ROOT / "migrations" / "create_reports_site_monitor.sql").read_text())   # second run changes nothing


def test_auto_pages_are_inserted_then_deactivated_not_deleted(db):
    site = _site(db)
    with db.cursor() as cur:
        monitor.sync_auto_pages(cur, site, CLIENT, 'loja.com',[{"host": "loja.com", "path": "/"}, {"host": "loja.com", "path": "/cursos"}])
        assert [t["path"] for t in monitor.active_targets(cur, site)] == ["/", "/cursos"]
        monitor.sync_auto_pages(cur, site, CLIENT, 'loja.com',[{"host": "loja.com", "path": "/"}])
        assert [t["path"] for t in monitor.active_targets(cur, site)] == ["/"]
        cur.execute("SELECT active FROM cadu_reports_site_monitor_pages WHERE site_id=%s AND path='/cursos'", (site,))
        assert cur.fetchone()[0] is False


def test_manual_pages_survive_auto_sync(db):
    site = _site(db)
    with db.cursor() as cur:
        monitor.sync_auto_pages(cur, site, CLIENT, 'loja.com',[{"host": "loja.com", "path": "/"}])
        cur.execute("""INSERT INTO cadu_reports_site_monitor_pages (site_id, host, path, label, source, active, position)
            VALUES (%s, 'loja.com', '/matricula', 'Matrícula', 'manual', TRUE, 5)""", (site,))
        monitor.sync_auto_pages(cur, site, CLIENT, 'loja.com',[])
        assert [t["path"] for t in monitor.active_targets(cur, site)] == ["/matricula"]


def test_resyncing_the_same_pages_does_not_duplicate(db):
    site = _site(db)
    pages = [{"host": "loja.com", "path": "/"}, {"host": "loja.com", "path": "/obrigado"}]
    with db.cursor() as cur:
        monitor.sync_auto_pages(cur, site, CLIENT, 'loja.com',pages)
        monitor.sync_auto_pages(cur, site, CLIENT, 'loja.com',pages)
        cur.execute("SELECT COUNT(*) FROM cadu_reports_site_monitor_pages WHERE site_id=%s", (site,))
        assert cur.fetchone()[0] == 2


def test_invalid_pages_are_skipped(db):
    site = _site(db)
    with db.cursor() as cur:
        monitor.sync_auto_pages(cur, site, CLIENT, 'loja.com',[{"host": "loja.com", "path": "sem-barra"}, {"host": "", "path": "/x"}, {"host": "loja.com", "path": "/ok"}])
        assert [t["path"] for t in monitor.active_targets(cur, site)] == ["/ok"]


def test_hosts_outside_the_site_domain_are_never_monitored(db):
    site = _site(db)
    with db.cursor() as cur:
        monitor.sync_auto_pages(cur, site, CLIENT, 'loja.com', [
            {"host": "evil.example", "path": "/"}, {"host": "loja.com.evil.example", "path": "/"},
            {"host": "www.loja.com", "path": "/sub"}, {"host": "loja.com", "path": "/"}])
        assert sorted((t["host"], t["path"]) for t in monitor.active_targets(cur, site)) == [("loja.com", "/"), ("www.loja.com", "/sub")]


def test_redacted_paths_are_not_monitored(db):
    """'/curso/:id' is not a real address: requesting it would report a working page as down. No contact detail is stored."""
    site = _site(db)
    with db.cursor() as cur:
        monitor.sync_auto_pages(cur, site, CLIENT, 'loja.com', [{"host": "loja.com", "path": path} for path in
            ("/contato/ana@exemplo.com", "/curso/1234567", "/curso/:id", "/curso/direito")])
        assert [t["path"] for t in monitor.active_targets(cur, site)] == ["/curso/direito"]


def test_cap_applies_after_discarding_invalid_pages(db):
    site = _site(db)
    junk = [{"host": "evil.example", "path": "/"}] * (monitor.MAX_MONITORED_PAGES + 5)
    valid = [{"host": "loja.com", "path": f"/p{i}"} for i in range(3)]
    with db.cursor() as cur:
        monitor.sync_auto_pages(cur, site, CLIENT, 'loja.com', junk + valid)
        assert len(monitor.active_targets(cur, site)) == 3


def test_online_check_waits_the_interval_and_failure_retries_in_five(db):
    site = _site(db)
    with db.cursor() as cur:
        monitor.ensure_monitor(cur, site, CLIENT)
        monitor.record_check(cur, site, CLIENT, "online", [_page("/")], 120, True, 15)
        cur.execute("SELECT status, next_check_at - checked_at FROM cadu_reports_site_monitor WHERE site_id=%s", (site,))
        status, gap = cur.fetchone()
        assert status == "online" and gap.total_seconds() == 15 * 60
        monitor.record_check(cur, site, CLIENT, "offline", [_page("/", status="offline")], 90, True, 15)
        cur.execute("SELECT status, next_check_at - checked_at FROM cadu_reports_site_monitor WHERE site_id=%s", (site,))
        status, gap = cur.fetchone()
        assert status == "offline" and gap.total_seconds() == 5 * 60


def test_disabled_monitor_schedules_no_next_check(db):
    site = _site(db)
    with db.cursor() as cur:
        monitor.ensure_monitor(cur, site, CLIENT)
        cur.execute("UPDATE cadu_reports_site_monitor SET enabled=FALSE WHERE site_id=%s", (site,))
        monitor.record_check(cur, site, CLIENT, "online", [_page("/")], 120, False, 15)
        cur.execute("SELECT next_check_at FROM cadu_reports_site_monitor WHERE site_id=%s", (site,))
        assert cur.fetchone()[0] is None


def test_daily_summary_accumulates_per_page(db):
    site = _site(db)
    with db.cursor() as cur:
        monitor.ensure_monitor(cur, site, CLIENT)
        monitor.record_check(cur, site, CLIENT, "online", [_page("/", duration=100)], 100, True, 15)
        monitor.record_check(cur, site, CLIENT, "offline", [_page("/", status="offline", duration=300)], 300, True, 15)
        cur.execute("""SELECT checks, online, duration_ms_sum, duration_ms_max FROM cadu_reports_site_monitor_daily
            WHERE site_id=%s AND path='/'""", (site,))
        rows = cur.fetchall()
        assert rows == [(2, 1, 400, 300)]


def test_history_keeps_only_the_latest_checks(db):
    site = _site(db)
    with db.cursor() as cur:
        monitor.ensure_monitor(cur, site, CLIENT)
        for _ in range(monitor.HISTORY_LIMIT + 3):
            monitor.record_check(cur, site, CLIENT, "online", [_page("/")], 50, True, 15)
        cur.execute("SELECT COUNT(*) FROM cadu_reports_site_monitor_checks WHERE site_id=%s", (site,))
        assert cur.fetchone()[0] == monitor.HISTORY_LIMIT


def test_deleting_the_site_removes_its_monitor(db):
    site = _site(db)
    with db.cursor() as cur:
        monitor.sync_auto_pages(cur, site, CLIENT, 'loja.com',[{"host": "loja.com", "path": "/"}])
        monitor.record_check(cur, site, CLIENT, "online", [_page("/")], 50, True, 15)
        cur.execute("DELETE FROM cadu_reports_supertag_sites WHERE id=%s", (site,))
        for table in ("cadu_reports_site_monitor", "cadu_reports_site_monitor_pages", "cadu_reports_site_monitor_checks", "cadu_reports_site_monitor_daily"):
            cur.execute(f"SELECT COUNT(*) FROM {table} WHERE site_id=%s", (site,))
            assert cur.fetchone()[0] == 0, table


def _with_pages(db, site):
    with db.cursor() as cur:
        monitor.sync_auto_pages(cur, site, CLIENT, "loja.com", [{"host": "loja.com", "path": "/"}, {"host": "loja.com", "path": "/cursos"}])


def _ok(target, allowed_host):
    return {**target, "status": "online", "duration_ms": 80, "http_status": 200}


def _down(target, allowed_host):
    return {**target, "status": "offline", "duration_ms": 40, "http_status": 503}


def _boom(target, allowed_host):
    raise RuntimeError("falha de rede simulada")


def test_due_site_is_checked_once_and_then_waits(db):
    site = _site(db)
    _with_pages(db, site)
    result = monitor.process_due_site(db, check_page=_ok)
    assert result["site_id"] == site and result["status"] == "online" and result["pages"] == 2
    with db.cursor() as cur:
        cur.execute("SELECT status, next_check_at > NOW() FROM cadu_reports_site_monitor WHERE site_id=%s", (site,))
        assert cur.fetchone() == ("online", True)
        cur.execute("SELECT COUNT(*) FROM cadu_reports_site_monitor_checks WHERE site_id=%s", (site,))
        assert cur.fetchone()[0] == 1
    assert monitor.process_due_site(db, check_page=_ok) is None


def test_failing_site_is_retried_in_five_minutes(db):
    site = _site(db)
    _with_pages(db, site)
    result = monitor.process_due_site(db, check_page=_down)
    assert result["status"] == "offline"
    with db.cursor() as cur:
        cur.execute("SELECT next_check_at - checked_at FROM cadu_reports_site_monitor WHERE site_id=%s", (site,))
        assert cur.fetchone()[0].total_seconds() == 5 * 60


def test_crashing_check_is_stored_as_unknown_and_retried(db):
    site = _site(db)
    _with_pages(db, site)
    result = monitor.process_due_site(db, check_page=_boom)
    assert result["status"] == "unknown"
    with db.cursor() as cur:
        cur.execute("SELECT status, next_check_at > NOW() + INTERVAL '4 minutes' FROM cadu_reports_site_monitor WHERE site_id=%s", (site,))
        assert cur.fetchone() == ("unknown", True)
        cur.execute("SELECT COUNT(*) FROM cadu_reports_site_monitor_checks WHERE site_id=%s", (site,))
        assert cur.fetchone()[0] == 0


def test_site_without_pages_is_not_checked(db):
    site = _site(db)
    with db.cursor() as cur:
        monitor.ensure_monitor(cur, site, CLIENT)
    result = monitor.process_due_site(db, check_page=_ok)
    assert result == {"site_id": site, "status": "unknown", "pages": 0}


def test_disabled_monitor_and_revoked_site_are_not_claimed(db):
    off, revoked = _site(db), _site(db)
    _with_pages(db, off)
    _with_pages(db, revoked)
    with db.cursor() as cur:
        cur.execute("UPDATE cadu_reports_site_monitor SET enabled=FALSE WHERE site_id=%s", (off,))
        cur.execute("UPDATE cadu_reports_supertag_sites SET revoked_at=NOW() WHERE id=%s", (revoked,))
    assert monitor.process_due_site(db, check_page=_ok) is None


def test_loop_keeps_running_after_a_failing_cycle_and_sleeps_only_when_idle():
    outcomes = iter([False, RuntimeError("falha simulada"), True])

    def step():
        outcome = next(outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    sleeps = []
    cycles = monitor.run_loop(step, 30, sleep=sleeps.append, max_cycles=3)
    assert cycles == 3
    assert sleeps == [30, 30]   # after the idle cycle and after the failure, not after the cycle that worked


def test_cli_commands_have_the_expected_names():
    assert monitor.worker_site_once_command.name == "reports-site-monitor-once"
    assert monitor.worker_site_loop_command.name == "reports-site-monitor-loop"


def test_works_with_the_dict_rows_of_the_app_connection(db):
    """get_db() opens the connection with dict_row; unpacking a dict yields the column names instead of the values."""
    from psycopg.rows import dict_row
    site = _site(db)
    _with_pages(db, site)
    db.row_factory = dict_row
    result = monitor.process_due_site(db, check_page=_ok)
    assert result["site_id"] == site and result["status"] == "online" and result["pages"] == 2
    saved = db.execute("SELECT client_id, status, pages FROM cadu_reports_site_monitor_checks WHERE id=%s", (result["check_id"],)).fetchone()
    assert saved["client_id"] == CLIENT and [page["path"] for page in saved["pages"]] == ["/", "/cursos"]


def test_check_of_the_largest_site_fits_the_history(db):
    """Incompressible paths at the maximum length: the real worst case for the payload limit of the history table."""
    site = _site(db)
    pages = [{"host": "loja.com", "path": "/" + "".join(uuid.uuid4().hex for _ in range(16))[:499]} for _ in range(monitor.MAX_MONITORED_PAGES)]
    with db.cursor() as cur:
        monitor.sync_auto_pages(cur, site, CLIENT, "loja.com", pages)

    def check(target, allowed_host):
        return {**_ok(target, allowed_host), "detail": "Página respondendo", "checked_url": f"https://{target['host']}{target['path']}"}

    result = monitor.process_due_site(db, check_page=check)
    assert result["status"] == "online" and result["pages"] == monitor.MAX_MONITORED_PAGES


def test_check_that_cannot_be_stored_leaves_the_site_unknown_and_retried(db, monkeypatch):
    site = _site(db)
    _with_pages(db, site)

    def refuse(cursor, *args):
        cursor.execute("SELECT 1/0")

    monkeypatch.setattr(monitor, "record_check", refuse)
    assert monitor.process_due_site(db, check_page=_ok)["status"] == "unknown"
    status, retried = db.execute("SELECT status, next_check_at <= NOW() + INTERVAL '5 minutes' FROM cadu_reports_site_monitor WHERE site_id=%s", (site,)).fetchone()
    assert status == "unknown" and retried
