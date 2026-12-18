"""Flow public link: the monitored flow (cards, connections and their volume) for anyone with the link.

Only what the canvas already shows as totals leaves the server: sessions per step and per connection, time on the
page, exits. Never a session, a visitor, a campaign name or an address outside the flow's own pages.
"""
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

from flask import abort, jsonify, make_response, render_template, request, send_file

from ..auth import login_required_api
from ..db import get_db
from .reports_flow_metrics import OUTSIDE_NODE
from .reports_flow import _flow_row, _host_allowed, _safe_path, flow_journey
from .reports_flow_schema import to_v3
from .reports_public_og import absolute, cached_png, flow_card, png_response, version
from .reports_v1 import _rows, _selection, _write_guard

SHARE_DAYS = (7, 30, 90)
PERIOD_DAYS = 30
OG_SECONDS = 600            # the preview picture follows the numbers' own ten-minute reading
CACHE_SECONDS = 600          # the journey takes seconds to read: one reading serves every viewer for ten minutes
MAX_NODES = 120
MEASURED = {'page', 'form', 'event', 'conversion', 'whatsapp', 'error'}
_cache, _cache_lock, _flow_locks = {}, threading.Lock(), {}


def ready():
    """The shares table arrives with a migration at deploy; until then the button explains and the link is a 404."""
    return bool(_rows("SELECT to_regclass('public.cadu_reports_flow_shares') IS NOT NULL AS ready")[0]['ready'])


def _int(value):
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def with_unmapped_origins(config, journey):
    """Visitors who arrive by an origin nobody drew become read-only origin cards, as on the canvas."""
    nodes, edges = list(config.get('nodes') or []), list(config.get('edges') or [])
    ids = {node.get('id') for node in nodes}
    landings = [item for item in journey.get('origin_landings') or []
                if not item.get('drawn') and (item.get('node_id') in ids or item.get('node_id') == OUTSIDE_NODE)
                and _int(item.get('sessions'))]
    metrics = {}
    if not landings:
        return _with_outside(nodes, edges, metrics, journey)
    sources = [node for node in nodes if node.get('type') == 'source']
    x = min((_int(node.get('x')) or 0 for node in sources), default=-320)
    y = max((_int(node.get('y')) or 0 for node in sources), default=0) + 240
    totals = {}
    for item in landings:
        totals[item['platform']] = totals.get(item['platform'], 0) + int(item['sessions'])
    for platform, total in totals.items():
        label = next(item.get('label') for item in landings if item['platform'] == platform)
        node_id = f'origin:{platform}'
        nodes.append({'id': node_id, 'type': 'source', 'title': label or platform, 'source': platform, 'x': x, 'y': y})
        metrics[node_id] = {'sessions': total}
        y += 240
    for item in landings:
        if item['node_id'] == OUTSIDE_NODE:
            continue
        edge_id = f"origin:{item['platform']}:{item['node_id']}"
        edges.append({'id': edge_id, 'from': f"origin:{item['platform']}", 'to': item['node_id']})
        metrics[edge_id] = {'sessions': int(item['sessions'])}
    return _with_outside(nodes, edges, metrics, journey)


def _with_outside(nodes, edges, metrics, journey):
    """Visits that never reached a drawn page go to one card, so every origin adds up to all its sessions."""
    ids = {node.get('id') for node in nodes}
    arrivals = [item for item in journey.get('outside_landings') or [] if item.get('from') in ids and _int(item.get('sessions'))]
    if not arrivals:
        return nodes, edges, metrics
    pages = [node for node in nodes if node.get('type') != 'source' and not str(node.get('id', '')).startswith('origin:')]
    x = min((_int(node.get('x')) or 0 for node in pages), default=0)
    column = [node for node in pages if abs((_int(node.get('x')) or 0) - x) <= 140]
    y = max((_int(node.get('y')) or 0 for node in column), default=0) + 360
    nodes.append({'id': OUTSIDE_NODE, 'type': 'page', 'title': 'Outras páginas do site', 'x': x, 'y': y})
    metrics[OUTSIDE_NODE] = {'sessions': sum(int(item['sessions']) for item in arrivals)}
    for item in arrivals:
        edge_id = f"outside:{item['from']}"
        edges.append({'id': edge_id, 'from': item['from'], 'to': OUTSIDE_NODE})
        metrics[edge_id] = {'sessions': int(item['sessions'])}
    return nodes, edges, metrics


