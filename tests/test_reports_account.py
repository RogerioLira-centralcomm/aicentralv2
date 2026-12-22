"""Conta na Super Tag: lê e grava pelo Workspace, sem devolver o que a tela não usa."""
from unittest import mock

import pytest
from flask import Flask

from aicentralv2.cadu_connect import reports_account
from aicentralv2.cadu_connect.routes import bp as connect
from aicentralv2.cadu_workspace import routes as workspace

API = '/connect/api/v2/reports/account'


@pytest.fixture
def client(monkeypatch):
    app = Flask(__name__)
    app.config.update(SECRET_KEY='test', TESTING=True)
    app.register_blueprint(workspace.bp)
    app.register_blueprint(connect)
    monkeypatch.setattr(reports_account, '_selection', lambda *_: {'client_id': 99, 'role': 'viewer'})
    client = app.test_client()
    with client.session_transaction() as session:
        session.update(user_id=7, cliente_id=12, family_csrf='known', user_type='admin', user_name='Ana')
    return client


def read(client, section, **account):
    data = {'people': [], 'invites': [], 'plan': {}, 'position': {'secret': 1}, **account}
    with mock.patch.object(workspace, '_php_account_data', return_value=data) as source, \
            mock.patch.object(workspace, '_workspace_settings_data', return_value={'organization': {'nome_fantasia': 'Acme', 'margem': 9}, 'current_user': {}, 'states': []}), \
            mock.patch.object(workspace, '_workspace_credit_requests', return_value=[]), \
            mock.patch.object(workspace, '_workspace_billing_data', return_value={'summary': {}, 'invoices': [{'number': 'F1'}]}), \
            mock.patch('aicentralv2.cadu_billing_catalog.load_packages', return_value=[{'slug': 'x'}]):
        response = client.get(f'{API}/{section}')
    assert response.status_code == 200, response.get_data(as_text=True)
    assert source.call_args.args[0] == 12  # the company of who signed in, not the account in the picker
    return response.get_json()


@pytest.mark.parametrize('section', reports_account.SECTIONS)
def test_each_section_sends_only_its_fields(client, section):
    body = read(client, section)
    assert set(body['account']) == {*reports_account.SHARED_FIELDS, *reports_account.FIELDS[section], *(['plan'] if section == 'plano' else [])}
    assert body['account']['organization'] == {'nome_fantasia': 'Acme'} and body['admin'] is True


def test_invite_token_and_plan_notes_stay_on_the_server(client):
    team = read(client, 'equipe', invites=[{'id': 1, 'email': 'a@example.com', 'invite_token': 'segredo', 'status': 'pending'}])
    assert 'segredo' not in str(team)
    plan = read(client, 'plano', plan={'plan_definition_name': 'Equipe', 'pd_tokens_monthly_limit': 10, 'margin': 3})['account']['plan']
    assert plan == {'name': 'Equipe', 'status': '', 'tokens_monthly': 10, 'ends_on': None}


def test_unknown_section_is_not_found(client):
    assert client.get(f'{API}/margens').status_code == 404


def test_writes_keep_the_workspace_rules(client):
    with mock.patch('aicentralv2.db.criar_invite') as create:
        refused = client.post(f'{API}/equipe/convites', data={'email': 'p@example.com'})
        assert refused.status_code == 403 and refused.get_json()['error']
        with client.session_transaction() as session:
            session['user_type'] = 'client'
        assert client.post(f'{API}/equipe/convites', data={'_csrf': 'known', 'email': 'p@example.com'}).status_code == 403
        create.assert_not_called()


def test_invite_is_cancelled_without_leaving_the_super_tag(client):
    with mock.patch('aicentralv2.db.obter_invite_por_id', return_value={'id': 4, 'id_cliente': 12, 'status': 'pending'}), \
            mock.patch('aicentralv2.db.cancelar_invite', return_value=True) as cancel:
        response = client.post(f'{API}/equipe/convites/4/cancelar', data={'_csrf': 'known'})
    assert response.status_code == 200 and response.get_json() == {'ok': True}
    cancel.assert_called_once_with(4)


def test_buying_tokens_needs_the_session_token(client):
    assert client.post(f'{API}/creditos', json={'package_slug': 'x'}).status_code == 403
