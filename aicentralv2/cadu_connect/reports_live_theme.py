"""The look of the 3D view of Ao vivo, per site: characters, funnel style, background picture and sounds.

Whoever can edit the site chooses it in Ao vivo → Configurações; the team's screen and the public link show the same. The
background is a page screenshot that already exists (never a new capture) or a picture sent by the team. The ids are the
ones of frontend/reports-v1/hubs/journey/liveTheme.js; tests/test_reports_live_theme.py compares the two.
"""
import hashlib
import io
import json
import re
import time
from pathlib import Path

from flask import abort, current_app, jsonify, request, send_file
from PIL import Image, ImageOps

from ..auth import login_required_api
from ..db import get_db
from .reports_live_share import _owned_site, _public, _share_of
from .reports_site_live import page_key, screen_file, site_flow
from .reports_v1 import _rows, _selection, _write_guard

CHARACTERS = ('people', 'students', 'graduates', 'patients', 'health', 'corporate', 'shoppers', 'workers', 'athletes', 'travelers')
FUNNELS = ('classic', 'glass', 'neon', 'steps', 'cascade', 'bricks')
SCENES = ('light', 'mint', 'warm', 'dusk', 'night')
SOUNDS = ('chimes', 'marimba', 'arcade')
PLACES = ('backdrop', 'board')
BLURS = ('sharp', 'soft', 'strong')
DEFAULT = {'characters': ['people'], 'funnel': 'neon', 'scene': 'night', 'color': '#2e90fa', 'flow': True,
           'background': {'kind': 'none', 'place': 'backdrop', 'blur': 'soft'}, 'sound': 'chimes', 'confetti': True}
_COLOR = re.compile(r'#[0-9a-f]{6}')
_UPLOAD_ID = re.compile(r'[0-9a-f]{32}')
UPLOAD_MAX_BYTES = 8 * 1024 * 1024
UPLOAD_MAX_PIXELS = 50_000_000
PICTURE_SIZE = (1920, 1200)
UNUSED_SECONDS = 86400       # a picture sent and not saved stays a day: someone may still be choosing
MAX_SCREENS = 12


def ready():
    """The table arrives with a migration at deploy; until then every site has the default look."""
    return bool(_rows("SELECT to_regclass('public.cadu_reports_live_themes') IS NOT NULL AS ready")[0]['ready'])


def normalize(value):
    """A complete theme from what the screen sent or the table holds; anything unknown becomes the default.
    A null colour is a choice too: one colour per origin."""
    theme = value if isinstance(value, dict) else {}
    known = lambda options, choice, fallback: choice if isinstance(choice, str) and choice in options else fallback
    chosen = theme.get('characters')
    characters = [item for item in CHARACTERS if isinstance(chosen, list) and item in chosen]
    picture = theme.get('background') if isinstance(theme.get('background'), dict) else {}
    background = {'kind': 'none', 'place': known(PLACES, picture.get('place'), 'backdrop'), 'blur': known(BLURS, picture.get('blur'), 'soft')}
    path, upload = picture.get('path'), picture.get('id')
    if picture.get('kind') == 'page' and isinstance(path, str) and path.startswith('/') and len(path) <= 500:
        background.update(kind='page', path=path)
    elif picture.get('kind') == 'upload' and isinstance(upload, str) and _UPLOAD_ID.fullmatch(upload):
        background.update(kind='upload', id=upload)
    color = theme.get('color').lower() if isinstance(theme.get('color'), str) else ''
    return {'characters': characters or list(DEFAULT['characters']), 'funnel': known(FUNNELS, theme.get('funnel'), DEFAULT['funnel']),
            'scene': known(SCENES, theme.get('scene'), DEFAULT['scene']),
            'color': color if _COLOR.fullmatch(color) else None if 'color' in theme and theme['color'] is None else DEFAULT['color'],
            'flow': theme['flow'] if isinstance(theme.get('flow'), bool) else DEFAULT['flow'], 'background': background, 'sound': known(SOUNDS, theme.get('sound'), 'chimes'),
            'confetti': theme.get('confetti') is not False}


def saved_theme(site_id, client_id):
    rows = _rows('SELECT theme FROM cadu_reports_live_themes WHERE site_id=%s AND client_id=%s', (str(site_id), client_id)) if ready() else []
    return normalize(rows[0]['theme'] if rows else None)


