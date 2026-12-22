"""New site: first reading of the address, what the form saves, installation state of the Super Tag and its e-mails.

The reading is free: plain HTTP requests, no paid scraping and no AI. Each item answers `ok`, `absent` or `unverified`,
so "we could not look" is never shown as "the site does not have it".
"""
import json
import os
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from threading import BoundedSemaphore
from time import monotonic
from urllib.parse import urljoin, urlparse

import urllib3
from flask import abort, current_app, has_request_context, jsonify, request, session
from itsdangerous import BadData, URLSafeTimedSerializer
from werkzeug.exceptions import BadRequest

from ..auth import login_required_api
from ..db import get_db
from . import reports_link_agentic as agentic
from . import reports_link_inventory as inventory
from . import reports_supertag as supertag
from .reports_flow import _host_allowed, _site_sitemap_urls
from .reports_link_tester import _meta
from .reports_page_metrics import MIN_RELIABLE_SESSIONS
from .reports_supertag_leads import DEFAULT_CONVERSION_RULES
from .reports_v1 import _rows, _selection, _write_guard

PAGE_MAX_BYTES = 1_000_000
GTM_MAX_BYTES = 2_000_000
MAX_CONTAINERS = 3
MAX_REDIRECTS = 4
READ_SECONDS = 12
SITEMAP_LIMIT = 5000
READING_TOKEN_SECONDS = 3600
REMINDER_AFTER = timedelta(days=3)
OPENED_LATEST = timedelta(days=7)   # a panel that opened long ago is no news
MAX_EMAIL_FAILURES = 3
EMAIL = re.compile(r'^[^@\s,;<>]{1,64}@[^@\s,;<>]{1,185}\.[^@\s,;<>.]{2,}$')
OBJECTIVES = {'leads': 'Leads', 'sales': 'Vendas', 'whatsapp': 'WhatsApp', 'enrollment': 'Inscrições', 'content': 'Conteúdo'}
ANALYTICS = ('Google Analytics 4',)
NOT_PIXELS = {'Google Analytics 4', 'Google Tag Manager', 'Cadu Super Tag', 'Universal Analytics (desativado)'}
# A cart address, or files served by a store platform. The name of a platform in an image is only a partner's logo.
_STORE = re.compile(r'''(?:href|action)=["'][^"']*/(?:cart|carrinho|checkout|sacola)(?=["'/?#])'''
                    r'''|(?:href|src)=["'](?:https?:)?//[^/"']*(?:cdn\.shopify\.com|vtexassets\.com|nuvemshop|tiendanube|lojaintegrada)'''
                    r'|/wp-content/plugins/woocommerce/', re.I)
_ENROLLMENT = re.compile(r'inscri[cç]|matr[ií]cul|vestibular|processo seletivo', re.I)
# Bounded on purpose: without limits, a page full of unclosed links takes minutes to search.
_LINK = re.compile(r'<(?:a|button)\b[^>]{0,2000}>.{0,1000}?</(?:a|button)>', re.I | re.S)
# A thank-you page is a short address ("/obrigado", "/contato/obrigado-lead"), never an article that mentions the word.
_THANKS = re.compile(r'/(?:[\w]+-)?(?:obrigad[oa]|thank-?you|thanks)(?:-\w+)?/?$', re.I)
_slots = BoundedSemaphore(4)


# ------------------------------------------------------------------------------------------------------- the page

class OtherDomain(Exception):
    def __init__(self, host):
        super().__init__(host)
        self.host = host


_SEARCHED = [(re.compile(rf'<{tag}\b'), f'</{tag}>') for tag in ('a', 'button', 'form', 'script', 'title')]
_OPENING = re.compile(r'<(?:a|button|form|script|title|meta|link|iframe)\b')
MAX_BROKEN_TAGS = 300


def broken_markup(html):
    """Hundreds of tags left open: after the last closing tag of their kind, or in one stretch without any ">". The
    searches made on a page (here and in the Link Tester's inventory) would take minutes on it."""
    text = html.lower()
    return any(len(opening.findall(text, text.rfind(closing) + 1)) > MAX_BROKEN_TAGS for opening, closing in _SEARCHED) \
        or any(len(_OPENING.findall(stretch)) > MAX_BROKEN_TAGS for stretch in text.split('>'))


def ascii_address(url):
    """The address with its host as the network writes it: "ação.com.br" → "xn--ao-siap.com.br"."""
    text = str(url or '').strip()
    try:
        parsed = urlparse(text if '://' in text else f'https://{text}')
        host = parsed.hostname or ''
        if host.isascii():
            return url
        port = f':{parsed.port}' if parsed.port else ''
        return parsed._replace(netloc=host.encode('idna').decode() + port).geturl()
    except ValueError:  # UnicodeError included: the address check answers for a bad one
        return url