def public_flow(flow, journey, image_ids=()):
    """The aggregate the public page draws. Pure: the tests read it without a database."""
    config = to_v3(journey.get('config') or {})
    nodes, edges, synthetic = with_unmapped_origins(config, journey)
    node_metrics = {item['id']: item for item in journey.get('nodes') or []}
    edge_metrics = {item['id']: item for item in journey.get('edges') or [] if item.get('id')}
    node_ids = {node.get('id') for node in nodes if isinstance(node, dict)}
    node_metrics.update({key: value for key, value in synthetic.items() if key in node_ids})
    edge_metrics.update({key: value for key, value in synthetic.items() if key not in node_ids})
    shown, out_nodes = set(), []
    for node in nodes[:MAX_NODES]:
        if not isinstance(node, dict) or not node.get('id') or node.get('type') in ('note', 'group', 'groupFrame'):
            continue
        metric = node_metrics.get(node['id'], {})
        kind = node.get('type')
        planned = node.get('status') in ('planned', 'in_production')
        avg_ms = _int(metric.get('avg_active_ms'))
        out_nodes.append({
            'id': node['id'], 'type': kind, 'title': str(node.get('title') or node.get('label') or '')[:80],
            'path': str(node.get('path') or '')[:120] if kind in MEASURED else '',
            'source': str(node.get('source') or '')[:24] if kind == 'source' else '',
            'x': _int(node.get('x')) or 0, 'y': _int(node.get('y')) or 0,
            'entry': bool(node.get('isEntry')), 'planned': planned,
            'sessions': None if planned else _int(metric.get('sessions')),
            'exits': None if planned else _int(metric.get('exits')),
            'seconds': round(avg_ms / 1000) if avg_ms else None,
            'image': node['id'] in image_ids,
        })
        shown.add(node['id'])
    out_edges = []
    for edge in edges:
        if not isinstance(edge, dict) or edge.get('from') not in shown or edge.get('to') not in shown or edge['from'] == edge['to']:
            continue
        sessions = _int(edge_metrics.get(edge.get('id'), {}).get('sessions'))
        out_edges.append({'from': edge['from'], 'to': edge['to'], 'sessions': sessions})
    outcome = journey.get('outcome') or {}
    engagement = journey.get('engagement') or {}
    return {
        'flow': {'name': str(flow.get('name') or '')[:120], 'host': flow.get('allowed_host') or ''},
        'period_days': journey.get('period_days'), 'generated_at': journey.get('generated_at'),
        'status': journey.get('status'),
        'totals': {'arrived': _int(outcome.get('sessions')), 'converted': _int(outcome.get('converted')),
                   'rate': outcome.get('rate'), 'pages_per_session': engagement.get('pages_per_session')},
        'nodes': out_nodes, 'edges': out_edges,
    }


def _page_targets(flow, config):
    """Pages of the flow on its own site: the only addresses whose screen the public page may show."""
    targets = {}
    for node in to_v3(config).get('nodes', []):
        if node.get('type') != 'page' or node.get('status') in ('planned', 'in_production'):
            continue
        host = node.get('host') or flow['allowed_host']
        path = node.get('path') or ''
        if not _host_allowed(host, flow['allowed_host']) or not path.startswith('/') or path.startswith('//'):
            continue
        targets[node['id']] = f'https://{host}{_safe_path(path)}'
    return targets


