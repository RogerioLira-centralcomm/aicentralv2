"""Preview pictures of the Super Tag links: one look for every site, with or without screenshots, and never a secret."""
import io

import pytest
from flask import Blueprint, Flask
from PIL import Image

from aicentralv2.cadu_connect import report_public, reports_public_og as og


def _size(body):
    with Image.open(io.BytesIO(body)) as image:
        return image.format, image.size


@pytest.fixture
def shot(tmp_path):
    path = tmp_path / 'page.webp'
    Image.new('RGB', (390, 3000), (180, 35, 24)).save(path)
    return path


def test_every_card_is_a_light_1200x630_picture(shot):
    broken = shot.parent / 'missing.webp'
    cards = [og.live_card('Rede Batista', 'redebatista.com', [shot, shot]), og.live_card('Rede Batista', 'redebatista.com', [shot]),
             og.live_card(None, 'redebatista.com'), og.flow_card('Fluxo', 'Matrículas 2027', 'redebatista.com', shot),
             og.flow_card('Fluxo do site', 'redebatista.com', 'redebatista.com', broken), og.report_card('Matrículas 2027', 'Rede Batista'),
             og.link_test_card('redebatista.com', 'Teste de 22/12/2026', shot), og.link_test_card('redebatista.com', '', None, broken),
             og.locked_card('Relatório protegido', 'Peça a senha a quem enviou')]
    for card in cards:
        assert _size(card) == ('JPEG', (1200, 630)) and len(card) < 300_000   # WhatsApp drops heavy pictures


def test_long_names_stay_inside_the_text_area():
    from PIL import ImageDraw
    draw = ImageDraw.Draw(Image.new('RGB', (10, 10)))
    for name in ('Colégio Presbiteriano Mackenzie Internacional de Belo Horizonte e Região Metropolitana', 'supercalifragilisticoexpialidoso.edu.br', 'A'):
        _, font, lines = og._title(draw, name, og.TEXT_WIDTH)
        assert 1 <= len(lines) <= 3 and all(draw.textlength(line, font=font) <= og.TEXT_WIDTH * og.S for line in lines)


def _report_client(monkeypatch, locked):
    seen = []
    monkeypatch.setattr(report_public, 'login_required', lambda view: view)
    monkeypatch.setattr(report_public, 'report_card', lambda *args: seen.append(args) or b'report')
    monkeypatch.setattr(report_public, 'locked_card', lambda *args: seen.append(args) or b'locked')
    monkeypatch.setattr(og, '_cache', {})

    def rows(sql, params=()):
        if 'information_schema' in sql:
            return [{'x': 1}]
        if 'workspace_versions' in sql:
            return [{'snapshot': {'document': {'brand_name': 'Rede Batista'}}}] if params == (5, 3) else []
        return [{'id': 5, 'published_revision': 3, 'campaign_name': 'Campanha Secreta', 'document': {'brand_name': 'Rascunho'}, 'locked': locked}] if params == ('ok',) else []
    app, bp = Flask(__name__), Blueprint('t', __name__)
    report_public.register(bp, rows)
    app.register_blueprint(bp, url_prefix='/connect')
    return app.test_client(), seen


def test_password_report_says_nothing_about_the_campaign(monkeypatch):
    client, seen = _report_client(monkeypatch, True)
    assert client.get('/connect/r/ok/og.jpg').data == b'locked'
    assert 'Secreta' not in str(seen) and 'Batista' not in str(seen)


def test_open_report_shows_its_name_and_unknown_link_is_a_404(monkeypatch):
    client, seen = _report_client(monkeypatch, False)
    first = client.get('/connect/r/ok/og.jpg')
    assert first.data == b'report' and first.mimetype == 'image/jpeg' and seen == [('Campanha Secreta', 'Rede Batista')]
    client.get('/connect/r/ok/og.jpg')
    assert len(seen) == 1                                       # drawn once an hour, whoever asks
    assert client.get('/connect/r/outro/og.jpg').status_code == 404
