"""Remarketing is read from the ad's link by one rule, in the live view, the conversions panel and the contacts list."""
import json
import os
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from aicentralv2.cadu_connect.reports_conversion_panel import conversion_panel
from aicentralv2.cadu_connect.reports_remarketing import is_remarketing, remarketing_sql
from aicentralv2.cadu_connect.reports_site_live import summarize

_REAL_CONNECT = psycopg.connect   # the suite blocks real connections; this one only ever opens the test database
NOW = datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc)
CASES = [
    (('meta', 'cpc', 'CBM | Remarketing 30d'), True), (('meta', 'cpc', 'matriculas_RMKT_2027'), True),
    (('google', 'cpc', 'remarketing-matriculas'), True), (('retargeting', 'remarketing', 'volta-as-aulas'), True),
    (('google', 'cpc', 'rmk30'), True), (('google', 'cpc', 'busca_bh'), False), (('meta', 'cpc', 'farmkt'), False),
    ((None, None, None), False),
    (('meta', 'cpc', 'CBM | Prospecção | excluir RMKT'), False), (('meta', 'cpc', 'prospeccao-sem-remarketing'), False),
    (('meta', 'cpc', 'NÃO remarketing'), False), (('meta', 'cpc', 'Excl. Retargeting 30d'), False),
    (('meta', 'cpc', 'excluir compradores | RMKT 30d'), True), (('meta', 'remarketing', 'sem remarketing'), True),
    (('google', 'sem', 'remarketing-matriculas'), True), (('meta', 'cpc', 'pague-menos-remarketing-30d'), True),
    (('google', 'sem', 'busca_bh'), False),
]


@pytest.mark.parametrize('link,expected', CASES)
def test_the_link_names_remarketing(link, expected):
    assert is_remarketing(*link) is expected


@pytest.mark.skipif(not os.environ.get('CX_TEST_DATABASE_URL'), reason='needs the test Postgres')
def test_postgres_reads_the_same_rule():
    with _REAL_CONNECT(os.environ['CX_TEST_DATABASE_URL'], connect_timeout=3) as connection:
        for (source, medium, campaign), expected in CASES:
            link = {key: value for key, value in (('utm_source', source), ('utm_medium', medium), ('utm_campaign', campaign)) if value}
            assert connection.execute(f'SELECT {remarketing_sql()} FROM (SELECT %s::jsonb AS attribution) x', (json.dumps(link),)).fetchone()[0] is expected


def test_a_live_visit_is_marked_by_the_link_it_arrived_with():
    def event(session, **extra):
        return {'id': 1, 'event_kind': 'page_view', 'page_path': '/cbm', 'occurred_at': NOW - timedelta(seconds=20), 'session_id': session,
                'visitor_id': session, 'utm_source': 'meta', 'utm_campaign': None, 'click_id': None, 'referrer_host': None, **extra}
    people, _ = summarize({'a': [event('a', utm_medium='remarketing')], 'b': [event('b', utm_campaign='prospeccao')]}, 'escola.com.br', NOW)
    assert {person['session_id']: person['remarketing'] for person in people} == {'a': True, 'b': False}


def test_the_panel_counts_remarketing_apart_without_changing_the_totals():
    sessions = [{'origin': 'meta', 'campaign': 'rmkt_cbm', 'landing': '/cbm', 'remarketing': True, 'sessions': 50},
                {'origin': 'meta', 'campaign': 'prospeccao', 'landing': '/cbm', 'remarketing': False, 'sessions': 150}]
    action = {'site_id': 'x', 'event_kind': 'whatsapp_click', 'path': '/cbm', 'occurred_at': NOW, 'site_host': 'escola.com.br', 'origin': 'meta', 'landing': '/cbm'}
    panel = conversion_panel(sessions, [{**action, 'session_id': '1', 'campaign': 'rmkt_cbm', 'remarketing': True},
                                        {**action, 'session_id': '1', 'campaign': 'rmkt_cbm', 'remarketing': True},
                                        {**action, 'session_id': '2', 'campaign': 'prospeccao', 'remarketing': False}])
    assert panel['totals']['conversions'] == 2 and panel['totals']['sessions'] == 200
    assert panel['remarketing'] == {'sessions': 50, 'conversions': 1, 'rate': 2.0, 'share': 50.0}
    assert panel['origins'][0]['remarketing'] == {'sessions': 50, 'conversions': 1}
    assert {item['campaign']: item['remarketing'] for item in panel['origins'][0]['campaigns']} == {
        'rmkt_cbm': {'sessions': 50, 'conversions': 1}, 'prospeccao': {'sessions': 0, 'conversions': 0}}


def test_a_campaign_with_only_some_remarketing_visits_shows_its_part():
    row = {'origin': 'meta', 'campaign': 'volta-as-aulas', 'landing': '/cbm'}
    panel = conversion_panel([{**row, 'remarketing': False, 'sessions': 900}, {**row, 'remarketing': True, 'sessions': 40}], [])
    campaign = panel['origins'][0]['campaigns'][0]
    assert campaign['sessions'] == 940 and campaign['remarketing'] == {'sessions': 40, 'conversions': 0}
