"""New site form on the server: reading, objective, installation state, stages and e-mails (no network, no real send)."""
import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import psycopg
import pytest
from flask import Blueprint, Flask, render_template
from psycopg.rows import dict_row

from aicentralv2.cadu_connect import reports_site_setup as setup
from aicentralv2.cadu_connect import reports_supertag as supertag
from aicentralv2.services import cadu_email_connector as connector

ROOT = Path(__file__).resolve().parents[1]
_REAL_CONNECT = psycopg.connect
MOD = 'aicentralv2.cadu_connect.reports_site_setup'
NOW = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
HTML = '''<html><head><title>Colégio Sol | Início</title><meta name="description" content="Do infantil  ao médio">
<link rel="icon" href="/f.png"><script>(function(){})('GTM-ABCD12')</script></head>
<body><form><input type="email" name="email"></form><a href="https://wa.me/5511">Fale</a></body></html>'''


# ---- objective

@pytest.mark.parametrize('signals,expected', [
    ({'store': True, 'enrollment': True, 'forms': 2}, 'sales'), ({'enrollment': True, 'forms': 2}, 'enrollment'),
    ({'forms': 1, 'whatsapp': 3}, 'leads'), ({'thanks_page': '/obrigado'}, 'leads'), ({'whatsapp': 1}, 'whatsapp'), ({}, 'content')])
def test_objective_follows_the_order_of_signals(signals, expected):
    objective, reason = setup.suggest_objective(signals)
    assert objective == expected and reason


def test_newsletter_invitation_is_not_an_enrollment():
    inv = {'forms': [], 'contacts': {}}
    assert not setup.page_signals('<a href="/news">Inscreva-se na newsletter</a>', inv)['enrollment']
    assert setup.page_signals('<a href="/x">Matrículas abertas</a>', inv)['enrollment']


@pytest.mark.parametrize('path,expected', [('/obrigado', True), ('/contato/obrigado-lead/', True), ('/thank-you', True), ('/blog/thanksgiving', False),
    ('/blog/como-a-atencao-redefine-o-sucesso-da-publicidade', False), ('/noticias/muito-obrigado-a-todos-os-pais', False)])
def test_thanks_page_is_a_short_address(path, expected):
    found = setup.page_signals('', {}, [f'https://sol.com{path}'])['thanks_page']
    assert bool(found) is expected


@pytest.mark.parametrize('html,expected', [('<a href="/carrinho">', True), ('<link href="//cdn.shopify.com/x.css">', True),
    ('<img src="https://x.dev/logos/ou-nuvemshop.png">', False), ('<a href="/cartilha">', False)])
def test_store_needs_a_cart_or_a_store_platform(html, expected):
    assert setup.page_signals(html, {})['store'] is expected


def test_enrollment_named_only_in_the_description():
    assert setup.page_signals('<div id="root"></div>', {}, about='Matrículas 2027 abertas')['enrollment']


def test_lead_rules_share_one_name_and_pass_the_validation():
    config = setup.objective_config('leads')
    app = Flask(__name__)
    with app.test_request_context():
        rules = supertag.leads.validate_conversion_rules(config['conversion_rules'])
    assert {rule['name'] for rule in rules} == {'lead'} and {rule['type'] for rule in rules} == {'valid_form', 'path'}
    assert setup.objective_config('content') == {'conversion_defaults': False}
    assert setup.objective_config('whatsapp') == {}


# ---- page and redirects

class Reply:
    def __init__(self, status=200, body='', headers=None):
        self.status_code, self.body, self.headers = status, body.encode(), {'Content-Type': 'text/html; charset=utf-8', **(headers or {})}

    def iter_content(self, _size):
        yield self.body

    def close(self):
        pass


def network(pages):
    """Fake DNS + HTTP: {url: Reply}."""
    from urllib.parse import urlparse

    def check(url):
        parsed = urlparse(url if '://' in url else f'https://{url}')
        return parsed, parsed.hostname, {'8.8.8.8'}
    return mock.patch.multiple(supertag, _check_site_url=check, _pinned_get=lambda url, addresses, accept: pages[url])


