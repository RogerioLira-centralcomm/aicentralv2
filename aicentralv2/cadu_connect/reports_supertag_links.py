"""Super Tag send links: one address per contact (a page of the site with ?cl=<code>), for any site with the tag.

The tag keeps the code on the browser and sends it in the attribution of every event (`attribution.link`), so a
contact who opens the link today and comes back next week without it is still the same contact. Here the panel
creates, lists and archives the links and reads, per link, what its visitors did: visits, how far they read
(the site's reading marks), video and conversions. Robot sessions are left out. The contact's name and e-mail are
encrypted with the same key as "Quem converteu" and shown in full only to whoever can edit the site.
"""
import re
import secrets
import uuid
from urllib.parse import urlparse

from flask import abort, jsonify, request, session

from ..auth import login_required_api
from ..db import get_db
from . import reports_supertag_leads as leads
from .reports_flow import _host_allowed
from .reports_v1 import _rows, _selection, _write_guard

TABLE = 'cadu_reports_supertag_links'
CODE = re.compile(r'[A-Za-z0-9_-]{6,24}')
EMAIL = re.compile(r'[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,63}')
MAX_LINKS_LISTED = 500

_METRICS_SQL = f'''
    WITH ev AS (
        SELECT attribution->>'link' AS code,session_id,visitor_id,event_kind,event_data,occurred_at
        FROM cadu_reports_supertag_events
        WHERE site_id=%(site)s AND occurred_at>=%(since)s AND expires_at>NOW() AND attribution->>'link' = ANY(%(codes)s)
    ), robots AS (
        SELECT session_id FROM ev GROUP BY session_id
        HAVING MAX(event_data->>'bot') IS NOT NULL OR MAX(event_data->>'bot_name') IS NOT NULL
    )
    SELECT code,
        COUNT(DISTINCT session_id) FILTER (WHERE event_kind='page_view')::int AS visits,
        COUNT(DISTINCT visitor_id)::int AS browsers,
        MIN(occurred_at) AS first_at,MAX(occurred_at) AS last_at,
        MAX(CASE WHEN event_kind='scroll_depth' AND event_data->>'depth' ~ '^[0-9]{{1,3}}$'
            THEN (event_data->>'depth')::int END) AS max_depth,
        BOOL_OR(event_kind='video' AND event_data->>'action'='start') AS video_started,
        BOOL_OR(event_kind='video' AND event_data->>'action'='complete') AS video_completed,
        COUNT(*) FILTER (WHERE event_kind='conversion')::int AS conversions,
        COALESCE(SUM(CASE WHEN event_kind='page_leave' AND event_data->>'duration_ms' ~ '^[0-9]{{1,9}}$'
            THEN (event_data->>'duration_ms')::bigint END),0)::bigint AS active_ms
    FROM ev WHERE session_id NOT IN (SELECT session_id FROM robots)
    GROUP BY code'''


def ready():
    """The table arrives with a migration at deploy; until then the panel explains and nothing is written."""
    return bool(_rows('SELECT to_regclass(%s) IS NOT NULL AS ready', (f'public.{TABLE}',))[0]['ready'])


def clean_code(value):
    """The code a tag may send in attribution.link; anything else is not a link."""
    return value if isinstance(value, str) and CODE.fullmatch(value) else None


def link_url(page_url, code):
    return f"{page_url}{'&' if '?' in page_url else '?'}cl={code}"


def _text(payload, field, limit, required=False):
    value = payload.get(field)
    if value is None or value == '':
        if required:
            abort(400, description='Informe a empresa.' if field == 'company' else f'Informe {field}.')
        return ''
    if not isinstance(value, str):
        abort(400, description='Campo de texto inválido.')
    value = ' '.join(value.split())
    if len(value) > limit:
        abort(400, description=f'Texto longo demais (até {limit} caracteres).')
    return value


def clean_page_url(value, allowed_host):
    """A page of the site (its domain or a subdomain), https or http, without fragment; the query string is kept."""
    if not isinstance(value, str) or not value.strip() or len(value) > 1000:
        abort(400, description='Informe o endereço da página.')
    raw = value.strip()
    if raw.startswith('/'):
        raw = f'https://{allowed_host}{raw}'
    elif '://' not in raw:
        raw = f'https://{raw}'
    parsed = urlparse(raw)
    if parsed.scheme not in ('https', 'http') or not parsed.hostname or parsed.username or parsed.password:
        abort(400, description='Endereço inválido.')
    if not _host_allowed(parsed.hostname, allowed_host):
        abort(400, description=f'A página precisa ser de {allowed_host}, onde a Super Tag está instalada.')
    query = '&'.join(part for part in parsed.query.split('&') if part and not part.startswith('cl=')) if parsed.query else ''
    port = f':{parsed.port}' if parsed.port else ''
    return f"{parsed.scheme}://{parsed.hostname.lower()}{port}{parsed.path or '/'}{'?' + query if query else ''}"


def _site(site_id, client_id):
    rows = _rows('''SELECT id,allowed_host,config FROM cadu_reports_supertag_sites
        WHERE id=%s AND client_id=%s AND revoked_at IS NULL''', (str(site_id), client_id))
    if not rows:
        abort(404, description='Site não encontrado neste cliente.')
    return rows[0]


def _contact(row, can_reveal):
    name = leads.decrypt(row.get('contact_name_enc')) or ''
    email = leads.decrypt(row.get('contact_email_enc')) or ''
    return (name, email) if can_reveal else (leads.mask_name(name), leads.mask_email(email))


