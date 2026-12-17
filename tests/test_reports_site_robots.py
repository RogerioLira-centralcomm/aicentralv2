from datetime import datetime, timedelta, timezone

from aicentralv2.cadu_connect.reports_site_robots import arrival_of, classify, robots_report
from aicentralv2.cadu_connect.reports_tech import bot_identity

NOW = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)


def test_robot_names_and_why_they_visit():
    assert bot_identity('Mozilla/5.0 (compatible; Googlebot/2.1)') == ('Googlebot', 'search')
    assert bot_identity('Mozilla/5.0 AdsBot-Google (+http://www.google.com/adsbot.html)') == ('AdsBot Google', 'ads')
    assert bot_identity('Mozilla/5.0 (compatible; GPTBot/1.1)') == ('GPTBot', 'ai')
    assert bot_identity('WhatsApp/2.23.20') == ('WhatsApp (prévia)', 'preview')
    assert bot_identity('python-requests/2.31') == ('Python', 'script')
    assert bot_identity('') == ('Sem identificação', 'other')
    assert bot_identity('Mozilla/5.0 (Windows NT 10.0) Chrome/120', automated=True) == ('Navegador automatizado', 'automation')
    assert bot_identity('Mozilla/5.0 (Linux; Android 10; Cubot X30) Chrome/120 Mobile') == ('', '')


def test_sessions_are_classified_by_mark_admin_area_or_silence():
    assert classify({'internal': True, 'bot': 'crawler'}) == ('Acesso interno (admin)', 'internal')
    assert classify({'bot': 'crawler', 'bot_name': 'Googlebot', 'bot_group': 'search'}) == ('Googlebot', 'search')
    assert classify({'bot': 'automation'}) == ('Navegador automatizado', 'automation')   # marked before names were kept
    assert classify({}) == ('Sem sinais de pessoa', 'suspect')


def test_arrival_tells_ad_click_campaign_referrer_or_direct():
    assert arrival_of({'ad_click': True, 'utm_source': 'google'}) == 'Clique em anúncio · google'
    assert arrival_of({'utm_source': 'facebook', 'utm_campaign': 'matriculas'}) == 'Link com campanha · facebook · matriculas'
    assert arrival_of({'referrer_host': 'l.instagram.com'}) == 'Veio de l.instagram.com'
    assert arrival_of({'landing': '/'}) == 'Direto no endereço'
    assert arrival_of(None) == 'Desconhecida'


def test_report_groups_robots_pages_and_arrivals():
    sessions = [
        {'session_id': 's1', 'bot': 'crawler', 'bot_name': 'Googlebot', 'bot_group': 'search', 'views': 3,
         'first_at': NOW - timedelta(hours=2), 'last_at': NOW - timedelta(hours=2)},
        {'session_id': 's2', 'bot': 'crawler', 'bot_name': 'Googlebot', 'bot_group': 'search', 'views': 1,
         'first_at': NOW - timedelta(days=1), 'last_at': NOW - timedelta(days=1)},
        {'session_id': 's3', 'bot': 'automation', 'bot_name': 'Chrome sem tela', 'bot_group': 'automation', 'views': 2,
         'first_at': NOW - timedelta(hours=1), 'last_at': NOW - timedelta(hours=1)},
    ]
    landings = [{'session_id': 's1', 'landing': '/', 'ad_click': False},
                {'session_id': 's2', 'landing': '/cbm', 'ad_click': False, 'referrer_host': 'google.com'},
                {'session_id': 's3', 'landing': '/matricula', 'ad_click': True, 'utm_source': 'google'}]
    hits = [{'session_id': 's1', 'page_path': '/', 'views': 2}, {'session_id': 's1', 'page_path': '/cbm', 'views': 1},
            {'session_id': 's2', 'page_path': '/cbm', 'views': 1}, {'session_id': 's3', 'page_path': '/matricula', 'views': 2}]
    report = robots_report(sessions, landings, hits, people_sessions=100)
    assert report['totals'] == {'robot_sessions': 3, 'robot_views': 6, 'sessions': 100, 'share': 3.0, 'robots': 2}
    google = report['robots'][0]
    assert google['name'] == 'Googlebot' and google['sessions'] == 2 and google['group_label'] == 'Buscador'
    assert google['pages'] == [{'value': '/', 'count': 2}, {'value': '/cbm', 'count': 2}]
    assert {item['value'] for item in google['arrivals']} == {'Direto no endereço', 'Veio de google.com'}
    cbm = next(page for page in report['pages'] if page['path'] == '/cbm')
    assert cbm == {'path': '/cbm', 'views': 2, 'sessions': 2, 'robots': ['Googlebot']}
    assert report['arrivals'][0]['example']['landing']
    ad = next(item for item in report['arrivals'] if item['arrival'].startswith('Clique em anúncio'))
    assert ad['robots'] == ['Chrome sem tela'] and ad['example']['ad_click'] is True
