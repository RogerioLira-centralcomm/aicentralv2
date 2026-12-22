"""Página 360 over time: the conversion rule of the page, whole weeks and Core Web Vitals per metric."""
import os
import uuid
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from psycopg.rows import dict_row

from aicentralv2.cadu_connect import reports_page_trend as trend
from aicentralv2.cadu_connect import reports_pages as pages

_REAL_CONNECT = psycopg.connect   # the suite blocks real connections; this one only ever opens the test database
NOW = datetime(2026, 12, 21, 23, 0, tzinfo=timezone.utc)     # 20:00 in São Paulo


def action(session, kind, minutes=5, **extra):
    return {'session_id': session, 'first_view': NOW - timedelta(days=1), 'occurred_at': NOW - timedelta(days=1) + timedelta(minutes=minutes),
            'event_kind': kind, 'path': '/cbm', 'site_host': 'escola.com.br', 'channel': None, 'link_host': None, **extra}


def test_a_visit_converts_once_by_the_conversion_panel_rule():
    leads = trend.read_leads([
        action('a', 'whatsapp_click'), action('a', 'form_submit', path='/contato'),
        action('b', 'contact_click', channel='phone', minutes=-10, path='/'),
        action('c', 'form_submit', path='/wp-login.php'), action('d', 'outbound_click', link_host='instagram.com')], '/cbm')
    assert {key: item['type'] for key, item in leads['sessions'].items()} == {'a': 'form', 'b': 'phone'}
    assert {key: kind for key, (_, kind) in leads['after_view'].items()} == {'a': 'whatsapp'} and leads['on_page'] == 1
    assert {item['key']: item['sessions'] for item in leads['types']} == {'form': 1, 'whatsapp': 1, 'phone': 1}
    assert [(item['reason'], item['sessions']) for item in leads['excluded']] == [('login', 1)]


def test_weeks_are_whole_and_short_periods_read_by_day():
    unit, buckets = trend.trend_buckets(30, NOW)
    assert unit == 'week' and len(buckets) == 4 and buckets[-1][1] == NOW and all(end - start == timedelta(days=7) for start, end in buckets)
    unit, buckets = trend.trend_buckets(7, NOW)
    assert unit == 'day' and len(buckets) == 7 and buckets[-1][0].isoformat() == '2026-12-21T00:00:00-03:00' and buckets[-1][1] == NOW


def test_each_visit_falls_in_its_week_and_thin_weeks_have_no_speed():
    unit, buckets = trend.trend_buckets(14 + 7, NOW)
    vitals = [{'path': '/cbm', 'width': 390, 'occurred_at': NOW - timedelta(days=1), 'lcp': 3000, 'inp': None, 'cls': 0.01} for _ in range(12)]
    vitals.append({**vitals[0], 'occurred_at': NOW - timedelta(days=10)})
    body = trend.build_trend(unit, buckets, [{'bucket': 3, 'origin': 'utm:google', 'sessions': 40, 'exits': 30}, {'bucket': 2, 'origin': None, 'sessions': 10, 'exits': 1}],
                             [{'bucket': 3, 'visitors': 35, 'avg_active_ms': 18000}], trend.read_leads([action('a', 'whatsapp_click')], '/cbm'), vitals, '/cbm')
    first, second, last = body['items']
    assert (last['start'], last['end']) == ('2026-12-15', '2026-12-21')
    assert last['sessions'] == 40 and last['conversions'] == 1 and last['conversion_rate'] == 2.5 and last['exit_rate'] == 75.0
    assert first['sessions'] == 0 and first['conversion_rate'] is None and first['avg_active_seconds'] is None
    assert last['lcp'] == {'mobile': 3000.0} and second['lcp'] == {'mobile': None}
    assert body['types'] == [{'key': 'whatsapp', 'label': 'WhatsApp'}] and sum(last['sources'].values()) == 40


def test_each_vital_has_its_own_grade():
    rows = [{'path': '/cbm', 'width': 390, 'lcp': 5000, 'inp': 100 if index < 3 else None, 'cls': 0.05} for index in range(20)]
    mobile = trend.build_vitals(rows, '/cbm')['devices']['mobile']
    assert mobile['grade'] == 'poor' and {key: item['grade'] for key, item in mobile['metrics'].items()} == {'lcp': 'poor', 'inp': None, 'cls': 'good'}
    assert trend.build_vitals([], '/cbm')['devices'] == {}


