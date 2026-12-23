"""The favicon of a site, for the public links of the Super Tag.

The page's CSP only takes pictures of our own address, and the visitor must not call the site just for opening the link:
so the server reads the icon once (public addresses only, checked at every hop) and serves its own copy.
"""
import io
import re
from html import unescape
from time import monotonic
from urllib.parse import urljoin

import urllib3
from flask import make_response
from PIL import Image
from werkzeug.exceptions import HTTPException

from ..cadu_workspace.brand_site_inspector import _request
from .reports_site_setup import OtherDomain, open_page
from .reports_swr import remembered

SIZE = 64
MAX_BYTES = 500_000
MAX_SIDE = 2048
MAX_TRIES = 4
FRESH, STALE = 6 * 3600, 7 * 86400
RETRY = 600                    # a site without a readable icon is asked again after this
TOTAL_SECONDS = 10             # no new address is tried after this: someone is waiting for the page
_last_good = {}
GLOBE = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#98a2b3" stroke-width="1.6">'
         b'<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c5 5 5 13 0 18M12 3c-5 5-5 13 0 18"/></svg>')
# Network, address and picture errors are all "this is not an icon we can use".
UNREADABLE = (HTTPException, OtherDomain, OSError, ValueError, SyntaxError, urllib3.exceptions.HTTPError,
              Image.DecompressionBombError)
# The document itself is an SVG; a page with a drawing inside is not.
# Possessive (*+, ?+): what was skipped is never read again, so a page made of comments cannot hold the server.
_SVG = re.compile(rb'(?:\xef\xbb\xbf)?+\s*+(?:(?><\?xml.*?\?>|<!--.*?-->|<!doctype\s+svg\b[^>\[]*+(?:\[.*?\]\s*+)?+>)\s*+)*+<svg\b', re.I | re.S)


def _attribute(tag, name):
    match = re.search(rf'''\s{name}\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))''', tag, re.I)
    return unescape(next((value for value in match.groups() if value is not None), '')).strip() if match else ''


def icon_addresses(html, base, schemes=('http://', 'https://')):
    """The icons the page declares, the ones we can resize first, and then the default address of every site."""
    found = []
    for tag in re.findall(r'<link\b[^>]*>', html, re.I):
        rel, href = _attribute(tag, 'rel').lower().split(), _attribute(tag, 'href')
        if href and ('icon' in rel or 'apple-touch-icon' in rel):
            vector = 'svg' in _attribute(tag, 'type').lower() or href.split('?')[0].lower().endswith('.svg')
            try:
                found.append((2 if vector else 1 if 'icon' not in rel else 0, urljoin(base, href)))
            except ValueError:
                continue   # a malformed address, such as an unfilled template: the other icons still count
    ordered = [address for _, address in sorted(found, key=lambda item: item[0])]
    # The default address always keeps its place among the tries.
    declared = [address for address in dict.fromkeys(ordered) if address.startswith(schemes)]
    return list(dict.fromkeys([*declared[:MAX_TRIES - 1], urljoin(base, '/favicon.ico')]))


def as_icon(content):
    """(bytes, type) ready to serve: PNG drawn by us, or the SVG as it came. Raises when it is not a picture."""
    if _SVG.match(content[:4096]):
        return content, 'image/svg+xml'
    with Image.open(io.BytesIO(content), formats=('PNG', 'ICO', 'JPEG', 'GIF', 'WEBP')) as image:
        if max(image.size) > MAX_SIDE:   # known from the header, before anything is decoded
            raise ValueError('Ícone grande demais.')
        picture = image.convert('RGBA')
    picture.thumbnail((SIZE, SIZE))
    output = io.BytesIO()
    picture.save(output, format='PNG')
    return output.getvalue(), 'image/png'


def _download(url, deadline):
    response, _ = _request(url, accept='image/*,*/*;q=0.2', max_bytes=MAX_BYTES + 1)
    try:
        if response.status_code != 200:
            raise ValueError('Ícone não encontrado.')
        content = b''
        for chunk in response.iter_content(16_384):
            content += chunk
            if monotonic() > deadline:
                raise ValueError('O ícone demorou demais.')
    finally:
        response.close()
    if len(content) > MAX_BYTES:
        raise ValueError('Ícone grande demais.')
    return content


def read_icon(host):
    """The site's icon, or None when it has none we can read."""
    deadline = monotonic() + TOTAL_SECONDS
    base, html = f'https://{host}/', ''
    try:
        page = open_page(base)
        base, html = page['url'], page['html']
    except UNREADABLE:
        pass   # the default address may still answer
    for address in icon_addresses(html, base):
        if monotonic() > deadline:
            break
        try:
            return as_icon(_download(address, deadline))
        except UNREADABLE:
            continue
    return None


def _reading(host):
    """A reading that fails keeps the last icon that worked: the site may only be down for a moment."""
    icon = read_icon(host) or _last_good.get(host)
    if icon:
        _last_good[host] = icon
    return icon


def icon_response(host):
    key = ('site-icon', host)
    icon = (remembered(key, lambda: _reading(host), fresh=FRESH, stale=STALE)
            or remembered(key, lambda: _reading(host), fresh=RETRY, stale=RETRY))
    content, mimetype = icon or (GLOBE, 'image/svg+xml')
    response = make_response(content)
    response.headers['Content-Type'] = mimetype
    response.headers['Cache-Control'] = f'public, max-age={86400 if icon else 3600}'
    response.headers['X-Robots-Tag'] = 'noindex, nofollow'
    # An SVG of someone else opened on its own must not run anything under our address.
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Content-Security-Policy'] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    return response
