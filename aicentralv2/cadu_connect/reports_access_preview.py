"""Links to Super Tag screens that need an account: the visitor signs in and lands on the address received.

Apps that draw link previews follow the redirect to /login, so the preview tags live on that page. The picture says the
area only: a link can be forwarded to anyone, so it never names the client, the site or the campaign.
"""
from urllib.parse import urlencode, urlparse

from flask import abort, request

from .reports_public_og import locked_card, og_response, og_url

# First match wins: the longer addresses come before the area that contains them.
AREAS = (
    ('/connect/app/journey/live', 'ao-vivo', 'Ao vivo'), ('/connect/ao-vivo', 'ao-vivo', 'Ao vivo'),
    ('/connect/app/journey/forecast', 'previsao', 'Previsão'),
    ('/connect/app/journey/flows', 'fluxos', 'Fluxos'), ('/connect/app/flows', 'fluxos', 'Fluxos'),
    ('/connect/app/journey/conversions', 'conversoes', 'Conversões'),
    ('/connect/app/journey/pages', 'paginas', 'Páginas'), ('/connect/app/journey/content', 'paginas', 'Páginas'),
    ('/connect/app/journey/heatmap', 'heatmap', 'Heatmap'),
    ('/connect/app/journey', 'comportamento', 'Comportamento do site'),
    ('/connect/app/media', 'midia', 'Mídia'),
    ('/connect/app/reports', 'relatorios', 'Relatórios'), ('/connect/relatorios', 'relatorios', 'Relatórios'),
    ('/connect/app/alerts', 'alertas', 'Alertas'),
    ('/connect/app/supertag', 'sites', 'Sites e domínios'),
    ('/connect/app/tools/link-tester', 'link-tester', 'Link Tester'),
    ('/connect/app/data-sources', 'dados', 'Fontes de dados'),
)
HOME = ('entrada', 'Entre na Super Tag')
TITLES = {HOME[0]: HOME[1], **{slug: title for _, slug, title in AREAS}}
IMAGE_PATH = '/connect/public/acesso/'


def area_of(target):
    path = urlparse(str(target or '')).path
    return next(((slug, title) for prefix, slug, title in AREAS if path == prefix or path.startswith(prefix + '/')), HOME)


def guest_login():
    """Sign-in on this same host; the relative address survives any host and cannot leave it."""
    query = request.query_string.decode('utf-8', 'replace')
    return '/login?' + urlencode({'next': request.path + (f'?{query}' if query else '')})


def preview(target):
    """What the login page tells WhatsApp, Slack and others about the link that led to it."""
    slug, title = area_of(target)
    known = slug != HOME[0]
    return {'title': f'{title} na Super Tag' if known else title, 'image': og_url(IMAGE_PATH + slug),
            'description': 'Entre com sua conta para abrir esta página.' if known
            else 'Veja quem está no seu site, de onde veio e o que converteu.'}


def register(bp):
    @bp.get('/public/acesso/<area>/og.jpg')
    def reports_access_image(area):
        if area not in TITLES:
            abort(404)
        title = 'Super Tag' if area == HOME[0] else TITLES[area]
        return og_response(f'access:{area}', lambda: locked_card(title, 'Entre com sua conta para abrir'))
