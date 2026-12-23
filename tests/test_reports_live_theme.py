"""Look of the 3D view of Ao vivo: what is saved, who saves it and what the public link shows."""
import io
import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from flask import Blueprint, Flask
from PIL import Image

from aicentralv2.cadu_connect import reports_live_theme as theme

CATALOG = (Path(__file__).resolve().parents[1] / 'frontend/reports-v1/hubs/journey/liveTheme.js').read_text()
SITE = uuid4()


def picture(size=(3000, 2000), kind='PNG'):
    output = io.BytesIO()
    Image.new('RGB', size, '#2e90fa').save(output, format=kind)
    return output.getvalue()


@pytest.mark.parametrize('name', ['CHARACTERS', 'FUNNELS', 'SCENES', 'SOUNDS', 'PLACES', 'BLURS'])
def test_screen_and_server_know_the_same_choices(name):
    block = re.search(rf'export const {name} = \[(.*?)\n\];', CATALOG, re.S).group(1)
    assert tuple(re.findall(r"\{id: '(\w+)'", block)) == getattr(theme, name)


def test_unknown_choices_become_the_default():
    assert theme.normalize(None) == theme.DEFAULT
    assert theme.normalize({'characters': ['x', 3], 'funnel': [], 'scene': 'moon', 'color': 'red', 'sound': None,
                            'background': {'kind': 'page', 'path': 'https://evil'}}) == theme.DEFAULT
    assert theme.normalize({'background': {'kind': 'upload', 'id': '../../etc/passwd'}})['background']['kind'] == 'none'
    kept = theme.normalize({'characters': ['patients', 'students', 'students'], 'funnel': 'glass', 'color': '#FF0000', 'flow': True,
                            'confetti': False, 'extra': 1, 'background': {'kind': 'page', 'path': '/cbm', 'place': 'board'}})
    assert kept['characters'] == ['students', 'patients'] and kept['color'] == '#ff0000' and 'extra' not in kept
    by_origin = theme.normalize({'funnel': 'glass', 'color': None, 'flow': False})
    assert by_origin['color'] is None and by_origin['flow'] is False, 'o que foi escolhido não vira o padrão'
    assert kept['background'] == {'kind': 'page', 'path': '/cbm', 'place': 'board', 'blur': 'soft'}


@pytest.fixture
def site(monkeypatch, tmp_path):
    """The routes over a table kept in memory."""
    saved, commits = {}, []

    def rows(sql, params=()):
        if 'to_regclass' in sql:
            return [{'ready': True}]
        if sql.startswith('SELECT theme'):
            return [{'theme': saved[params[0]]}] if params[0] in saved else []
        if 'INSERT' in sql:
            saved[params[0]] = __import__('json').loads(params[2])
            return []
        return [{'allowed_host': 'escola.com.br'}]
    monkeypatch.setattr(theme, '_rows', rows)
    monkeypatch.setattr(theme, '_owned_site', lambda site_id, client_id: None)
    monkeypatch.setattr(theme, '_selection', lambda: {'client_id': 7, 'user_id': 2, 'role': 'admin'})
    monkeypatch.setattr(theme, '_write_guard', lambda selected: None)
    monkeypatch.setattr(theme, 'get_db', lambda: type('Db', (), {'commit': lambda self: commits.append(1)})())
    monkeypatch.setattr(theme, 'login_required_api', lambda view: view)
    monkeypatch.setattr(theme, '_share_of', lambda token: {'site_id': SITE, 'client_id': 7, 'allowed_host': 'escola.com.br',
                                                           'expires_at': datetime.now(timezone.utc)} if token == 'tok' else None)
    app = Flask(__name__)
    app.testing = True
    app.config['REPORTS_LIVE_BACKGROUND_DIR'] = str(tmp_path)
    bp = Blueprint('t', __name__)
    theme.register(bp)
    app.register_blueprint(bp)
    return app.test_client(), saved, commits


URL = f'/api/v2/reports/supertag/sites/{SITE}/live/theme'