def _image(flow, client_id, url):
    from .reports_flow_previews import _image_for, _root
    return _image_for(_root(), {'client_id': client_id, 'site_id': flow['site_id']}, flow, url)


def _share_of(token):
    if not token or len(token) > 80 or not ready():
        return None
    rows = _rows('''SELECT token,flow_id,client_id,expires_at FROM cadu_reports_flow_shares
        WHERE token=%s AND revoked_at IS NULL AND expires_at>NOW()''', (token,))
    return rows[0] if rows else None


def _published(flow):
    return flow['status'] == 'published' and flow.get('published_revision') is not None and not flow.get('revoked_at')


def _snapshot(share):
    """One reading per flow every CACHE_SECONDS; viewers arriving meanwhile wait for it instead of starting another."""
    key = str(share['flow_id'])
    with _cache_lock:
        lock = _flow_locks.setdefault(key, threading.Lock())
    with lock:
        cached = _cache.get(key)
        if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
            return cached[1]
        flow = _flow_row(share['flow_id'], {'client_id': share['client_id']})
        if not _published(flow):
            abort(404)
        journey = flow_journey(flow, share['client_id'], PERIOD_DAYS)
        get_db().rollback()
        targets = _page_targets(flow, flow.get('active_config') or {})
        images = {node_id for node_id, url in targets.items() if _image(flow, share['client_id'], url) is not None}
        body = public_flow(flow, journey, images)
        _cache[key] = (time.monotonic(), body)
        return body


def _active_share(flow_id, client_id):
    rows = _rows('''SELECT token,expires_at,created_at FROM cadu_reports_flow_shares
        WHERE flow_id=%s AND client_id=%s AND revoked_at IS NULL AND expires_at>NOW()
        ORDER BY created_at DESC LIMIT 1''', (str(flow_id), client_id))
    return rows[0] if rows else None


def _share_body(share):
    if not share:
        return None
    return {'url': f"{request.host_url.rstrip('/')}/connect/public/flow/{share['token']}",
            'expires_at': share['expires_at'].isoformat(), 'created_at': share['created_at'].isoformat()}


def _public(response):
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Robots-Tag'] = 'noindex, nofollow'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response


