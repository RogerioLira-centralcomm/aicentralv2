from datetime import datetime, timedelta, timezone

from aicentralv2.cadu_connect.reports_conversion_panel import action_type, conversion_panel, page_pattern, split_visits

AT = datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc)
SITE = 'redebatista.com'


def act(kind, path='/cbm', session='s1', origin='google', campaign='busca_bh', **extra):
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
    sessions = [{'origin': 'google', 'campaign': 'busca_bh', 'landing': '/cbm', 'sessions': 40},
                {'origin': 'meta', 'campaign': '', 'landing': '/cbb', 'sessions': 60}]
    actions = [
        act('form_submit', '/contato'), act('conversion', '/obrigado'),       # form + its thank-you page: one lead
        act('whatsapp_click'),                                                 # same visit also clicked WhatsApp
        act('whatsapp_click', '/cbb', session='s2', origin='meta', campaign='', landing='/cbb'),
        act('form_submit', '/admin/login', session='s3', origin='direct', campaign='', landing='/admin'),
    ]
    panel = conversion_panel(sessions, actions)
    assert panel['totals'] == {'sessions': 100, 'conversions': 2, 'rate': 2.0,
                               'types': {'form': 1, 'whatsapp': 2, 'signup': 0, 'phone': 0, 'email': 0}}
    google = next(item for item in panel['origins'] if item['origin'] == 'google')
    assert (google['label'], google['sessions'], google['conversions'], google['rate'], google['share']) == ('Google Ads', 40, 1, 2.5, 50.0)
    assert google['campaigns'] == [{'campaign': 'busca_bh', 'sessions': 40, 'conversions': 1, 'rate': 2.5,
                                    'types': {'form': 1, 'whatsapp': 1, 'signup': 0, 'phone': 0, 'email': 0}, 'remarketing': {'sessions': 0, 'conversions': 0}}]
    assert panel['places'][0]['type'] in ('form', 'whatsapp')
    assert panel['daily'] == [{'day': '2026-12-10', 'conversions': 2, 'form': 1, 'whatsapp': 2, 'signup': 0, 'phone': 0, 'email': 0,
                               'main': {'form': 1, 'whatsapp': 1, 'signup': 0, 'phone': 0, 'email': 0}}]
    assert panel['excluded'] == [{'reason': 'login', 'label': 'Login e área administrativa', 'events': 1, 'sessions': 1, 'examples': ['/admin/login']}]
    assert {item['origin'] for item in panel['origins']} == {'google', 'meta'}   # the admin visit has no page view here


def seen(session, **fields):
    """A visit as the query returns it."""
    return {'site_id': 'x', 'session_id': session, 'site_host': SITE, 'landing': '/cbm', 'paths': ['/cbm'], 'human': True, 'marked': False,
            'started': AT, 'ended': AT, 'remarketing': False, **fields}


def test_robots_admin_visits_and_silent_ones_leave_the_visits_and_are_counted_by_reason():
    later = AT + timedelta(minutes=2)
    visits = [seen('s1'), seen('s2', marked=True), seen('s3', paths=['/wp-admin/x']),
              seen('s4', human=False, paths=['/a', '/b', '/c'], ended=later), seen('s5', human=False)]      # one silent page is still a person
    actions = [act('whatsapp_click'), act('whatsapp_click', session='s2'), act('whatsapp_click', session='no-page-view')]
    sessions, kept, left_out = split_visits(visits, actions)
    assert left_out == {'marked': 1, 'internal': 1, 'silent': 1, 'total': 3}
    assert conversion_panel(sessions, kept)['totals']['sessions'] == 2 and [row['session_id'] for row in kept] == ['s1']


def test_paid_networks_are_apart_from_their_free_visits():
    visits = [seen('s1', utm_source='ig', utm_medium='paid', utm_campaign=' Volta '), seen('s2', utm_source='instagram', utm_medium='bio'),
              seen('s3', referrer_host='l.facebook.com'), seen('s4', utm_source='linkedin', utm_medium='cpc'), seen('s5', utm_source='linkedin', utm_medium='social'),
              seen('s6', utm_source='tiktok', utm_medium='cpc'), seen('s7', referrer_host=SITE)]
    sessions, kept, _ = split_visits(visits, [act('whatsapp_click')])
    panel = conversion_panel(sessions, kept)
    assert {row['label']: row['sessions'] for row in panel['origins']} == {'Meta Ads': 1, 'Redes sociais': 3, 'LinkedIn Ads': 1, 'TikTok Ads': 1, 'Origem desconhecida': 1}
    meta = panel['origins'][0]
    assert (meta['origin'], meta['conversions'], meta['campaigns'][0]['campaign']) == ('meta', 1, 'volta')


def test_the_panel_and_fluxos_give_the_same_numbers():
    from aicentralv2.cadu_connect.reports_flow_base import build_base, is_robot, visit
    visits = [seen('s1', utm_source='ig', utm_medium='paid'), seen('s2', utm_source='google', utm_medium='cpc'), seen('s3', marked=True), seen('s4')]
    actions = [act('form_submit', '/contato'), act('conversion', '/obrigado'), act('whatsapp_click', session='s2'), act('form_submit', '/login', session='s4')]
    rows = [{**row, 'titles': [''], 'actions': [{**item, 'at': 1} for item in actions if item['session_id'] == row['session_id']]} for row in visits]
    base = build_base([visit(row, SITE) for row in rows if not is_robot(row)])
    panel = conversion_panel(*split_visits(visits, actions)[:2])
    assert (base['totals']['sessions'], base['totals']['converted']) == (panel['totals']['sessions'], panel['totals']['conversions']) == (3, 2)
    assert {row['platform']: (row['sessions'], row['converted']) for row in base['origins']} == \
           {row['origin']: (row['sessions'], row['conversions']) for row in panel['origins']}