def test_www_and_https_redirects_are_followed():
    with network({'http://sol.com/': Reply(301, headers={'Location': 'https://www.sol.com/'}), 'https://www.sol.com/': Reply(body=HTML)}):
        assert setup.open_page('http://sol.com/')['host'] == 'www.sol.com'


def test_another_domain_is_reported_not_followed():
    with network({'https://sol.com/': Reply(302, headers={'Location': 'https://outro.com/'})}), pytest.raises(setup.OtherDomain) as failure:
        setup.open_page('https://sol.com/')
    assert failure.value.host == 'outro.com'


def test_accented_domain_uses_its_network_name():
    host = 'ação.com.br'.encode('idna').decode()
    with network({f'https://{host}/': Reply(body=HTML)}):
        assert setup.open_page('https://ação.com.br/')['host'] == host
    assert setup.ascii_address('https://sol.com/a?b=1') == 'https://sol.com/a?b=1'


def test_nul_characters_never_reach_the_database():
    with network({'https://sol.com/': Reply(body='<title>S\x00o\x00l</title>')}):
        assert '\x00' not in setup.open_page('https://sol.com/')['html']


@pytest.mark.parametrize('piece', ['<a>', '<form>', '<script>', '<title>', '<meta ', '<link ', '<iframe ', '<a '])
def test_a_page_of_unclosed_tags_counts_as_unread_instead_of_freezing(piece):
    from time import monotonic
    started = monotonic()
    with network({'https://sol.com/': Reply(body=piece * (900_000 // len(piece)))}):
        reading = setup.read_site('https://sol.com/')
    assert reading['reachable'] is False and monotonic() - started < 5


def test_the_tag_is_still_found_on_a_page_of_broken_markup():
    site = {'allowed_host': 'sol.com', 'public_id': 'pub123'}
    with network({'https://sol.com/': Reply(body='<script data-cadu-site="pub123"></script>' + '<a>' * 1000)}):
        assert setup.look_for_tag(site)['tag_in_html'] is True


def test_an_ordinary_page_is_not_taken_for_broken():
    assert not setup.broken_markup('<a href="/f" data-sub-html="<h4>Foto</h4>"><img></a>' * 2000 + '<article>x</article>' * 900)
    assert not setup.broken_markup('<title>Sol</title>' + '<li><a href="/x">x</a></li>' * 5000 + '<meta name="a" content="b">' * 900 + '<script>for(i=0;i<9;i++){}</script>' * 500)


def test_private_address_is_refused():
    from werkzeug.exceptions import BadRequest
    with pytest.raises(BadRequest):
        setup.open_page('http://127.0.0.1/')


# ---- reading

def fetch(answers):
    def get(url, **_options):
        status, body = next((value for key, value in answers.items() if key in url), (404, ''))
        return {'status': status, 'body': body, 'content_type': 'text/plain', 'headers': {}, 'error': None, 'final_url': url, 'ms': 1}
    return mock.patch.object(setup.agentic, '_get', side_effect=get)


CONTAINER = r'{"vtp_tagId":"G-ABC12345"} "\u003Cscript data-cadu-site=\"pub_123456\"\u003E fbq(\"init\",\"123456789012\")'


def read(answers, sitemap=([], False), html=HTML):
    with network({'https://sol.com/': Reply(body=html)}), fetch(answers), mock.patch(f'{MOD}._site_sitemap_urls', return_value=sitemap):
        return setup.read_site('https://sol.com/')


def test_reading_finds_what_is_inside_the_gtm_container():
    reading = read({'gtm.js': (200, CONTAINER), 'llms.txt': (200, '# Sol\n> x\n## A\n[a](/a)')}, (['https://sol.com/obrigado', 'https://sol.com/'], False))
    items = reading['items']
    assert items['analytics'] == {'status': 'ok', 'ids': ['G-ABC12345'], 'via': 'gtm'}
    assert items['gtm']['ids'] == ['GTM-ABCD12'] and items['pixels']['names'] == ['Meta Pixel']
    assert items['supertag']['ids'] == ['pub_123456']
    assert items['sitemap'] == {'status': 'ok', 'pages': 2, 'truncated': False} and items['llms']['status'] == 'ok'
    assert (reading['title'], reading['description'], reading['favicon']) == ('Colégio Sol', 'Do infantil ao médio', 'https://sol.com/f.png')
    assert reading['objective']['value'] == 'leads' and '/obrigado' in reading['objective']['reason']


def test_container_ignores_placeholders_and_names_template_pixels():
    found = setup.container_platforms('"G-1234567" "https://connect.facebook.net/en_US/fbevents.js" https://www.googletagmanager.com/gtag/js?id=G-')
    assert found == {'Meta Pixel': []}


def test_absent_and_unverified_are_different():
    absent = read({}, html=HTML.replace('GTM-ABCD12', ''))['items']
    assert {absent[key]['status'] for key in ('sitemap', 'llms', 'analytics', 'gtm')} == {'absent'}
    blocked = read({'gtm.js': (None, ''), 'llms.txt': (403, ''), 'sitemap.xml': (503, '')})['items']
    assert {blocked[key]['status'] for key in ('sitemap', 'llms', 'analytics')} == {'unverified'}


def test_site_down_still_answers():
    with mock.patch(f'{MOD}.open_page', side_effect=OSError):
        reading = setup.read_site('https://sol.com/')
    assert reading['reachable'] is False and reading['objective'] is None


def test_a_slow_item_never_holds_the_reading():
    import time
    with network({'https://sol.com/': Reply(body=HTML)}), fetch({}), mock.patch(f'{MOD}._site_sitemap_urls', side_effect=lambda *a, **k: time.sleep(2)):
        started = time.monotonic()
        reading = setup.read_site('https://sol.com/', seconds=0.5)
    assert time.monotonic() - started < 1.5 and reading['items']['sitemap']['status'] == 'unverified'


def test_sealed_reading_is_only_valid_for_its_client_and_domain():
    app = Flask(__name__)
    app.config['SECRET_KEY'] = 'k'
    with app.app_context():
        token = setup.seal_reading(7, {'host': 'www.sol.com', 'items': {}})
        assert setup.open_reading(7, 'sol.com', token)
        assert setup.open_reading(8, 'sol.com', token) is None
        assert setup.open_reading(7, 'lua.com', token) is None
        assert setup.open_reading(7, 'sol.com', 'x' + token) is None and setup.open_reading(7, 'sol.com', None) is None


# ---- stages

@pytest.mark.parametrize('site,expected', [
    ({'last_event_at': None}, 'installing'), ({'sessions_30d': 1}, 'first'), ({'sessions_30d': 29}, 'first'), ({'sessions_30d': 30}, None),
    ({'sessions_30d': 29, 'created_at': NOW - timedelta(days=60)}, 'low'),
    ({'sessions_30d': 5, 'created_at': NOW - timedelta(days=60), 'first_event_at': NOW - timedelta(days=2)}, 'first'),
    ({'sessions_30d': 0}, None), ({'sessions_30d': 2, 'revoked_at': NOW}, None)])
def test_site_stage(site, expected):
    assert setup.site_stage({'enabled': True, 'created_at': NOW - timedelta(days=3), 'last_event_at': NOW, **site}, now=NOW) == expected


# ---- installation

@pytest.mark.parametrize('html,containers,expected', [
    ('<script data-cadu-site="pub_1">', {}, (True, False)), ('GTM-ABCD12', {'GTM-ABCD12': 'x pub_1 y'}, (False, True)), ('', {}, (False, False))])
def test_look_for_tag(html, containers, expected):
    page = {'url': 'https://sol.com/', 'host': 'sol.com', 'status': 200, 'html': html}
    with mock.patch(f'{MOD}.open_page', return_value=page), mock.patch(f'{MOD}.gtm_containers', return_value=containers):
        found = setup.look_for_tag({'allowed_host': 'sol.com', 'public_id': 'pub_1'})
    assert (found['tag_in_html'], found['tag_in_gtm']) == expected


# ---- template

@pytest.mark.parametrize('kind,external', [('installing', False), ('installing', True), ('reminder', True), ('active', False), ('opened', False)])
def test_email_template(kind, external):
    app = Flask(__name__, template_folder=str(ROOT / 'aicentralv2' / 'templates'))
    with app.test_request_context():
        html = render_template('emails/externos/site-em-instalacao.html', kind=kind, external=external, site_name='<b>Sol</b>', host='sol.com',
            requested_by='Ana', objective='Leads', summary=[{'label': 'Sitemap', 'value': '2 páginas'}] if kind == 'installing' else [],
            snippet='<script src="a"></script>', snippet_gtm='<script>b</script>', brand={'icon_url': 'i', 'name': 'Super Tag', 'accent': '#111'},
            cta_label='' if external else 'Ver', cta_url='' if external else 'https://r/x')
    assert '<b>Sol</b>' not in html and '&lt;b&gt;Sol' in html
    assert ('&lt;script src=' in html) == (kind not in ('active', 'opened')) and '<script' not in html
    assert 'Super Tag' in html and 'Reports' not in html
    assert ('https://r/x' in html) == (not external)


# ---- database: create, claim once, old sites (throwaway schema; needs CX_TEST_DATABASE_URL)

STUB = '''CREATE TABLE cadu_reports_supertag_sites (id UUID PRIMARY KEY, client_id BIGINT NOT NULL, public_id TEXT, label TEXT, allowed_host TEXT,
    enabled BOOLEAN NOT NULL DEFAULT TRUE, config JSONB NOT NULL DEFAULT '{}', config_version INT NOT NULL DEFAULT 1, customer_id BIGINT, created_by BIGINT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), revoked_at TIMESTAMPTZ);
CREATE TABLE cadu_reports_supertag_events (id BIGSERIAL, site_id UUID, event_kind TEXT, occurred_at TIMESTAMPTZ, expires_at TIMESTAMPTZ DEFAULT NOW()+INTERVAL '1 day');
CREATE TABLE cadu_reports_supertag_sessions (site_id UUID, session_id UUID, last_seen_at TIMESTAMPTZ);
CREATE TABLE cadu_reports_customers (id BIGINT, client_id BIGINT, status TEXT);
CREATE TABLE tbl_contato_cliente (id_contato_cliente BIGINT, email TEXT, nome_completo TEXT, status BOOLEAN);
INSERT INTO tbl_contato_cliente VALUES (5,'ana@sol.com','Ana',TRUE);'''


OPENED = 'add_reports_site_setup_opened_email.sql'


class Uncommitted:
    """The test's connection with commit/rollback disarmed, so everything vanishes at the end."""
    def __init__(self, conn):
        self.conn = conn

    def cursor(self, **options):
        return self.conn.cursor(**options)

    def commit(self):
        pass

    rollback = commit


@pytest.fixture
def db():
    url = os.getenv('CX_TEST_DATABASE_URL')
    if not url:
        pytest.skip('CX_TEST_DATABASE_URL não definida')
    conn = _REAL_CONNECT(url, connect_timeout=3, row_factory=dict_row)
    schema = f'site_setup_test_{uuid.uuid4().hex[:8]}'
    conn.execute(f'CREATE SCHEMA {schema}')
    conn.execute(f'SET search_path TO {schema}')
    conn.execute(STUB)
    for name in ('create_reports_site_monitor.sql', 'create_reports_site_setup.sql', 'create_reports_site_setup.sql', OPENED, OPENED):
        conn.execute((ROOT / 'migrations' / name).read_text())
    fake = Uncommitted(conn)
    try:
        with mock.patch('aicentralv2.cadu_connect.reports_v1.get_db', return_value=fake), mock.patch(f'{MOD}.get_db', return_value=fake), \
                mock.patch('aicentralv2.cadu_connect.reports_supertag.get_db', return_value=fake):
            yield conn
    finally:
        conn.rollback()
        conn.close()


@pytest.fixture
def client():
    app = Flask(__name__)
    app.config.update(SECRET_KEY='k', CONNECT_URL='https://r.test', TESTING=True)
    bp = Blueprint('reports', __name__, url_prefix='/connect')
    supertag.register(bp)
    setup.register(bp)
    app.register_blueprint(bp)
    http = app.test_client()
    with http.session_transaction() as session:
        session.update(user_id=5, family_csrf='t')
    role = {'client_id': 7, 'role': 'admin'}
    with mock.patch.object(setup, '_selection', return_value=role), mock.patch.object(supertag, '_selection', return_value=role), \
            mock.patch.object(supertag, '_customer_scope', return_value=None), mock.patch.object(supertag, '_customer_id', side_effect=lambda _s, value: value):
        http.app, http.role = app, role
        yield http


API = '/connect/api/v2/reports/supertag/sites'
FORM = {'label': 'Sol', 'allowed_host': 'sol.com', 'objective': 'leads', 'description': 'Escola', 'installer_email': 'dev@x.com'}


def post(client, path='', body=None):
    return client.post(f'{API}{path}', json=body or {}, headers={'X-CSRF-Token': 't'})


def test_create_saves_the_setup_once_and_starts_the_monitor(db, client):
    first = post(client, body=FORM)
    assert first.status_code == 201, first.get_data(as_text=True)
    site = first.get_json()['site']
    row = db.execute('SELECT * FROM cadu_reports_site_setup').fetchone()
    assert (row['objective'], row['installer_email'], row['created_by'], row['reading']) == ('leads', 'dev@x.com', 5, None)
    assert db.execute('SELECT path FROM cadu_reports_site_monitor_pages').fetchall() == [{'path': '/'}]
    assert site['config']['conversion_rules'][0] == {'type': 'valid_form', 'name': 'lead'}
    again = post(client, body={**FORM, 'objective': 'sales'})
    assert again.status_code == 200 and again.get_json()['reused'] is True
    assert db.execute('SELECT objective FROM cadu_reports_site_setup').fetchall() == [{'objective': 'leads'}]
    listed = client.get(API).get_json()['sites'][0]
    assert listed['stage'] == 'installing' and listed['setup']['objective'] == 'leads' and listed['setup']['installer_email'] == 'dev@x.com'
    client.role['role'] = 'viewer'
    assert 'installer_email' not in client.get(API).get_json()['sites'][0]['setup']


def test_older_screens_still_create_a_site_without_setup(db, client):
    assert post(client, body={'label': 'Sol', 'allowed_host': 'sol.com'}).status_code == 201
    assert db.execute('SELECT COUNT(*) AS n FROM cadu_reports_site_setup').fetchone()['n'] == 0


@pytest.mark.parametrize('change', [{'objective': 'x'}, {'installer_email': 'a@b.com, c@d.com'}, {'installer_email': 'nada'}])
def test_invalid_setup_creates_nothing(db, client, change):
    assert post(client, body={**FORM, **change}).status_code == 400
    assert db.execute('SELECT COUNT(*) AS n FROM cadu_reports_supertag_sites').fetchone()['n'] == 0


def test_viewer_cannot_create_or_email(db, client):
    site = post(client, body=FORM).get_json()['site']['id']
    client.role['role'] = 'viewer'
    assert post(client, body=FORM).status_code == 403
    assert post(client, f'/{site}/install-email').status_code == 403 and post(client, f'/{site}/prepare').status_code == 403


def test_install_email_goes_to_both_and_waits_a_minute(db, client):
    site = post(client, body=FORM).get_json()['site']['id']
    with mock.patch.object(connector, 'send_cadu_event', return_value={'success': True}) as send:
        assert post(client, f'/{site}/install-email').get_json()['sent'] == ['ana@sol.com', 'dev@x.com']
        assert post(client, f'/{site}/install-email').status_code == 429
    mine, theirs = (call.kwargs['params'] for call in send.call_args_list)
    assert mine['CTA_URL'].startswith('https://r.test/connect/app/supertag') and theirs['CTA_URL'] == ''
    assert 'https://r.test/v1/supertag.js' in mine['SNIPPET']


@pytest.mark.parametrize('customer, ending', [(10, '&customer=10'), (None, '')])
def test_email_links_open_the_client_of_the_site(db, client, customer, ending):
    site = post(client, body=FORM).get_json()['site']['id']
    db.execute('UPDATE cadu_reports_supertag_sites SET customer_id=%s', (customer,))
    db.commit()
    with mock.patch.object(connector, 'send_cadu_event', return_value={'success': True}) as send:
        post(client, f'/{site}/install-email')
    assert send.call_args_list[0].kwargs['params']['CTA_URL'] == f'https://r.test/connect/app/supertag?scope_site={site}{ending}'


def test_failed_install_email_can_be_sent_again_at_once(db, client):
    site = post(client, body=FORM).get_json()['site']['id']
    with mock.patch.object(connector, 'send_cadu_event', return_value={'success': False}):
        for _ in range(2):
            answer = post(client, f'/{site}/install-email')
            assert answer.status_code == 200 and answer.get_json()['sent'] == []


def test_verify_install_states(db, client):
    site = post(client, body=FORM).get_json()['site']['id']
    url, nothing = f'{API}/{site}/verify-install', {'reachable': True, 'tag_in_html': False, 'tag_in_gtm': False}
    with mock.patch(f'{MOD}.look_for_tag', return_value=nothing) as look:
        assert client.get(f'{url}?live=0').get_json()['state'] == 'waiting' and not look.called
        look.return_value = {**nothing, 'tag_in_gtm': True}
        assert client.get(url).get_json()['state'] == 'installed'
        assert client.get(f'{url}?live=0').get_json()['state'] == 'installed'
        db.execute("INSERT INTO cadu_reports_supertag_events (site_id,occurred_at) VALUES (%s,NOW())", (site,))
        assert client.get(f'{url}?live=0').get_json()['state'] == 'active'


def test_worker_warns_once_and_never_old_sites(db, client):
    active, late, fresh = (post(client, body={**FORM, 'allowed_host': host}).get_json()['site']['id'] for host in ('a.com', 'b.com', 'c.com'))
    old = post(client, body={'label': 'Velho', 'allowed_host': 'd.com'}).get_json()['site']['id']
    for site in (active, old):
        db.execute("INSERT INTO cadu_reports_supertag_events (site_id,occurred_at) VALUES (%s,NOW())", (site,))
    db.execute("UPDATE cadu_reports_site_setup SET created_at=NOW()-INTERVAL '4 days' WHERE site_id=%s", (late,))
    with client.app.app_context(), mock.patch.object(connector, 'send_cadu_event', return_value={'success': True}) as send:
        assert setup.process_setups() == 2
        assert setup.process_setups() == 0
    sent = sorted((call.kwargs['event'], call.kwargs['recipient']) for call in send.call_args_list)
    assert sent == [('connect.site_active', 'ana@sol.com'), ('connect.site_reminder', 'ana@sol.com'), ('connect.site_reminder', 'dev@x.com')]


def edit(client, site, body):
    return client.patch(f'{API}/{site}', json=body, headers={'X-CSRF-Token': 't'})


def test_editing_changes_only_what_was_sent_and_keeps_the_conversion_rules(db, client):
    site = post(client, body=FORM).get_json()['site']
    assert edit(client, site['id'], {'label': 'Sol Novo', 'objective': 'sales', 'installer_email': ''}).status_code == 200
    row = db.execute('SELECT * FROM cadu_reports_site_setup').fetchone()
    assert (row['objective'], row['description'], row['installer_email']) == ('sales', 'Escola', None)
    listed = client.get(API).get_json()['sites'][0]
    assert listed['label'] == 'Sol Novo' and listed['config']['conversion_rules'] == site['config']['conversion_rules']


@pytest.mark.parametrize('change', [{'objective': 'x'}, {'objective': ['leads']}, {'installer_email': 'nada'}, {'favicon': 'https://x.com/a.png'}])
def test_editing_refuses_invalid_data(db, client, change):
    site = post(client, body=FORM).get_json()['site']['id']
    assert edit(client, site, change).status_code == 400
    assert db.execute('SELECT objective,installer_email FROM cadu_reports_site_setup').fetchone() == {'objective': 'leads', 'installer_email': 'dev@x.com'}


def test_editing_an_old_site_never_sends_an_email(db, client):
    old = post(client, body={'label': 'Velho', 'allowed_host': 'd.com'}).get_json()['site']['id']
    assert edit(client, old, {'label': 'Velho 2'}).status_code == 200
    assert edit(client, old, {'description': 'Loja'}).status_code == 400   # the first time needs the objective
    assert edit(client, old, {'description': 'Loja', 'objective': 'sales', 'installer_email': 'dev@x.com'}).status_code == 200
    db.execute("INSERT INTO cadu_reports_supertag_events (site_id,occurred_at) VALUES (%s,NOW())", (old,))
    db.execute("UPDATE cadu_reports_site_setup SET created_at=NOW()-INTERVAL '4 days'")
    with client.app.app_context(), mock.patch.object(connector, 'send_cadu_event', return_value={'success': True}) as send:
        assert setup.process_setups() == 0
    assert not send.called


def test_editing_an_old_site_keeps_its_age(db, client):
    old = post(client, body={'label': 'Velho', 'allowed_host': 'd.com'}).get_json()['site']['id']
    db.execute("UPDATE cadu_reports_supertag_sites SET created_at=NOW()-INTERVAL '1 year' WHERE id=%s", (old,))
    db.execute("INSERT INTO cadu_reports_supertag_events (site_id,occurred_at) VALUES (%s,NOW()-INTERVAL '20 days')", (old,))
    assert edit(client, old, {'objective': 'sales'}).status_code == 200
    with client.app.app_context():
        setup.process_setups()
    row = db.execute('SELECT p.first_event_at,s.created_at FROM cadu_reports_site_setup p JOIN cadu_reports_supertag_sites s ON s.id=p.site_id').fetchone()
    assert row['first_event_at'] == row['created_at']


def test_viewer_cannot_edit(db, client):
    site = post(client, body=FORM).get_json()['site']['id']
    client.role['role'] = 'viewer'
    assert edit(client, site, {'description': 'x'}).status_code == 403


def test_worker_gives_up_after_three_failures(db, client):
    site = post(client, body=FORM).get_json()['site']['id']
    db.execute("INSERT INTO cadu_reports_supertag_events (site_id,occurred_at) VALUES (%s,NOW())", (site,))
    with client.app.app_context(), mock.patch.object(connector, 'send_cadu_event', return_value={'success': False}):
        assert [setup.process_setups() for _ in range(4)] == [1, 1, 1, 0]


def visit(db, site, ago='0 hours'):
    db.execute("INSERT INTO cadu_reports_supertag_events (site_id,occurred_at) VALUES (%s,NOW()-%s::interval)", (site, ago))


def later(db, hours):
    db.execute("UPDATE cadu_reports_site_setup SET first_event_at=first_event_at-%s*INTERVAL '1 hour'", (hours,))


def test_connected_then_opened_once_each_even_when_the_tag_reconnects(db, client):
    site = post(client, body={**FORM, 'customer_id': 9}).get_json()['site']['id']
    visit(db, site)
    with client.app.app_context(), mock.patch.object(connector, 'send_cadu_event', return_value={'success': True}) as send:
        assert [setup.process_setups() for _ in range(2)] == [1, 0]
        later(db, 23.9)
        assert setup.process_setups() == 0
        later(db, 0.2)
        assert [setup.process_setups() for _ in range(2)] == [1, 0]
        db.execute('UPDATE cadu_reports_supertag_sites SET enabled=FALSE')
        db.execute('UPDATE cadu_reports_supertag_sites SET enabled=TRUE')
        db.execute('DELETE FROM cadu_reports_supertag_events')
        visit(db, site)
        assert setup.process_setups() == 0
    calls = [call.kwargs for call in send.call_args_list]
    assert [(call['event'], call['recipient'], call['subject']) for call in calls] == [
        ('connect.site_active', 'ana@sol.com', 'Super Tag conectada em sol.com'), ('connect.site_opened', 'ana@sol.com', 'O painel de sol.com está liberado')]
    assert calls[1]['params']['CTA_URL'].startswith(f'https://r.test/connect/app/overview?scope_site={site}')
    assert {call['params']['BRAND']['name'] for call in calls} == {'Super Tag'}


def test_opened_email_is_tried_again_and_does_not_pay_for_earlier_failures(db, client):
    site = post(client, body=FORM).get_json()['site']['id']
    visit(db, site)
    with client.app.app_context(), mock.patch.object(connector, 'send_cadu_event', return_value={'success': False}) as send:
        assert [setup.process_setups() for _ in range(4)] == [1, 1, 1, 0]
        later(db, 25)
        assert setup.process_setups() == 1
        send.side_effect = RuntimeError('fora do ar')
        assert setup.process_setups() == 1
        send.side_effect, send.return_value = None, {'success': True}
        assert [setup.process_setups() for _ in range(2)] == [1, 0]


def test_opened_email_has_its_three_attempts_when_connected_was_still_failing(db, client):
    site = post(client, body=FORM).get_json()['site']['id']
    visit(db, site)
    with client.app.app_context(), mock.patch.object(connector, 'send_cadu_event', return_value={'success': False}):
        assert [setup.process_setups() for _ in range(2)] == [1, 1]
        later(db, 25)
        assert [setup.process_setups() for _ in range(4)] == [1, 1, 1, 0]


def test_worker_back_after_a_long_stop_only_says_the_panel_is_open(db, client):
    recent, ancient = (post(client, body={**FORM, 'allowed_host': host}).get_json()['site']['id'] for host in ('a.com', 'b.com'))
    visit(db, recent, '30 hours')
    visit(db, ancient, '20 days')
    with client.app.app_context(), mock.patch.object(connector, 'send_cadu_event', return_value={'success': True}) as send:
        assert [setup.process_setups() for _ in range(2)] == [1, 0]
    assert [(call.kwargs['event'], call.kwargs['params']['HOST']) for call in send.call_args_list] == [('connect.site_opened', 'a.com')]


def test_sites_with_signals_before_the_deploy_never_get_the_emails(db, client):
    connected, unseen, waiting = (post(client, body={**FORM, 'allowed_host': host}).get_json()['site']['id'] for host in ('a.com', 'b.com', 'c.com'))
    db.execute('ALTER TABLE cadu_reports_site_setup DROP COLUMN opened_email_at')
    db.execute('UPDATE cadu_reports_site_setup SET first_event_at=NOW() WHERE site_id=%s', (connected,))
    visit(db, unseen)   # arrived, but the worker had not noted it yet
    migration = (ROOT / 'migrations' / OPENED).read_text()
    db.execute(migration)
    visit(db, waiting)
    db.execute(migration)   # a second run must not silence whoever connected after the first
    with client.app.app_context(), mock.patch.object(connector, 'send_cadu_event', return_value={'success': True}) as send:
        assert setup.process_setups() == 1
        later(db, 25)
        assert setup.process_setups() == 1
    assert [(call.kwargs['event'], call.kwargs['params']['HOST']) for call in send.call_args_list] == [('connect.site_active', 'c.com'), ('connect.site_opened', 'c.com')]


def test_worker_renders_the_template_outside_a_request():
    """The app's context processors read the session: in production the worker failed on every e-mail because of it."""
    from flask import session
    from aicentralv2.services.brevo_service import BrevoService
    app = Flask(__name__, template_folder=str(ROOT / 'aicentralv2' / 'templates'))
    app.config.update(SECRET_KEY='k', CONNECT_URL='https://r.test')
    app.context_processor(lambda: {'known': 'user_id' in session})
    site = {'id': 's1', 'client_id': 7, 'customer_id': None, 'public_id': 'p', 'label': 'Sol', 'allowed_host': 'sol.com', 'objective': 'leads',
            'reading': None, 'installer_email': None, 'creator_email': 'ana@sol.com', 'creator_name': 'Ana'}
    with app.app_context(), mock.patch.object(setup, '_site_for_email', return_value=site), mock.patch('aicentralv2.email_service.record_workspace_email_event'), \
            mock.patch.object(BrevoService, 'enviar_email', return_value={'success': True}) as send:
        pages = {}
        for kind in ('active', 'opened', 'installing'):
            assert setup.send_setup_email(kind, 's1') == (['ana@sol.com'], [])
            pages[kind] = send.call_args.kwargs['html_content']
    assert 'O painel de sol.com está liberado' in pages['opened']
    for kind, name in setup.ILLUSTRATIONS.items():
        assert f'/static/emails/supertag/{name}"' in pages[kind] and (ROOT / 'aicentralv2/static/emails/supertag' / name).is_file()
    assert '/emails/supertag/' not in pages['installing']


def test_reading_saved_with_the_site(db, client):
    with client.app.app_context():
        token = setup.seal_reading(7, {'host': 'sol.com', 'items': {'gtm': {'status': 'absent'}}})
    post(client, body={**FORM, 'reading': token})
    assert db.execute('SELECT reading FROM cadu_reports_site_setup').fetchone()['reading']['items']['gtm']['status'] == 'absent'
    assert json.loads(client.get(API).get_data())['sites'][0]['setup']['items']['gtm']['status'] == 'absent'
