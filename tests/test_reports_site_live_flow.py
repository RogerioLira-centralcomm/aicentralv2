"""Ao vivo (Supervisão): the flow the funnel and the map are drawn from."""
from aicentralv2.cadu_connect.reports_site_live import flow_payload


def row(name, nodes, edges=(), revision=3):
    return {'id': name, 'name': name, 'published_revision': revision, 'config': {'nodes': nodes, 'edges': list(edges)}}


PAGE = {'id': 'a', 'type': 'page', 'title': 'Início', 'path': '/', 'x': 1, 'y': 2, 'extra': 'dropped'}
GOAL = {'id': 'b', 'type': 'conversion', 'title': 'Inscrição', 'path': '/ok', 'host': 'forms.exemplo.com'}


def test_the_flow_someone_built_wins_over_the_observed_one():
    observed = row('Jornada observada · site.com', [PAGE])
    built = row('Matrículas 2027', [PAGE, GOAL], [{'from': 'a', 'to': 'b'}])
    body = flow_payload([observed, built])
    assert body['flow'] == {'id': 'Matrículas 2027', 'name': 'Matrículas 2027', 'revision': 3}
    assert [node['id'] for node in body['nodes']] == ['a', 'b']
    assert body['edges'] == [{'from': 'a', 'to': 'b'}]
    assert 'extra' not in body['nodes'][0]


def test_only_the_observed_flow_is_still_a_flow():
    assert flow_payload([row('Jornada observada · site.com', [PAGE])])['flow']['name'].startswith('Jornada observada')


def test_no_published_flow():
    assert flow_payload([]) == {'flows': [], 'flow': None, 'nodes': [], 'edges': []}


def test_every_flow_of_the_site_is_offered_built_ones_first():
    body = flow_payload([row('Jornada observada · site.com', [PAGE]), row('Matrículas', [PAGE]), row('Rematrícula', [GOAL])])
    assert [(item['name'], item['observed']) for item in body['flows']] == [
        ('Matrículas', False), ('Rematrícula', False), ('Jornada observada · site.com', True)]
    assert body['flows'][1]['nodes'][0]['id'] == 'b'


def test_edges_to_missing_nodes_are_dropped():
    body = flow_payload([row('F', [PAGE], [{'from': 'a', 'to': 'zzz'}])])
    assert body['edges'] == []
