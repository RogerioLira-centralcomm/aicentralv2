"""Base flow public link: the site's base flow (origins, 1st/2nd/3rd page, conversions) for anyone with the link.

Only the base flow's own aggregates leave the server: counts per card and per connection. The screenshots served are
only those of pages already on the map, never another address of the site.
"""
import secrets
from datetime import datetime, timedelta, timezone

from flask import abort, jsonify, make_response, render_template, request

from ..auth import login_required_api
from ..db import get_db
from .reports_flow_base import DAYS, cached_base
from .reports_public_og import flow_card, og_response, og_url
from .reports_site_icon import icon_response
from .reports_v1 import _rows, _selection, _write_guard

TABLE = 'cadu_reports_flow_base_shares'
LINK_DAYS = (7, 30, 90)
CSP = ("default-src 'none'; script-src 'self'; connect-src 'self'; img-src 'self'; style-src 'unsafe-inline'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def ready():
    """The table arrives with a migration at deploy; until then the button explains and the link is a 404."""
    return bool(_rows('SELECT to_regclass(%s) IS NOT NULL AS ready', (f'public.{TABLE}',))[0]['ready'])


def _site(site_id, client_id):
    rows = _rows('''SELECT id,client_id,label,allowed_host FROM cadu_reports_supertag_sites
        WHERE id=%s AND client_id=%s AND revoked_at IS NULL''', (str(site_id), client_id))
    if not rows:
        abort(404, description='Site não encontrado neste cliente.')
    return rows[0]


def _share_of(token):
    if not token or len(token) > 80 or not ready():
        return None
    rows = _rows(f'''SELECT token,site_id,client_id,days,expires_at FROM {TABLE}
        WHERE token=%s AND revoked_at IS NULL AND expires_at>NOW()''', (token,))
    return rows[0] if rows else None


def _active(site_id, client_id):
    rows = _rows(f'''SELECT token,expires_at,created_at FROM {TABLE}
        WHERE site_id=%s AND client_id=%s AND revoked_at IS NULL AND expires_at>NOW()
        ORDER BY created_at DESC LIMIT 1''', (str(site_id), client_id))
    return rows[0] if rows else None


def _body(share):
    if not share:
        return None
    return {'url': f"{request.host_url.rstrip('/')}/connect/public/base/{share['token']}",
            'expires_at': share['expires_at'].isoformat(), 'created_at': share['created_at'].isoformat()}


def _public(response):
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Robots-Tag'] = 'noindex, nofollow'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response


def public_view(base):
    """What the public page gets: the map and its totals, without the site's internal id."""
    return {key: value for key, value in base.items() if key not in ('site', 'daily')} | {'host': (base.get('site') or {}).get('host')}


def _view(share):
    site = _site(share['site_id'], share['client_id'])
    days = share['days'] if share['days'] in DAYS else 30
    from .reports_flow_base import with_screens
    return site, with_screens(cached_base(site, days), share['client_id'], site)


def register(bp):
    @bp.get('/api/v2/reports/flow/sites/<uuid:site_id>/base/share')
    @login_required_api
    def flow_base_share_read(site_id):
        selected = _selection()
        _site(site_id, selected['client_id'])
        if not ready():
            return jsonify(ready=False, share=None)
        return jsonify(ready=True, share=_body(_active(site_id, selected['client_id'])))

    @bp.post('/api/v2/reports/flow/sites/<uuid:site_id>/base/share')
    @login_required_api
    def flow_base_share_create(site_id):
        selected = _selection()
        _write_guard(selected)
        _site(site_id, selected['client_id'])
        if not ready():
            abort(409, description='O link público fica disponível depois da próxima atualização do servidor.')
        days = (request.get_json(silent=True) or {}).get('days', 30)
        if days not in LINK_DAYS:
            abort(400, description='Escolha 7, 30 ou 90 dias.')
        # One link per site: a new one turns the old one off, so a link sent by mistake is undone by making another.
        _rows(f'''UPDATE {TABLE} SET revoked_at=NOW() WHERE site_id=%s AND client_id=%s AND revoked_at IS NULL RETURNING id''',
              (str(site_id), selected['client_id']))
        share = _rows(f'''INSERT INTO {TABLE} (token,site_id,client_id,days,created_by,expires_at)
            VALUES (%s,%s,%s,30,%s,%s) RETURNING token,expires_at,created_at''',
            (secrets.token_urlsafe(24), str(site_id), selected['client_id'], selected.get('user_id'),
             datetime.now(timezone.utc) + timedelta(days=days)))[0]
        get_db().commit()   # the connection rolls back at the end of the request
        return jsonify(ready=True, share=_body(share)), 201

    @bp.delete('/api/v2/reports/flow/sites/<uuid:site_id>/base/share')
    @login_required_api
    def flow_base_share_revoke(site_id):
        selected = _selection()
        _write_guard(selected)
        _site(site_id, selected['client_id'])
        if ready():
            _rows(f'''UPDATE {TABLE} SET revoked_at=NOW() WHERE site_id=%s AND client_id=%s AND revoked_at IS NULL RETURNING id''',
                  (str(site_id), selected['client_id']))
            get_db().commit()
        return jsonify(ready=ready(), share=None)

    @bp.get('/public/base/<token>')
    def flow_base_share_page(token):
        share = _share_of(token)
        if not share:
            abort(404)
        site = _site(share['site_id'], share['client_id'])
        response = _public(make_response(render_template('cadu_connect/public_base.html', token=token, host=site['allowed_host'],
                                                         og_image=og_url(f'/connect/public/base/{token}'))))
        response.headers['Content-Security-Policy'] = CSP
        return response

    @bp.get('/public/base/<token>/icon')
    def flow_base_share_icon(token):
        share = _share_of(token)
        if not share:
            abort(404)
        return icon_response(_site(share['site_id'], share['client_id'])['allowed_host'])

    @bp.get('/public/base/<token>/og.jpg')
    def flow_base_share_og(token):
        share = _share_of(token)
        if not share:
            abort(404)
        site = _site(share['site_id'], share['client_id'])

        def build():
            from .reports_site_live import screen_file
            return flow_card('Fluxo do site', site['label'] or site['allowed_host'], site['allowed_host'],
                             screen_file(share['client_id'], site['allowed_host'], str(site['id']), '/'))
        return og_response(f"base:{site['id']}", build)

    @bp.get('/public/base/<token>/data')
    def flow_base_share_data(token):
        share = _share_of(token)
        if not share:
            return _public(jsonify(error='not_found')), 404
        return _public(jsonify(public_view(_view(share)[1])))

    @bp.get('/public/base/<token>/screen')
    def flow_base_share_screen(token):
        share = _share_of(token)
        if not share:
            abort(404)
        site, base = _view(share)
        path = request.args.get('path', '')
        if path not in {node.get('path') for node in base.get('nodes') or [] if node.get('type') == 'page'}:
            abort(404)
        from .reports_site_live import screen_response
        response = screen_response(share['client_id'], site['allowed_host'], str(site['id']), path)
        response.headers['Cache-Control'] = 'public, max-age=600'
        response.headers['X-Robots-Tag'] = 'noindex, nofollow'
        return response
