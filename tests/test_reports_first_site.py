"""First access with one address: the name taken from the title, who may register, and what is created (throwaway Postgres)."""
import contextlib
import os
import uuid
from pathlib import Path
from unittest import mock

import psycopg
import pytest
from flask import Blueprint, Flask
from psycopg.rows import dict_row

from aicentralv2.cadu_connect import reports_first_site as first
from aicentralv2.cadu_connect import reports_site_setup as setup

ROOT = Path(__file__).resolve().parents[1]
_REAL_CONNECT = psycopg.connect
URL = '/connect/api/v2/reports/first-site'
FORM = {'label': 'Colégio Sol', 'allowed_host': 'www.colegiosol.com.br', 'objective': 'enrollment', 'description': 'Escola'}


@pytest.mark.parametrize('title,host,brand,expected', [
    ('Colégio Sol | Início', 'www.colegiosol.com.br', '', 'Colégio Sol'),
    ('Matrículas 2027 abertas - Colégio Sol', 'colegiosol.com.br', '', 'Colégio Sol'),
    ('Início', 'colegiosol.com.br', '', 'Colegiosol'),
    ('Home', 'loja.padaria.com', '', 'Padaria'),
    ('Pães artesanais em Curitiba | Entrega no dia', 'padariasol.com', 'Padaria Sol', 'Padaria Sol'),
    ('Pré-vestibular Alfa: aulas ao vivo', 'x.edu.br', '', 'Pré-vestibular Alfa'),
    ('', 'www.exemplo.com.br', '', 'Exemplo'),
    ('Uma frase muito longa que alguém colocou no título da página inicial do próprio site', 'z.com', '', 'Uma frase muito longa que alguém colocou no título'),
])
def test_name_comes_short_from_the_title(title, host, brand, expected):
    assert setup.site_name(title, host, brand) == expected


NEW = {'in_use': False, 'revoked_at': None, 'known': False, 'has_admin': False, 'role': None, 'access_scope': None}


@pytest.mark.parametrize('change,expected', [
    ({}, True), ({'in_use': True}, False), ({'has_admin': True}, False), ({'known': True, 'role': 'member', 'access_scope': 'all'}, True),
    ({'known': True, 'role': 'member', 'access_scope': 'all', 'has_admin': True}, True), ({'known': True, 'role': 'viewer', 'access_scope': 'all'}, False),
    ({'known': True, 'role': 'member', 'access_scope': 'shared'}, False), ({'known': True, 'role': 'admin', 'access_scope': 'all', 'revoked_at': 'x'}, False)])
def test_nobody_gives_themselves_access_to_an_account_in_use(change, expected):
    assert first._allowed({**NEW, **change}) is expected
    assert first._allowed(None) is False


class Uncommitted:
    def __init__(self, conn):
        self.conn = conn

    def cursor(self, **options):
        return self.conn.cursor(**options)

    def commit(self):
        pass

    rollback = commit


MODULES = ('cadu_connect.reports_v1', 'cadu_connect.reports_first_site', 'cadu_connect.reports_access', 'cadu_connect.reports_supertag',
           'cadu_connect.reports_site_setup', 'cadu_family.repository')


@pytest.fixture
def db():
    url = os.getenv('CX_TEST_DATABASE_URL')
    if not url:
        pytest.skip('CX_TEST_DATABASE_URL não definida')
    conn = _REAL_CONNECT(url, connect_timeout=3, row_factory=dict_row)
    schema = f'first_site_test_{uuid.uuid4().hex[:8]}'
    conn.execute(f'CREATE SCHEMA {schema}')
    conn.execute(f'SET search_path TO {schema}')
    conn.execute((ROOT / 'tests/fixtures/reports_first_site_schema.sql').read_text())
    conn.execute((ROOT / 'migrations/create_reports_site_monitor.sql').read_text())
    conn.execute("INSERT INTO tbl_cliente (id_cliente,razao_social,nome_fantasia,pessoa,status) VALUES (7,'Sol','Sol','J',TRUE)")
    for person in (5, 6):
        conn.execute("INSERT INTO tbl_contato_cliente (id_contato_cliente,nome_completo,email,pk_id_tbl_cliente,status) VALUES (%s,'Ana',%s,7,TRUE)", (person, f'p{person}@sol.com'))
    fake = Uncommitted(conn)
    try:
        with contextlib.ExitStack() as stack:
            for module in MODULES:
                stack.enter_context(mock.patch(f'aicentralv2.{module}.get_db', return_value=fake))
            # The throwaway schema is not "public": the readiness questions answer yes.
            stack.enter_context(mock.patch('aicentralv2.cadu_connect.reports_access.authorized_clients', side_effect=lambda: conn.execute(
                'SELECT client_id AS id,role,access_scope FROM cadu_reports_client_memberships WHERE user_id=%s AND revoked_at IS NULL', (conn.person,)).fetchall()))
            conn_person(conn, 5)
            yield conn
    finally:
        conn.rollback()
        conn.close()