@pytest.mark.skipif(not os.environ.get('CX_TEST_DATABASE_URL'), reason='needs the test Postgres')
def test_postgres_runs_every_query_of_the_page(monkeypatch):
    site, other = str(uuid.uuid4()), str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    with _REAL_CONNECT(os.environ['CX_TEST_DATABASE_URL'], connect_timeout=3, row_factory=dict_row) as db:
        db.execute('''CREATE TEMP TABLE cadu_reports_supertag_sites (id uuid, allowed_host text, client_id bigint, revoked_at timestamptz);
            CREATE TEMP TABLE cadu_reports_supertag_sessions (site_id uuid, session_id uuid, last_seen_at timestamptz);
            CREATE TEMP TABLE cadu_reports_supertag_events (id bigserial, site_id uuid, session_id uuid, visitor_id uuid, event_kind text, page_path text,
                referrer_host text, attribution jsonb DEFAULT '{}', event_data jsonb DEFAULT '{}', viewport_width smallint, occurred_at timestamptz,
                expires_at timestamptz DEFAULT NOW()+INTERVAL '90 days')''')
        db.execute("INSERT INTO cadu_reports_supertag_sites VALUES (%s,'escola.com.br',1,NULL)", (site,))

        def event(session, kind, path, at, data='{}'):
            db.execute('''INSERT INTO cadu_reports_supertag_events (site_id,session_id,visitor_id,event_kind,page_path,event_data,viewport_width,occurred_at)
                VALUES (%s,%s,%s,%s,%s,%s,390,%s)''', (site, session, session, kind, path, data, at))
        converted = str(uuid.uuid4())
        for session, days in ((converted, 2), (other, 9)):
            at = now - timedelta(days=days)
            event(session, 'page_view', '/cbm/', at)
            event(session, 'page_leave', '/cbm', at + timedelta(minutes=1), '{"duration_ms":18000,"lcp":2100,"cls":0.02}')
            db.execute('INSERT INTO cadu_reports_supertag_sessions VALUES (%s,%s,%s)', (site, session, at))
        event(converted, 'contact_click', '/cbm', now - timedelta(days=2) + timedelta(seconds=30), '{"channel":"phone"}')
        monkeypatch.setattr(pages, '_rows', lambda sql, params=(): db.execute(sql, params).fetchall())
        since = now - timedelta(days=30)
        metrics, _, leads = pages.page_window(site, '/cbm', since, now)
        assert metrics['sessions'] == 2 and metrics['session_conversion_rate'] == 50.0 and metrics['conversions_on_page'] == 1
        assert pages.window_metrics(site, '/cbm', since, now)[0]['session_conversion_rate'] == 0      # the alerts' reading is unchanged
        assert pages.page_window(site, '/nada', since, now)[0]['sessions'] == 0                       # no lead: an empty list still runs
        unit, buckets = trend.trend_buckets(30, now)
        params = {'site': site, 'path': '/cbm', 'since': buckets[0][0], 'until': now, 'starts': [start for start, _ in buckets]}
        body = trend.build_trend(unit, buckets, pages._rows(trend.TREND_VISITS_SQL, params), pages._rows(trend.TREND_EVENTS_SQL, params), leads,
                                 pages._rows(trend.PAGE_VITALS_SQL, params), '/cbm')
        assert [item['sessions'] for item in body['items']] == [0, 0, 1, 1] and [item['conversions'] for item in body['items']] == [0, 0, 0, 1]
        assert body['items'][-1]['visitors'] == 1 and body['items'][-1]['avg_active_seconds'] == 18.0 and body['items'][-1]['exit_rate'] == 100.0
        sql = pages._CONVERSION_MAP_SQL.replace('{crm}', pages._NO_CRM_COLUMNS)
        rows = pages._rows(sql, {**params, 'client': 1, **trend.lead_params(leads)})
        assert sorted((row['kind'], row['converted']) for row in rows) == [('exit', False), ('phone', True)]      # a call is a step, not an exit