# ------------------------------------------------------------------------------------------------- the background picture

def _root():
    root = Path(current_app.config.get('REPORTS_LIVE_BACKGROUND_DIR') or Path(current_app.instance_path) / 'reports-live-backgrounds')
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root


def upload_file(site_id, upload_id):
    found = _root() / f'{site_id}-{upload_id}.webp' if _UPLOAD_ID.fullmatch(str(upload_id or '')) else None
    return found if found and found.is_file() else None


def store_upload(site_id, content):
    """Re-encodes the picture (what is served is never the file someone sent) and returns its id."""
    try:
        with Image.open(io.BytesIO(content), formats=('PNG', 'JPEG', 'WEBP')) as image:
            if image.width * image.height > UPLOAD_MAX_PIXELS:
                raise ValueError('A imagem tem pixels demais. Envie uma menor.')
            picture = ImageOps.exif_transpose(image).convert('RGBA')
            # A logo without background gets white behind it, not black.
            picture = Image.alpha_composite(Image.new('RGBA', picture.size, 'white'), picture).convert('RGB')
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError('Envie uma imagem PNG, JPG ou WebP.') from error
    picture.thumbnail(PICTURE_SIZE, Image.LANCZOS)
    output = io.BytesIO()
    picture.save(output, format='WEBP', quality=82)
    upload_id = hashlib.sha256(output.getvalue()).hexdigest()[:32]
    target = _root() / f'{site_id}-{upload_id}.webp'
    temporary = target.with_suffix('.tmp')
    temporary.write_bytes(output.getvalue())
    temporary.replace(target)
    return upload_id


def forget_unused(site_id, keep):
    """Takes away the pictures of the site that are no longer its background."""
    for file in _root().glob(f'{site_id}-*.webp'):
        if file.name != f'{site_id}-{keep}.webp' and time.time() - file.stat().st_mtime > UNUSED_SECONDS:
            file.unlink(missing_ok=True)


def _page_picture(client_id, host, site_id, path):
    """The widest screenshot that already exists of the page, and the proportion of its first screen."""
    from .reports_flow import _safe_path as flow_path
    from .reports_flow_previews import _key, _root as preview_root
    from .reports_page_captures import _safe_path as capture_path, capture_key, get_store
    key_path = page_key(path)
    variants = list(dict.fromkeys([key_path, key_path if key_path == '/' else key_path + '/']))
    for variant in variants:                     # the card in Fluxos: 1440 px wide
        try:
            found = preview_root() / f"{_key({'client_id': client_id, 'site_id': site_id}, f'https://{host}{flow_path(variant)}')}.webp"
        except Exception:                        # an address one of them refuses: try the next
            continue
        if found.is_file() and found.stat().st_size:
            return found, 9 / 16
    for variant in variants:                     # Página 360 on the computer
        try:
            found = get_store().image_file(capture_key(client_id, host, capture_path(variant), 'desktop'))
        except Exception:
            continue
        if found is not None:
            return found, 9 / 16
    return screen_file(client_id, host, site_id, path), 4 / 3


def background_response(site_id, client_id, host, background):
    if background['kind'] == 'upload':
        found = upload_file(site_id, background['id'])
        if found is None:
            abort(404)
        response = send_file(found, mimetype='image/webp', conditional=True)
    elif background['kind'] == 'page':
        found, ratio = _page_picture(client_id, host, str(site_id), background['path'])
        if found is None:
            abort(404)
        with Image.open(found) as image:
            top = image.crop((0, 0, image.width, min(image.height, round(image.width * ratio)))).convert('RGB')
        output = io.BytesIO()
        top.save(output, format='WEBP', quality=80)
        output.seek(0)
        response = send_file(output, mimetype='image/webp')
    else:
        abort(404)
    response.headers['Cache-Control'] = 'private, max-age=3600'      # the address changes with the picture
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


def existing_screens(site_id, client_id, host):
    """Pages with a screenshot on disk: the home page and the ones drawn in the site's flows."""
    paths = ['/']
    for flow in site_flow(site_id, client_id)['flows']:
        paths += [node['path'] for node in flow['nodes'] if node['type'] == 'page' and str(node.get('path') or '').startswith('/')]
    found = []
    for path in dict.fromkeys(page_key(path) for path in paths):
        if screen_file(client_id, host, str(site_id), path) is not None:
            found.append(path)
        if len(found) == MAX_SCREENS:
            break
    return found


