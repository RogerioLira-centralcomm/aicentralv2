"""Previsão against a real PostgreSQL: migrations, daily summary, start/follow/charge and the public link.

Runs in a throwaway schema. Skipped unless CX_TEST_DATABASE_URL points to a database made for tests.
"""
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import psycopg
import pytest
from flask import Blueprint, Flask
from psycopg.rows import dict_row
from werkzeug.exceptions import Conflict, Forbidden

from aicentralv2.cadu_connect import reports_forecast as forecast
from aicentralv2.cadu_connect import reports_forecast_ai as ai
from aicentralv2.cadu_connect import reports_forecast_data as data

ROOT = Path(__file__).resolve().parents[1]
SITE, CLIENT = str(uuid.uuid4()), 7
READING = {'summary': 'Texto.', 'traffic': '', 'chatgpt': '', 'first_step': 'Comece.'}
_REAL_CONNECT = psycopg.connect      # the suite blocks psycopg.connect; this one was captured at import


@pytest.fixture
def db():
    url = os.getenv('CX_TEST_DATABASE_URL')
    if not url:
        pytest.skip('CX_TEST_DATABASE_URL não definida')
    conn = _REAL_CONNECT(url, row_factory=dict_row, autocommit=True)
    schema = f'forecast_test_{uuid.uuid4().hex[:8]}'
    cur = conn.cursor()
    cur.execute(f'CREATE SCHEMA {schema}')
    cur.execute(f'SET search_path TO {schema}')
    for name in ('add_reports_supertag_v1.sql', 'add_reports_supertag_enhanced_events.sql', *['create_reports_supertag_daily.sql', 'create_reports_forecasts.sql'] * 2):
        cur.execute((ROOT / 'migrations' / name).read_text())
    cur.execute("INSERT INTO cadu_reports_supertag_sites (id,organization_id,client_id,public_id,label,allowed_host,created_by) VALUES (%s,1,%s,'p','Loja','loja.com',1)", (SITE, CLIENT))

    def rows(sql, params=()):
        # The tables live in the test's schema, not in public.
        cur.execute(sql.replace("'public.", f"'{schema}."), params)
        return list(cur.fetchall()) if cur.description else []
    rows.cursor = cur
    yield rows
    cur.execute(f'DROP SCHEMA {schema} CASCADE')
    conn.close()


def fill(db, days=40, per_day=12, converting=4):
    """`per_day` visits a day until yesterday, spread over the day, `converting` of them clicking WhatsApp."""
    yesterday, events = data.today() - timedelta(days=1), []
    for at in range(days):
        for index in range(per_day):
            when = data.midnight(yesterday - timedelta(days=at)) + timedelta(hours=8 + index)
            session, source = uuid.uuid4(), 'google' if index % 2 else 'chatgpt.com'
            for kind, shift in (('page_view', 0), ('scroll_depth', 5), *((('whatsapp_click', 9),) if index < converting else ())):
                events.append((SITE, CLIENT, uuid.uuid4(), session, kind, '/contato', '{"utm_source": "%s", "utm_medium": "cpc"}' % source, 390,
                               when + timedelta(seconds=shift), datetime.now(timezone.utc) + timedelta(days=30)))
    db.cursor.executemany('''INSERT INTO cadu_reports_supertag_events (site_id,organization_id,client_id,event_id,session_id,event_kind,page_path,attribution,
        viewport_width,occurred_at,expires_at) VALUES (%s,1,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s)''', events)


@pytest.fixture
def api(db):
    app = Flask(__name__, template_folder=str(ROOT / 'aicentralv2/templates'), static_folder=str(ROOT / 'aicentralv2/static'))
    app.secret_key = 't'
    bp = Blueprint('connect', __name__, url_prefix='/connect')
    who = {'client_id': CLIENT, 'role': 'admin', 'user_id': 3, 'access_scope': 'all'}
    paid, balance = [], [100000]

    def write(result, actor, forecast_id, call=None):
        paid.append(actor.client_id)
        if api_state.get('fail'):
            raise ai.ReadingError('sem texto')
        return READING, {'tokens': 5}

    def authorize(actor, estimate=1):
        if balance[0] < estimate:
            raise Conflict('Saldo insuficiente')
    api_state = {'who': who, 'paid': paid, 'balance': balance}
    with mock.patch.object(forecast, '_rows', db), mock.patch.object(forecast, 'get_db'), mock.patch.object(forecast, 'login_required_api', lambda f: f), \
         mock.patch.object(forecast, '_write_guard', lambda selected: (_ for _ in ()).throw(Forbidden()) if selected['role'] == 'viewer' else None), \
         mock.patch.object(forecast, '_selection', lambda: who), mock.patch.object(ai, 'write', write), \
         mock.patch.object(forecast.reports_ai, '_authorize', authorize), \
         mock.patch.object(forecast, '_background', lambda target, *args: api_state.get('hold') or target(app, *args)):
        forecast.register(bp)
        app.register_blueprint(bp)
        client = app.test_client()
        client.state = api_state
        yield client


