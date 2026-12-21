"""Rotas públicas das apresentações: sem sessão, sem navegação do CentralX."""

import hashlib
import os

from flask import Blueprint, abort, current_app, render_template, request, url_for

bp = Blueprint(
    "apresentacoes",
    __name__,
    url_prefix="/connect/a",
    template_folder="templates",
    static_folder="static",
    static_url_path="/_",
)

# Site da Super Tag que mede as apresentações: www.centralcomm.media (o Reports é subdomínio dele).
SUPERTAG_SITE = "FsPMbluVGo6WbaziClidk4N8"

DECKS = {
    "ctv-na-pratica": {
        "titulo": "CTV na prática",
        "descricao": "A TV conectada no Brasil em números, plataformas, compra e quatro cases. Edição 2026.",
        "imagem": "ctv-na-pratica/abertura.jpg",
        "contato": "mailto:contato@centralcomm.media?subject=Plano%20de%20CTV",
        "pdf": "ctv-na-pratica/ctv-na-pratica-2026.pdf",
    },
}

_versions = {}


def asset(path):
    """URL de um arquivo estático da apresentação com versão pelo conteúdo (cache longo sem arquivo velho)."""
    version = _versions.get(path)
    if version is None or current_app.debug:
        full = os.path.join(bp.static_folder, path)
        try:
            with open(full, "rb") as handle:
                version = hashlib.sha1(handle.read()).hexdigest()[:10]
        except OSError:
            version = "0"
        _versions[path] = version
    return url_for("apresentacoes.static", filename=path, v=version)


@bp.get("/<slug>")
@bp.get("/<slug>/")
def deck(slug):
    meta = DECKS.get(slug)
    if not meta:
        abort(404)
    site = current_app.config.get("APRESENTACOES_SUPERTAG_SITE") or os.getenv("APRESENTACOES_SUPERTAG_SITE") or SUPERTAG_SITE
    response = current_app.make_response(render_template(
        f"apresentacoes/{slug}.html",
        deck=meta,
        slug=slug,
        asset=asset,
        supertag_site=site,
        canonical=url_for("apresentacoes.deck", slug=slug, _external=True),
        og_image=url_for("apresentacoes.static", filename=meta["imagem"], _external=True),
    ))
    # Links enviados a contatos (?cl=) não devem ser indexados nem vazar o código por Referer.
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Cache-Control"] = "public, max-age=300"
    if request.args.get("interno"):
        response.headers["Cache-Control"] = "private, no-store"
    return response