def register(bp):
    @bp.get('/api/v2/reports/flow/flows/<uuid:flow_id>/share')
    @login_required_api
    def flow_share_read(flow_id):
        selected = _selection()
        _flow_row(str(flow_id), selected)
        if not ready():
            return jsonify(ready=False, share=None)
        return jsonify(ready=True, share=_share_body(_active_share(flow_id, selected['client_id'])))

    @bp.post('/api/v2/reports/flow/flows/<uuid:flow_id>/share')
    @login_required_api
    def flow_share_create(flow_id):
        selected = _selection()
        _write_guard(selected)
        flow = _flow_row(str(flow_id), selected)
        if not ready():
            abort(409, description='O link público fica disponível depois da próxima atualização do servidor.')
        if not _published(flow):
            abort(409, description='Publique o fluxo para compartilhar o monitoramento.')
        days = (request.get_json(silent=True) or {}).get('days', 30)
        if days not in SHARE_DAYS:
            abort(400, description='Escolha 7, 30 ou 90 dias.')
        # One link per flow: a new one turns the old one off, so a link sent by mistake is undone by making another.
        _rows('''UPDATE cadu_reports_flow_shares SET revoked_at=NOW()
            WHERE flow_id=%s AND client_id=%s AND revoked_at IS NULL RETURNING id''', (str(flow_id), selected['client_id']))
        share = _rows('''INSERT INTO cadu_reports_flow_shares (token,flow_id,client_id,created_by,expires_at)
            VALUES (%s,%s,%s,%s,%s) RETURNING token,expires_at,created_at''',
            (secrets.token_urlsafe(24), str(flow_id), selected['client_id'], selected.get('user_id'),
             datetime.now(timezone.utc) + timedelta(days=days)))[0]
        get_db().commit()   # the connection rolls back at the end of the request: without this the link is never saved
        return jsonify(ready=True, share=_share_body(share)), 201

    @bp.delete('/api/v2/reports/flow/flows/<uuid:flow_id>/share')
    @login_required_api
    def flow_share_revoke(flow_id):
        selected = _selection()
        _write_guard(selected)
        _flow_row(str(flow_id), selected)
        if ready():
            _rows('''UPDATE cadu_reports_flow_shares SET revoked_at=NOW()
                WHERE flow_id=%s AND client_id=%s AND revoked_at IS NULL RETURNING id''', (str(flow_id), selected['client_id']))
            get_db().commit()
            _cache.pop(str(flow_id), None)
        return jsonify(ready=ready(), share=None)

    @bp.get('/public/flow/<token>')
    def flow_share_page(token):
        share = _share_of(token)
        if not share:
            abort(404)
        flow = _flow_row(share['flow_id'], {'client_id': share['client_id']})
        cached = _cache.get(str(share['flow_id']))
        totals = (cached[1].get('totals') or {}) if cached else {}
        if totals.get('arrived') is not None:
            description = f"{totals['arrived']:,}".replace(',', '.') + f' visitas em {PERIOD_DAYS} dias, andando pelas etapas do fluxo.'
        else:
            description = 'O caminho das visitas pelo site, etapa por etapa, com o volume de cada conexão.'
        og = absolute(f'/connect/public/flow/{token}/og.png?v={version(OG_SECONDS)}')
        response = _public(make_response(render_template('cadu_connect/public_flow.html', token=token, og_image=og,
                                                         og_title=f"{flow.get('name') or 'Fluxo'} · Fluxo monitorado",
                                                         og_description=description, host=flow.get('allowed_host'))))
        response.headers['Content-Security-Policy'] = (
            "default-src 'none'; script-src 'self'; connect-src 'self'; img-src 'self'; style-src 'unsafe-inline'; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        return response

    @bp.get('/public/flow/<token>/data')
    def flow_share_data(token):
        share = _share_of(token)
        if not share:
            return _public(jsonify(error='not_found')), 404
        return _public(jsonify(_snapshot(share)))

    @bp.get('/public/flow/<token>/og.png')
    def flow_share_og(token):
        share = _share_of(token)
        if not share:
            abort(404)

        def build():
            view = _snapshot(share)
            flow = _flow_row(share['flow_id'], {'client_id': share['client_id']})
            targets = _page_targets(flow, flow.get('active_config') or {})
            screens = {}
            for node in view.get('nodes') or []:
                if node.get('image') and node['id'] in targets:
                    found = _image(flow, share['client_id'], targets[node['id']])
                    if found is not None:
                        screens[node['id']] = found
            return flow_card(view, screens)
        return png_response(cached_png(f"flow:{share['flow_id']}", OG_SECONDS, build), OG_SECONDS)

    @bp.get('/public/flow/<token>/screen/<node_id>')
    def flow_share_screen(token, node_id):
        share = _share_of(token)
        if not share:
            abort(404)
        flow = _flow_row(share['flow_id'], {'client_id': share['client_id']})
        url = _page_targets(flow, flow.get('active_config') or {}).get(node_id)
        path = _image(flow, share['client_id'], url) if url else None
        if path is None:
            abort(404)
        from PIL import Image
        import io
        with Image.open(path) as image:
            # The card shows the page's first screen, at its own proportion.
            top = image.crop((0, 0, image.width, min(image.height, round(image.width * 150 / 240))))
            top.thumbnail((240, 150))
            buffer = io.BytesIO()
            top.convert('RGB').save(buffer, format='WEBP', quality=78)
        buffer.seek(0)
        response = send_file(buffer, mimetype='image/webp', max_age=0)
        response.headers['Cache-Control'] = 'public, max-age=600'
        response.headers['X-Robots-Tag'] = 'noindex, nofollow'
        return response
