"""First access: whoever has no site fills the "Novo site" form without choosing a client; access, client and project are created behind it."""
import re
import unicodedata

from flask import abort, jsonify, request, session

from ..auth import login_required_api
from ..db import get_db
from . import reports_access
from . import reports_site_setup as site_setup
from . import reports_supertag as supertag
from .reports_v1 import _rows, _write_guard

FIELDS = {'label', 'allowed_host'} | site_setup.FIELDS


def _account(client_id=None):
    """The person's account and what it already has. `client_id` None = the account of their own registration."""
    found = _rows('''SELECT c.id_cliente AS client_id,c.nome_fantasia AS client_name,m.role,m.access_scope,m.revoked_at,(m.user_id IS NOT NULL) AS known,
            EXISTS(SELECT 1 FROM cadu_reports_client_memberships a JOIN tbl_contato_cliente x ON x.id_contato_cliente=a.user_id AND x.status=TRUE
                WHERE a.client_id=c.id_cliente AND a.role='admin' AND a.revoked_at IS NULL) AS has_admin,
            (EXISTS(SELECT 1 FROM cadu_reports_supertag_sites s WHERE s.client_id=c.id_cliente)
                OR EXISTS(SELECT 1 FROM cadu_reports_customers k WHERE k.client_id=c.id_cliente)
                OR EXISTS(SELECT 1 FROM cadu_reports_accounts t WHERE t.client_id=c.id_cliente)
                OR EXISTS(SELECT 1 FROM cadu_reports_campaigns p WHERE p.client_id=c.id_cliente)) AS in_use
        FROM tbl_contato_cliente u JOIN tbl_cliente c ON c.id_cliente=COALESCE(%s,u.pk_id_tbl_cliente) AND c.status=TRUE
        LEFT JOIN cadu_reports_client_memberships m ON m.client_id=c.id_cliente AND m.user_id=u.id_contato_cliente
        WHERE u.id_contato_cliente=%s AND u.status=TRUE''', (client_id, session['user_id']))
    return found[0] if found else None


def _allowed(account):
    """Nobody gives themselves access to data that is already there, nor takes back an access that was removed."""
    if not account or account['in_use'] or account['revoked_at']:
        return False
    if account['known']:
        return account['role'] != 'viewer' and account['access_scope'] == 'all'
    return not account['has_admin']


def state():
    """None = the person already has where to go; otherwise the account and whether they may register the first site."""
    clients = reports_access.authorized_clients()
    if len(clients) > 1:
        return None   # the client switcher must stay at hand
    account = _account(clients[0]['id'] if clients else None)
    allowed = _allowed(account)
    if clients and not allowed:
        return None
    return {'allowed': allowed, 'client_id': account['client_id'] if account else None, 'client_name': account['client_name'] if account else ''}


def _slug(name):
    return re.sub(r'[^a-z0-9]+', '-', unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode().lower()).strip('-')[:160]


def _create_project(client_id, site_id, name):
    """The Workspace project of the site. A plan without room for one more keeps the site and creates none."""
    from ..cadu_family import repository
    if reports_access.reports_only():
        return None
    limit = repository.entity_limit(client_id)
    if limit is not None and repository.active_entity_count(client_id) >= limit:
        return None
    user_id = session['user_id']
    ref = repository.create_entity(client_id, user_id, {'kind': 'project', 'name': name[:150], 'idempotency_key': f'reports-site:{site_id}'}, commit=False)
    _rows('''INSERT INTO cadu_family_project_access (client_id,project_ref,user_id,role,source,granted_by)
        VALUES (%s,%s,%s,'owner','owner',%s) ON CONFLICT (client_id,project_ref,user_id) DO NOTHING''', (client_id, ref, user_id, user_id))
    _rows('INSERT INTO cadu_reports_workspace_links (client_id,site_id,project_ref,created_by) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING',
          (client_id, str(site_id), ref, user_id))
    return ref


def create(client_id, name, host, setup, reading):
    """Access, client, site and project in one transaction. Aborts when the account stopped being empty meanwhile."""
    user_id = session['user_id']
    _rows('SELECT pg_advisory_xact_lock(hashtext(%s))', (f'reports-first-site:{client_id}',))
    account = _account(client_id)
    if not _allowed(account):
        get_db().rollback()
        abort(409, description='Esta conta já tem um site. Atualize a página.')
    # An account without administrator could never manage its own access.
    if not account['has_admin']:
        _rows('''INSERT INTO cadu_reports_client_memberships (client_id,user_id,role,granted_by) VALUES (%s,%s,'admin',%s)
            ON CONFLICT (client_id,user_id) DO UPDATE SET role='admin' ''', (client_id, user_id, user_id))
    customer = _rows('INSERT INTO cadu_reports_customers (client_id,name,slug,created_by) VALUES (%s,%s,%s,%s) RETURNING id',
                     (client_id, name, _slug(name) or _slug(host), user_id))[0]
    selected = {'client_id': client_id, 'user_id': user_id}
    site, _created = supertag.ensure_supertag_site(selected, host, name)
    supertag.adopt_site_customer(site, customer['id'])
    site_setup.save_setup(selected, site, setup, reading)
    _create_project(client_id, site['id'], name)
    get_db().commit()
    return site


def register(bp):
    def account():
        found = state()
        if not found or not found['allowed']:
            abort(403, description='Peça acesso a quem administra esta conta.')
        return found['client_id']

    @bp.get('/api/v2/reports/first-site/site-check')
    @login_required_api
    def reports_first_site_check():
        account()
        return jsonify(**supertag.quick_look(request.args.get('url')))

    @bp.get('/api/v2/reports/first-site/site-read')
    @login_required_api
    def reports_first_site_read():
        return jsonify(**site_setup.full_reading(account(), request.args.get('url')))

    @bp.post('/api/v2/reports/first-site/sites')
    @login_required_api
    def reports_first_site_create():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or set(payload) - FIELDS or not {'label', 'allowed_host', 'objective'} <= set(payload):
            abort(400, description='Informe o endereço, o nome e o objetivo do site.')
        client_id = account()
        _write_guard({'role': 'member'})
        name = ' '.join(str(payload['label'] or '').split())[:120]
        if not name:
            abort(400, description='Informe o nome do site.')
        host = supertag._host(payload['allowed_host'])
        site = create(client_id, name, host, site_setup.validate(payload), site_setup.open_reading(client_id, host, payload.get('reading')))
        session['reports_client_id'] = client_id
        return jsonify(site=site, reused=False), 201
