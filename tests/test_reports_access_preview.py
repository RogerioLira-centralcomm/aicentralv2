"""Links to Super Tag screens that need an account: sign in, land on the address received, and a preview that names no one."""
import re
from urllib.parse import parse_qs, urlparse

import pytest

from aicentralv2.cadu_connect import reports_access_preview as access, reports_public_og as og
from tests.shared_app import get_app


@pytest.fixture
def client(monkeypatch):
    app = get_app()
    for key, host in (('CENTRALX_URL', 'interno'), ('CONNECT_URL', 'reports'), ('CADU_URL', 'cadu')):
        monkeypatch.setitem(app.config, key, f'https://{host}.exemplo.com')      # localhost is CentralX in development
    return app.test_client()


@pytest.mark.parametrize('path', ['/connect/app/journey/live?scope_site=abc&client_id=7', '/connect/ao-vivo', '/connect/relatorios', '/connect/app/overview'])
def test_guest_signs_in_and_keeps_the_address(client, path):
    response = client.get(path)
    assert response.status_code == 302
    target = urlparse(response.headers['Location'])
    assert target.path == '/login' and parse_qs(target.query)['next'] == [path]


def test_login_page_carries_the_address_and_the_area_preview(client):
    html = client.get('/connect/app/journey/live?scope_site=abc', follow_redirects=True).get_data(as_text=True)
    assert '<meta property="og:title" content="Ao vivo na Super Tag">' in html
    assert '/connect/public/acesso/ao-vivo/og.jpg?v=' in html
    assert '/connect/app/journey/live?scope_site=abc' in html
    assert 'Entrar | Super Tag do Cadu' in html and 'Workspace' not in html


def test_outside_address_is_never_a_destination(client):
    html = client.get('/login?next=https://golpe.example/connect/app/journey/live').get_data(as_text=True)
    assert '<meta property="og:title" content="Entre na Super Tag">' in html


def test_centralx_login_has_no_super_tag_preview(client):
    html = client.get('/login', headers={'Host': 'interno.exemplo.com'}).get_data(as_text=True)
    assert 'Entrar | CentralX' in html
    assert 'og:image' not in html and 'Super Tag' not in html


def test_each_area_has_its_picture_and_unknown_is_a_404(client, monkeypatch):
    drawn = []
    monkeypatch.setattr(og, '_cache', {})
    monkeypatch.setattr(access, 'locked_card', lambda *args: drawn.append(args) or b'jpg')
    for slug, title in access.TITLES.items():
        response = client.get(f'/connect/public/acesso/{slug}/og.jpg')
        assert response.status_code == 200 and response.mimetype == 'image/jpeg', slug
    assert ('Fluxos', 'Entre com sua conta para abrir') in drawn and len(drawn) == len(access.TITLES)
    assert client.get('/connect/public/acesso/outra/og.jpg').status_code == 404


def test_area_follows_whole_segments():
    assert access.area_of('/connect/app/journey/live')[0] == 'ao-vivo'
    assert access.area_of('https://reports.exemplo.com/connect/app/flows/123/monitor')[0] == 'fluxos'
    assert access.area_of('/connect/app/journey/navigation')[0] == 'comportamento'
    assert access.area_of('/connect/app/mediacao') == access.HOME and access.area_of(None) == access.HOME


def test_after_signing_in_the_visitor_opens_the_link_received(client, monkeypatch):
    from aicentralv2 import db
    monkeypatch.setattr(db, 'verificar_credenciais', lambda *_: {'id_contato_cliente': 1, 'nome_completo': 'Ana', 'email': 'ana@exemplo.com', 'pk_id_tbl_cliente': 2})
    monkeypatch.setattr(db, 'obter_cliente_por_id', lambda *_: {'status': True, 'nome_fantasia': 'Escola'})
    monkeypatch.setattr('aicentralv2.cadu_connect.reports_access.reports_only', lambda: False)
    target = '/connect/app/journey/live?scope_site=abc'
    response = client.post('/login', data={'email': 'ana@exemplo.com', 'password': 'senha-de-teste', 'next': target})
    assert response.status_code == 303 and response.headers['Location'].endswith('/acesso-confirmado')
    page = client.get('/acesso-confirmado').get_data(as_text=True)
    assert f'href="{target}"' in page and 'Estamos abrindo sua página.' in page


def test_the_password_screen_gives_the_address_back(client):
    target = '/connect/app/journey/live?scope_site=abc'
    pages = [client.get('/login', query_string={'next': target}), client.get('/forgot-password', query_string={'next': target})]
    links = [re.search(rf'"{key}": "([^"]+)"', page.get_data(as_text=True)).group(1) for key, page in zip(('forgotUrl', 'loginUrl'), pages)]
    assert [urlparse(link).path for link in links] == ['/forgot-password', '/login']
    assert all(parse_qs(urlparse(link).query)['next'] == [target] for link in links)
    assert '"forgotUrl": "/forgot-password"' in client.get('/login').get_data(as_text=True)
