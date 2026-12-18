"""Imagem de compartilhamento (og:image) do link público do PI.

Cartão 1200×630 em JPEG: à esquerda, título da campanha, cliente/plataforma e situação; à
direita, o primeiro criativo da campanha inteiro (moldurado, sem corte) ou, sem criativo, a
marca Centralcomm em grande. Nunca mostra custos nem números de entrega (a prévia circula
fora do link, por exemplo em grupos de WhatsApp).
"""

from __future__ import annotations

import io
import os
import threading
from collections import OrderedDict

from PIL import Image, ImageDraw, ImageFont, ImageOps

W, H = 1200, 630
FUNDO = (13, 23, 26)
FUNDO_2 = (22, 39, 43)
TINTA = (255, 255, 255)
TINTA_2 = (181, 200, 197)
VERDE = (61, 174, 153)
VERDE_VIVO = (36, 206, 123)
AMARELO = (240, 176, 45)

_EXT_IMAGEM = (".png", ".jpg", ".jpeg", ".webp")
_cache: "OrderedDict[tuple, bytes]" = OrderedDict()
_cache_lock = threading.Lock()
_CACHE_MAX = 64


def _fonte(bold: bool, tamanho: int):
    base = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "fonts", "brand")
    nome = "Inter-Bold.ttf" if bold else "Inter-Regular.ttf"
    try:
        return ImageFont.truetype(os.path.join(base, nome), tamanho)
    except OSError:
        return ImageFont.load_default()


def _quebrar(draw, texto, fonte, largura, max_linhas):
    palavras, linhas, atual = str(texto or "").split(), [], ""
    for p in palavras:
        teste = f"{atual} {p}".strip()
        if draw.textlength(teste, font=fonte) <= largura:
            atual = teste
            continue
        if atual:
            linhas.append(atual)
        atual = p
        if len(linhas) == max_linhas:
            break
    if atual and len(linhas) < max_linhas:
        linhas.append(atual)
    usadas = " ".join(linhas).split()
    if len(usadas) < len(palavras) and linhas:  # cortou: reticências na última linha
        ult = linhas[-1]
        while ult and draw.textlength(ult + "…", font=fonte) > largura:
            ult = ult.rsplit(" ", 1)[0] if " " in ult else ult[:-1]
        linhas[-1] = ult + "…"
    return linhas


def _logo(img, x, y, altura):
    caminho = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "images", "cc_logo.png")
    try:
        logo = Image.open(caminho).convert("RGBA")
    except OSError:
        return 0
    escala = altura / logo.height
    logo = logo.resize((max(1, int(logo.width * escala)), altura), Image.LANCZOS)
    img.paste(logo, (x, y), logo)
    return logo.width


def primeiro_criativo(pi, listar=None, resolver=None):
    """Caminho do primeiro criativo em imagem do PI (pasta de peças), ou None."""
    from .pi_local_storage import is_local_arquivos_url, listar_arquivos_secao, resolve_arquivo

    if not is_local_arquivos_url((pi or {}).get("googled_pi_princ")):
        return None
    listar = listar or listar_arquivos_secao
    resolver = resolver or resolve_arquivo
    for secao in ("pecas", "principal", "assinados"):
        try:
            itens = sorted(listar(pi, secao) or [], key=lambda a: str(a.get("name") or "").lower())
        except Exception:
            continue
        for it in itens:
            nome = str(it.get("name") or "")
            if nome.lower().endswith(_EXT_IMAGEM) and not nome.startswith("."):
                try:
                    return str(resolver(pi, secao, nome))
                except Exception:
                    continue
    return None


def em_cache(chave):
    """JPEG já gerado para esta chave, sem tocar no disco/SSH dos criativos."""
    with _cache_lock:
        dados = _cache.get(chave)
        if dados is not None:
            _cache.move_to_end(chave)
        return dados


def gerar_og(*, titulo, cliente, detalhe, situacao, criativo=None, chave=None) -> bytes:
    """Gera o JPEG. ``chave`` (opcional) liga o cache em memória."""
    if chave is not None:
        with _cache_lock:
            if chave in _cache:
                _cache.move_to_end(chave)
                return _cache[chave]

    img = Image.new("RGB", (W, H), FUNDO)
    d = ImageDraw.Draw(img)

    # Lado direito: criativo inteiro numa moldura, ou a marca em grande.
    texto_larg = 560
    arte = None
    if criativo:
        try:
            arte = ImageOps.exif_transpose(Image.open(criativo)).convert("RGB")
        except Exception:
            arte = None
    if arte is not None:
        d.rectangle([640, 0, W, H], fill=FUNDO_2)
        caixa_w, caixa_h = 500, 470
        arte.thumbnail((caixa_w, caixa_h), Image.LANCZOS)
        ax = 640 + (W - 640 - arte.width) // 2
        ay = (H - arte.height) // 2
        d.rounded_rectangle([ax - 8, ay - 8, ax + arte.width + 8, ay + arte.height + 8], radius=18, fill=(255, 255, 255))
        img.paste(arte, (ax, ay))
    else:
        # Sem criativo: os dois "C" da marca, grandes e cortados na borda.
        d.ellipse([760, 70, 1250, 560], outline=AMARELO, width=70)
        d.ellipse([900, 70, 1390, 560], outline=VERDE_VIVO, width=70)
        d.rectangle([W - 10, 0, W, H], fill=FUNDO)
        texto_larg = 640

    x = 64
    lw = _logo(img, x, 58, 34)
    d.text((x + lw + 12, 60), "Centralcomm", font=_fonte(True, 26), fill=TINTA)

    d.text((x, 150), "ACOMPANHAMENTO DA CAMPANHA", font=_fonte(True, 20), fill=VERDE)

    f_tit = _fonte(True, 50)
    linhas = _quebrar(d, titulo, f_tit, texto_larg, 3)
    if len(linhas) == 3 or any(d.textlength(l, font=f_tit) > texto_larg for l in linhas):
        f_tit = _fonte(True, 42)
        linhas = _quebrar(d, titulo, f_tit, texto_larg, 3)
    y = 190
    for linha in linhas:
        d.text((x, y), linha, font=f_tit, fill=TINTA)
        y += int(f_tit.size * 1.18)

    y += 14
    for linha in _quebrar(d, " · ".join(p for p in (cliente, detalhe) if p), _fonte(False, 26), texto_larg, 2):
        d.text((x, y), linha, font=_fonte(False, 26), fill=TINTA_2)
        y += 34

    if situacao:
        f_s = _fonte(True, 24)
        larg = int(d.textlength(situacao, font=f_s)) + 58
        sy = H - 64 - 48
        d.rounded_rectangle([x, sy, x + larg, sy + 48], radius=24, fill=(18, 61, 50))
        d.ellipse([x + 20, sy + 18, x + 32, sy + 30], fill=VERDE_VIVO)
        d.text((x + 44, sy + 10), situacao, font=f_s, fill=TINTA)

    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=86, optimize=True, progressive=True)
    dados = buf.getvalue()
    if chave is not None:
        with _cache_lock:
            _cache[chave] = dados
            while len(_cache) > _CACHE_MAX:
                _cache.popitem(last=False)
    return dados
