"""The favicon shown in the public links: read by the server, only from the link's own site."""
import io

import pytest
from flask import Flask
from PIL import Image

from aicentralv2.cadu_connect import reports_site_icon as icon


def png(side=128):
    output = io.BytesIO()
    Image.new('RGBA', (side, side), 'red').save(output, format='PNG')
    return output.getvalue()


def test_declared_icons_come_before_the_default_address():
    html = '''<link href="/a.svg" rel="icon" type="image/svg+xml"><link rel="apple-touch-icon" href="/touch.png">
        <link rel=icon href=/b.png><link rel="stylesheet" href="/icon.css"><link rel="icon" href="data:image/png;base64,x">'''
    assert icon.icon_addresses(html, 'https://sol.com/x') == [
        'https://sol.com/b.png', 'https://sol.com/touch.png', 'https://sol.com/a.svg', 'https://sol.com/favicon.ico']


def test_pictures_are_redrawn_and_other_content_is_refused():
    content, mimetype = icon.as_icon(png())
    assert mimetype == 'image/png' and Image.open(io.BytesIO(content)).size == (64, 64)
    assert icon.as_icon(b'<?xml version="1.0"?><!-- x --><svg/>')[1] == 'image/svg+xml'
    for bad in (b'<html>404</html>', b'<!doctype html><body><svg></svg>', b'', png(3000)):
        with pytest.raises(icon.UNREADABLE):
            icon.as_icon(bad)


def test_next_address_when_one_fails_and_none_without_icon(monkeypatch):
    monkeypatch.setattr(icon, 'open_page', lambda url: {'url': url, 'html': '<link rel="icon" href="/x.png">'})
    asked = []

    def download(url, deadline):
        asked.append(url)
        if url.endswith('x.png'):
            raise ValueError
        return png()
    monkeypatch.setattr(icon, '_download', download)
    assert icon.read_icon('sol.com')[1] == 'image/png' and asked == ['https://sol.com/x.png', 'https://sol.com/favicon.ico']
    monkeypatch.setattr(icon, '_download', lambda url, deadline: b'nada')
    assert icon.read_icon('sol.com') is None


def test_response_is_locked_and_has_a_picture_even_without_icon(monkeypatch):
    app = Flask(__name__)
    app.testing = True
    monkeypatch.setattr(icon, 'read_icon', lambda host: None)
    with app.test_request_context():
        response = icon.icon_response('sol.com')
    assert response.mimetype == 'image/svg+xml' and b'<svg' in response.data
    assert 'sandbox' in response.headers['Content-Security-Policy'] and response.headers['X-Content-Type-Options'] == 'nosniff'


def test_both_links_serve_the_icon_of_their_own_site(monkeypatch):
    from flask import Blueprint
    from aicentralv2.cadu_connect import reports_flow_base_share as base, reports_live_share as live
    app = Flask(__name__)
    bp = Blueprint('t', __name__)
    for module in (live, base):
        monkeypatch.setattr(module, '_share_of', lambda token: {'site_id': 's', 'client_id': 1, 'allowed_host': 'sol.com'} if token == 'ok' else None)
        monkeypatch.setattr(module, 'icon_response', lambda host: host)
        module.register(bp)
    monkeypatch.setattr(base, '_site', lambda site, client: {'allowed_host': 'sol.com'})
    app.register_blueprint(bp, url_prefix='/connect')
    for kind in ('live', 'base'):
        assert app.test_client().get(f'/connect/public/{kind}/ok/icon?host=outro.com').get_data(as_text=True) == 'sol.com'
        assert app.test_client().get(f'/connect/public/{kind}/nao/icon').status_code == 404


def test_site_that_moved_to_another_domain_and_slow_site(monkeypatch):
    def moved(url):
        raise icon.OtherDomain('outro.com')
    monkeypatch.setattr(icon, 'open_page', moved)
    monkeypatch.setattr(icon, '_download', lambda url, deadline: png())
    assert icon.read_icon('sol.com')[1] == 'image/png'
    monkeypatch.setattr(icon, 'TOTAL_SECONDS', -1)
    assert icon.read_icon('sol.com') is None


def test_failed_reading_keeps_the_last_icon(monkeypatch):
    monkeypatch.setattr(icon, '_last_good', {})
    readings = iter([None, (b'png', 'image/png'), None])
    monkeypatch.setattr(icon, 'read_icon', lambda host: next(readings))
    assert icon._reading('sol.com') is None
    assert icon._reading('sol.com') == icon._reading('sol.com') == (b'png', 'image/png')


def test_missing_icon_is_asked_again_only_after_the_retry_time(monkeypatch):
    from aicentralv2.cadu_connect import reports_swr as swr
    monkeypatch.setattr(swr, '_cache', {})
    monkeypatch.setattr(icon, '_last_good', {})
    asked = []
    monkeypatch.setattr(icon, 'read_icon', lambda host: asked.append(host))
    app, key = Flask(__name__), ('site-icon', 'sol.com')
    with app.test_request_context():
        icon.icon_response('sol.com')
        icon.icon_response('sol.com')
        assert len(asked) == 1
        swr._cache[key] = (swr._cache[key][0] - icon.RETRY - 1, None)
        icon.icon_response('sol.com')
    assert len(asked) == 2


def test_svg_check_is_quick_on_hostile_content():
    from time import monotonic
    started = monotonic()
    for content in (b'<!---->' * 580 + b'x', b'<?xml ?>' * 500, b' ' * 4096):
        with pytest.raises(icon.UNREADABLE):
            icon.as_icon(content)
    assert monotonic() - started < 1
    svg = b'\xef\xbb\xbf<?xml version="1.0"?>\n<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "x.dtd">\n<!-- a --><!-- b -->\n<svg/>'
    assert icon.as_icon(svg)[1] == 'image/svg+xml'


def test_the_registered_icon_is_found_whatever_the_order_of_the_attributes():
    """centralcomm.media writes href before rel and has no /favicon.ico."""
    from aicentralv2.cadu_connect.reports_supertag import _site_preview
    html = '<title>Sol</title><link href="/img/sol-32.png?v=1" rel="icon" type="image/png" sizes="32x32">'
    assert _site_preview(html, 'https://www.sol.com/') == ('Sol', 'https://www.sol.com/img/sol-32.png?v=1')
    embedded = 'data:image/png;base64,iVBORw0KGgo='
    assert _site_preview(f'<link rel="icon" href="{embedded}">', 'https://www.sol.com/')[1] == embedded
    broken = '<link rel="apple-touch-icon" href="https://[site_url]/t.png">'
    assert _site_preview(html + broken, 'https://www.sol.com/')[1] == 'https://www.sol.com/img/sol-32.png?v=1'
    assert _site_preview('', 'https://www.sol.com/a')[1] == 'https://www.sol.com/favicon.ico'
