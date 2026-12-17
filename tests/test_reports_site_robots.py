from datetime import datetime, timedelta, timezone

from aicentralv2.cadu_connect.reports_site_robots import ai_entry, ai_report, arrival_of, classify, llm_of, robots_report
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


def test_sessions_are_classified_by_mark_or_silence():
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


def test_daily_robots_split_by_group():
    sessions = [{'session_id': 'a', 'bot': 'crawler', 'bot_name': 'Googlebot', 'bot_group': 'search', 'views': 1, 'first_at': NOW, 'last_at': NOW},
                {'session_id': 'b', 'bot': 'crawler', 'bot_name': 'GPTBot', 'bot_group': 'ai', 'views': 1, 'first_at': NOW, 'last_at': NOW}]
    assert robots_report(sessions, [], [], 10)['daily'] == [{'day': '2026-12-17', 'sessions': 2, 'search': 1, 'ai': 1}]


def test_llm_names_and_how_the_context_came_in():
    assert llm_of('chatgpt.com') == ('chatgpt', 'ChatGPT')
    assert llm_of('www.perplexity.ai') == ('perplexity', 'Perplexity')
    assert llm_of('chat.deepseek.com') == ('deepseek', 'DeepSeek')
    assert llm_of('google.com') is None and llm_of('bardahl.com') is None
    assert ai_entry({'utm_source': 'chatgpt.com'}) == 'Link citado na resposta (marcado pela IA)'
    assert ai_entry({'utm_source': 'chatgpt.com', 'referrer_host': 'chatgpt.com'}) == 'Link citado na resposta, clicado no site da IA'
    assert ai_entry({'referrer_host': 'perplexity.ai'}) == 'Clique vindo do site da IA'


def test_ai_report_counts_visits_pages_and_leads_per_assistant():
    firsts = [{'session_id': 'a', 'landing': '/cbm/calendario-escolar/', 'utm_source': 'chatgpt.com', 'title': 'Calendário', 'occurred_at': NOW},
              {'session_id': 'b', 'landing': '/cbm/calendario-escolar/', 'utm_source': 'chatgpt.com', 'occurred_at': NOW},
              {'session_id': 'c', 'landing': '/', 'referrer_host': 'perplexity.ai', 'occurred_at': NOW},
              {'session_id': 'd', 'landing': '/', 'referrer_host': 'bardahl.com', 'occurred_at': NOW}]       # not an AI
    events = [{'session_id': 'a', 'event_kind': 'page_view', 'path': '/cbm/calendario-escolar/', 'site_host': 'redebatista.com'},
              {'session_id': 'a', 'event_kind': 'page_view', 'path': '/matricula', 'site_host': 'redebatista.com'},
              {'session_id': 'a', 'event_kind': 'whatsapp_click', 'path': '/matricula', 'site_host': 'redebatista.com'},
              {'session_id': 'c', 'event_kind': 'form_submit', 'path': '/admin/login', 'site_host': 'redebatista.com'}]   # login is not a lead
    report = ai_report(firsts, events)
    assert report['totals'] == {'sessions': 3, 'converted': 1, 'rate': 33.3, 'agents': 2}
    chatgpt = report['agents'][0]
    assert (chatgpt['name'], chatgpt['sessions'], chatgpt['converted'], chatgpt['depth']) == ('ChatGPT', 2, 1, 1.5)
    assert chatgpt['leads'] == [{'type': 'whatsapp', 'label': 'WhatsApp', 'count': 1}]
    assert report['pages'][0] == {'path': '/cbm/calendario-escolar/', 'title': 'Calendário', 'sessions': 2, 'converted': 1,
                                  'agents': ['ChatGPT'], 'depth': 1.5, 'rate': 50.0}
    assert report['daily'] == [{'day': '2026-12-17', 'chatgpt': 2, 'perplexity': 1}]
