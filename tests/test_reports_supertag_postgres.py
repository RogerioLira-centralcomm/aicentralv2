"""Super Tag collection against a real PostgreSQL: one leave per page view, the migration and isolated flows.

Runs in a throwaway schema that is rolled back. Skipped unless CX_TEST_DATABASE_URL points to a database made for tests
(never the .env one, which may be production).
"""
import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import psycopg
import pytest
from flask import Blueprint, Flask
from psycopg.rows import dict_row

from aicentralv2.cadu_connect import reports_flow_versions, reports_supertag
from aicentralv2.cadu_connect import reports_supertag_leads as leads

ROOT = Path(__file__).resolve().parents[1]
_REAL_CONNECT = psycopg.connect   # the suite blocks psycopg.connect for every test; this one was captured at import
SITE = uuid.uuid4()   # as the database returns it
STUB = '''
CREATE TABLE cadu_reports_supertag_events (id BIGSERIAL PRIMARY KEY, site_id UUID NOT NULL, client_id BIGINT NOT NULL, event_id UUID NOT NULL,
    visitor_id UUID, session_id UUID NOT NULL, event_kind VARCHAR(24) NOT NULL, event_name VARCHAR(80), page_path VARCHAR(500) NOT NULL,
    referrer_host VARCHAR(253), attribution JSONB NOT NULL, event_data JSONB NOT NULL, viewport_width SMALLINT, viewport_height SMALLINT,
    occurred_at TIMESTAMPTZ NOT NULL, received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), expires_at TIMESTAMPTZ NOT NULL, UNIQUE (site_id,event_id));
CREATE TABLE cadu_reports_supertag_rate_limits (site_id UUID, bucket_start TIMESTAMPTZ, event_count INTEGER, PRIMARY KEY (site_id,bucket_start));
CREATE TABLE cadu_reports_supertag_ip_rate_limits (site_id UUID, ip_digest CHAR(64), bucket_start TIMESTAMPTZ, event_count INTEGER,
    PRIMARY KEY (site_id,ip_digest,bucket_start));
CREATE TABLE cadu_reports_supertag_sessions (site_id UUID, session_id UUID, visitor_id UUID, ip_digest CHAR(64), started_at TIMESTAMPTZ,
    last_seen_at TIMESTAMPTZ, campaign_scope TEXT, expires_at TIMESTAMPTZ, PRIMARY KEY (site_id,session_id));
CREATE TABLE cadu_reports_supertag_visitor_sessions (site_id UUID, session_id UUID, expires_at TIMESTAMPTZ);
CREATE TABLE cadu_reports_site_tags (id UUID PRIMARY KEY, allowed_host TEXT, revoked_at TIMESTAMPTZ);
CREATE TABLE cadu_reports_flow_registry (id UUID PRIMARY KEY, client_id BIGINT, site_id UUID, flow_code TEXT, config JSONB, tag_id UUID, status TEXT);
CREATE TABLE cadu_reports_flow_rate_limits (tag_id UUID, bucket_start TIMESTAMPTZ, event_count INTEGER, PRIMARY KEY (tag_id,bucket_start));
CREATE TABLE cadu_reports_flow_events (id BIGSERIAL PRIMARY KEY, client_id BIGINT, tag_id UUID, visitor_id UUID, session_id UUID,
    event_kind VARCHAR(24), event_name VARCHAR(120), page_host TEXT, page_path TEXT, referrer_host TEXT, utm_source VARCHAR(160),
    utm_medium VARCHAR(160), utm_campaign VARCHAR(160), utm_id VARCHAR(160), click_id VARCHAR(160), step_id BIGINT, campaign_id BIGINT,
    attribution_method TEXT, duration_ms INTEGER, occurred_at TIMESTAMPTZ, flow_revision BIGINT, source_event_id UUID);
CREATE UNIQUE INDEX ON cadu_reports_flow_events (tag_id,source_event_id) WHERE source_event_id IS NOT NULL;
'''


@pytest.fixture
def db():
    url = os.getenv('CX_TEST_DATABASE_URL')
    if not url:
        pytest.skip('CX_TEST_DATABASE_URL não definida')
    conn = _REAL_CONNECT(url, connect_timeout=3, row_factory=dict_row)
    schema = f'supertag_test_{uuid.uuid4().hex[:8]}'
    conn.execute(f'CREATE SCHEMA {schema}')
    conn.execute(f'SET search_path TO {schema}')
    conn.execute(STUB)
    migration = (ROOT / 'migrations' / 'upgrade_reports_supertag_collect_v2.sql').read_text()
    conn.execute(migration)
    conn.execute(migration)   # a second run changes nothing
    try:
        yield conn
    finally:
        conn.rollback()
        conn.close()