def open_page(url, max_bytes=PAGE_MAX_BYTES):
    """The page behind an address, following http→https and www redirects of the same domain. Every hop is checked to be
    public. Raises OtherDomain when it leaves the domain, BadRequest for a bad address, OSError-like for the network."""
    current, asked = url, None
    for _ in range(MAX_REDIRECTS + 1):
        parsed, host, addresses = supertag._check_site_url(ascii_address(current))
        asked = asked or host
        if not (_host_allowed(host, asked) or _host_allowed(asked, host)):
            raise OtherDomain(host)
        response = supertag._pinned_get(parsed.geturl(), addresses, accept='text/html')
        try:
            location = response.headers.get('Location')
            if response.status_code in {301, 302, 303, 307, 308} and location:
                current = urljoin(parsed.geturl(), location)
                continue
            response.max_bytes = max_bytes
            content_type = response.headers.get('Content-Type', '').lower()
            html = b''.join(response.iter_content(16_384)).decode(supertag._html_charset(content_type), errors='replace') if 'html' in content_type else ''
            # Postgres refuses NUL in text and JSON (a UTF-16 page without charset is full of them).
            return {'url': parsed.geturl(), 'host': host, 'status': response.status_code, 'html': html.replace('\x00', ''),
                    'broken': broken_markup(html)}
        finally:
            response.close()
    raise BadRequest('O endereço redireciona vezes demais. Informe a URL final do site.')


NETWORK_ERRORS = (OSError, ValueError, urllib3.exceptions.HTTPError)


def gtm_containers(html):
    """Published GTM containers of the page, as text to search in: {id: text or None when it could not be read}.
    Custom HTML inside a container is a JavaScript string, so its escapes are undone first."""
    ids = list(dict.fromkeys(re.findall(r'\bGTM-[A-Z0-9]{4,10}\b', html or '')))[:MAX_CONTAINERS]
    found = {}
    for container in ids:
        got = agentic._get(f'https://www.googletagmanager.com/gtm.js?id={container}', accept='*/*', limit=GTM_MAX_BYTES)
        text = got['body'] if got['status'] == 200 else None
        if text:
            text = re.sub(r'\\(?:u00|x)([0-9a-fA-F]{2})', lambda match: chr(int(match.group(1), 16)), text)
            text = text.replace('\\/', '/').replace('\\"', '"').replace("\\'", "'")
        found[container] = text
    return found


def container_platforms(text):
    """Analytics and pixels configured inside a published container. Ids count only when quoted: the container also
    carries Google's own code, where a bare "G-…" can be anything."""
    found = {}
    for name, hosts, patterns in inventory.PLATFORMS:
        if name == 'Google Tag Manager':
            continue
        ids = {match for pattern in patterns for match in re.findall(pattern, text)}
        if name in ('Google Analytics 4', 'Google Ads', 'Universal Analytics (desativado)'):
            ids = {item for item in ids if len(item) >= 10 and (f'"{item}"' in text or f"'{item}'" in text)}
        if name == 'Google Ads':
            ids |= {f'AW-{item}' for item in re.findall(r'"vtp_conversionId"\s*:\s*"(\d{6,12})"', text)}
        # A pixel set by a template keeps its id in a variable; the script it loads still names it.
        if ids or (not name.startswith('Google') and any(host in text for host in hosts if '.' in host.split('/')[0])):
            found[name] = sorted(ids)[:6]
    return found


# --------------------------------------------------------------------------------------------- objective (rules only)

def page_signals(html, inv, sitemap_urls=(), about=''):
    """`about` is the title and description: on a site drawn by JavaScript they are all the page says about itself."""
    links = about + ' ' + ' '.join(re.sub(r'\s+', ' ', link) for link in _LINK.findall(html or ''))
    return {'store': bool(_STORE.search(html or '')), 'enrollment': bool(_ENROLLMENT.search(links)),
            'forms': sum(1 for form in inv.get('forms') or [] if form['has_email'] or form['has_phone']),
            'whatsapp': int((inv.get('contacts') or {}).get('whatsapp') or 0),
            'thanks_page': next((path for path in (urlparse(url).path for url in sitemap_urls) if _THANKS.search(path)), None)}


def suggest_objective(signals):
    """(objective, reason shown in the form), from what the first page shows. The person has the last word."""
    forms, thanks = signals.get('forms') or 0, signals.get('thanks_page')
    if signals.get('store'):
        return 'sales', 'Encontramos carrinho ou loja virtual.'
    if signals.get('enrollment'):
        return 'enrollment', 'Encontramos chamadas de inscrição ou matrícula.'
    if forms or thanks:
        parts = ([f'{forms} formulário{"s" if forms > 1 else ""} de contato'] if forms else []) + ([f'a página {thanks}'] if thanks else [])
        return 'leads', f'Encontramos {" e ".join(parts)}.'
    if signals.get('whatsapp'):
        return 'whatsapp', 'O contato do site é pelo WhatsApp.'
    return 'content', 'Não vimos formulário, loja nem WhatsApp na página inicial. Confirme o objetivo.'


