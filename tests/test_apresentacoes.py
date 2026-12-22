"""Apresentações interativas: rota pública, medição pela Super Tag e regras de densidade da skill."""
import os
import re
import subprocess
import sys

import pytest
from flask import Flask

from aicentralv2.apresentacoes import routes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COUNTER = os.path.join(ROOT, '.claude', 'skills', 'apresentacao-interativa', 'scripts', 'contar_palavras.py')
TEMPLATES = os.path.join(ROOT, 'aicentralv2', 'apresentacoes', 'templates', 'apresentacoes')


@pytest.fixture
def client():
    app = Flask(__name__, static_folder=os.path.join(ROOT, 'aicentralv2', 'static'))
    app.register_blueprint(routes.bp)
    return app.test_client()


def test_deck_is_public_and_not_indexed(client):
    response = client.get('/connect/a/ctv-na-pratica')
    assert response.status_code == 200
    assert response.headers['X-Robots-Tag'] == 'noindex, nofollow'
    assert response.headers['Cache-Control'] == 'public, max-age=300'
    html = response.get_data(as_text=True)
    assert '<meta name="robots" content="noindex, nofollow">' in html
    assert 'CTV na prática' in html


def test_unknown_deck_is_404(client):
    assert client.get('/connect/a/nao-existe').status_code == 404


def test_internal_visit_is_not_cached(client):
    response = client.get('/connect/a/ctv-na-pratica?interno=true')
    assert response.headers['Cache-Control'] == 'private, no-store'


def test_supertag_loads_in_head_in_manual_mode(client):
    html = client.get('/connect/a/ctv-na-pratica').get_data(as_text=True)
    head = html.split('</head>', 1)[0]
    tag = re.search(r'<script async src="/v1/supertag.js"[^>]*>', head)
    assert tag, 'Super Tag precisa estar no <head>'
    assert f'data-cadu-site="{routes.SUPERTAG_SITE}"' in tag.group(0)
    assert 'data-cadu-scroll="manual"' in tag.group(0)
    assert 'googletagmanager' not in head[:head.index(tag.group(0))], 'GTM nunca antes da Super Tag'


def test_reading_marks_and_conversion_are_in_the_page(client):
    html = client.get('/connect/a/ctv-na-pratica').get_data(as_text=True)
    assert sorted(int(m) for m in re.findall(r'data-marco="(\d+)"', html)) == [15, 40, 75, 100]
    assert 'data-conversao="falar_executivo"' in html
    assert re.search(r'href="/connect/a/_/ctv-na-pratica/ctv-na-pratica-2026\.pdf\?v=[0-9a-f]{10}" download', html)


def test_assets_exist_and_carry_a_content_version(client):
    html = client.get('/connect/a/ctv-na-pratica').get_data(as_text=True)
    urls = set(re.findall(r'"(/connect/a/_/[^"?]+)\?v=[0-9a-f]{10}"', html))
    assert {'/connect/a/_/motor.css', '/connect/a/_/motor.js', '/connect/a/_/ctv-na-pratica/abertura.mp4'} <= urls
    for url in urls:
        assert client.get(url).status_code == 200, url


def test_has_at_least_one_video(client):
    html = client.get('/connect/a/ctv-na-pratica').get_data(as_text=True)
    video = re.search(r'<video[^>]*>', html).group(0)
    for attr in ('muted', 'playsinline', 'loop', 'poster='):
        assert attr in video


def test_ai_images_carry_the_format_label(client):
    html = client.get('/connect/a/ctv-na-pratica').get_data(as_text=True)
    figures = re.findall(r'<figure>.*?</figure>', html, flags=re.S)
    assert figures
    for figure in figures:
        assert 'Ilustração do formato' in figure


