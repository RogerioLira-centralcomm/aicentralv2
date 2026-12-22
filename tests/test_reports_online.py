"""Visão geral → online agora: people now and along the last 6 hours, by the person/robot rule of Ao vivo."""
from datetime import datetime, timedelta, timezone
from unittest import mock

import pytest
from flask import Blueprint, Flask

from aicentralv2.cadu_connect import reports_online as online
from aicentralv2.cadu_connect import reports_overview

NOW = datetime(2026, 12, 22, 13, 40, tzinfo=timezone.utc)


def row(session, seconds_ago, **extra):
    at = NOW - timedelta(seconds=seconds_ago)
    return {'site_id': 's', 'session_id': session, 'slot': max(0, seconds_ago // online.SLOT_SECONDS), 'first_at': at, 'last_at': at,
            'bot': False, 'internal': False, 'human': True, 'pages': ['/'], **extra}


def test_empty_site_still_has_the_whole_line():
    out = online.summarize([], NOW)
    assert (out['online'], out['people'], out['peak'], len(out['points'])) == (0, 0, 0, 72)
    assert out['points'][-1]['at'] == NOW.isoformat()


def test_online_is_the_last_90_seconds_and_the_line_keeps_who_left():
    out = online.summarize([row('a', 30), row('a', 400), row('b', 90), row('c', 91), row('d', 5 * 3600)], NOW)
    assert out['online'] == 2 and out['people'] == 4
    assert out['points'][-1]['people'] == 3 and out['points'][-2]['people'] == 1 and out['peak'] == 3


def test_robots_and_the_team_never_count_even_when_the_mark_is_in_another_slot():
    rows = [row('bot', 10), row('bot', 900, bot=True), row('adm', 10, internal=True),
            row('mute', 10, human=False, pages=['/a', '/b']), row('mute', 400, human=False, pages=['/c'])]
    assert online.summarize(rows, NOW)['people'] == 0
    assert online.summarize([row('silent', 60, human=False, pages=['/a'])], NOW)['online'] == 1


def test_session_older_than_the_window_only_helps_to_judge():
    out = online.summarize([row('old', 7 * 3600)], NOW)
    assert out['people'] == 0 and out['peak'] == 0


@pytest.mark.parametrize('query,expected,absent', [('', 's.client_id', 's.customer_id='), ('?customer_id=5', 's.customer_id=%(customer)s', 's.id=%(site)s')])
def test_route_is_limited_to_the_client(query, expected, absent):
    app = Flask(__name__)
    app.secret_key = 'test'
    bp = Blueprint('connect', __name__, url_prefix='/connect')
    reports_overview.register(bp)
    app.register_blueprint(bp)
    client = app.test_client()
    with client.session_transaction() as session:
        session['user_id'] = 42
    calls = []

    def rows(sql, params=()):
        calls.append((sql, params))
        return [{'ready': True}] if 'to_regclass' in sql else []

    with mock.patch.object(online, '_rows', rows), mock.patch.object(online, '_selection', lambda: {'client_id': 7}), \
            mock.patch.object(online, '_customer_scope', lambda selected: 5 if query else None), \
            mock.patch.object(online, 'site_param', lambda selected: None):
        body = client.get('/connect/api/v2/reports/overview/online' + query).get_json()
    sql, params = calls[-1]
    assert expected in sql and absent not in sql and params['client'] == 7
    assert body['hours'] == 6 and len(body['points']) == 72