def objective_config(objective):
    """Conversion settings a new site starts with. The form and the thank-you page share one name, so the collector's
    deduplication counts a lead that triggers both only once."""
    if objective in ('leads', 'enrollment'):
        name = 'inscricao' if objective == 'enrollment' else 'lead'
        return {'conversion_rules': [{'type': 'valid_form', 'name': name}, *({**rule, 'name': name} for rule in DEFAULT_CONVERSION_RULES)]}
    return {'conversion_defaults': False} if objective == 'content' else {}


# ------------------------------------------------------------------------------------------------------ the reading

_TITLE_BREAK = re.compile(r'\s+[|\-–—·•»:]+\s+|\s*[|·•»]\s*|:\s+')
_GENERIC_NAME = re.compile(r'(?:in[ií]cio|home(?:page)?|p[áa]gina inicial|(?:seja )?bem[- ]vindo[sa]?|site oficial|oficial|index|welcome)[.!]?', re.I)
_LOOSE_END = re.compile(r'(?:\s+(?:[aeo]|as|os|ao|com|d[aeo]s?|em|n[ao]s?|para|por|que))+$', re.I)
_SECOND_LEVEL = {'com', 'net', 'org', 'gov', 'edu', 'ind', 'art', 'adv', 'med', 'eco', 'blog', 'co'}


def _plain(text):
    return re.sub(r'[^a-z0-9]', '', unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().lower())


def site_name(title, host, brand=''):
    """The short name of a site: what it calls itself, else the piece of the title that is in its address ("Matrículas
    2027 | Colégio Sol" → "Colégio Sol"), else the first piece that says something, else the address."""
    labels = [part for part in (host or '').split('.') if part and part != 'www']
    root = labels[-3] if len(labels) > 2 and labels[-2] in _SECOND_LEVEL else labels[-2] if len(labels) > 1 else ''.join(labels)
    root = _plain(root)
    for source in (brand, title):
        parts = [part.strip(' -–—|') for part in _TITLE_BREAK.split(' '.join((source or '').split()))]
        parts = [part for part in parts if len(_plain(part)) > 1 and not _GENERIC_NAME.fullmatch(part)]
        if parts:
            match = [part for part in parts if len(root) > 2 and (_plain(part) in root or root in _plain(part))]
            name = min(match, key=len) if match else parts[0]
            return name if len(name) <= 60 else _LOOSE_END.sub('', name[:60].rsplit(' ', 1)[0]).rstrip(' ,;:-')
    return root[:1].upper() + root[1:]


def _basics(page):
    html = page['html']
    title, icon = supertag._site_preview(html)
    description = _meta(html, 'description') or _meta(html, 'og:description') or ''
    return {'title': site_name(title, page['host'], _meta(html, 'og:site_name')), 'description': ' '.join(description.split())[:300], 'favicon': urljoin(page['url'], icon)[:1000]}


def _read_sitemap(root, host):
    urls, truncated = _site_sitemap_urls(root, host, limit=SITEMAP_LIMIT)
    if urls:
        return {'status': 'ok', 'pages': len(urls), 'truncated': bool(truncated)}, urls
    probe = agentic._get(urljoin(root, '/sitemap.xml'))
    refused = probe['status'] is None or probe['status'] in agentic.BLOCK_STATUS or probe['status'] >= 500
    return {'status': 'unverified' if refused else 'absent'}, []


def _read_llms(root):
    got = agentic._get(urljoin(root, '/llms.txt'))
    if got['status'] is None or got['status'] in agentic.BLOCK_STATUS or got['status'] >= 500:
        return {'status': 'unverified'}
    parsed = agentic._llms(got)
    return {'status': 'ok', 'links': parsed['links'], 'sections': parsed['sections']} if parsed['valid'] else {'status': 'absent'}


def _tag_items(inv, containers):
    """Analytics, GTM, pixels, consent and an existing Super Tag, from the page code and its published containers."""
    code = {item['name']: item['ids'] for item in inv['platforms']}
    through = {}
    for text in containers.values():
        for name, ids in container_platforms(text or '').items():
            through[name] = sorted(set(through.get(name, [])) | set(ids))
    opaque = any(text is None for text in containers.values())

    def item(name):
        if name in code:
            return {'status': 'ok', 'ids': code[name], 'via': 'code'}
        if name in through:
            return {'status': 'ok', 'ids': through[name], 'via': 'gtm'}
        return {'status': 'unverified', 'via': 'gtm'} if opaque else {'status': 'absent'}
    pixels = sorted((set(code) | set(through)) - NOT_PIXELS)
    consent = inv['consent']['tools']
    return {'analytics': item(ANALYTICS[0]),
            'gtm': {'status': 'ok', 'ids': list(containers)} if containers else {'status': 'absent'},
            'pixels': {'status': 'ok', 'names': pixels} if pixels else {'status': 'unverified' if opaque else 'absent'},
            'consent': {'status': 'ok', 'names': consent} if consent else {'status': 'absent'},
            'supertag': item('Cadu Super Tag')}