@pytest.mark.parametrize('template', sorted(n for n in os.listdir(TEMPLATES) if n != 'base.html'))
def test_every_screen_respects_the_word_limit(template):
    result = subprocess.run([sys.executable, COUNTER, os.path.join(TEMPLATES, template)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout


def test_media_kit_deck(client):
    """Mídia kit 2027: marcos pelas telas, conversões, executivo no fecho, sem Serasa e com todos os arquivos servidos."""
    response = client.get('/connect/a/centralcomm')
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert sorted(int(m) for m in re.findall(r'data-marco="(\d+)"', html)) == [15, 40, 75, 100]
    assert 'data-conversao="solicitar_plano"' in html and 'data-conversao="falar_executivo"' in html
    assert routes.DECKS['centralcomm']['executivo']['nome'] in html
    assert 'serasa' not in html.lower(), 'Serasa saiu do kit a pedido'
    assert 'id="relatorios"' in html, 'tela de Relatórios e Área do Cliente'
    urls = set(re.findall(r'"(/connect/a/_/[^"?]+)\?v=[0-9a-f]{10}"', html))
    assert '/connect/a/_/centralcomm/abertura.mp4' in urls
    for url in urls:
        assert client.get(url).status_code == 200, url


def test_media_kit_does_not_mention_cadu(client):
    """Pedido de 2026-12-21: o link do kit não fala do Cadu (os atributos data-cadu-* da Super Tag não contam)."""
    html = client.get('/connect/a/centralcomm').get_data(as_text=True)
    sem_tag = re.sub(r'data-cadu-[a-z-]+="[^"]*"', '', html)
    assert 'cadu' not in sem_tag.lower()


def test_pricing_page_discounts_and_honest_labels(client):
    """Planos da Super Tag: marca do produto, 40% e 50% de desconto em todas as faixas e nada pronto que ainda não existe."""
    response = client.get('/connect/a/planos')
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'connect-icon.png' in html and 'Reports' not in html and f'data-cadu-site="{routes.SUPERTAG_SITE}"' in html
    table = re.search(r'<table class="precos">.*?</table>', html, flags=re.S).group(0)
    values = [float(v.replace('.', '').replace(',', '.')) for v in re.findall(r'<td>([\d.]+,\d\d)</td>', table)]
    assert len(values) == 6 * 2 * 3
    for month, year, two_years in zip(values[::3], values[1::3], values[2::3]):
        assert year == pytest.approx(month * 0.6) and two_years == pytest.approx(month * 0.5)
    assert 'R$ 2.858,40 por ano' in html and 'R$ 7.178,40 por ano' in html
    for feature in ('Alertas por webhook', 'MCP e chave de API', 'Análise de página com IA'):
        row = re.search(rf'<th scope="row">{feature}.*?</tr>', html, flags=re.S).group(0)
        assert 'Em breve' in row and 'Incluído' not in row
    for title in ('MCP nos seus agentes', 'Webhooks para eventos'):
        assert re.search(rf'<h3>{title} <small class="breve">Em breve</small></h3>', html), title
    image = re.search(r'og:image" content="https?://[^/]+(/connect/a/planos/og\.jpg\?v=\d+)"', html).group(1)
    assert client.get(image).mimetype == 'image/jpeg'
    for internal in ('margem', 'custo de', 'Batista', 'Energy Future'):
        assert internal.lower() not in html.lower()
    for url in set(re.findall(r'"(/connect/a/_/[^"?]+)\?v=[0-9a-f]{10}"', html)):
        assert client.get(url).status_code == 200, url


@pytest.mark.parametrize('slug', ['centralcomm', 'ctv-na-pratica'])
def test_presentation_video_slot(client, slug, monkeypatch):
    """Sem o MP4 o cliente não vê a tela e a equipe vê o espaço; com o MP4 todos veem o player."""
    arquivo = routes.DECKS[slug]['video']['arquivo']
    monkeypatch.setitem(routes.DECKS[slug]['video'], 'arquivo', f'{slug}/video-que-nao-existe.mp4')
    publico = client.get(f'/connect/a/{slug}').get_data(as_text=True)
    assert 'id="video"' not in publico and 'href="#numeros">Começar' in publico
    equipe = client.get(f'/connect/a/{slug}?interno=true').get_data(as_text=True)
    assert 'Espaço do vídeo' in equipe and 'data-apresentacao' not in equipe
    monkeypatch.setitem(routes.DECKS[slug]['video'], 'arquivo', f'{slug}/abertura.mp4')
    pronto = client.get(f'/connect/a/{slug}').get_data(as_text=True)
    assert 'data-apresentacao' in pronto and 'Espaço do vídeo' not in pronto and 'href="#video">Começar' in pronto
    assert arquivo.startswith(f'{slug}/')


@pytest.mark.parametrize('slug', ['centralcomm', 'ctv-na-pratica'])
def test_indicator_dashboards_by_channel_or_format(client, slug):
    """Cada canal ou formato tem painel próprio, só de mídia, com números marcados como exemplo e pouco texto."""
    from aicentralv2.apresentacoes.indicadores import INDICADORES
    html = client.get(f'/connect/a/{slug}').get_data(as_text=True)
    section = re.search(r'<section[^>]*id="indicadores".*?</section>', html, re.S).group(0)
    paineis = INDICADORES[slug]['paineis']
    assert section.count('role="tab"') == section.count('role="tabpanel"') == len(paineis) == len({p['id'] for p in paineis})
    assert 'Números de exemplo' in section and 'Super Tag' not in section
    icons = set(re.findall(r'<symbol[^>]*id="(i-[^"]+)"|id="(i-[^"]+)"', html))
    for p in paineis:
        assert any(f"i-{p['icone']}" in pair for pair in icons), p['icone']
        assert len(p['numeros']) == 3 and len(p['formatos']) == 3
        words = ' '.join([p['pergunta'], p['grafico']['titulo'], *(' '.join(x) for x in p['numeros']), *(' '.join(x) for x in p['formatos'])]).split()
        assert len(words) <= 40, (p['id'], len(words))
    assert len({tuple(r for r, _ in p['numeros']) for p in paineis}) == len(paineis), 'cada painel tem indicadores próprios'