BASE = '/connect/api/v2/reports/forecast'


def test_an_analysis_runs_once_a_day_and_charges_once(api, db):
    fill(db)
    started = api.post(BASE, json={'site_id': SITE})
    assert started.status_code == 202 and started.json['started']
    body = api.get(f"{BASE}/{started.json['forecast']['id']}").json['forecast']
    assert body['status'] == 'ready' and body['step'] == 'done' and body['reading'] == READING
    assert body['result']['now']['visits'] == 28 * 12 and body['result']['now']['conversions'] == 28 * 4
    again = api.post(BASE, json={'site_id': SITE})
    assert again.status_code == 200 and not again.json['started'] and again.json['forecast']['id'] == body['id']
    assert api.state['paid'] == [CLIENT]
    home = api.get(f'{BASE}?site_id={SITE}').json
    assert home['up_to_date'] and home['latest']['id'] == body['id'] and home['estimate'] > 0


def test_too_little_data_fails_without_charging_and_can_be_tried_again(api, db):
    fill(db, days=5)
    first = api.post(BASE, json={'site_id': SITE}).json['forecast']['id']
    row = api.get(f'{BASE}/{first}').json['forecast']
    assert row['status'] == 'failed' and '28 dias medidos' in row['error'] and api.state['paid'] == []
    assert api.post(BASE, json={'site_id': SITE}).json['started']


def test_no_balance_viewer_or_guest_never_starts(api, db):
    api.state['balance'][0] = 10
    assert api.post(BASE, json={'site_id': SITE}).status_code == 409
    api.state['balance'][0] = 100000
    api.state['who']['role'] = 'viewer'
    assert api.post(BASE, json={'site_id': SITE}).status_code == 403
    api.state['who'].update(role='member', access_scope='shared')
    assert api.post(BASE, json={'site_id': SITE}).status_code == 403
    assert db('SELECT COUNT(*) AS n FROM cadu_reports_forecasts')[0]['n'] == 0


def test_when_the_text_fails_the_numbers_stay_and_only_the_text_is_redone(api, db):
    fill(db)
    api.state['fail'] = True
    key = api.post(BASE, json={'site_id': SITE}).json['forecast']['id']
    row = api.get(f'{BASE}/{key}').json['forecast']
    assert row['status'] == 'ready' and row['result'] and row['reading'] is None and row['reading_error'] == 'sem texto'
    api.state['fail'] = False
    assert api.post(f'{BASE}/{key}/reading').status_code == 202
    assert api.get(f'{BASE}/{key}').json['forecast']['reading'] == READING
    assert api.post(f'{BASE}/{key}/reading').status_code == 409 and len(api.state['paid']) == 2


def test_a_run_whose_worker_died_is_closed(api, db):
    api.state['hold'] = True
    key = api.post(BASE, json={'site_id': SITE}).json['forecast']['id']
    assert api.get(f'{BASE}/{key}').json['forecast']['status'] == 'running'
    db("UPDATE cadu_reports_forecasts SET heartbeat_at=NOW()-INTERVAL '11 minutes'")
    row = api.get(f'{BASE}/{key}').json['forecast']
    assert row['status'] == 'failed' and 'interrompida' in row['error']