ITEMS = ('sitemap', 'llms', 'analytics', 'gtm', 'pixels', 'consent', 'supertag')


def read_site(url, seconds=READ_SECONDS):
    """Everything the form shows about an address. Never raises for a site that does not answer: `reachable` says so."""
    deadline = monotonic() + seconds
    result = {'reachable': False, 'items': {key: {'status': 'unverified'} for key in ITEMS}, 'objective': None}
    # The reads run without the app: a slow server is abandoned at the deadline, never waited for.
    pool = ThreadPoolExecutor(max_workers=4)
    try:
        page = open_page(url)
        result.update(host=page['host'], status=page['status'], reachable=page['status'] < 400 and bool(page['html']) and not page['broken'])
        if not result['reachable']:
            return result
        result.update(_basics(page))
        inv = inventory.build(page['html'], '', page['url'])
        jobs = {'sitemap': pool.submit(_read_sitemap, page['url'], page['host']), 'llms': pool.submit(_read_llms, page['url']),
                'gtm': pool.submit(gtm_containers, page['html'])}
        wait(jobs.values(), timeout=max(0.5, deadline - monotonic()))

        def done(name):
            return jobs[name].result() if jobs[name].done() and not jobs[name].exception() else None
        containers = done('gtm')
        if containers is None:
            containers = dict.fromkeys(re.findall(r'\bGTM-[A-Z0-9]{4,10}\b', page['html']))
        result['items'].update(_tag_items(inv, containers))
        sitemap, urls = done('sitemap') or ({'status': 'unverified'}, [])
        result['items'].update(sitemap=sitemap, llms=done('llms') or {'status': 'unverified'})
        objective, reason = suggest_objective(page_signals(page['html'], inv, urls, f"{supertag._site_preview(page['html'])[0]} {result['title']} {result['description']}"))
        result['objective'] = {'value': objective, 'reason': reason}
    except NETWORK_ERRORS:
        pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return result


def _serializer():
    return URLSafeTimedSerializer(current_app.config['SECRET_KEY'], salt='reports-site-reading')


def seal_reading(client_id, reading):
    """The reading travels through the browser signed, so saving neither repeats 12 s of requests nor trusts the page."""
    return _serializer().dumps({'client_id': client_id, 'reading': reading})


def open_reading(client_id, host, token):
    try:
        value = _serializer().loads(str(token or ''), max_age=READING_TOKEN_SECONDS)
    except BadData:
        return None
    reading = value.get('reading') or {}
    same = reading.get('host') and (_host_allowed(reading['host'], host) or _host_allowed(host, reading['host']))
    return reading if value.get('client_id') == client_id and same else None


# --------------------------------------------------------------------------------------------------- saving the setup

FIELDS = {'description', 'objective', 'favicon', 'installer_email', 'reading'}
EDITABLE = {'description', 'objective', 'installer_email'}


def _objective(value):
    if not isinstance(value, str) or value not in OBJECTIVES:
        abort(400, description='Escolha o objetivo do site.')
    return value


def _description(value):
    return ' '.join(str(value or '').split())[:300]


def _installer(value):
    email = str(value or '').strip().lower()
    if email and (len(email) > 254 or not EMAIL.match(email)):
        abort(400, description='O e-mail de quem vai instalar é inválido.')
    return email or None


def validate(payload):
    """Setup fields of the create request, or None when the caller is an older screen that does not send them."""
    if 'objective' not in payload:
        if FIELDS & set(payload):
            abort(400, description='Escolha o objetivo do site.')
        return None
    favicon = str(payload.get('favicon') or '').strip()
    return {'objective': _objective(payload['objective']), 'description': _description(payload.get('description')),
            'favicon': favicon if len(favicon) <= 1000 and re.match(r'https?://', favicon) else '', 'installer_email': _installer(payload.get('installer_email'))}


def save_setup(selected, site, setup, reading):
    """The setup row, the starting conversion settings and the availability monitor of a site that was just created."""
    from .reports_site_monitor import sync_auto_pages
    config = {**(site.get('config') or {}), **objective_config(setup['objective'])}
    _rows('UPDATE cadu_reports_supertag_sites SET config=%s::jsonb,config_version=config_version+1,updated_at=NOW() WHERE id=%s',
          (json.dumps(config), str(site['id'])))
    site['config'] = config
    site['config_version'] = int(site.get('config_version') or 0) + 1
    _rows('''INSERT INTO cadu_reports_site_setup (site_id,client_id,created_by,description,objective,favicon,reading,read_at,installer_email)
        VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb,CASE WHEN %s THEN NOW() END,%s) ON CONFLICT (site_id) DO NOTHING''',
          (str(site['id']), selected['client_id'], session.get('user_id'), setup['description'], setup['objective'], setup['favicon'],
           json.dumps(reading) if reading else None, bool(reading), setup['installer_email']))
    with get_db().cursor() as cursor:
        sync_auto_pages(cursor, str(site['id']), selected['client_id'], site['allowed_host'],
                        [{'host': site['allowed_host'], 'path': '/', 'label': 'Página inicial'}])


