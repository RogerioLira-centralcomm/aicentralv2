"""Super Tag send links: one address per contact (?cl=), its code in the event attribution and the per-link reading."""
import json
import uuid
from datetime import datetime, timezone
from unittest import mock

import pytest
from flask import Blueprint, Flask
from werkzeug.exceptions import BadRequest, HTTPException

from aicentralv2.cadu_connect import reports_supertag
from aicentralv2.cadu_connect import reports_supertag_links as links
from tests.test_reports_supertag import FakeDb, raw_event

SITE_ID = str(uuid.uuid4())
SITE = {'id': SITE_ID, 'client_id': 7, 'public_id': 'pub', 'allowed_host': 'centralcomm.media', 'config': {'scroll_marks': [15, 40]},
        'config_version': 1}


@pytest.fixture
def app():
    flask_app = Flask(__name__)
    flask_app.config['SECRET_KEY'] = 'test-secret'
    bp = Blueprint('reports', __name__, url_prefix='/connect')
    links.register(bp)
    flask_app.register_blueprint(bp)
    return flask_app


def _client(app):
    client = app.test_client()
    with client.session_transaction() as sess:
        sess['user_id'] = 1
        sess['family_csrf'] = 'csrf'
    return client


# ---------------------------------------------------------------- attribution

def test_link_code_travels_in_the_attribution():
    stored = reports_supertag._event(raw_event(attribution={'link': 'Ab3_d-9x', 'utm_source': 'email'}), SITE)
    assert json.loads(stored[9]) == {'link': 'Ab3_d-9x', 'utm_source': 'email'}


@pytest.mark.parametrize('code', ['abc', 'a' * 25, 'ana@x.com', 'abc def1', 12345678, ['abcdefgh']])
def test_odd_link_codes_are_refused(code):
    with pytest.raises(BadRequest):
        reports_supertag._event(raw_event(attribution={'link': code}), SITE)


# ---------------------------------------------------------------- addresses

@pytest.mark.parametrize('value,expected', [
    ('/a/ctv-na-pratica', 'https://centralcomm.media/a/ctv-na-pratica'),
    ('www.centralcomm.media/pdooh-max', 'https://www.centralcomm.media/pdooh-max'),
    ('https://Reports.CentralComm.media/connect/a/ctv?x=1&cl=velho#topo', 'https://reports.centralcomm.media/connect/a/ctv?x=1'),
    ('https://centralcomm.media', 'https://centralcomm.media/'),
])
def test_page_addresses_are_normalized(value, expected):
    assert links.clean_page_url(value, 'centralcomm.media') == expected


@pytest.mark.parametrize('value', ['', None, 'https://outro.com/a', 'ftp://centralcomm.media/a', 'https://user:pw@centralcomm.media/',
                                   'https://centralcomm.media.evil.com/', 'x' * 1200])
def test_pages_outside_the_site_are_refused(value):
    with pytest.raises(HTTPException):
        links.clean_page_url(value, 'centralcomm.media')


def test_link_url_keeps_an_existing_query():
    assert links.link_url('https://a.com/p', 'abcdef12') == 'https://a.com/p?cl=abcdef12'
    assert links.link_url('https://a.com/p?x=1', 'abcdef12') == 'https://a.com/p?x=1&cl=abcdef12'


# ---------------------------------------------------------------- funnel

def test_funnel_counts_contacts_per_mark():
    rows = [{'visits': 2, 'max_depth': 100, 'conversions': 1}, {'visits': 1, 'max_depth': 40, 'conversions': 0},
            {'visits': 0, 'max_depth': None, 'conversions': 0}, {'visits': 1, 'max_depth': None, 'conversions': 0}]
    steps = links.funnel(rows, [15, 25, 40, 50, 75, 100])
    assert [(step['label'], step['count']) for step in steps] == [
        ('Abriu', 3), ('15%', 2), ('25%', 2), ('40%', 2), ('50%', 1), ('75%', 1), ('Fim', 1), ('Converteu', 1)]


# ---------------------------------------------------------------- endpoints

def _answer(created, metrics=()):
    def answer(sql, params=()):
        if 'to_regclass' in sql:
            return [{'ready': True}]
        if 'FROM cadu_reports_supertag_sites' in sql:
            return [SITE]
        if sql.lstrip().startswith('INSERT INTO cadu_reports_supertag_links'):
            created['params'] = params
            return [{'id': params[0], 'code': params[1], 'page_url': params[4], 'company': params[5], 'contact_name_enc': params[6],
                     'contact_email_enc': params[7], 'note': params[8], 'created_at': datetime.now(timezone.utc), 'archived_at': None}]
        if 'SELECT 1 AS taken' in sql:
            return []
        if 'FROM cadu_reports_supertag_links WHERE site_id' in sql:
            return created.get('rows', [])
        if 'WITH ev AS' in sql:
            created['metrics_params'] = params
            return list(metrics)
        return []
    return answer


