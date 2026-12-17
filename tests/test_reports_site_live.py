"""Ao vivo: robots are recognised at collection and grouped apart; each session keeps its path in order."""
from datetime import datetime, timedelta, timezone

from aicentralv2.cadu_connect.reports_site_live import bot_kind, session_steps, summarize
from aicentralv2.cadu_connect.reports_tech import bot_from_user_agent

NOW = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)
CHROME = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'
INSTAGRAM = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Instagram 356.0'


def event(kind, path='/', seconds=0, **extra):
    base = {'id': seconds * 10 + len(path), 'event_kind': kind, 'page_path': path, 'occurred_at': NOW - timedelta(seconds=300 - seconds),
            'session_id': 's1', 'visitor_id': 'v1', 'utm_source': None, 'utm_campaign': None, 'click_id': None, 'referrer_host': None}
    return {**base, **extra}


def test_user_agent_robots_and_people():
    assert bot_from_user_agent('Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)') == 'crawler'
    assert bot_from_user_agent('facebookexternalhit/1.1') == 'crawler'
    assert bot_from_user_agent('python-requests/2.32') == 'crawler'
    assert bot_from_user_agent('') == 'crawler'
    assert bot_from_user_agent('Mozilla/5.0 (X11; Linux x86_64) HeadlessChrome/120.0 Safari/537.36') == 'automation'
    assert bot_from_user_agent(CHROME, automated=True) == 'automation'
    assert bot_from_user_agent(CHROME) == '' and bot_from_user_agent(INSTAGRAM) == ''


def test_a_silent_single_page_is_a_person_but_a_silent_crawl_is_not():
    assert bot_kind([event('page_view', '/cbm/')], NOW) == ''
    crawl = [event('page_view', f'/p{index}', index) for index in range(3)]
    assert bot_kind(crawl, NOW) == 'suspect'
    assert bot_kind(crawl + [event('scroll_depth', '/p2', 5)], NOW) == ''
    assert bot_kind([event('page_view', '/', bot='crawler')], NOW) == 'crawler'


def test_steps_fold_repeated_views_and_map_the_exit_to_the_flow():
    nodes = [{'id': 'cbm', 'type': 'page', 'path': '/cbm/'},
             {'id': 'saida', 'type': 'conversion', 'kind': 'conversion.outbound', 'target_host': 'inscricao.edu.br'}]
    steps = session_steps([event('page_view', '/cbm/', 1), event('page_view', '/cbm/', 2), event('page_leave', '/cbm/', 3, duration_ms=12000),
                           event('outbound_click', '/cbm/', 4, link_host='inscricao.edu.br')], nodes, 'site.com')
    assert [(step['kind'], step['node_id']) for step in steps] == [('page_view', 'cbm'), ('outbound_click', 'saida')]
    assert steps[0]['seconds'] == 12 and steps[1]['target_host'] == 'inscricao.edu.br'


def test_people_and_robots_are_returned_apart():
    people, robots = summarize({'p': [event('page_view', '/', 1, session_id='p', os='iOS', browser='Instagram')],
                                'r': [event('page_view', '/', 2, session_id='r', bot='crawler')]}, [], 'site.com', NOW)
    assert [row['session_id'] for row in people] == ['p'] and people[0]['device']['browser'] == 'Instagram'
    assert [row['bot'] for row in robots] == ['crawler'] and robots[0]['bot_label'] == 'Robô declarado'


def test_phone_brands_with_bot_in_the_name_are_people():
    assert bot_from_user_agent('Mozilla/5.0 (Linux; Android 11; Cubot Note 20 Pro) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36') == ''
    assert bot_from_user_agent('Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)') == 'crawler'
    assert bot_from_user_agent('Mozilla/5.0 (compatible; YandexBot/3.0)') == 'crawler'
