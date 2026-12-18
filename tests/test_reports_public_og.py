"""Preview pictures of the public links: drawn from the aggregates, 1200x630, with no data or with the full flow."""
import io

from PIL import Image

from aicentralv2.cadu_connect.reports_flow_share import public_flow
from aicentralv2.cadu_connect.reports_public_og import flow_card, live_card
from tests.test_reports_flow_share import FLOW, JOURNEY


def _size(body):
    with Image.open(io.BytesIO(body)) as image:
        return image.format, image.size


def test_flow_card_draws_the_flow_and_survives_an_empty_one():
    assert _size(flow_card(public_flow(FLOW, JOURNEY))) == ('PNG', (1200, 630))
    assert _size(flow_card({'flow': {'name': 'Novo'}, 'nodes': [], 'edges': []})) == ('PNG', (1200, 630))


def test_flow_card_ignores_a_missing_screen():
    view = public_flow(FLOW, JOURNEY, {'home'})
    assert _size(flow_card(view, {'home': '/nao/existe.png'})) == ('PNG', (1200, 630))


def test_live_card_with_and_without_people():
    view = {'totals': {'active': 3, 'people': 20, 'with_signal': 2},
            'pages': [{'name': 'Início', 'people': 2}, {'name': 'Matrículas', 'people': 1}]}
    assert _size(live_card(view, 'Rede Batista', 'redebatista.com')) == ('PNG', (1200, 630))
    assert _size(live_card({'totals': {}, 'pages': []}, None, 'redebatista.com')) == ('PNG', (1200, 630))