def test_create_encrypts_the_contact_and_answers_the_full_link(app):
    created = {}
    with mock.patch.object(links, '_selection', return_value={'client_id': 7, 'role': 'admin'}), \
            mock.patch.object(links, '_rows', side_effect=_answer(created)), mock.patch.object(links, 'get_db', return_value=FakeDb()):
        response = _client(app).post(f'/connect/api/v2/reports/supertag/sites/{SITE_ID}/links', headers={'X-CSRF-Token': 'csrf'},
            json={'page_url': '/a/ctv', 'company': '  Banco  Exemplo ', 'contact_name': 'Ana Souza', 'contact_email': 'Ana@Exemplo.com'})
    assert response.status_code == 201, response.get_json()
    link = response.get_json()['link']
    assert link['url'].startswith('https://centralcomm.media/a/ctv?cl=') and link['company'] == 'Banco Exemplo'
    assert (link['contact_name'], link['contact_email']) == ('Ana Souza', 'ana@exemplo.com')
    params = created['params']
    assert 'Ana' not in str(params[6]) and 'exemplo' not in str(params[7])


@pytest.mark.parametrize('payload', [{'page_url': '/a', 'company': ''}, {'page_url': 'https://outro.com/a', 'company': 'X'},
                                     {'page_url': '/a', 'company': 'X', 'contact_email': 'sem-arroba'},
                                     {'page_url': '/a', 'company': 'X', 'extra': 1}])
def test_create_refuses_bad_input(payload, app):
    created = {}
    with mock.patch.object(links, '_selection', return_value={'client_id': 7, 'role': 'admin'}), \
            mock.patch.object(links, '_rows', side_effect=_answer(created)), mock.patch.object(links, 'get_db', return_value=FakeDb()):
        response = _client(app).post(f'/connect/api/v2/reports/supertag/sites/{SITE_ID}/links', headers={'X-CSRF-Token': 'csrf'}, json=payload)
    assert response.status_code == 400 and 'params' not in created


def test_viewers_cannot_create(app):
    with mock.patch.object(links, '_selection', return_value={'client_id': 7, 'role': 'viewer'}):
        response = _client(app).post(f'/connect/api/v2/reports/supertag/sites/{SITE_ID}/links', headers={'X-CSRF-Token': 'csrf'},
                                     json={'page_url': '/a', 'company': 'X'})
    assert response.status_code == 403


def test_list_masks_contacts_for_viewers_and_reads_metrics_per_code(app):
    from aicentralv2.cadu_connect import reports_supertag_leads as leads
    with app.app_context():
        name, email = leads.encrypt('Ana Maria Souza'), leads.encrypt('ana.souza@banco.com')
    created = {'rows': [{'id': uuid.uuid4(), 'code': 'abcdef12', 'page_url': 'https://centralcomm.media/a', 'company': 'Banco',
                         'contact_name_enc': name, 'contact_email_enc': email,
                         'note': None, 'created_at': datetime(2026, 12, 1, tzinfo=timezone.utc), 'archived_at': None}]}
    metrics = [{'code': 'abcdef12', 'visits': 3, 'browsers': 1, 'first_at': datetime(2026, 12, 2, tzinfo=timezone.utc),
                'last_at': datetime(2026, 12, 5, tzinfo=timezone.utc), 'max_depth': 40, 'video_started': True,
                'video_completed': False, 'conversions': 0, 'active_ms': 95000}]
    with app.app_context(), mock.patch.object(links, '_selection', return_value={'client_id': 7, 'role': 'viewer'}), \
            mock.patch.object(links, '_rows', side_effect=_answer(created, metrics)):
        body = _client(app).get(f'/connect/api/v2/reports/supertag/sites/{SITE_ID}/links').get_json()
    link = body['links'][0]
    assert (link['contact_name'], link['contact_email']) == ('Ana S.', 'an••••••@banco.com')
    assert (link['visits'], link['max_depth'], link['video_started'], link['active_seconds']) == (3, 40, True, 95)
    assert created['metrics_params']['codes'] == ['abcdef12']
    assert body['marks'] == [15, 25, 40, 50, 75, 100] and body['funnel'][3] == {'key': 'mark_40', 'label': '40%', 'count': 1}
    assert body['can_edit'] is False and 'csrf' not in body


def test_list_before_the_migration_explains_instead_of_failing(app):
    def answer(sql, params=()):
        return [{'ready': False}] if 'to_regclass' in sql else [SITE]
    with mock.patch.object(links, '_selection', return_value={'client_id': 7, 'role': 'admin'}), \
            mock.patch.object(links, '_rows', side_effect=answer):
        body = _client(app).get(f'/connect/api/v2/reports/supertag/sites/{SITE_ID}/links').get_json()
    assert body['ready'] is False and body['links'] == []
