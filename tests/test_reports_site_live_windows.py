"""Ao vivo windows: minutes, the last day, yesterday (São Paulo calendar day), week and month."""
from datetime import datetime, timedelta, timezone

import pytest

from aicentralv2.cadu_connect.reports_site_live import LONG_WINDOWS, window_bounds


NOW = datetime(2026, 12, 18, 15, 0, tzinfo=timezone.utc)   # 12:00 in São Paulo


def test_minute_window_reaches_a_little_past_now():
    start, end, label, minutes = window_bounds('60', NOW)
    assert (start, minutes, label) == (NOW - timedelta(minutes=60), 60, '60 min')
    assert end > NOW


def test_yesterday_is_the_whole_previous_day_in_sao_paulo():
    start, end, label, minutes = window_bounds('yesterday', NOW)
    assert label == 'Ontem' and minutes == 1440
    assert start == datetime(2026, 12, 17, 3, 0, tzinfo=timezone.utc)
    assert end == datetime(2026, 12, 18, 3, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize('key,days', [('1d', 1), ('7d', 7), ('30d', 30)])
def test_long_windows_end_now(key, days):
    start, end, _, minutes = window_bounds(key, NOW)
    assert (start, end, minutes) == (NOW - timedelta(days=days), NOW, days * 1440)
    assert key in LONG_WINDOWS


def test_unknown_window_is_refused():
    with pytest.raises((KeyError, ValueError)):
        window_bounds('2h', NOW)


def test_six_hours_and_today():
    start, end, label, minutes = window_bounds('6h', NOW)
    assert (start, end, minutes) == (NOW - timedelta(hours=6), NOW, 360)
    start, end, label, minutes = window_bounds('today', NOW)
    assert (start, end, label) == (datetime(2026, 12, 18, 3, 0, tzinfo=timezone.utc), NOW, 'Hoje')
    assert minutes == 720   # 00:00 to 12:00 in São Paulo


def census_row(session, visitor, minutes_ago=600, **over):
    return {'session_id': session, 'visitor_id': visitor, 'started_at': NOW - timedelta(minutes=minutes_ago), 'last_at': NOW - timedelta(minutes=minutes_ago - 1), 'bot': False, 'human': True,
            'pages': 1, 'internal': False, 'utm_source': None, 'utm_medium': None, 'utm_campaign': None, 'click_id': None, 'referrer_host': None, **over}


def test_window_totals_count_every_visit_by_the_rules_of_the_list():
    from aicentralv2.cadu_connect.reports_site_live import count_window
    sessions = [census_row('s1', 'v1'), census_row('s2', 'v1', 60), census_row('s3', 'v3', utm_campaign='remarketing-matriculas'),
                census_row('bot', 'v4', bot=True), census_row('silent', 'v5', human=False, pages=3), census_row('team', 'v6', internal=True)]
    action = lambda session, kind, path='/', **over: {'session_id': session, 'event_kind': kind, 'page_path': path, 'channel': None, 'link_host': None, 'at': NOW, **over}
    actions = [action('s1', 'whatsapp_click'), action('s1', 'form_submit', '/contato'), action('s2', 'form_submit', '/login'),
               action('s3', 'outbound_click', link_host='instagram.com'), action('bot', 'form_submit', '/contato')]
    first = {'v1': ('s1', NOW - timedelta(minutes=600)), 'v3': ('s3', NOW - timedelta(minutes=600))}
    counted = count_window(sessions, actions, first, 'escola.com.br', NOW)
    assert {key: counted[key] for key in ('sessions', 'people', 'robots', 'returning', 'converted', 'remarketing')} == {
        'sessions': 6, 'people': 3, 'robots': 2, 'returning': 1, 'converted': ['s1'], 'remarketing': 1}
    assert counted['people_ids'] == ['s2', 's3', 's1'] and sorted(counted['robot_ids']) == ['bot', 'silent'], 'mais recentes primeiro, robôs à parte'


def test_the_funnel_of_the_window_groups_equal_visits_and_keeps_where_each_one_ended():
    from aicentralv2.cadu_connect.reports_site_live import count_window
    view = lambda session, path, first, last=None, engaged=False: {'session_id': session, 'page_path': path, 'engaged': engaged,
        'first_at': NOW + timedelta(seconds=first), 'last_at': NOW + timedelta(seconds=first if last is None else last)}
    sessions = [census_row('a', 'a'), census_row('b', 'b'), census_row('c', 'c', 1), census_row('bot', 'd', bot=True)]
    views = [view('a', '/', 0), view('b', '/', 0), view('bot', '/', 0),
             view('c', '/', 0, 9), view('c', '/contato/', 5, engaged=True)]            # went to the contact page and back home
    action = {'session_id': 'c', 'event_kind': 'whatsapp_click', 'page_path': '/contato', 'channel': None, 'link_host': None, 'at': NOW}
    funnel = count_window(sessions, [action], {}, 'escola.com.br', NOW, views)['funnel']
    assert funnel['paths'] == ['/', '/contato'] and funnel['origins'] == {'direct': 'Acesso direto'}
    assert sorted(funnel['visits'], key=lambda row: row[0]) == [
        [1, 'direct', 1, ((0, 0), (1, 1), (0, 0)), (('whatsapp_click', 1, 'whatsapp'),)], [2, 'direct', 0, ((0, 0),), ()]]


def test_long_window_shows_the_totals_of_the_window_and_lists_only_who_converted(monkeypatch):
    from aicentralv2.cadu_connect import reports_site_live as live
    from flask import Flask
    asked = []
    monkeypatch.setattr(live, '_rows', lambda sql, params=(): asked.append((sql, params)) or [])
    people = [f'p{index}' for index in range(700)] + ['s1', 's2']
    monkeypatch.setattr(live, 'window_census', lambda *args: {'sessions': 15627, 'people': 15425, 'robots': 115, 'returning': 900,
        'converted': ['p1', 's1', 's2'], 'remarketing': 3, 'people_ids': people, 'replayed': 700, 'robot_ids': ['r1'], 'funnel': {'visits': []}})
    app = Flask(__name__)
    app.testing = True
    with app.app_context():
        site = {'id': 'site-1', 'allowed_host': 'escola.com.br'}
        body = live.live_snapshot(site, 7, 1440, window='30d')
        assert (body['totals']['people_with_signal'], body['totals']['people_returning'], body['totals']['robots']) == (3, 900, 115)
        assert body['window_totals'] == {'sessions': 15627, 'people': 15425} and body['funnel'] == {'visits': []} and body['truncated']
        # A page is of people only; beside it, the robots and the conversions that are not on it.
        read = asked[0][1][0]
        assert read[:302] == people[:300] + ['s1', 's2'] and read[-1] == 'r1'
        week = read[302:-1]                                    # the replay: spread over the last week, not the last hours
        assert len(week) == 240 and week[0] == 'p300' and week[-1] == 'p698' and len(set(read)) == len(read)
        asked.clear()
        last = live.live_snapshot(site, 7, 1440, window='30d', offset=600)
        assert asked[0][1][0] == people[600:] and not last['truncated'] and last['funnel']
        asked.clear()
        only = live.live_snapshot(site, 7, 1440, window='30d', converted=True)
        assert only['only_converted'] is True and only['funnel'] is None and asked[0][1][0] == ['p1', 's1', 's2']


def test_busy_minute_window_shares_one_census_between_screens(monkeypatch):
    from aicentralv2.cadu_connect import reports_site_live as live
    from flask import Flask
    counted = []
    monkeypatch.setattr(live, '_rows', lambda sql, params=(): [])
    monkeypatch.setattr(live, 'window_census', lambda *args: counted.append(1) or {
        'sessions': 420, 'people': 410, 'robots': 10, 'returning': 5, 'converted': ['s1'], 'remarketing': 0,
        'people_ids': ['s1'], 'replayed': 1, 'robot_ids': [], 'funnel': None})
    app = Flask(__name__)
    with app.app_context():
        site = {'id': 'busy-site', 'allowed_host': 'escola.com.br'}
        for _ in range(3):
            assert live.live_snapshot(site, 7, 60, converted=True)['totals']['people_with_signal'] == 1
    assert len(counted) == 1


def test_a_long_visit_keeps_its_conversion():
    from aicentralv2.cadu_connect.reports_site_live import MAX_STEPS, session_steps
    event = lambda index, kind, path: {'event_kind': kind, 'page_path': path, 'occurred_at': NOW + timedelta(seconds=index)}
    events = [event(0, 'whatsapp_click', '/')] + [event(index, 'page_view', f'/p{index}') for index in range(1, 60)]
    steps = session_steps(events, 'escola.com.br')
    assert steps[0]['signal'] == 'whatsapp' and len(steps) == MAX_STEPS + 1
