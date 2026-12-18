"""Flow public link: the monitored flow as aggregates only, and a link that is really saved."""
import json
from datetime import datetime, timezone
from uuid import uuid4

from flask import Blueprint, Flask

from aicentralv2.cadu_connect import reports_flow_share as share
from aicentralv2.cadu_connect.reports_flow_share import public_flow

FLOW = {'name': 'Matrículas', 'allowed_host': 'redebatista.com'}
JOURNEY = {
    'status': 'ready', 'period_days': 30, 'generated_at': '2026-12-18T12:00:00+00:00',
    'config': {'nodes': [
        {'id': 'meta', 'type': 'source', 'title': 'Meta Ads', 'source': 'meta', 'x': -300, 'y': 0},
        {'id': 'home', 'type': 'page', 'title': 'Início', 'path': '/', 'x': 0, 'y': 0, 'isEntry': True},
        {'id': 'form', 'type': 'form', 'title': 'Inscrição', 'path': '/inscricao', 'x': 300, 'y': 0, 'status': 'planned'},
    ], 'edges': [{'id': 'e1', 'from': 'meta', 'to': 'home'}, {'id': 'e2', 'from': 'home', 'to': 'form'}]},
    'nodes': [{'id': 'meta', 'sessions': 50}, {'id': 'home', 'sessions': 80, 'exits': 60, 'avg_active_ms': 24000},
              {'id': 'form', 'sessions': 0}],
    'edges': [{'id': 'e1', 'from': 'meta', 'to': 'home', 'sessions': 45}, {'id': 'e2', 'from': 'home', 'to': 'form', 'sessions': 0}],
    'origin_landings': [{'platform': 'direct', 'label': 'Acesso direto', 'node_id': 'home', 'sessions': 30, 'drawn': False},
                        {'platform': 'meta', 'label': 'Meta Ads', 'node_id': 'home', 'sessions': 45, 'drawn': True}],
    'origins': [{'origin': 'utm:meta|matriculas-2027-segredo', 'sessions': 45}],
    'suggestions': [{'from': 'home', 'to': 'pagina-sugerida', 'sessions': 3}],
    'outcome': {'sessions': 80, 'converted': 0, 'rate': 0.0}, 'engagement': {'pages_per_session': 1.2},
}


def test_public_flow_draws_steps_connections_and_unclaimed_origins():
    view = public_flow(FLOW, JOURNEY, {'home'})
    nodes = {node['id']: node for node in view['nodes']}
    assert nodes['home']['sessions'] == 80 and nodes['home']['seconds'] == 24 and nodes['home']['image'] is True
    assert nodes['form']['planned'] is True and nodes['form']['sessions'] is None
    assert nodes['origin:direct'] == {**nodes['origin:direct'], 'type': 'source', 'title': 'Acesso direto', 'sessions': 30}
    edges = {(edge['from'], edge['to']): edge['sessions'] for edge in view['edges']}
    assert edges == {('meta', 'home'): 45, ('home', 'form'): 0, ('origin:direct', 'home'): 30}
    assert view['totals'] == {'arrived': 80, 'converted': 0, 'rate': 0.0, 'pages_per_session': 1.2}


def test_public_flow_leaks_no_campaign_or_unrelated_path():
    text = json.dumps(public_flow(FLOW, JOURNEY))
    for secret in ('matriculas-2027-segredo', 'utm:', 'pagina-sugerida'):
        assert secret not in text


def test_create_and_revoke_are_committed(monkeypatch):
    commits = []

    class Db:
        def commit(self):
            commits.append(True)

    now = datetime.now(timezone.utc)
    monkeypatch.setattr(share, '_rows', lambda sql, params=(): [{'token': 'tok', 'expires_at': now, 'created_at': now}]
                        if 'INSERT' in sql else [{'ready': True}] if 'to_regclass' in sql else [])
    monkeypatch.setattr(share, '_selection', lambda: {'client_id': 1, 'user_id': 2})
    monkeypatch.setattr(share, '_write_guard', lambda selected: None)
    monkeypatch.setattr(share, '_flow_row', lambda flow_id, selected: {'status': 'published', 'published_revision': 3, 'revoked_at': None})
    monkeypatch.setattr(share, 'get_db', lambda: Db())
    monkeypatch.setattr(share, 'login_required_api', lambda view: view)  # read when register() runs
    app = Flask(__name__)
    bp = Blueprint('t', __name__)
    share.register(bp)
    app.register_blueprint(bp)
    client = app.test_client()
    flow = uuid4()
    created = client.post(f'/api/v2/reports/flow/flows/{flow}/share', json={'days': 30})
    assert created.status_code == 201 and created.get_json()['share']['url'].endswith('/connect/public/flow/tok')
    assert len(commits) == 1
    assert client.delete(f'/api/v2/reports/flow/flows/{flow}/share').status_code == 200
    assert len(commits) == 2


def test_unpublished_flow_cannot_be_shared(monkeypatch):
    monkeypatch.setattr(share, '_rows', lambda sql, params=(): [{'ready': True}])
    monkeypatch.setattr(share, '_selection', lambda: {'client_id': 1})
    monkeypatch.setattr(share, '_write_guard', lambda selected: None)
    monkeypatch.setattr(share, '_flow_row', lambda flow_id, selected: {'status': 'draft', 'published_revision': None})
    monkeypatch.setattr(share, 'login_required_api', lambda view: view)
    app = Flask(__name__)
    bp = Blueprint('t', __name__)
    share.register(bp)
    app.register_blueprint(bp)
    assert app.test_client().post(f'/api/v2/reports/flow/flows/{uuid4()}/share', json={'days': 30}).status_code == 409


def test_visits_outside_the_drawing_get_their_own_card():
    journey = {**JOURNEY,
               'origin_landings': JOURNEY['origin_landings'] + [{'platform': 'direct', 'label': 'Acesso direto', 'node_id': 'outside:pages', 'sessions': 12, 'drawn': False}],
               'outside_landings': [{'from': 'origin:direct', 'to': 'outside:pages', 'sessions': 12}, {'from': 'meta', 'to': 'outside:pages', 'sessions': 5}]}
    view = public_flow(FLOW, journey)
    nodes = {node['id']: node for node in view['nodes']}
    assert nodes['origin:direct']['sessions'] == 42 and nodes['outside:pages']['sessions'] == 17
    assert nodes['outside:pages']['title'] == 'Outras páginas do site'
    edges = {(edge['from'], edge['to']): edge['sessions'] for edge in view['edges']}
    assert edges[('origin:direct', 'outside:pages')] == 12 and edges[('meta', 'outside:pages')] == 5
