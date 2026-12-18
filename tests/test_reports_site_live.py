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


def test_steps_fold_repeated_views_and_mark_conversion_signals():
    steps = session_steps([event('page_view', '/cbm/', 1), event('page_view', '/cbm/', 2), event('page_leave', '/cbm/', 3, duration_ms=12000),
                           event('outbound_click', '/cbm/', 4, link_host='www.Inscricao.escola.edu.br'),
                           event('outbound_click', '/cbm/', 5, link_host='instagram.com'),
                           event('whatsapp_click', '/cbm/', 6)], 'escola.com.br')
    assert [(step['kind'], step.get('signal')) for step in steps] == [
        ('page_view', None), ('outbound_click', 'signup'), ('outbound_click', None), ('whatsapp_click', 'whatsapp')]
    assert steps[0]['seconds'] == 12 and steps[1]['target_host'] == 'inscricao.escola.edu.br'


def test_people_with_conversion_signals_come_first_and_robots_apart():
    people, robots = summarize({
        'online': [event('page_view', '/', 290, session_id='online', os='iOS', browser='Instagram')],
        'whats': [event('page_view', '/', 10, session_id='whats'), event('whatsapp_click', '/', 11, session_id='whats')],
        'signup': [event('page_view', '/', 5, session_id='signup'), event('outbound_click', '/', 6, session_id='signup', link_host='matricula.site.com')],
        'robot': [event('page_view', '/', 2, session_id='robot', bot='crawler')]}, 'site.com', NOW)
    assert [row['session_id'] for row in people] == ['signup', 'whats', 'online']
    assert people[0]['signals'] == [{'kind': 'signup', 'label': 'Foi se inscrever'}]
    assert people[2]['active'] and people[2]['device']['browser'] == 'Instagram'
    assert [row['bot'] for row in robots] == ['crawler'] and robots[0]['bot_label'] == 'Robô declarado'


def test_phone_brands_with_bot_in_the_name_are_people():
    assert bot_from_user_agent('Mozilla/5.0 (Linux; Android 11; Cubot Note 20 Pro) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36') == ''
    assert bot_from_user_agent('Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)') == 'crawler'
    assert bot_from_user_agent('Mozilla/5.0 (compatible; YandexBot/3.0)') == 'crawler'


def test_admin_sessions_are_internal_not_people():
    assert bot_kind([event('page_view', '/admin/login', 1), event('click', '/admin/login', 2)], NOW) == 'internal'
    assert bot_kind([event('page_view', '/administracao-escolar', 1), event('scroll_depth', '/administracao-escolar', 2)], NOW) == ''
    admin = [event('page_view', '/admin/login', 1, session_id='a'), event('click', '/admin/login', 2, session_id='a')]
    people, robots = summarize({'a': admin}, 'redebatista.com', NOW)
    assert people == [] and robots == []          # the site's own team: neither a person nor a robot


def test_a_visitor_login_page_is_still_a_person():
    assert bot_kind([event('page_view', '/login', 1), event('scroll_depth', '/login', 2)], NOW) == ''
    assert bot_kind([event('page_view', '/wp-admin/', 1)], NOW) == 'internal'


def test_a_browser_seen_in_an_earlier_visit_is_marked_returning():
    from aicentralv2.cadu_connect.reports_site_live import mark_returning
    people = [{'visitor_id': 'v1', 'session_id': 's2', 'started_at': NOW.isoformat()},
              {'visitor_id': 'v2', 'session_id': 's3', 'started_at': NOW.isoformat()}]
    earlier = [{'visitor_id': 'v1', 'session_id': 's1', 'started_at': NOW - timedelta(days=2)},
               {'visitor_id': 'v1', 'session_id': 's0', 'started_at': NOW - timedelta(days=5)},
               {'visitor_id': 'v1', 'session_id': 's2', 'started_at': NOW},
               {'visitor_id': 'v2', 'session_id': 's3', 'started_at': NOW}]
    mark_returning(people, earlier)
    assert people[0]['returning'] == {'visits': 2, 'last_at': (NOW - timedelta(days=2)).isoformat()}
    assert people[1]['returning'] is None


def test_a_page_step_keeps_time_scroll_and_clicked_labels():
    steps = session_steps([
        event('page_view', '/'), event('scroll_depth', '/', 5, depth='50'), event('click', '/', 6, el_label='  Manaus '),
        event('scroll_depth', '/', 7, depth='75'), event('click', '/', 8, el_label='MANAUS'),
        event('click', '/', 8, el_label='Estou Ciente e Concordo'), event('click', '/', 8, el_label='Próximo slide'),
        event('whatsapp_click', '/', 9), event('page_leave', '/', 10, duration_ms=40000),
        event('page_view', '/unidades', 11), event('file_download', '/unidades', 12, file_ext='PDF'),
    ], 'redebatista.edu.br')
    home, whatsapp, units, download = steps
    assert home['seconds'] == 40 and home['scroll'] == 75 and home['clicks'] == ['Manaus']
    assert whatsapp['signal'] == 'whatsapp'
    assert units['path'] == '/unidades' and 'scroll' not in units
    assert download == {**download, 'kind': 'file_download', 'file_ext': 'pdf'}


def test_session_context_tells_the_site_ad_click_app_and_screen():
    events = [event('page_view', '/', referrer_host='www.google.com', click_id='abc', browser='Instagram', os='iOS',
                    viewport_width=430),
              event('page_view', '/b', 3, referrer_host='redebatista.edu.br')]
    people, _ = summarize({'s1': events}, 'redebatista.edu.br', NOW)
    assert people[0]['context'] == {'referrer': 'busca do Google', 'paid_click': True, 'in_app': 'Instagram', 'screen': 'celular'}
    own = summarize({'s1': [event('page_view', '/', referrer_host='www.redebatista.edu.br', browser='Chrome')]},
                    'redebatista.edu.br', NOW)[0][0]['context']
    assert own['referrer'] is None and own['in_app'] is None and own['paid_click'] is False


def test_referrers_are_named_and_unknown_hosts_kept():
    from aicentralv2.cadu_connect.reports_site_live import referrer_name
    assert referrer_name('syndicatedsearch.goog') == 'parceiros de busca do Google'
    assert referrer_name('9a0c.safeframe.googlesyndication.com') == 'anúncio em site parceiro do Google'
    assert referrer_name('m.facebook.com') == 'Facebook' and referrer_name('google.com.br') == 'busca do Google'
    assert referrer_name('part-kaik.ai') == 'part-kaik.ai'


def test_a_narrow_window_on_windows_is_a_computer():
    events = [event('page_view', '/', os='Windows', browser='Chrome', viewport_width=850)]
    assert summarize({'s1': events}, 'redebatista.edu.br', NOW)[0][0]['context']['screen'] == 'computador'