def update_setup(client_id, site_id, payload):
    """Edits the site's administrative data, in the caller's transaction. Conversion rules are never touched here.
    A site older than the form gets its row with the e-mails already marked as sent, so editing it never sends one,
    and with its real age, so a site with visits is not shown as one that is just starting."""
    clean = {'objective': _objective, 'description': _description, 'installer_email': _installer}
    values = {field: clean[field](payload[field]) for field in clean if field in payload}
    if not values:
        return
    if not setup_ready():
        abort(503, description='A edição destes dados ainda não está disponível. Tente novamente mais tarde.')
    changed = _rows(f'''UPDATE cadu_reports_site_setup SET {','.join(f'{field}=%s' for field in values)},updated_at=NOW()
        WHERE site_id=%s AND client_id=%s RETURNING site_id''', (*values.values(), str(site_id), client_id))
    if changed:
        return
    if 'objective' not in values:
        abort(400, description='Escolha o objetivo do site.')
    _rows('''INSERT INTO cadu_reports_site_setup (site_id,client_id,created_by,description,objective,installer_email,
            installing_email_at,active_email_at,reminder_email_at,opened_email_at,first_event_at)
        SELECT s.id,%s,%s,%s,%s,%s,NOW(),NOW(),NOW(),NOW(),
            CASE WHEN EXISTS (SELECT 1 FROM cadu_reports_supertag_events e WHERE e.site_id=s.id) THEN s.created_at END
        FROM cadu_reports_supertag_sites s WHERE s.id=%s''',
          (client_id, session.get('user_id'), values.get('description', ''), values['objective'], values.get('installer_email'), str(site_id)))


# -------------------------------------------------------------------------------------------------- installation state

def install_state(tag_found, first_event_at):
    return 'active' if first_event_at else 'installed' if tag_found else 'waiting'


def look_for_tag(site):
    """Opens the site: is the tag in its code, or inside a published GTM container?"""
    found = {'reachable': False, 'status': None, 'tag_in_html': False, 'tag_in_gtm': False, 'gtm_detected': False}
    try:
        page = open_page(f"https://{site['allowed_host']}/")
    except OtherDomain as failure:
        return {**found, 'redirect_to': failure.host}
    except NETWORK_ERRORS + (BadRequest,):
        return found
    containers = {}
    in_html = site['public_id'] in page['html']
    if not in_html:
        containers = gtm_containers(page['html'])
    return {'reachable': page['status'] < 400, 'status': page['status'], 'tag_in_html': in_html,
            'tag_in_gtm': any(site['public_id'] in (text or '') for text in containers.values()),
            'gtm_detected': bool(containers) or 'googletagmanager.com/gtm.js' in page['html'] or 'GTM-' in page['html']}


def install_check(site, client_id, live=True):
    """State of the installation. `live=False` reads only the database (the form's automatic polling)."""
    site_id = str(site['id'])
    first = _rows('''SELECT MIN(occurred_at) AS at FROM cadu_reports_supertag_events
        WHERE site_id=%s AND expires_at>NOW() AND occurred_at>=NOW()-INTERVAL '30 days' ''', (site_id,))[0]['at']
    saved = setup_row(site_id, client_id)
    seen = bool(saved and saved['tag_seen_at'])
    result = {'host': site['allowed_host'], 'live': live}
    if live:
        look = look_for_tag(site)
        result.update(look)
        # A page we could not open says nothing: what was already seen stays.
        seen = look['tag_in_html'] or look['tag_in_gtm'] or (seen and not look['reachable'])
    if saved and ((seen and not saved['tag_seen_at']) or (first and not saved['first_event_at'])):
        _rows('''UPDATE cadu_reports_site_setup SET tag_seen_at=COALESCE(tag_seen_at,CASE WHEN %s THEN NOW() END),
            first_event_at=COALESCE(first_event_at,%s),updated_at=NOW() WHERE site_id=%s''', (seen, first, site_id))
        get_db().commit()
    return {**result, 'state': install_state(seen, first), 'first_event_at': first, 'checked_at': datetime.now(timezone.utc).isoformat()}


def setup_ready():
    return bool(_rows("SELECT to_regclass('cadu_reports_site_setup') IS NOT NULL AS ready")[0]['ready'])


def setup_row(site_id, client_id):
    if not setup_ready():
        return None
    found = _rows('SELECT * FROM cadu_reports_site_setup WHERE site_id=%s AND client_id=%s', (str(site_id), client_id))
    return found[0] if found else None


