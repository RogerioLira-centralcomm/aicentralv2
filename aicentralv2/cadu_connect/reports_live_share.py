"""Public link of Ao vivo: anyone with the link sees the site's movement now, never a person's path.

The team creates the link in Ao vivo (one per site; a new one replaces the old) and it lasts 7, 30 or 90 days unless
turned off. What the link shows is aggregate only: how many are online, which pages have people and from which
origins, conversion signals as they happen and how many robots were set apart. No session, visitor, click or
journey leaves the server through it.
"""
import secrets
import time
from urllib.parse import parse_qs, urlparse
from datetime import datetime, timedelta, timezone

from flask import abort, jsonify, make_response, render_template, request

from ..auth import login_required_api
from ..db import get_db
from .reports_flow_metrics import PLATFORM_LABELS
from .reports_public_og import absolute, cached_png, live_card, png_response, version
from .reports_site_live import SIGNALS, live_snapshot, page_key, screen_file, screen_response
from .reports_v1 import _rows, _selection, _write_guard

SHARE_DAYS = (7, 30, 90)
PUBLIC_WINDOW_MINUTES = 30
OG_SECONDS = 120              # the preview picture of who is online is redrawn every two minutes
PUBLIC_CACHE_SECONDS = 10      # every viewer of a site's link reads the same snapshot: one query per 10 s per site
MAX_PAGES = 8
MAX_FEED = 12
_cache = {}


def ready():
    """The shares table arrives with a migration at deploy; until then the button explains and the link is a 404."""
    return bool(_rows("SELECT to_regclass('public.cadu_reports_live_shares') IS NOT NULL AS ready")[0]['ready'])


def public_view(snapshot, page_name=lambda path, title: title or path):
    """The aggregate of a live snapshot: counts, pages with people by origin, and the latest conversion signals.

    Built from the snapshot field by field so nothing about one session (its id, visitor, path, clicks) can leak.
    """
    people = snapshot['sessions']
    pages = {}
    origins = {}
    for person in people:
        origin = person['origin']
        origins.setdefault(origin, {'origin': origin, 'label': PLATFORM_LABELS.get(origin, origin), 'people': 0, 'active': 0})
        origins[origin]['people'] += 1
        origins[origin]['active'] += bool(person['active'])
        if not person['active']:
            continue
        key = page_key(person['current_path'])
        card = snapshot['pages'].get(key) or {}
        page = pages.setdefault(key, {'name': page_name(key, card.get('title')), 'image_url': card.get('image_url'),
                                      'people': 0, 'origins': {}})
        page['people'] += 1
        page['origins'][origin] = page['origins'].get(origin, 0) + 1
    feed = []
    # Sessions are read whole (hours back) to keep their landing page: the feed keeps only the window's signals.
    since = datetime.fromisoformat(snapshot['generated_at']) - timedelta(minutes=snapshot['window_minutes'])
    for person in people:
        for step in person['steps']:
            if step.get('signal') and datetime.fromisoformat(step['at']) >= since:
                card = snapshot['pages'].get(page_key(step['path'])) or {}
                feed.append({'kind': step['signal'], 'label': SIGNALS[step['signal']], 'at': step['at'],
                             'origin': person['origin'], 'origin_label': PLATFORM_LABELS.get(person['origin'], person['origin']),
                             'page': page_name(page_key(step['path']), card.get('title'))})
    feed.sort(key=lambda item: item['at'], reverse=True)
    totals = snapshot['totals']
    return {'generated_at': snapshot['generated_at'], 'window_minutes': snapshot['window_minutes'],
            'host': snapshot['site']['host'],
            'totals': {'active': totals['people_active'], 'people': totals['people'],
                       'with_signal': totals['people_with_signal'], 'returning': totals['people_returning'],
                       'robots': totals['robots']},
            'origins': sorted(origins.values(), key=lambda row: (-row['active'], -row['people'])),
            'pages': sorted(pages.values(), key=lambda row: -row['people'])[:MAX_PAGES],
            'feed': feed[:MAX_FEED]}


def _name(path, title):
    """A page by its title without the site's name after a separator; the address when there is no title."""
    if title:
        for separator in (' | ', ' - ', ' – ', ' — '):
            if separator in title:
                return title.split(separator)[0].strip() or title
        return title
    return 'Início' if path == '/' else path


def _share_of(token):
    if not token or len(token) > 80 or not ready():
        return None
    rows = _rows('''SELECT s.token,s.site_id,s.client_id,s.expires_at,t.allowed_host,t.label
        FROM cadu_reports_live_shares s JOIN cadu_reports_supertag_sites t ON t.id=s.site_id AND t.client_id=s.client_id
        WHERE s.token=%s AND s.revoked_at IS NULL AND s.expires_at>NOW() AND t.enabled AND t.revoked_at IS NULL''', (token,))
    return rows[0] if rows else None


def _active_share(site_id, client_id):
    rows = _rows('''SELECT token,expires_at,created_at FROM cadu_reports_live_shares
        WHERE site_id=%s AND client_id=%s AND revoked_at IS NULL AND expires_at>NOW()
        ORDER BY created_at DESC LIMIT 1''', (str(site_id), client_id))
    return rows[0] if rows else None


def _share_body(share):
    if not share:
        return None
    return {'url': f"{request.host_url.rstrip('/')}/connect/public/live/{share['token']}",
            'expires_at': share['expires_at'].isoformat(), 'created_at': share['created_at'].isoformat()}