def test_another_client_sees_nothing(api, db):
    fill(db)
    key = api.post(BASE, json={'site_id': SITE}).json['forecast']['id']
    api.state['who']['client_id'] = 8
    for call in (api.get(f'{BASE}/{key}'), api.get(f'{BASE}?site_id={SITE}'), api.post(BASE, json={'site_id': SITE}), api.post(f'{BASE}/{key}/share', json={}),
                 api.get(f'{BASE}/{key}/share'), api.delete(f'{BASE}/{key}/share'), api.post(f'{BASE}/{key}/reading')):
        assert call.status_code == 404


def test_public_link_opens_the_frozen_report_until_it_is_turned_off(api, db):
    fill(db)
    key = api.post(BASE, json={'site_id': SITE}).json['forecast']['id']
    assert api.get(f'{BASE}/{key}/share').json == {'ready': True, 'share': None}
    assert api.post(f'{BASE}/{key}/share', json={'days': 5}).status_code == 400
    path = api.post(f'{BASE}/{key}/share', json={'days': 30}).json['share']['url'].split('localhost')[1]
    page = api.get(path)
    assert page.status_code == 200 and page.headers['X-Robots-Tag'] == 'noindex, nofollow' and "script-src 'self'" in page.headers['Content-Security-Policy']
    body = api.get(path + '/data').json
    assert set(body) == {'result', 'reading', 'created_at', 'expires_at'} and SITE not in str(body)
    newer = api.post(f'{BASE}/{key}/share', json={'days': 7}).json['share']['url'].split('localhost')[1]
    assert api.get(path).status_code == 404 and api.get(newer).status_code == 200
    api.delete(f'{BASE}/{key}/share')
    assert api.get(newer + '/data').status_code == 404


def test_the_link_of_an_older_report_is_shown_and_can_be_turned_off(api, db):
    fill(db)
    old = api.post(BASE, json={'site_id': SITE}).json['forecast']['id']
    path = api.post(f'{BASE}/{old}/share', json={'days': 90}).json['share']['url'].split('localhost')[1]
    db("UPDATE cadu_reports_forecasts SET data_day=data_day-1")
    new = api.post(BASE, json={'site_id': SITE}).json['forecast']['id']
    assert new != old and api.get(f'{BASE}/{new}/share').json['share']['url'].endswith(path)
    api.delete(f'{BASE}/{new}/share')
    assert api.get(path).status_code == 404


def test_the_report_never_looks_idle_before_its_text(api, db):
    fill(db)
    seen, save = [], forecast._save
    with mock.patch.object(forecast, '_save', lambda key, **fields: (save(key, **fields), seen.append(db('SELECT status,step FROM cadu_reports_forecasts')[0]))):
        api.post(BASE, json={'site_id': SITE})
    assert [(row['status'], row['step']) for row in seen] == [('running', 'compute'), ('ready', 'write'), ('ready', 'write'), ('ready', 'done')]


def test_daily_summary_matches_the_events_and_is_written_once(db, monkeypatch):
    fill(db, days=20)
    db('DELETE FROM cadu_reports_supertag_events WHERE (occurred_at AT TIME ZONE \'America/Sao_Paulo\')::date=%s', (data.today() - timedelta(days=6),))
    commits = []
    monkeypatch.setattr(data, 'closed_day', lambda: data.today() - timedelta(days=1))      # whatever the hour the test runs
    assert data.roll_up_all(db, lambda: commits.append(1), lambda: None) == 20 and commits == [1]
    total = db('SELECT SUM(visits) AS visits,SUM(conversions) AS conversions FROM cadu_reports_supertag_daily')[0]
    assert (total['visits'], total['conversions']) == (19 * 12, 19 * 4)
    assert [row['day'] for row in db('SELECT day FROM cadu_reports_supertag_daily_status WHERE missing')] == [data.today() - timedelta(days=6)]
    assert data.roll_up_all(db, lambda: None, lambda: None) == 0
    columns = {row['column_name'] for row in db("SELECT column_name FROM information_schema.columns WHERE table_name='cadu_reports_supertag_daily'")}
    assert columns == {'site_id', 'client_id', 'day', 'origin', 'device', 'landing', 'visits', 'conversions'}


def test_one_site_that_fails_does_not_stop_the_summary(db):
    undone, said = [], []
    with mock.patch.object(data, 'roll_up_site', side_effect=RuntimeError('x')):
        assert data.roll_up_all(db, lambda: None, lambda: undone.append(1), said.append) == 0
    assert undone == [1] and 'x' in said[0]
