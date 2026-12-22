"""Base flow public link: aggregates only, and only screenshots of pages already on the map."""
import pytest
from flask import Blueprint, Flask, Response

from aicentralv2.cadu_connect import reports_flow_base_share as share

BASE = {'site': {'id': 'site-uuid', 'host': 'example.com', 'label': 'x'}, 'totals': {'sessions': 3}, 'edges': [], 'columns': [],
        'nodes': [{'id': 'p1:/a', 'type': 'page', 'path': '/a'}, {'id': 'p1:other', 'type': 'other', 'path': ''}]}


def test_public_view_drops_the_site_id():
    view = share.public_view(BASE)
    assert 'site' not in view and view['host'] == 'example.com' and view['nodes'] == BASE['nodes']


@pytest.fixture
def client(monkeypatch):
    app = Flask(__name__, template_folder='../aicentralv2/templates')
    bp = Blueprint('t', __name__)
    share.register(bp)
    app.register_blueprint(bp, url_prefix='/connect')
    monkeypatch.setattr(share, '_share_of', lambda token: {'token': token, 'site_id': 's', 'client_id': 1, 'days': 30} if token == 'ok' else None)
    monkeypatch.setattr(share, '_view', lambda found: ({'id': 's', 'allowed_host': 'example.com'}, BASE))
    return app.test_client()


def test_unknown_link_is_a_404_and_data_has_no_site_id(client):
    assert client.get('/connect/public/base/nao/data').status_code == 404
    body = client.get('/connect/public/base/ok/data').get_json()
    assert 'site' not in body and body['totals']['sessions'] == 3


def test_screens_only_for_pages_on_the_map(client, monkeypatch):
    from aicentralv2.cadu_connect import reports_site_live
    served = []
    monkeypatch.setattr(reports_site_live, 'screen_response', lambda *args: served.append(args[-1]) or Response(b'img', mimetype='image/webp'))
    assert client.get('/connect/public/base/ok/screen?path=/segredo').status_code == 404
    assert client.get('/connect/public/base/ok/screen?path=/a').status_code == 200 and served == ['/a']


def test_preview_picture_of_the_link(client, monkeypatch):
    from aicentralv2.cadu_connect import reports_site_live
    monkeypatch.setattr(share, '_site', lambda site, owner: {'id': 's', 'label': 'Rede Batista', 'allowed_host': 'example.com'})
    monkeypatch.setattr(reports_site_live, 'screen_file', lambda *args: None)
    page = client.get('/connect/public/base/ok').get_data(as_text=True)
    assert '/connect/public/base/ok/og.jpg?v=' in page and 'summary_large_image' in page
    assert client.get('/connect/public/base/ok/og.jpg').mimetype == 'image/jpeg'
    assert client.get('/connect/public/base/nao/og.jpg').status_code == 404