def site_stage(site, now=None):
    """Where a site stands for the screens: installing, first (visits), low (traffic) or None = show everything.
    A site that had traffic and stopped is not new: the silence alert covers it."""
    if site.get('revoked_at') or not site.get('enabled', True):
        return None
    sessions = int(site.get('sessions_30d') or 0)
    since = site.get('first_event_at') or site.get('created_at')
    if not site.get('last_event_at'):
        return None if site.get('first_event_at') else 'installing'
    if not sessions or sessions >= MIN_RELIABLE_SESSIONS:
        return None
    now = now or datetime.now(timezone.utc)
    return 'low' if since and now - since > timedelta(days=30) else 'first'


def add_stage(sites, client_id, can_edit=False):
    """stage + setup of each site in the list. The installer's e-mail only goes to who can edit the site."""
    if not sites:
        return sites
    counts = {str(row['id']): row['sessions'] for row in _rows('''SELECT s.id,
            (SELECT COUNT(*) FROM (SELECT 1 FROM cadu_reports_supertag_sessions v
                WHERE v.site_id=s.id AND v.last_seen_at>=NOW()-INTERVAL '30 days' LIMIT %s) few) AS sessions
        FROM cadu_reports_supertag_sites s WHERE s.client_id=%s''', (MIN_RELIABLE_SESSIONS, client_id))}
    setups = {}
    if setup_ready():
        setups = {str(row['site_id']): row for row in _rows('''SELECT site_id,description,objective,favicon,installer_email,reading,read_at,tag_seen_at,first_event_at,
                (installing_email_at IS NOT NULL) AS email_sent FROM cadu_reports_site_setup WHERE client_id=%s''', (client_id,))}
    monitors = {}
    if _rows("SELECT to_regclass('cadu_reports_site_monitor') IS NOT NULL AS ready")[0]['ready']:
        monitors = {str(row['site_id']): row['status'] for row in _rows('SELECT site_id,status FROM cadu_reports_site_monitor WHERE client_id=%s', (client_id,))}
    for site in sites:
        setup = setups.get(str(site['id']))
        site['sessions_30d'] = int(counts.get(str(site['id'])) or 0)
        site['monitor_status'] = monitors.get(str(site['id']))
        site['sessions_needed'] = MIN_RELIABLE_SESSIONS
        site['stage'] = site_stage({**site, 'first_event_at': (setup or {}).get('first_event_at')})
        site['setup'] = {key: setup[key] for key in ('description', 'objective', 'favicon', 'read_at', 'tag_seen_at', 'email_sent')} | {
            'items': (setup['reading'] or {}).get('items')} | ({'installer_email': setup['installer_email']} if can_edit else {}) if setup else None
    from .reports_site_collecting import mark_collecting
    return mark_collecting(sites, client_id)


# ------------------------------------------------------------------------------------------------------------ e-mails

def _public_base():
    return str(current_app.config.get('CONNECT_URL') or os.environ.get('REPORTS_PUBLIC_BASE_URL') or '').rstrip('/')


def _site_for_email(site_id):
    rows = _rows('''SELECT s.id::text AS id,s.client_id,s.customer_id,s.public_id,s.label,s.allowed_host,p.objective,p.reading,p.installer_email,
            u.email AS creator_email,u.nome_completo AS creator_name
        FROM cadu_reports_site_setup p JOIN cadu_reports_supertag_sites s ON s.id=p.site_id
        LEFT JOIN tbl_contato_cliente u ON u.id_contato_cliente=p.created_by AND u.status=TRUE
        WHERE p.site_id=%s AND s.enabled=TRUE AND s.revoked_at IS NULL''', (str(site_id),))
    return rows[0] if rows else None


def reading_summary(reading):
    """Short lines about the reading, for the e-mail. Only what was found or is certainly missing."""
    items = (reading or {}).get('items') or {}
    lines = []

    def add(label, key, text):
        item = items.get(key) or {}
        if item.get('status') == 'ok':
            lines.append({'label': label, 'value': text(item)})
        elif item.get('status') == 'absent':
            lines.append({'label': label, 'value': 'Não encontrado'})
    add('Sitemap', 'sitemap', lambda item: '1 página' if item['pages'] == 1 else f"{item['pages']} páginas")
    add('llms.txt', 'llms', lambda item: 'Encontrado')
    add('Google Analytics', 'analytics', lambda item: ', '.join(item.get('ids') or []) or 'Encontrado')
    add('Google Tag Manager', 'gtm', lambda item: ', '.join(item['ids']))
    return lines


SUBJECTS = {'installing': 'Instale a Super Tag em {host}', 'active': 'Super Tag conectada em {host}', 'opened': 'O painel de {host} está liberado',
            'reminder': 'A Super Tag de {host} ainda não recebeu visitas'}