def conn_person(conn, person):
    conn.person = person


@pytest.fixture
def client():
    app = Flask(__name__)
    app.config.update(SECRET_KEY='k', CONNECT_URL='https://r.test', TESTING=True)
    bp = Blueprint('reports', __name__, url_prefix='/connect')
    first.register(bp)
    app.register_blueprint(bp)
    return app.test_client()


def send(client, db, body, person=5, token='t'):
    conn_person(db, person)
    with client.session_transaction() as session:
        session.update(user_id=person, family_csrf='t')
    return client.post(f'{URL}/sites', json=body, headers={'X-CSRF-Token': token})


def count(db, table):
    return db.execute(f'SELECT COUNT(*) AS n FROM {table}').fetchone()['n']


def test_one_address_creates_access_client_site_and_project(db, client):
    answer = send(client, db, FORM)
    assert answer.status_code == 201, answer.json
    site = answer.json['site']
    assert (site['label'], site['allowed_host']) == ('Colégio Sol', 'www.colegiosol.com.br') and site['public_id'] in site['snippet']
    assert db.execute('SELECT role,access_scope,revoked_at FROM cadu_reports_client_memberships').fetchall() == [{'role': 'admin', 'access_scope': 'all', 'revoked_at': None}]
    customer = db.execute('SELECT id,name,slug FROM cadu_reports_customers').fetchone()
    assert (customer['name'], customer['slug'], site['customer_id']) == ('Colégio Sol', 'colegio-sol', customer['id'])
    project = db.execute('SELECT id::text AS id,nome,tipo FROM cadu_ci_projetos').fetchone()
    assert (project['nome'], project['tipo']) == ('Colégio Sol', 'projeto')
    link = db.execute('SELECT site_id::text AS site,project_ref FROM cadu_reports_workspace_links').fetchone()
    assert link == {'site': site['id'], 'project_ref': f"ci:{project['id']}"} and count(db, 'cadu_family_project_access') == 1
    assert db.execute('SELECT objective FROM cadu_reports_site_setup').fetchone()['objective'] == 'enrollment'
    # Second click, and a colleague arriving after: nothing else is created.
    assert send(client, db, FORM).status_code == 403
    assert send(client, db, {**FORM, 'allowed_host': 'outro.com.br'}, person=6).status_code == 403
    assert count(db, 'cadu_reports_supertag_sites') == 1 and count(db, 'cadu_reports_client_memberships') == 1


def test_a_plan_without_room_keeps_the_site_and_creates_no_project(db, client):
    db.execute("INSERT INTO cadu_ci_projetos (id,id_cliente,criado_por,nome,tipo,status) VALUES (%s,7,5,'Outro','projeto','ativo')", (str(uuid.uuid4()),))
    assert send(client, db, FORM).status_code == 201
    assert count(db, 'cadu_reports_supertag_sites') == 1 and count(db, 'cadu_reports_workspace_links') == 0


def test_a_member_of_an_empty_account_becomes_its_administrator(db, client):
    db.execute("INSERT INTO cadu_reports_client_memberships (client_id,user_id,role) VALUES (7,5,'member'),(7,6,'member')")
    assert send(client, db, FORM).status_code == 201
    assert db.execute('SELECT user_id,role FROM cadu_reports_client_memberships ORDER BY user_id').fetchall() == [{'user_id': 5, 'role': 'admin'}, {'user_id': 6, 'role': 'member'}]


def test_removed_access_is_not_taken_back(db, client):
    db.execute("INSERT INTO cadu_reports_client_memberships (client_id,user_id,role,revoked_at) VALUES (7,5,'admin',NOW())")
    assert send(client, db, FORM).status_code == 403
    assert count(db, 'cadu_reports_supertag_sites') == 0