def link_body(row, metrics, can_reveal):
    name, email = _contact(row, can_reveal)
    found = metrics or {}
    return {'id': str(row['id']), 'code': row['code'], 'url': link_url(row['page_url'], row['code']),
            'page_url': row['page_url'], 'company': row['company'], 'contact_name': name, 'contact_email': email,
            'note': row.get('note') or '', 'created_at': row['created_at'].isoformat() if row.get('created_at') else None,
            'archived': bool(row.get('archived_at')),
            'visits': int(found.get('visits') or 0), 'browsers': int(found.get('browsers') or 0),
            'first_at': found['first_at'].isoformat() if found.get('first_at') else None,
            'last_at': found['last_at'].isoformat() if found.get('last_at') else None,
            'max_depth': found.get('max_depth'), 'video_started': bool(found.get('video_started')),
            'video_completed': bool(found.get('video_completed')), 'conversions': int(found.get('conversions') or 0),
            'active_seconds': round(int(found.get('active_ms') or 0) / 1000)}


def funnel(links, marks):
    """Opened, then each reading mark, then conversion: how many links (contacts) got there."""
    opened = [link for link in links if link['visits']]
    steps = [{'key': 'opened', 'label': 'Abriu', 'count': len(opened)}]
    steps += [{'key': f'mark_{mark}', 'label': f'{mark}%' if mark < 100 else 'Fim',
               'count': sum(1 for link in opened if (link['max_depth'] or 0) >= mark)} for mark in marks]
    steps.append({'key': 'converted', 'label': 'Converteu', 'count': sum(1 for link in opened if link['conversions'])})
    return steps


def register(bp):
    @bp.get('/api/v2/reports/supertag/sites/<uuid:site_id>/links')
    @login_required_api
    def supertag_links(site_id):
        from .reports_supertag import scroll_marks
        selected = _selection()
        site = _site(site_id, selected['client_id'])
        marks = scroll_marks(site.get('config'))
        can_reveal = selected['role'] != 'viewer'
        if not ready():
            return jsonify(ready=False, links=[], funnel=[], marks=marks, can_edit=can_reveal)
        rows = _rows(f'''SELECT id,code,page_url,company,contact_name_enc,contact_email_enc,note,created_at,archived_at
            FROM {TABLE} WHERE site_id=%s AND client_id=%s ORDER BY created_at DESC LIMIT {MAX_LINKS_LISTED}''',
            (str(site_id), selected['client_id']))
        metrics = {}
        if rows:
            found = _rows(_METRICS_SQL, {'site': str(site_id), 'codes': [row['code'] for row in rows],
                                         'since': min(row['created_at'] for row in rows)})
            metrics = {row['code']: row for row in found}
        links = [link_body(row, metrics.get(row['code']), can_reveal) for row in rows]
        body = dict(ready=True, links=links, funnel=funnel([link for link in links if not link['archived']], marks),
                    marks=marks, can_edit=can_reveal)
        if can_reveal:
            body['csrf'] = session.get('family_csrf', '')
        return jsonify(body)

    @bp.post('/api/v2/reports/supertag/sites/<uuid:site_id>/links')
    @login_required_api
    def supertag_link_create(site_id):
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict) or set(payload) - {'page_url', 'company', 'contact_name', 'contact_email', 'note', 'client_id'}:
            abort(400, description='Link de envio inválido.')
        selected = _selection(payload)
        _write_guard(selected)
        if not ready():
            abort(409, description='Os links de envio chegam com a próxima atualização do Reports.')
        site = _site(site_id, selected['client_id'])
        page_url = clean_page_url(payload.get('page_url'), site['allowed_host'])
        company = _text(payload, 'company', 160, required=True)
        name = _text(payload, 'contact_name', 160)
        email = _text(payload, 'contact_email', 254).lower()
        if email and not EMAIL.fullmatch(email):
            abort(400, description='E-mail do contato inválido.')
        note = _text(payload, 'note', 300)
        for _ in range(5):
            code = secrets.token_urlsafe(6)
            if not _rows(f'SELECT 1 AS taken FROM {TABLE} WHERE code=%s', (code,)):
                break
        else:
            abort(503, description='Não foi possível gerar o código do link. Tente de novo.')
        row = _rows(f'''INSERT INTO {TABLE} (id,code,site_id,client_id,page_url,company,contact_name_enc,contact_email_enc,note,created_by)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            RETURNING id,code,page_url,company,contact_name_enc,contact_email_enc,note,created_at,archived_at''',
            (str(uuid.uuid4()), code, str(site_id), selected['client_id'], page_url, company,
             leads.encrypt(name) if name else None, leads.encrypt(email) if email else None, note or None,
             session.get('user_id')))[0]
        get_db().commit()
        return jsonify(link=link_body(row, None, True)), 201

    @bp.post('/api/v2/reports/supertag/sites/<uuid:site_id>/links/<uuid:link_id>/archive')
    @login_required_api
    def supertag_link_archive(site_id, link_id):
        payload = request.get_json(silent=True) or {}
        selected = _selection(payload)
        _write_guard(selected)
        if not ready():
            abort(404)
        archived = payload.get('archived', True)
        if not isinstance(archived, bool):
            abort(400, description='Informe se o link fica arquivado.')
        changed = _rows(f'''UPDATE {TABLE} SET archived_at={'NOW()' if archived else 'NULL'}
            WHERE id=%s AND site_id=%s AND client_id=%s RETURNING id''', (str(link_id), str(site_id), selected['client_id']))
        if not changed:
            abort(404)
        get_db().commit()
        return jsonify(archived=archived)