CTA = {'active': 'Acompanhar a coleta', 'opened': 'Abrir o painel'}
ILLUSTRATIONS = {'active': 'tag-conectada.jpg', 'opened': 'site-analisado.jpg'}


def _send(**message):
    """The global connector, also from the worker: the app's templates read the session, which only exists in a request."""
    from ..services.cadu_email_connector import send_cadu_event
    if has_request_context():
        return send_cadu_event(**message)
    with current_app.test_request_context('/'):
        return send_cadu_event(**message)


def send_setup_email(kind, site_id):
    """(sent, failed) addresses. The installer may have no account, so their copy never links to the app."""
    from ..services.brevo_service import email_asset_url, product_email_brand
    site = _site_for_email(site_id)
    if not site:
        return [], []
    base, sent, failed = _public_base(), [], []
    creator, installer = site['creator_email'], site['installer_email']
    people = [(creator, site['creator_name'] or 'Equipe', False)] if creator else []
    connected = kind in CTA
    if not connected and installer and installer != (creator or '').lower():
        people.append((installer, 'Equipe', True))
    # The screens open on the last client used in the browser: without this one, the link could show another client's site.
    customer = f"&customer={site['customer_id']}" if site['customer_id'] else ''
    path = f"/connect/app/{'overview' if connected else 'supertag'}?scope_site={site['id']}{customer}"
    for address, name, external in people:
        result = {}
        try:
            result = _send(
                product='connect', event=f'connect.site_{kind}',
                template='site-em-instalacao.html', recipient=address, recipient_name=name, client_id=site['client_id'],
                subject=SUBJECTS[kind].format(host=site['allowed_host']),
                params={'BRAND': {**product_email_brand('connect'), 'name': 'Super Tag'}, 'KIND': kind,
                        'ILLUSTRATION_URL': email_asset_url(f'/static/emails/supertag/{ILLUSTRATIONS[kind]}') if kind in ILLUSTRATIONS else '', 'EXTERNAL': external, 'SITE_NAME': site['label'], 'HOST': site['allowed_host'],
                        'REQUESTED_BY': site['creator_name'] or 'A equipe', 'OBJECTIVE': OBJECTIVES[site['objective']],
                        'SUMMARY': reading_summary(site['reading']) if kind == 'installing' else [],
                        'SNIPPET': '' if connected else supertag._supertag_snippet(site, base), 'SNIPPET_GTM': '' if connected else supertag._supertag_gtm_snippet(site, base),
                        'CTA_LABEL': '' if external or not base else CTA.get(kind, 'Acompanhar a instalação'),
                        'CTA_URL': '' if external or not base else f'{base}{path}'})
        except Exception:
            current_app.logger.exception('E-mail %s do site %s falhou', kind, site_id)
        (sent if (result or {}).get('success') else failed).append(address)
    return sent, failed


def _deliver(kind, site_id):
    """Sends an e-mail already claimed in the database. A total failure gives the claim back, up to MAX_EMAIL_FAILURES
    in a row; the count then starts over, so one e-mail's failures are not charged to the next."""
    sent, failed = send_setup_email(kind, site_id)
    if sent:
        _rows('UPDATE cadu_reports_site_setup SET email_failures=0 WHERE site_id=%s AND email_failures>0', (str(site_id),))
        get_db().commit()
    else:
        _rows(f'''UPDATE cadu_reports_site_setup SET email_failures=CASE WHEN email_failures+1<%s THEN email_failures+1 ELSE 0 END,updated_at=NOW(),
            {kind}_email_at=CASE WHEN email_failures+1<%s THEN NULL ELSE {kind}_email_at END WHERE site_id=%s''', (MAX_EMAIL_FAILURES, MAX_EMAIL_FAILURES, str(site_id)))
        get_db().commit()
    return sent, failed


