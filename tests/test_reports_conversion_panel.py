from datetime import datetime, timezone

from aicentralv2.cadu_connect.reports_conversion_panel import action_type, conversion_panel, page_pattern

AT = datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc)
SITE = 'redebatista.com'


def act(kind, path='/cbm', session='s1', origin='google_ads', campaign='busca_bh', **extra):
    return {'site_id': 'x', 'session_id': session, 'event_kind': kind, 'path': path, 'occurred_at': extra.pop('at', AT),
            'site_host': SITE, 'origin': origin, 'campaign': campaign, 'landing': extra.pop('landing', '/cbm'), **extra}


def test_login_admin_and_jobs_forms_are_not_leads():
    assert action_type(act('form_submit', '/admin/login')) == ('excluded', 'login')
    assert action_type(act('form_submit', '/login')) == ('excluded', 'login')
    assert action_type(act('form_submit', '/wp-login.php')) == ('excluded', 'login')
    assert action_type(act('form_submit', '/contato/trabalhe-conosco')) == ('excluded', 'jobs')
    assert action_type(act('form_submit', '/contato')) == ('lead', 'form')
    assert action_type(act('conversion', '/obrigado')) == ('lead', 'form')
    assert action_type(act('form_submit', '/blog/como-fazer-login-no-portal')) == ('lead', 'form')   # a word in a slug is not a login page
    assert action_type(act('form_submit', '/entrar-em-contato')) == ('lead', 'form')
    assert action_type(act('form_submit', '/matricula/vagas-remanescentes')) == ('lead', 'form')     # school places, not jobs
    assert action_type(act('form_submit', '/trabalhe-na-rede-batista')) == ('excluded', 'jobs')


def test_whatsapp_signup_calls_and_portal_exits():
    assert action_type(act('whatsapp_click')) == ('lead', 'whatsapp')
    assert action_type(act('outbound_click', link_host='wa.me')) == ('lead', 'whatsapp')
    assert action_type(act('outbound_click', link_host='processoseletivo.colegio.redebatista.edu.br')) == ('lead', 'signup')
    assert action_type(act('outbound_click', link_host='portal2.redebatista.edu.br')) == ('excluded', 'portal')
    assert action_type(act('outbound_click', link_host='www.instagram.com')) is None
    assert action_type(act('contact_click', channel='phone')) == ('lead', 'phone')
    assert action_type(act('contact_click', channel='email')) == ('lead', 'email')
    assert action_type(act('contact_click', channel='map')) is None


def test_page_pattern_groups_ids():
    assert page_pattern('/pedido/123/obrigado/') == '/pedido/*/obrigado'
    assert page_pattern('') == '/'


def test_one_visit_counts_once_with_every_action_type_and_its_origin():
    sessions = [{'origin': 'google_ads', 'campaign': 'busca_bh', 'landing': '/cbm', 'sessions': 40},
                {'origin': 'social', 'campaign': '', 'landing': '/cbb', 'sessions': 60}]
    actions = [
        act('form_submit', '/contato'), act('conversion', '/obrigado'),       # form + its thank-you page: one lead
        act('whatsapp_click'),                                                 # same visit also clicked WhatsApp
        act('whatsapp_click', '/cbb', session='s2', origin='social', campaign='', landing='/cbb'),
        act('form_submit', '/admin/login', session='s3', origin='direct', campaign='', landing='/admin'),
    ]
    panel = conversion_panel(sessions, actions)
    assert panel['totals'] == {'sessions': 100, 'conversions': 2, 'rate': 2.0,
                               'types': {'form': 1, 'whatsapp': 2, 'signup': 0, 'phone': 0, 'email': 0}}
    google = next(item for item in panel['origins'] if item['origin'] == 'google_ads')
    assert (google['label'], google['sessions'], google['conversions'], google['rate'], google['share']) == ('Google Ads', 40, 1, 2.5, 50.0)
    assert google['campaigns'] == [{'campaign': 'busca_bh', 'sessions': 40, 'conversions': 1, 'rate': 2.5,
                                    'types': {'form': 1, 'whatsapp': 1, 'signup': 0, 'phone': 0, 'email': 0}, 'remarketing': {'sessions': 0, 'conversions': 0}}]
    assert panel['places'][0]['type'] in ('form', 'whatsapp')
    assert panel['daily'] == [{'day': '2026-12-10', 'conversions': 2, 'form': 1, 'whatsapp': 2, 'signup': 0, 'phone': 0, 'email': 0,
                               'main': {'form': 1, 'whatsapp': 1, 'signup': 0, 'phone': 0, 'email': 0}}]
    assert panel['excluded'] == [{'reason': 'login', 'label': 'Login e área administrativa', 'events': 1, 'sessions': 1, 'examples': ['/admin/login']}]
    assert {item['origin'] for item in panel['origins']} == {'google_ads', 'social'}   # the admin visit has no page view here
