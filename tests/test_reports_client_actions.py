"""The client's conversions read whole (no row limit) and the contents table that follows the same rule."""
import os
import uuid
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from psycopg.rows import dict_row

from aicentralv2.cadu_connect import reports_conversion_panel as panel
from aicentralv2.cadu_connect import reports_journey as journey

_REAL_CONNECT = psycopg.connect   # the suite blocks real connections; this one only ever opens the test database


def test_no_row_limit_can_cut_the_previous_period():
    assert 'LIMIT' not in panel._CLIENT_ACTIONS_SQL


@pytest.mark.skipif(not os.environ.get('CX_TEST_DATABASE_URL'), reason='needs the test Postgres')
def test_postgres_reads_each_action_once_a_day_and_contents_follow_the_panel_rule():
    site, called, signed, looked = (str(uuid.uuid4()) for _ in range(4))
    now = datetime.now(timezone.utc)
    noon = (now - timedelta(days=3)).replace(hour=15, minute=0, second=0, microsecond=0)
    with _REAL_CONNECT(os.environ['CX_TEST_DATABASE_URL'], connect_timeout=3, row_factory=dict_row) as db:
        db.execute('''CREATE TEMP TABLE cadu_reports_supertag_sites (id uuid, allowed_host text, client_id bigint, customer_id bigint, revoked_at timestamptz);
            CREATE TEMP TABLE cadu_reports_supertag_events (id bigserial, site_id uuid, session_id uuid, visitor_id uuid, event_kind text, page_path text,
                event_data jsonb DEFAULT '{}', occurred_at timestamptz, expires_at timestamptz DEFAULT NOW()+INTERVAL '90 days')''')
        db.execute("INSERT INTO cadu_reports_supertag_sites VALUES (%s,'escola.com.br',1,5,NULL)", (site,))

        def event(session, kind, at, data='{}', path='/cursos/medio/'):
            db.execute('''INSERT INTO cadu_reports_supertag_events (site_id,session_id,visitor_id,event_kind,page_path,event_data,occurred_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s)''', (site, session, session, kind, path, data, at))
        for session in (called, signed, looked):
            event(session, 'page_view', noon)
        for minute in (2, 1, 3):
            event(called, 'contact_click', noon + timedelta(minutes=minute), '{"channel":"phone"}')
        event(called, 'contact_click', noon + timedelta(days=1), '{"channel":"phone"}')
        event(signed, 'outbound_click', noon, '{"link_host":"www.Inscricao.escola.com.br"}')
        event(looked, 'outbound_click', noon, '{"link_host":"instagram.com"}')

        read = lambda sql, params: db.execute(sql, params).fetchall()
        since = now - timedelta(days=30)
        rows = panel.client_actions(read, 1, since, now, customer=5, site=site)
        assert sorted((str(row['session_id']) == called, row['occurred_at']) for row in rows) == [
            (False, noon), (True, noon + timedelta(minutes=1)), (True, noon + timedelta(days=1))]
        assert panel.client_actions(read, 1, since, now, customer=6) == []
        found = panel.conversions_by_site(rows)[site]
        assert found['conversions'] == 2 and found['session_ids'] == sorted([called, signed])
        scope = {'client': 1, 'since': since, 'until': now, 'site': site, 'customer': 5}
        sections = read(journey._one_site(journey._CONTENT_SQL, site, 5), {**scope, 'leads': found['session_ids']})
        assert [(row['section'], row['sessions'], row['converted_sessions']) for row in sections] == [('/cursos', 3, 2)]
        assert read(journey._one_site(journey._CONTENT_SQL, site, 5), {**scope, 'leads': []})[0]['converted_sessions'] == 0