def process_setups():
    """Worker step: tells who registered the site that the tag is connected and, 24 hours later, that the panel is open; or
    reminds once when nothing came in 3 days.
    The claim is committed before sending, so two workers (or a crash) never send the same e-mail twice."""
    if not setup_ready():
        return 0
    _rows('''UPDATE cadu_reports_site_setup p SET first_event_at=e.at,updated_at=NOW()
        FROM (SELECT w.site_id,(SELECT MIN(occurred_at) FROM cadu_reports_supertag_events v WHERE v.site_id=w.site_id AND v.expires_at>NOW()) AS at
              FROM cadu_reports_site_setup w WHERE w.first_event_at IS NULL) e
        WHERE p.site_id=e.site_id AND e.at IS NOT NULL''')
    from .reports_site_collecting import WAIT
    now = datetime.now(timezone.utc)
    # After a long stop of the worker only the news that still holds goes out: "open", never "connected, wait 24 hours".
    active = _rows('''UPDATE cadu_reports_site_setup p SET active_email_at=NOW(),updated_at=NOW() FROM cadu_reports_supertag_sites s
        WHERE s.id=p.site_id AND s.enabled=TRUE AND s.revoked_at IS NULL AND p.first_event_at>%s AND p.active_email_at IS NULL RETURNING p.site_id''', (now - WAIT,))
    opened = _rows('''UPDATE cadu_reports_site_setup p SET opened_email_at=NOW(),active_email_at=COALESCE(p.active_email_at,NOW()),updated_at=NOW(),
            email_failures=CASE WHEN p.active_email_at IS NULL THEN 0 ELSE p.email_failures END
        FROM cadu_reports_supertag_sites s WHERE s.id=p.site_id AND s.enabled=TRUE AND s.revoked_at IS NULL
            AND p.first_event_at<=%s AND p.first_event_at>%s AND p.opened_email_at IS NULL RETURNING p.site_id''', (now - WAIT, now - WAIT - OPENED_LATEST))
    late = _rows('''UPDATE cadu_reports_site_setup p SET reminder_email_at=NOW(),updated_at=NOW() FROM cadu_reports_supertag_sites s
        WHERE s.id=p.site_id AND s.enabled=TRUE AND s.revoked_at IS NULL AND p.first_event_at IS NULL AND p.reminder_email_at IS NULL
            AND p.created_at<%s RETURNING p.site_id''', (now - REMINDER_AFTER,))
    get_db().commit()
    for kind, rows in (('active', active), ('opened', opened), ('reminder', late)):
        for row in rows:
            _deliver(kind, row['site_id'])
    return len(active) + len(opened) + len(late)


# ------------------------------------------------------------------------------------------------------------- routes

def _site_or_404(selected, site_id):
    found = _rows('''SELECT id,client_id,public_id,label,allowed_host FROM cadu_reports_supertag_sites
        WHERE id=%s AND client_id=%s AND revoked_at IS NULL''', (str(site_id), selected['client_id']))
    if not found:
        abort(404)
    return found[0]


def full_reading(client_id, url):
    """The answer the form waits for: the reading, signed for this account, or the domain the address leads to."""
    if not _slots.acquire(blocking=False):
        abort(429, description='Há outras leituras em andamento. Tente novamente em instantes.')
    try:
        reading = read_site(url)
    except OtherDomain as failure:
        return {'redirect_to': failure.host}
    finally:
        _slots.release()
    return {**reading, 'token': seal_reading(client_id, reading) if reading['reachable'] else None}


def register(bp):
    from . import reports_site_collecting
    reports_site_collecting.register(bp)

    @bp.get('/api/v2/reports/supertag/site-read')
    @login_required_api
    def supertag_site_read():
        return jsonify(**full_reading(_selection()['client_id'], request.args.get('url')))

    @bp.post('/api/v2/reports/supertag/sites/<uuid:site_id>/prepare')
    @login_required_api
    def supertag_site_prepare(site_id):
        """After saving: the page catalog and, when the form was saved before the reading ended, the reading itself."""
        from .reports_site_pages import refresh_catalog
        selected = _selection(request.get_json(silent=True) or {})
        _write_guard(selected)
        site = _site_or_404(selected, site_id)
        setup = setup_row(site_id, selected['client_id'])
        if setup and not setup['reading']:
            try:
                reading = read_site(f"https://{site['allowed_host']}/")
            except (OtherDomain, BadRequest):
                reading = None
            if reading and reading['reachable']:
                _rows('UPDATE cadu_reports_site_setup SET reading=%s::jsonb,read_at=NOW(),updated_at=NOW() WHERE site_id=%s', (json.dumps(reading), str(site_id)))
                get_db().commit()
        pages, _truncated = refresh_catalog(selected['client_id'], site['allowed_host'])
        return jsonify(pages=pages)

    @bp.post('/api/v2/reports/supertag/sites/<uuid:site_id>/install-email')
    @login_required_api
    def supertag_site_install_email(site_id):
        """First send and "Reenviar" of the installation e-mail, at most once a minute per site."""
        payload = request.get_json(silent=True) or {}
        selected = _selection(payload)
        _write_guard(selected)
        _site_or_404(selected, site_id)
        claimed = _rows('''UPDATE cadu_reports_site_setup SET installing_email_at=NOW(),updated_at=NOW()
            WHERE site_id=%s AND client_id=%s AND (installing_email_at IS NULL OR installing_email_at<NOW()-INTERVAL '1 minute')
            RETURNING site_id''', (str(site_id), selected['client_id']))
        get_db().commit()
        if not claimed:
            if not setup_row(site_id, selected['client_id']):
                abort(404)
            abort(429, description='O e-mail acabou de ser enviado. Aguarde um minuto para reenviar.')
        sent, failed = send_setup_email('installing', site_id)
        if not sent:
            _rows('UPDATE cadu_reports_site_setup SET installing_email_at=NULL,updated_at=NOW() WHERE site_id=%s', (str(site_id),))
            get_db().commit()
        return jsonify(sent=sent, failed=failed)