def _owned_site(site_id, client_id):
    if not _rows('SELECT 1 FROM cadu_reports_supertag_sites WHERE id=%s AND client_id=%s', (str(site_id), client_id)):
        abort(404)


def _public(response):
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Robots-Tag'] = 'noindex, nofollow'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response


def register(bp):
    @bp.get('/api/v2/reports/supertag/sites/<uuid:site_id>/live/share')
    @login_required_api
    def live_share_read(site_id):
        selected = _selection()
        _owned_site(site_id, selected['client_id'])
        if not ready():
            return jsonify(ready=False, share=None)
        return jsonify(ready=True, share=_share_body(_active_share(site_id, selected['client_id'])))

    @bp.post('/api/v2/reports/supertag/sites/<uuid:site_id>/live/share')
    @login_required_api
    def live_share_create(site_id):
        selected = _selection()
        _write_guard(selected)
        _owned_site(site_id, selected['client_id'])
        if not ready():
            abort(409, description='O link público fica disponível depois da próxima atualização do servidor.')
        days = (request.get_json(silent=True) or {}).get('days', 30)
        if days not in SHARE_DAYS:
            abort(400, description='Escolha 7, 30 ou 90 dias.')
        # One link per site: a new one turns the old one off, so a link sent by mistake is undone by making another.
        _rows('''UPDATE cadu_reports_live_shares SET revoked_at=NOW()
            WHERE site_id=%s AND client_id=%s AND revoked_at IS NULL RETURNING id''', (str(site_id), selected['client_id']))
        share = _rows('''INSERT INTO cadu_reports_live_shares (token,site_id,client_id,created_by,expires_at)
            VALUES (%s,%s,%s,%s,%s) RETURNING token,expires_at,created_at''',
            (secrets.token_urlsafe(24), str(site_id), selected['client_id'], selected.get('user_id'),
             datetime.now(timezone.utc) + timedelta(days=days)))[0]
        get_db().commit()   # the connection rolls back at the end of the request: without this the link is never saved
        return jsonify(ready=True, share=_share_body(share)), 201

    @bp.delete('/api/v2/reports/supertag/sites/<uuid:site_id>/live/share')
    @login_required_api
    def live_share_revoke(site_id):
        selected = _selection()
        _write_guard(selected)
        _owned_site(site_id, selected['client_id'])
        if ready():
            _rows('''UPDATE cadu_reports_live_shares SET revoked_at=NOW()
                WHERE site_id=%s AND client_id=%s AND revoked_at IS NULL RETURNING id''', (str(site_id), selected['client_id']))
            get_db().commit()
        return jsonify(ready=ready(), share=None)

    @bp.get('/public/live/<token>')
    def live_share_page(token):
        share = _share_of(token)
        if not share:
            abort(404)
        og = absolute(f"/connect/public/live/{share['token']}/og.png?v={version(OG_SECONDS)}")
        response = _public(make_response(render_template('cadu_connect/public_live.html', token=share['token'],
                                                         host=share['allowed_host'], label=share['label'], og_image=og)))
        response.headers['Content-Security-Policy'] = (
            "default-src 'none'; script-src 'self'; connect-src 'self'; img-src 'self'; style-src 'unsafe-inline'; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        return response

    @bp.get('/public/live/<token>/data')
    def live_share_data(token):
        share = _share_of(token)
        if not share:
            abort(404)
        site_id = str(share['site_id'])
        cached = _cache.get(site_id)
        if cached and time.monotonic() - cached[0] < PUBLIC_CACHE_SECONDS:
            body = cached[1]
        else:
            snapshot = live_snapshot({'id': site_id, 'allowed_host': share['allowed_host']}, share['client_id'],
                                     PUBLIC_WINDOW_MINUTES, screen_url=lambda query: f'screen?{query}')
            body = public_view(snapshot, _name)
            _cache[site_id] = (time.monotonic(), body)
        # Image addresses are relative to the link, so a cached body serves every token of the site.
        return _public(jsonify({**body, 'expires_at': share['expires_at'].isoformat()}))

    @bp.get('/public/live/<token>/og.png')
    def live_share_og(token):
        share = _share_of(token)
        if not share:
            abort(404)
        site_id = str(share['site_id'])

        def build():
            snapshot = live_snapshot({'id': site_id, 'allowed_host': share['allowed_host']}, share['client_id'],
                                     PUBLIC_WINDOW_MINUTES, screen_url=lambda query: f'screen?{query}')
            get_db().rollback()
            view = public_view(snapshot, _name)
            screens = {}
            for index, page in enumerate(view['pages'][:4]):
                path = parse_qs(urlparse(page.get('image_url') or '').query).get('path', [''])[0]
                found = screen_file(share['client_id'], share['allowed_host'], site_id, path) if path.startswith('/') else None
                if found is not None:
                    screens[index] = found  # by position: two pages can share a title
            return live_card(view, share['label'], share['allowed_host'], screens)
        return png_response(cached_png(f'live:{site_id}', OG_SECONDS, build), OG_SECONDS)

    @bp.get('/public/live/<token>/screen')
    def live_share_screen(token):
        share = _share_of(token)
        path = request.args.get('path', '')
        if not share or not path.startswith('/') or len(path) > 500:
            abort(404)
        return screen_response(share['client_id'], share['allowed_host'], str(share['site_id']), path)