@pytest.fixture
def collect(db):
    app = Flask(__name__)
    app.config['SECRET_KEY'] = 'test-secret'
    bp = Blueprint('reports', __name__, url_prefix='/connect')
    reports_supertag.register(bp)
    app.register_blueprint(bp)
    leads._ready_tables.clear()

    def rows(sql, params=()):
        cursor = db.execute(sql, params)
        return cursor.fetchall() if cursor.description else []

    class Connection:   # everything stays in the test's transaction
        cursor, transaction = db.cursor, db.transaction
        commit = rollback = staticmethod(lambda: None)

    def snapshot(flow, session_id):
        if flow['flow_code'] == 'QUEBRADO':
            rows('SELECT 1/0')
        return {**flow, 'published_revision': 1}

    def send(*events):
        response = app.test_client().post('/connect/public/supertag/v1/pub/collect', headers={'Origin': 'https://example.test'},
                                          data=json.dumps({'events': list(events)}), content_type='text/plain')
        assert response.status_code == 202, response.get_data(as_text=True)
        return response.get_json()

    site = {'id': SITE, 'client_id': 7, 'public_id': 'pub', 'allowed_host': 'example.test', 'config': {}, 'config_version': 1}
    with mock.patch.object(reports_supertag, '_site_by_public_id', return_value=site), \
            mock.patch.object(reports_supertag, 'get_db', return_value=Connection), \
            mock.patch.object(reports_supertag, '_rows', side_effect=rows), mock.patch.object(leads, '_rows', side_effect=rows), \
            mock.patch.object(reports_supertag, '_campaign_match', return_value=(None, None)), \
            mock.patch.object(reports_flow_versions, 'session_snapshot', side_effect=snapshot), \
            mock.patch.object(reports_flow_versions, 'match_version_step', return_value=None):
        yield send


def _flow(db, code):
    tag = str(uuid.uuid4())
    db.execute('INSERT INTO cadu_reports_site_tags VALUES (%s,%s)', (tag, 'example.test'))
    db.execute("INSERT INTO cadu_reports_flow_registry VALUES (%s,7,%s,%s,'{}',%s,'published')", (str(uuid.uuid4()), SITE, code, tag))
    return tag


def _event(kind, session, *, seconds=0, **extra):
    return {'event_id': str(uuid.uuid4()), 'visitor_id': session, 'session_id': session, 'kind': kind, 'path': '/lp', 'data': {},
            'attribution': {}, 'occurred_at': (datetime.now(timezone.utc) - timedelta(seconds=60 - seconds)).isoformat(), **extra}


def test_leaving_twice_keeps_one_event_with_the_longest_time(db, collect):
    _flow(db, 'BOM')
    session, leave = str(uuid.uuid4()), str(uuid.uuid4())
    collect(_event('page_view', session))
    collect(_event('page_leave', session, seconds=5, event_id=leave, data={'duration_ms': 5000, 'lcp': 1200}))
    collect(_event('page_leave', session, seconds=30, event_id=leave, data={'duration_ms': 20000, 'lcp': 1200, 'inp': 90}))
    collect(_event('page_leave', session, seconds=5, event_id=leave, data={'duration_ms': 5000}))   # late copy of the first
    stored = db.execute("SELECT event_data,occurred_at FROM cadu_reports_supertag_events WHERE event_kind='page_leave'").fetchall()
    assert [row['event_data'] for row in stored] == [{'duration_ms': 20000, 'lcp': 1200, 'inp': 90}]
    mirrored = db.execute("SELECT duration_ms,occurred_at FROM cadu_reports_flow_events WHERE event_kind='page_leave'").fetchall()
    assert [row['duration_ms'] for row in mirrored] == [20000]
    assert mirrored[0]['occurred_at'] == stored[0]['occurred_at']


def test_another_session_or_kind_cannot_change_a_stored_event(db, collect):
    session, view = str(uuid.uuid4()), str(uuid.uuid4())
    leave = _event('page_leave', session, data={'duration_ms': 1000})
    collect(_event('page_view', session, event_id=view), leave)
    collect({**leave, 'session_id': str(uuid.uuid4()), 'data': {'duration_ms': 9000}})
    collect(_event('page_leave', session, event_id=view, data={'duration_ms': 9000}))
    rows = db.execute('SELECT event_kind,event_data FROM cadu_reports_supertag_events ORDER BY id').fetchall()
    assert [row['event_kind'] for row in rows] == ['page_view', 'page_leave']
    assert rows[1]['event_data'] == {'duration_ms': 1000}


def test_a_broken_flow_costs_neither_the_batch_nor_the_other_flows(db, collect):
    broken, good = _flow(db, 'QUEBRADO'), _flow(db, 'BOM')
    code = 'IwY2xjaw' + 'x' * 300
    answer = collect(_event('page_view', str(uuid.uuid4()), attribution={'click_id': code}))
    assert answer['accepted'] == 1
    assert db.execute('SELECT COUNT(*) AS n FROM cadu_reports_supertag_events').fetchone()['n'] == 1
    mirrored = db.execute('SELECT tag_id::text AS tag,click_id FROM cadu_reports_flow_events').fetchall()
    assert mirrored == [{'tag': good, 'click_id': code}] and broken != good


def test_refused_events_are_counted_by_reason(db, collect):
    session = str(uuid.uuid4())
    collect(_event('nope', session), _event('page_view', session))
    collect(_event('nope', session), _event('nope', session))
    found = db.execute('SELECT reason,total FROM cadu_reports_supertag_rejections').fetchall()
    assert found == [{'reason': 'Tipo de evento inválido.', 'total': 3}]
