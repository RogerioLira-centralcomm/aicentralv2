"""Rotas públicas das apresentações: sem sessão, sem navegação do CentralX."""

import hashlib
import os

from flask import Blueprint, abort, current_app, render_template, request, url_for

from .indicadores import INDICADORES

from ..cadu_connect.reports_public_og import og_response, og_url, plans_card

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
        "edicao": "Edição 2026",
        "video": {"arquivo": "ctv-na-pratica/apresentacao.mp4", "selo": "O mercado", "titulo": "A CTV no Brasil em", "destaque": "um minuto."},
    },
    # Institucional + mídia kit numa apresentação só. Plano: docs/plans/midia-kit-institucional-2027.md.
    # O executivo padrão é o do fecho do deck de agosto/2026; o link do executivo (fase 2) troca este bloco.
    "centralcomm": {
        "titulo": "Mídia kit 2027",
        "descricao": "Centralcomm: mídia de alta complexidade em +50 canais premium, formatos interativos, audiências e cases.",
        "imagem": "centralcomm/abertura-poster.jpg",
        "contato": "mailto:contato@centralcomm.media?subject=Quero%20um%20plano%20de%20m%C3%ADdia",
        "edicao": "Institucional e mídia kit",
        "video": {"arquivo": "centralcomm/apresentacao.mp4", "selo": "Apresentação", "titulo": "A Centralcomm em", "destaque": "um minuto."},
        "executivo": {
            "nome": "Alexandre Borges",
            "cargo": "CEO e Novos Negócios",
            "email": "contato@centralcomm.media",
            # Mesma foto da página Sobre do site (centralcomm/www/imagens/equipe).
            "foto": "centralcomm/equipe/alexandre-borges.webp",
        },
    },
    # Página de preços (não é apresentação: tem CSS e JS próprios em static/planos/).
    "planos": {
        "titulo": "Planos da Super Tag",
        "descricao": "Veja o que acontece depois do clique no anúncio: cliques, rolagem, páginas lentas ou fora do ar e conversões.",
        "contato": "mailto:contato@centralcomm.media?subject=Planos%20da%20Super%20Tag",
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


def video_do_deck(meta, interno):
    """Vídeo de apresentação do deck. Sem o MP4 no disco devolve None, menos para a equipe, que vê o espaço reservado.

    Ao lado do MP4, com o mesmo nome, podem existir .jpg (capa) e .vtt (legendas).
    """
    video = meta.get("video")
    if not video:
        return None
    base = os.path.splitext(video["arquivo"])[0]

    def existe(path):
        return os.path.isfile(os.path.join(bp.static_folder, path))

    pronto = existe(video["arquivo"])
    if not pronto and not interno:
        return None
    return {
        **video,
        "pronto": pronto,
        "poster": f"{base}.jpg" if existe(f"{base}.jpg") else meta["imagem"],
        "legendas": f"{base}.vtt" if existe(f"{base}.vtt") else None,
    }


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
        video=video_do_deck(meta, bool(request.args.get("interno"))),
        indicadores=INDICADORES.get(slug),
        supertag_site=site,
        canonical=url_for("apresentacoes.deck", slug=slug, _external=True),
        og_image=url_for("apresentacoes.static", filename=meta["imagem"], _external=True) if "imagem" in meta else og_url(f"/connect/a/{slug}"),
    ))
    # Links enviados a contatos (?cl=) não devem ser indexados nem vazar o código por Referer.
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Cache-Control"] = "public, max-age=300"
    if request.args.get("interno"):
        response.headers["Cache-Control"] = "private, no-store"
    return response


@bp.get("/planos/og.jpg")
def planos_imagem():
    return og_response("planos", plans_card)