def test_reading_is_signed_for_the_account_and_a_wrong_request_creates_nothing(db, client):
    found = {'reachable': True, 'host': 'www.colegiosol.com.br', 'title': 'Colégio Sol', 'items': {}}
    with client.session_transaction() as session:
        session.update(user_id=5, family_csrf='t')
    with mock.patch.object(setup, 'read_site', return_value=found):
        token = client.get(f'{URL}/site-read?url=x').json['token']
    with mock.patch.object(setup, 'read_site', side_effect=setup.OtherDomain('novo.com.br')):
        assert client.get(f'{URL}/site-read?url=x').json == {'redirect_to': 'novo.com.br'}
    for body, token_sent, status in ((FORM, 'x', 403), ({**FORM, 'label': ' '}, 't', 400), ({**FORM, 'objective': 'x'}, 't', 400), ({**FORM, 'customer_id': 3}, 't', 400)):
        assert send(client, db, body, token=token_sent).status_code == status
    assert count(db, 'cadu_reports_supertag_sites') == 0 and count(db, 'cadu_reports_client_memberships') == 0
    assert send(client, db, {**FORM, 'reading': token}).status_code == 201
    assert db.execute('SELECT reading FROM cadu_reports_site_setup').fetchone()['reading'] == found


# ---- the pages that lead there, and the internal notice

def app_as(state):
    from aicentralv2.cadu_connect import reports_v1
    app = Flask(__name__, template_folder=str(ROOT / 'aicentralv2/templates'))
    app.config.update(SECRET_KEY='k', TESTING=True)
    bp = Blueprint('reports', __name__, url_prefix='/connect')
    reports_v1.register(bp) if hasattr(reports_v1, 'register') else reports_v1.register_reports_v1(bp)
    app.register_blueprint(bp)
    http = app.test_client()
    with http.session_transaction() as session:
        session['user_id'] = 5
    return http, mock.patch.object(first, 'state', return_value=state), mock.patch.object(reports_v1, 'render_template', return_value='tela'), \
        mock.patch.object(reports_v1, '_rows', return_value=[{'name': 'Sol'}])


def test_without_access_the_app_opens_on_the_first_site_instead_of_an_error():
    state = {'allowed': True, 'client_id': 7, 'client_name': 'Sol'}
    http, *patches = app_as(state)
    with patches[0], patches[1], patches[2]:
        assert http.get('/connect/app').status_code == 200
        boot = http.get('/connect/api/v2/reports/bootstrap').json
    assert boot['first_site'] == state and boot['ready'] is False and boot['csrf']


def test_internal_notices_go_once_through_the_connector_with_the_team_in_copy():
    from aicentralv2.email_area_cc import CC_CADASTRO_CADU, EMAIL_APOLO, EMAIL_DEMETRIUS
    from aicentralv2.services import brevo_service, onboarding_comercial as notice
    app = Flask(__name__, template_folder=str(ROOT / 'aicentralv2/templates'))
    user = {'nome_completo': 'Ana', 'email': 'ana@sol.com', 'pk_id_tbl_cliente': 7}
    owner = {'nome_completo': 'Demetrius Decottignies', 'email': EMAIL_DEMETRIUS}
    answers = {'perfil': 'agencia', 'empresa': 'Sol', 'cargo': None, 'telefone': '31 9', 'objetivo': 'Leads'}
    with app.test_request_context(), mock.patch.object(brevo_service.BrevoService, 'enviar_email', return_value={'success': True}) as send, \
            mock.patch('aicentralv2.email_service.record_workspace_email_event') as log:
        assert notice.enviar_notificacao_cadastro(usuario=user, executivo=owner)['success']
        assert notice.enviar_notificacao_demetrius(usuario=user, onboarding=answers, executivo=owner)['success']
        notice.enviar_notificacao_cadastro(usuario=user, executivo=None)
        notice.enviar_notificacao_cadastro(usuario=user, executivo={'nome_completo': 'Apolo', 'email': EMAIL_APOLO.upper()})
    account, onboarding, nobody, copied = [call.kwargs for call in send.call_args_list]
    assert (account['to_email'], account['cc_email']) == (EMAIL_DEMETRIUS, CC_CADASTRO_CADU)
    assert all(text in account['html_content'] for text in ('Ana', 'ana@sol.com', 'Demetrius Decottignies', 'formulário'))
    assert all(text in onboarding['html_content'] for text in ('Agência', 'Sol', 'Não informado', '31 9', 'Leads'))
    assert nobody['to_email'] == EMAIL_DEMETRIUS and copied['to_email'] == EMAIL_APOLO and EMAIL_APOLO not in copied['cc_email']
    assert [call.kwargs['event_type'] for call in log.call_args_list][:2] == ['workspace.new_account_internal', 'workspace.onboarding_completed_internal']
