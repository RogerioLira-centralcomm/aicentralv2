"""Comportamento do site → Visão geral: one reading per period, and the collection failures the client does not see."""
import uuid
from datetime import date, datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

import pytest
from flask import Blueprint, Flask

from aicentralv2.cadu_connect import reports_journey as journey, reports_journey_overview as overview

SITE = str(uuid.uuid4())
ZONE = ZoneInfo('America/Sao_Paulo')
END = date.today() - timedelta(days=1)
PERIOD = f'start_date={(END - timedelta(days=6)).isoformat()}&end_date={END.isoformat()}'


def row(block, sessions, **values):
    return {'block': block, 'local_day': None, 'origin': None, 'device': None, 'path': None, 'depth': None, 'came_back': None, 'local_hour': None,
            'sessions': sessions, 'views': sessions * 2, 'converted_sessions': sessions // 10, 'lost': sessions // 2, 'visitors': None, **values}


@pytest.fixture
def client():
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY='test')
    bp = Blueprint('test_overview', __name__, url_prefix='/connect')
    journey.register(bp)
    app.register_blueprint(bp)
    client = app.test_client()
    with client.session_transaction() as session:
        session['user_id'] = 1
    return client


def ask(client, query, sessions=(100, 50), measured_days=90):
    seen = []

    def fake_rows(sql, params=()):
        seen.append((sql, params))
        count = sessions[len(seen) - 1]
        day = params['since'].date()
        return [row('total', count, visitors=count - 10, measured_since=datetime.now(ZONE) - timedelta(days=measured_days)), row('day', count, local_day=day), row('origin', count, origin='direct'),
                row('device', count - 5, device='mobile'), row('device', 5, device='desktop'), row('entry', count - 5, path='/b'), row('entry', 5, path='/a'),
                row('depth', count, depth=1), row('came_back', count - 20, came_back=False), row('came_back', 20, came_back=True),
                row('hour', count, local_day=day, local_hour=9)]

    with mock.patch.object(overview, '_rows', fake_rows), mock.patch.object(overview, '_lead_params', return_value={'leads': ['v1', 'v1', 'v2']}), \
         mock.patch.object(overview, '_customer_scope', return_value=5), \
         mock.patch.object(overview, '_selection', return_value={'client_id': 174, 'role': 'admin', 'user_id': 1}):
        return client.get(f'/connect/api/v2/reports/journey/overview?{query}'), seen


def test_one_reading_per_period_answers_the_whole_screen(client):
    response, seen = ask(client, f'site_id={SITE}&{PERIOD}')
    body = response.get_json()
    assert response.status_code == 200 and len(seen) == 2
    for sql, params in seen:
        assert '{site}' not in sql and 'AND e.site_id=%(site)s::uuid' in sql and 'AND s.customer_id=%(customer)s' in sql
        assert params['client'] == 174 and params['site'] == SITE and params['customer'] == 5
    assert body['totals'] == {'visitors': 90, 'sessions': 100, 'views': 200, 'conversions': 2, 'returning_sessions': 20,
                              'conversion_rate': 2.0, 'returning_rate': 20.0, 'views_per_session': 2.0}
    assert body['changes']['sessions'] == 100.0 and body['changes']['conversions'] == 0.0
    assert len(body['daily']) == len(body['previous_daily']) == 7 and body['daily'][0]['sessions'] == 100 and body['daily'][1]['sessions'] == 0
    assert [item['origin'] for item in body['origins']] == ['direct'] and body['origins'][0]['sessions_change'] == 100.0
    assert [item['label'] for item in body['devices']] == ['Celular', 'Computador'] and body['devices'][1]['conversion_rate'] is None   # small base
    assert [item['path'] for item in body['entries']] == ['/b', '/a'] and body['entries'][1]['lost_rate'] is None
    assert [item['share'] for item in body['visitors']] == [80.0, 20.0]


def test_needs_a_site_and_does_not_compare_small_periods(client):
    assert ask(client, PERIOD)[0].status_code == 400
    assert ask(client, f'site_id=nope&{PERIOD}')[0].status_code == 400
    assert ask(client, f'site_id={SITE}&{PERIOD}', sessions=(100, 25))[0].get_json()['changes'] is None


def test_returning_visits_are_compared_only_with_enough_history(client):
    known = ask(client, f'site_id={SITE}&{PERIOD}')[0].get_json()['changes']
    recent = ask(client, f'site_id={SITE}&{PERIOD}', measured_days=20)[0].get_json()
    assert known['returning_sessions'] == 0.0
    assert 'returning_sessions' not in recent['changes'] and recent['changes']['sessions'] == 100.0
    assert recent['totals']['returning_sessions'] == 20


def test_hours_show_the_usual_day_and_not_one_burst():
    since, until = datetime(2026, 11, 2, tzinfo=ZONE), datetime(2026, 11, 30, tzinfo=ZONE)      # four whole weeks, from a Monday
    rows = [{'local_day': date(2026, 11, day), 'local_hour': 14, 'sessions': count} for day, count in ((5, 900), (12, 10), (19, 12), (26, 11), (6, 80))]
    hours = {(item['weekday'], item['hour']): item['sessions'] for item in overview._hours(rows, since, until, date(2026, 12, 1))}
    assert hours[(4, 14)] == 11.5                       # not (900+10+12+11)/4
    assert hours[(5, 14)] == 0                          # a single Friday out of four is not a habit
    assert len(hours) == 7 * 24
    # The days the service was down are not days without visits.
    down = overview._hours(rows, since, until, date(2026, 12, 1), ['2026-11-12', '2026-11-19'])
    assert {(item['weekday'], item['hour']): item['sessions'] for item in down}[(4, 14)] == 455.5
    today_only = overview._hours([{'local_day': date(2026, 11, 2), 'local_hour': 9, 'sessions': 3}], since, since + timedelta(days=1), date(2026, 11, 2))
    assert len(today_only) == 24 and today_only[9]['sessions'] == 3


def test_a_failure_of_every_site_is_not_announced_and_one_of_this_site_is():
    since, until, today = datetime(2026, 11, 1, tzinfo=ZONE), datetime(2026, 11, 11, tzinfo=ZONE), date(2026, 11, 11)
    others = [{'day': date(2026, 11, day), 'sessions': 5 if day == 4 else 300} for day in range(1, 11)]
    with mock.patch.object(journey, '_rows', return_value=others) as rows:
        assert journey.site_only_gaps(['2026-11-04', '2026-11-07'], SITE, since, until, today) == ['2026-11-07']
        assert rows.call_args.args[1]['site'] == SITE
        rows.reset_mock()
        assert journey.site_only_gaps([], SITE, since, until, today) == [] and not rows.called       # nothing to check: no query
        # In the chart, the day of the service is blank and the others keep their zeros.
        assert journey.service_gaps(['2026-11-04', '2026-11-07'], SITE, since, until, today) == ['2026-11-04']
    days = overview._daily([], since, since + timedelta(days=4), ['2026-11-04'])
    assert [item['sessions'] for item in days] == [0, 0, 0, None]
    with mock.patch.object(journey, '_rows', return_value=[]):      # no other site to compare with
        assert journey.site_only_gaps(['2026-11-04'], SITE, since, until, today) == ['2026-11-04']