def test_saved_look_reaches_the_public_link(site):
    client, _, commits = site
    assert client.get(URL).get_json()['theme'] == theme.DEFAULT
    sent = client.post(f'{URL}/background', data={'image': (io.BytesIO(picture()), 'campus.png')})
    assert sent.status_code == 201
    upload = sent.get_json()['id']
    # Sent but not saved: the team can look at it, the link cannot.
    assert client.get(f'{URL}/background?upload={upload}').status_code == 200
    assert client.get(f'/public/live/tok/live/theme/background?upload={upload}').status_code == 404
    choice = {'characters': ['students'], 'funnel': 'glass', 'background': {'kind': 'upload', 'id': upload}}
    assert client.put(URL, json={'theme': choice}).status_code == 200 and commits
    public = client.get('/public/live/tok/live/theme')
    assert public.get_json()['theme']['characters'] == ['students'] and public.headers['Cache-Control'] == 'no-store'
    served = client.get('/public/live/tok/live/theme/background')
    with Image.open(io.BytesIO(served.data)) as image:
        assert image.format == 'WEBP' and image.width <= 1920 and image.height <= 1200
    assert client.get('/public/live/other/live/theme').status_code == 404
    assert client.get('/public/live/other/live/theme/background').status_code == 404


def test_transparent_picture_gets_a_white_background(site):
    client, _, _ = site
    logo = io.BytesIO()
    Image.new('RGBA', (40, 40), (0, 0, 0, 0)).save(logo, format='PNG')
    logo.seek(0)
    upload = client.post(f'{URL}/background', data={'image': (logo, 'logo.png')}).get_json()['id']
    with Image.open(io.BytesIO(client.get(f'{URL}/background?upload={upload}').data)) as image:
        assert min(image.convert('RGB').getpixel((20, 20))) > 250


def test_refuses_what_is_not_a_picture_or_is_gone(site):
    client, saved, _ = site
    for content in (b'', b'<svg xmlns="http://www.w3.org/2000/svg"/>', b'\x89PNG broken', picture(kind='GIF')):
        assert client.post(f'{URL}/background', data={'image': (io.BytesIO(content), 'a.png')}).status_code == 400
    assert client.put(URL, json={'theme': {'background': {'kind': 'upload', 'id': 'a' * 32}}}).status_code == 400
    assert client.put(URL, json={'theme': 'x'}).status_code == 400 and client.put(URL, json=[]).status_code == 400
    assert not saved


def test_page_background_uses_only_an_existing_screenshot(site, monkeypatch, tmp_path):
    client, _, _ = site
    shot = tmp_path / 'shot.webp'
    Image.new('RGB', (1440, 5000), '#fff').save(shot)
    monkeypatch.setattr(theme, '_page_picture', lambda client_id, host, site_id, path: (shot if path == '/cbm' else None, 9 / 16))
    served = client.get(f'{URL}/background?path=/cbm')
    with Image.open(io.BytesIO(served.data)) as image:
        assert image.size == (1440, 810)
    assert client.get(f'{URL}/background?path=/other').status_code == 404
    assert client.get(f'{URL}/background').status_code == 404


def test_before_the_migration_everyone_has_the_default(site, monkeypatch):
    client, _, _ = site
    monkeypatch.setattr(theme, 'ready', lambda: False)
    assert client.get(URL).get_json()['theme'] == theme.DEFAULT
    assert client.put(URL, json={'theme': {}}).status_code == 409


def test_old_unsaved_pictures_are_taken_away(site, tmp_path):
    import os
    client, _, _ = site
    old, other = tmp_path / f'{SITE}-{"a" * 32}.webp', tmp_path / f'{uuid4()}-{"a" * 32}.webp'
    for file in (old, other):
        file.write_bytes(b'x')
        os.utime(file, (0, 0))
    client.put(URL, json={'theme': {}})
    assert not old.exists() and other.exists()


def test_screen_and_server_have_the_same_default():
    block = re.search(r'export const DEFAULT_THEME = \{(.*?)\n\};', CATALOG, re.S).group(1)
    for field in ('funnel', 'scene', 'color', 'sound'):
        assert re.search(rf"\b{field}: '([^']+)'", block).group(1) == theme.DEFAULT[field]
    assert ('flow: true' in block) is theme.DEFAULT['flow']