# --------------------------------------------------------------------------------------------------------------- routes

def _host(site_id, client_id):
    rows = _rows('SELECT allowed_host FROM cadu_reports_supertag_sites WHERE id=%s AND client_id=%s', (str(site_id), client_id))
    if not rows:
        abort(404)
    return rows[0]['allowed_host']


def register(bp):
    base = '/api/v2/reports/supertag/sites/<uuid:site_id>/live/theme'

    @bp.get(base)
    @login_required_api
    def live_theme_read(site_id):
        selected = _selection()
        _owned_site(site_id, selected['client_id'])
        return jsonify(site_id=str(site_id), theme=saved_theme(site_id, selected['client_id']))

    @bp.put(base)
    @login_required_api
    def live_theme_save(site_id):
        selected = _selection()
        _write_guard(selected)
        _owned_site(site_id, selected['client_id'])
        if not ready():
            abort(409, description='A personalização fica disponível depois da próxima atualização do servidor.')
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or not isinstance(payload.get('theme'), dict):
            abort(400, description='Envie a personalização escolhida.')
        theme = normalize(payload['theme'])
        background = theme['background']
        if background['kind'] == 'upload' and upload_file(site_id, background['id']) is None:
            abort(400, description='A imagem enviada não está mais no servidor. Envie de novo.')
        _rows('''INSERT INTO cadu_reports_live_themes (site_id,client_id,theme,updated_by) VALUES (%s,%s,%s::jsonb,%s)
            ON CONFLICT (site_id) DO UPDATE SET client_id=EXCLUDED.client_id,theme=EXCLUDED.theme,
                updated_by=EXCLUDED.updated_by,updated_at=NOW()''',
              (str(site_id), selected['client_id'], json.dumps(theme), selected.get('user_id')))
        get_db().commit()    # the connection rolls back at the end of the request
        forget_unused(site_id, background.get('id'))
        return jsonify(site_id=str(site_id), theme=theme)

    @bp.get(f'{base}/screens')
    @login_required_api
    def live_theme_screens(site_id):
        selected = _selection()
        return jsonify(screens=existing_screens(site_id, selected['client_id'], _host(site_id, selected['client_id'])))

    @bp.post(f'{base}/background')
    @login_required_api
    def live_theme_upload(site_id):
        selected = _selection()
        _write_guard(selected)
        _owned_site(site_id, selected['client_id'])
        sent = request.files.get('image')
        content = sent.stream.read(UPLOAD_MAX_BYTES + 1) if sent else b''
        if not content:
            abort(400, description='Escolha uma imagem.')
        if len(content) > UPLOAD_MAX_BYTES:
            abort(413, description='A imagem passa de 8 MB.')
        try:
            return jsonify(id=store_upload(site_id, content)), 201
        except ValueError as error:
            abort(400, description=str(error))

    @bp.get(f'{base}/background')
    @login_required_api
    def live_theme_background(site_id):
        """Any existing picture of the site, so the team can look at it before saving."""
        selected = _selection()
        host = _host(site_id, selected['client_id'])
        if request.args.get('upload'):
            wanted = {'kind': 'upload', 'id': request.args['upload']}
        else:
            wanted = {'kind': 'page', 'path': request.args.get('path', '')}
        return background_response(site_id, selected['client_id'], host, normalize({'background': wanted})['background'])

    # The public link: the saved look and its picture, nothing chosen by the request.
    @bp.get('/public/live/<token>/live/theme')
    def live_share_theme(token):
        share = _share_of(token)
        if not share:
            abort(404)
        return _public(jsonify(site_id=str(share['site_id']), theme=saved_theme(share['site_id'], share['client_id'])))

    @bp.get('/public/live/<token>/live/theme/background')
    def live_share_background(token):
        share = _share_of(token)
        if not share:
            abort(404)
        response = background_response(share['site_id'], share['client_id'], share['allowed_host'],
                                       saved_theme(share['site_id'], share['client_id'])['background'])
        response.headers['X-Robots-Tag'] = 'noindex, nofollow'
        return response
