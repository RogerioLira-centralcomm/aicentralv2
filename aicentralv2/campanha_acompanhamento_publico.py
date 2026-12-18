"""Monta o objeto CAMPANHA da página pública de acompanhamento (template operacional)."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from urllib.parse import urlparse, urlunparse

from .campanha_pi_metrics import parse_volume_float
from .pi_operacao_service import PiOperacaoService


_LOOKER_HOSTS = ("lookerstudio.google.com", "datastudio.google.com")


_CONTA_GOOGLE = re.compile(r"^/u/\d+(?=/)")


def _sem_conta_google(path):
    """Remove o prefixo de conta (/u/0/) que o Google põe no link copiado do navegador."""
    return _CONTA_GOOGLE.sub("", path or "")


def normalizar_url_embed_looker_studio(url):
    """Converte link de visualização do Looker Studio para URL de incorporação."""
    text = (url or "").strip()
    if not text:
        return ""

    parsed = urlparse(text if "://" in text else f"https://{text}")
    host = (parsed.hostname or "").lower().removeprefix("www.")  # tolera "host:" sem porta
    if host not in _LOOKER_HOSTS:
        return text

    path = _sem_conta_google(parsed.path)
    if path.startswith("/embed/reporting/"):
        return urlunparse(("https", host, path, parsed.params, parsed.query, parsed.fragment))
    if path.startswith("/reporting/"):
        path = "/embed" + path
    elif not path.startswith("/embed/reporting/"):
        return text

    normalized = urlunparse(
        (
            "https",
            host,
            path,
            parsed.params,
            parsed.query,
            parsed.fragment,
        )
    )
    return normalized


def normalizar_url_visualizacao_looker_studio(url):
    """Link para abrir o relatório no Looker (não depende de incorporação ativa)."""
    text = (url or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = f"https://{text}"

    parsed = urlparse(text)
    host = (parsed.hostname or "").lower().removeprefix("www.")  # tolera "host:" sem porta
    if host not in _LOOKER_HOSTS:
        return text

    path = _sem_conta_google(parsed.path)
    if path.startswith("/embed/reporting/"):
        path = path.replace("/embed/reporting/", "/reporting/", 1)
    elif not path.startswith("/reporting/"):
        return text

    return urlunparse(
        (
            "https",
            host,
            path,
            parsed.params,
            parsed.query,
            parsed.fragment,
        )
    )


def _as_date(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None
    return None


def _iso(value):
    parsed = _as_date(value)
    return parsed.isoformat() if parsed else ""


def _fmt_periodo_br(inicio, fim):
    ini = _as_date(inicio)
    f = _as_date(fim)
    if not ini and not f:
        return "—"
    fmt = lambda d: d.strftime("%d/%m/%Y")
    if ini and f:
        return f"{fmt(ini)} a {fmt(f)}"
    if ini:
        return f"A partir de {fmt(ini)}"
    return f"Até {fmt(f)}"


def _shift(base, days):
    parsed = _as_date(base)
    if not parsed:
        return None
    return parsed + timedelta(days=days)


def _timeline_map(timeline):
    mapped = {}
    for item in timeline or []:
        etapa = item.get("etapa")
        if not etapa:
            continue
        mapped[etapa] = item
    return mapped


def _realizado_etapa(timeline_by_etapa, *etapas):
    for etapa in etapas:
        row = timeline_by_etapa.get(etapa) or {}
        if not row.get("concluida"):
            continue
        when = row.get("concluida_em")
        if when:
            return _iso(when)
        return date.today().isoformat()
    return ""


def _volume_label(value):
    if value is None or str(value).strip() == "":
        return "—"
    parsed = parse_volume_float(value)
    if parsed is None:
        return str(value).strip()
    if parsed == int(parsed):
        return f"{int(parsed):,}".replace(",", ".")
    return f"{parsed:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _contato_cc(nome, papel, email):
    if not (nome or email):
        return None
    return {
        "nome": nome or "Centralcomm",
        "papel": papel or "Operações",
        "email": email or "",
    }


def _so_digitos(value):
    return re.sub(r"\D", "", str(value or ""))


def _whatsapp(telefone):
    digitos = _so_digitos(telefone)
    if len(digitos) in (10, 11):
        digitos = "55" + digitos
    return f"https://wa.me/{digitos}" if len(digitos) >= 12 else ""


def _pessoa_interna(contato, nome, papel):
    contato = contato or {}
    nome = nome or contato.get("nome_completo")
    if not nome:
        return None
    telefone = contato.get("telefone") or ""
    return {
        "nome": nome,
        "papel": papel,
        "email": contato.get("email") or "",
        "telefone": telefone,
        "whatsapp": _whatsapp(telefone),
        "foto_url": _foto_url(contato.get("foto_url")),
    }


def _foto_url(foto):
    """Foto do executivo: caminho local quando o arquivo existe aqui; senão o endereço público
    (o upload fica no servidor de produção, e cópias locais/staging não têm o arquivo)."""
    import os

    foto = str(foto or "").strip()
    if not foto or foto.startswith(("http://", "https://", "data:")):
        return foto
    try:
        from flask import current_app

        raiz = os.path.dirname(current_app.static_folder)
        if os.path.isfile(os.path.join(raiz, foto.lstrip("/"))):
            return foto
        from .services.brevo_service import email_asset_url

        return email_asset_url(foto)
    except Exception:
        return foto


_NOMES_GENERICOS = {"usuario comercial", "usuario", "comercial", "centralcomm"}


def _nome_generico(nome):
    """Cadastro de preenchimento ("Usuário Comercial") não é pessoa: não vai ao cliente."""
    import unicodedata

    raw = unicodedata.normalize("NFKD", str(nome or "").strip().lower())
    raw = "".join(ch for ch in raw if not unicodedata.combining(ch))
    return not raw or raw in _NOMES_GENERICOS


def _executivo_da_conta(db, pi, cotacao=None):
    """Executivo do cliente: PI → cotação → cadastro do cliente. Ignora cadastros genéricos."""
    candidatos = [pi.get("id_resp_comercial"), (cotacao or {}).get("responsavel_comercial")]
    if pi.get("id_cliente"):
        try:
            candidatos.append((db.obter_cliente_por_id(pi["id_cliente"]) or {}).get("vendas_central_comm"))
        except Exception:
            pass
    vistos = set()
    for cid in candidatos:
        if not cid or cid in vistos:
            continue
        vistos.add(cid)
        try:
            contato = db.obter_contato_por_id(cid) or {}
        except Exception:
            contato = {}
        if contato and not _nome_generico(contato.get("nome_completo")):
            return contato
    return None


def _pct(atingido, meta):
    if not meta or meta <= 0:
        return None
    return round(atingido / meta * 100)


def _urls_dashboard(link_raw, incorporar=True):
    """Normaliza link Looker para embed e visualização."""
    link_raw = (link_raw or "").strip()
    incorporar = True if incorporar is None else bool(incorporar)
    view = normalizar_url_visualizacao_looker_studio(link_raw)
    embed = normalizar_url_embed_looker_studio(link_raw) if incorporar and link_raw else ""
    return {
        "link_raw": link_raw,
        "dash_embed": embed,
        "dash_abrir": view or link_raw,
        "incorporar": incorporar,
    }


def resolver_dashboard_publico(pi, campanha_sel=None):
    """Dashboard padrão do PI; campanha só substitui se o link for distinto."""
    pi = pi or {}
    pi_urls = _urls_dashboard(pi.get("link_dash"), pi.get("link_dash_incorporar", True))
    rotulo_pi = (pi.get("titulo_pi") or pi.get("codigo_pi_cc") or "PI").strip() or "PI"
    base = {
        "escopo": "pi",
        "rotulo": "Dashboard do PI",
        "nome": rotulo_pi,
        "dash_embed": pi_urls["dash_embed"],
        "dash_abrir": pi_urls["dash_abrir"],
        "incorporar": pi_urls["incorporar"],
    }
    if not campanha_sel:
        return base

    sel_abrir = (campanha_sel.get("dash_abrir") or "").strip()
    if not sel_abrir:
        return base

    pi_abrir = (pi_urls["dash_abrir"] or pi_urls["link_raw"] or "").strip()
    pi_key = normalizar_url_visualizacao_looker_studio(pi_abrir) or pi_abrir.rstrip("/")
    sel_key = normalizar_url_visualizacao_looker_studio(sel_abrir) or sel_abrir.rstrip("/")
    if sel_key and pi_key and sel_key == pi_key:
        return base
    if sel_key and (not pi_key or sel_key != pi_key):
        return {
            **base,
            "escopo": "campanha",
            "rotulo": campanha_sel.get("nome") or "Campanha",
            "nome": campanha_sel.get("nome") or "Campanha",
            "dash_embed": campanha_sel.get("dash_embed") or "",
            "dash_abrir": sel_abrir,
            "incorporar": bool(campanha_sel.get("dash_embed")),
        }
    return base


def _resultado_campanha(row, atual_id, hoje=None):
    """Painel de entrega de uma campanha: objetivo, meta, atingido. Nunca expõe custo."""
    from .campanha_pi_metrics import calcular_periodo_progresso

    meta = parse_volume_float(row.get("obj_contratados"))
    atingido = parse_volume_float(row.get("totalizador_atingido"))
    periodo = calcular_periodo_progresso(row.get("periodo_inicio"), row.get("periodo_fim"), hoje=hoje)
    pct = _pct(atingido, meta)
    tempo = periodo.get("periodo_pct_elapsed")
    ritmo = ""
    if pct is not None and tempo:
        ritmo = "adiantado" if pct >= tempo + 5 else "no_ritmo" if pct >= tempo - 10 else "atencao"
    link_raw = (row.get("link_dash") or "").strip()
    incorporar = row.get("link_dash_incorporar")
    incorporar = True if incorporar is None else bool(incorporar)
    return {
        "id": int(row.get("id_campanha") or 0),
        "nome": row.get("nome_campanha") or "Campanha",
        "plataforma": row.get("plataforma_nome") or "",
        "objetivo": row.get("objetivo_nome") or "—",
        "status": row.get("status_nome") or row.get("status_descricao") or "",
        "periodo": {"inicio": _iso(row.get("periodo_inicio")), "fim": _iso(row.get("periodo_fim"))},
        "meta": meta if meta > 0 else None,
        "meta_label": _volume_label(row.get("obj_contratados")),
        "atingido": atingido,
        "atingido_label": _volume_label(row.get("totalizador_atingido")) if atingido else "0",
        "pct": pct,
        "tempo_pct": tempo,
        "dias_restantes": periodo.get("periodo_dias_restantes"),
        "ritmo": ritmo,
        "dash_embed": normalizar_url_embed_looker_studio(link_raw) if incorporar and link_raw else "",
        "dash_abrir": normalizar_url_visualizacao_looker_studio(link_raw) if link_raw else "",
        "atual": int(row.get("id_campanha") or 0) == int(atual_id),
    }


def _segmentacao(texto):
    """Texto livre da proposta ("#1 Comportamental\n- Viajantes…") em grupos de etiquetas."""
    grupos, atual = [], None
    for linha in str(texto or "").splitlines():
        t = linha.strip().strip("*").strip()
        if not t:
            continue
        if t.startswith("#"):
            titulo = re.sub(r"^#\s*\d*\s*[-–.:]?\s*", "", t).strip() or "Segmentação"
            atual = {"titulo": titulo, "itens": []}
            grupos.append(atual)
            continue
        item = re.sub(r"^[-•·]\s*", "", t).strip()
        if not item:
            continue
        if atual is None:
            atual = {"titulo": "Segmentação", "itens": []}
            grupos.append(atual)
        atual["itens"].append(item)
    return [g for g in grupos if g["itens"]]


_SIGLAS_PRACA = {"bh": "Belo Horizonte", "sp": "São Paulo", "rj": "Rio de Janeiro", "poa": "Porto Alegre",
                 "bsb": "Brasília", "df": "Distrito Federal"}


def contratado_detalhado(cotacao, linhas, linhas_campanhas=None):
    """O que foi contratado, a partir das linhas da proposta aprovada. Nunca leva valores.

    Sem cotação/linhas, cai nas campanhas do PI (plataforma, objetivo, meta, período).
    """
    itens = []
    for l in linhas or []:
        if l.get("is_subtotal") or l.get("is_header") or l.get("is_deleted"):
            continue
        texto = " ".join(str(l.get(k) or "") for k in ("especificacoes", "detalhamento", "segmentacao")).lower()
        if "bonifica" in texto:
            continue  # bonificação não aparece para o cliente (decisão do usuário, 2026-12-18)
        bonus = False
        obj = l.get("objetivo_kpi") or ""
        vol = l.get("volume_contratado")
        itens.append({
            "plataforma": (l.get("plataforma") or "").strip() or "Mídia",
            "formato": (l.get("formatos") or "").strip(),
            "objetivo": obj,
            "bonificacao": bonus,
            "volume": None if bonus or not vol else f"{_volume_label(vol)} {unidade_entrega(obj)}",
            "periodo": _fmt_periodo_br(l.get("data_inicio"), l.get("data_fim")),
            "pracas": (l.get("praca") or "").strip(),
            "compra": "" if bonus else (l.get("especificacoes") or "").strip(),
            "viewability": f"{int(l['viewability_minimo'])}%" if l.get("viewability_minimo") else "",
            "segmentacao": [] if bonus else _segmentacao(l.get("segmentacao")),
        })
    # Mídia comprada primeiro; bonificação por último.
    itens.sort(key=lambda it: it["bonificacao"])
    if not itens:
        for r in linhas_campanhas or []:
            obj = r.get("objetivo_nome") or ""
            itens.append({
                "plataforma": r.get("plataforma_nome") or r.get("nome_campanha") or "Mídia",
                "formato": "", "objetivo": obj, "bonificacao": False,
                "volume": f"{_volume_label(r.get('obj_contratados'))} {unidade_entrega(obj)}" if r.get("obj_contratados") else None,
                "periodo": _fmt_periodo_br(r.get("periodo_inicio"), r.get("periodo_fim")),
                "pracas": "", "compra": "", "viewability": "", "segmentacao": [],
            })
    pracas = []
    for it in itens:
        for p in re.split(r",|\se\s", it["pracas"]):
            p = _SIGLAS_PRACA.get(p.strip().lower(), p.strip())
            if p and p.lower() not in {x.lower() for x in pracas}:
                pracas.append(p)
    cot = cotacao or {}
    aprovada = _as_date(cot.get("aprovada_em"))
    return {
        "aprovada_em": aprovada.isoformat() if aprovada else "",
        "proposta": cot.get("numero_cotacao") or "",
        "frequencia": cot.get("frequencia_impacto") or None,
        "pracas": pracas,
        "itens": itens,
    }


def _linhas_cotacao(db, cotacao):
    if not (cotacao or {}).get("id"):
        return []
    try:
        return db.obter_linhas_cotacao(cotacao["id"]) or []
    except Exception:
        return []


def montar_payload_acompanhamento_campanha(
    id_campanha, *, service=None, linhas_campanhas=None, escopo_pi=False, link_token=None
):
    """Retorna dict usado pelas páginas públicas.

    ``escopo_pi``: a página é do PI inteiro (link por PI); com mais de uma campanha,
    título, período e marco do dashboard passam a valer para o grupo.
    """
    from . import db

    campanha_row = db.obter_campanha_pi_por_id(id_campanha)
    if not campanha_row:
        raise LookupError("Campanha não encontrada.")

    id_pi = campanha_row["id_pi"]
    operacao = (service or PiOperacaoService()).estado_campanha(id_pi, id_campanha)
    pi = operacao.get("pi") or {}
    pi["id_pi"] = id_pi
    pi_db = db.obter_cadu_pi_por_id(id_pi) or {}
    if pi_db.get("link_dash") is not None:
        pi["link_dash"] = pi_db.get("link_dash")
    if pi_db.get("link_dash_incorporar") is not None:
        pi["link_dash_incorporar"] = pi_db.get("link_dash_incorporar")
    if not pi.get("titulo_pi"):
        pi["titulo_pi"] = pi_db.get("titulo_pi")
    campanha = operacao.get("campanha") or dict(campanha_row)
    if not campanha.get("link_dash") and campanha_row.get("link_dash"):
        campanha["link_dash"] = campanha_row["link_dash"]
    campanhas_pi = operacao.get("campanhas_relacionadas") or []
    timeline = _timeline_map(operacao.get("timeline"))
    if linhas_campanhas is None:
        linhas_campanhas = db.obter_campanhas_pi({"id_pi": id_pi}) or []
    linhas_campanhas = list(linhas_campanhas)

    grupo = bool(escopo_pi and len(linhas_campanhas) > 1)
    pi_urls = _urls_dashboard(pi.get("link_dash"), pi.get("link_dash_incorporar", True))
    camp_urls = _urls_dashboard(
        campanha.get("link_dash") or campanha_row.get("link_dash"),
        campanha.get("link_dash_incorporar")
        if campanha.get("link_dash_incorporar") is not None
        else campanha_row.get("link_dash_incorporar", True),
    )
    if escopo_pi or grupo:
        link_dash_embed = pi_urls["dash_embed"]
        link_dash_view = pi_urls["dash_abrir"]
        link_raw = pi_urls["link_raw"]
        incorporar = pi_urls["incorporar"]
    else:
        link_raw = camp_urls["link_raw"]
        link_dash_view = camp_urls["dash_abrir"]
        incorporar = camp_urls["incorporar"]
        link_dash_embed = camp_urls["dash_embed"]
    inicio = campanha.get("periodo_inicio") or pi.get("periodo_inicio")
    fim = campanha.get("periodo_fim") or pi.get("periodo_fim")
    if grupo:
        inicios = [d for d in (_as_date(r.get("periodo_inicio")) for r in linhas_campanhas) if d]
        fins = [d for d in (_as_date(r.get("periodo_fim")) for r in linhas_campanhas) if d]
        inicio = min(inicios) if inicios else _as_date(pi.get("periodo_inicio")) or inicio
        fim = max(fins) if fins else _as_date(pi.get("periodo_fim")) or fim
    algum_dash = bool(link_dash_embed or link_dash_view) or any(
        (r.get("link_dash") or "").strip() for r in linhas_campanhas
    )

    codigo_pi = pi.get("codigo_pi_cc") or pi.get("codigo_pi_ag") or ""
    pi_label = codigo_pi or f"PI #{id_pi}"

    cotacao = None
    if pi.get("cotacao_id"):
        cotacao = db.obter_cotacao_por_id(pi["cotacao_id"])

    pracas = []
    if cotacao and cotacao.get("praca"):
        pracas.append(str(cotacao["praca"]).strip())

    # Só dados reais do PI: nada de prazos ou canais genéricos que o PI não define.
    combinados_pi = [{"rotulo": "Período de veiculação", "valor": _fmt_periodo_br(inicio, fim)}]
    for r in linhas_campanhas or [campanha_row]:
        partes = [p for p in (r.get("plataforma_nome"), r.get("objetivo_nome")) if p]
        meta = _volume_label(r.get("obj_contratados"))
        rotulo = r.get("nome_campanha") or "Campanha" if grupo else "Formato contratado"
        valor = " · ".join(partes) or "—"
        if meta != "—":
            valor = f"{valor} · meta de {meta}"
        combinados_pi.append({"rotulo": rotulo, "valor": valor})
    if pracas:
        combinados_pi.append({"rotulo": "Praças", "valor": ", ".join(pracas)})

    combinados_campanhas = []
    for item in campanhas_pi:
        full = next(
            (
                c
                for c in operacao.get("campanhas") or []
                if int(c.get("id_campanha") or 0) == int(item.get("id_campanha") or 0)
            ),
            None,
        )
        if not full and int(item.get("id_campanha") or 0) != int(id_campanha):
            full = next(
                (
                    c
                    for c in linhas_campanhas
                    if int(c.get("id_campanha") or 0) == int(item.get("id_campanha") or 0)
                ),
                None,
            )
        nome = item.get("nome") or (full or {}).get("nome_campanha") or "Campanha"
        plataforma = item.get("plataforma") or (full or {}).get("plataforma_nome") or ""
        titulo = nome if not plataforma else f"{nome} · {plataforma}"
        combinados_campanhas.append(
            {
                "nome": titulo,
                "itens": [
                    {
                        "rotulo": "Objetivo",
                        "valor": (full or {}).get("objetivo_nome") or "—",
                    },
                    {
                        "rotulo": "KPI",
                        "valor": (full or {}).get("objetivo_nome") or "Conforme PI",
                    },
                    {
                        "rotulo": "Volume contratado",
                        "valor": _volume_label((full or {}).get("obj_contratados")),
                    },
                    {
                        "rotulo": "Formato",
                        "valor": plataforma or "—",
                    },
                ],
            }
        )

    marcos = [
        {
            "id": "pi",
            "titulo": "PI aprovado",
            "previsto": _iso(_shift(inicio, -14) or pi.get("periodo_inicio")),
            "realizado": _realizado_etapa(timeline, "dados_validados"),
            "responsavel": "cliente",
            "nota": "Combinados extraídos do PI",
        },
        {
            "id": "materiais",
            "titulo": "Recebimento dos materiais",
            "previsto": _iso(_shift(inicio, -10)),
            "realizado": _realizado_etapa(timeline, "materiais_recebidos"),
            "responsavel": "cliente",
            "nota": "Criativos e URLs",
        },
        {
            "id": "setup",
            "titulo": "Planejamento e setup",
            "previsto": _iso(_shift(inicio, -7)),
            "realizado": _realizado_etapa(timeline, "campanhas_configuradas"),
            "responsavel": "cc",
            "nota": "Configuração nas plataformas",
        },
        {
            "id": "dashboard",
            "titulo": "Dashboard de entregas publicado",
            "previsto": _iso(_shift(inicio, -3)),
            "realizado": _iso(campanha.get("updated_at"))
            if algum_dash
            else "",
            "responsavel": "cc",
            "nota": "Acompanhamento diário",
        },
        {
            "id": "no_ar",
            "titulo": "Campanhas no ar",
            "previsto": _iso(inicio),
            "realizado": _realizado_etapa(timeline, "campanha_iniciada"),
            "responsavel": "cc",
            "nota": "Em operação",
        },
        {
            "id": "fim",
            "titulo": "Fim do período de veiculação",
            "previsto": _iso(fim),
            "realizado": _realizado_etapa(timeline, "fechamento_comunicado")
            if _as_date(fim) and _as_date(fim) <= date.today()
            else "",
            "responsavel": "cc",
            "nota": "Encerramento das campanhas",
        },
        {
            "id": "prestacao",
            "titulo": "Prestação de contas",
            "previsto": _iso(_shift(fim, 10)),
            "realizado": _realizado_etapa(timeline, "fechamento_comunicado"),
            "responsavel": "cc",
            "nota": "Resultados e entregas",
        },
        {
            "id": "faturamento",
            "titulo": "Faturamento",
            "previsto": _iso(_shift(fim, 15)),
            "realizado": _realizado_etapa(timeline, "enviado_financeiro"),
            "responsavel": "cc",
            "nota": "Emissão da nota fiscal",
        },
    ]

    resp_comercial = _executivo_da_conta(db, pi, cotacao)
    resp_operacao = None
    if campanha.get("id_responsavel_operacao"):
        resp_operacao = db.obter_contato_por_id(campanha["id_responsavel_operacao"])

    centralcomm = []
    cc_vendas = _contato_cc(
        pi.get("responsavel_comercial_nome")
        or (resp_comercial or {}).get("nome_completo"),
        "Atendimento",
        (resp_comercial or {}).get("email"),
    )
    if cc_vendas:
        centralcomm.append(cc_vendas)
    resp_op = (
        campanha.get("responsavel_operacao_nome")
        or (resp_operacao or {}).get("nome_completo")
        or operacao.get("resumo", {}).get("executivo_vendas")
    )
    cc_ops = _contato_cc(resp_op, "Operações", (resp_operacao or {}).get("email"))
    if cc_ops:
        centralcomm.append(cc_ops)
    if not centralcomm:
        centralcomm.append(
            {"nome": "Centralcomm", "papel": "Operações", "email": "operacao@centralcomm.media"}
        )

    clientes = []
    for dest in operacao.get("destinatarios") or []:
        email = (dest.get("email") or "").strip()
        if not email:
            continue
        papel = dest.get("papel") or "cliente_final"
        label = {
            "agencia": "Agência",
            "parceiro": "Parceiro",
            "cliente_final": "Cliente",
        }.get(papel, "Cliente")
        clientes.append(
            {
                "nome": dest.get("nome_completo") or label,
                "papel": label,
                "email": email,
            }
        )

    from aicentralv2.services.pi_local_storage import (
        itens_documentos_pi_publicos,
        url_arquivos_para_cliente,
    )

    documentos = []
    for item in itens_documentos_pi_publicos(pi, link_token=link_token):
        documentos.append(
            {
                "titulo": item["titulo"],
                "url": item["url"],
                "data": _iso(pi.get("updated_at") or campanha.get("updated_at")),
            }
        )

    relatorios = []
    try:
        financ_url = url_arquivos_para_cliente(
            pi, "financeiro", pi.get("googled_pi_financ"), link_token=link_token
        )
    except Exception:
        financ_url = ""
    if financ_url:
        relatorios.append(
            {
                "titulo": "Relatório de prestação de contas",
                "url": financ_url,
                "data": _iso(_shift(fim, 10)),
                "marco": "prestacao",
            }
        )

    linhas = list(linhas_campanhas) or [{**campanha_row, **campanha}]
    if not any(int(r.get("id_campanha") or 0) == int(id_campanha) for r in linhas):
        linhas.insert(0, {**campanha_row, **campanha})
    resultados = [_resultado_campanha(r, id_campanha) for r in linhas]
    if grupo:
        for r in resultados:
            r["atual"] = False  # no link do PI nenhuma campanha é "a principal"
    resultados.sort(key=lambda r: (not r["atual"], r["id"]))

    executivo = _pessoa_interna(
        resp_comercial,
        (resp_comercial or {}).get("nome_completo"),
        "Executivo(a) de atendimento",
    ) if resp_comercial else None
    # Operação só com responsável próprio (sem cair no executivo de vendas) e sem repetir a pessoa.
    nome_op = campanha.get("responsavel_operacao_nome") or (resp_operacao or {}).get("nome_completo")
    operacao_pessoa = None if _nome_generico(nome_op) else _pessoa_interna(resp_operacao, nome_op, "Operações")
    if not executivo:
        executivo, operacao_pessoa = operacao_pessoa, None
    if executivo and operacao_pessoa and operacao_pessoa["nome"] == executivo["nome"]:
        operacao_pessoa = None

    atualizado = operacao.get("resumo", {}).get("ultima_atualizacao") or campanha.get(
        "updated_at"
    ) or pi.get("updated_at")
    if isinstance(atualizado, datetime):
        atualizado = atualizado.date()

    return {
        "demo": False,
        "cliente": pi.get("cliente_nome") or campanha.get("cliente_nome") or "Cliente",
        "campanha": (pi.get("titulo_pi") or pi_label)
        if grupo
        else campanha.get("nome_campanha") or "Campanha",
        "pi": pi_label,
        "id_pi": id_pi,
        "pi_titulo": pi.get("titulo_pi") or "",
        "pi_dash": {
            "link_dash": pi.get("link_dash"),
            "link_dash_incorporar": pi.get("link_dash_incorporar", True),
            "titulo_pi": pi.get("titulo_pi") or "",
            "codigo_pi_cc": pi.get("codigo_pi_cc") or pi_db.get("codigo_pi_cc") or "",
        },
        "grupo": grupo,
        "periodo": {"inicio": _iso(inicio), "fim": _iso(fim)},
        "atualizado_em": _iso(atualizado) or date.today().isoformat(),
        "marcos": marcos,
        "resultados": resultados,
        "executivo": executivo,
        "operacao": operacao_pessoa,
        "modulos": {
            "dashboard": {
                "aparece_apos": "dashboard",
                "titulo": "Dashboard de entregas",
                "descricao": "Atualizado diariamente pela operação Centralcomm.",
                "url_embed": link_dash_embed,
                "url_abrir": link_dash_view or link_raw,
                "incorporar_ativo": incorporar,
            },
            "relatorios": {
                "aparece_apos": "prestacao",
                "titulo": "Prestação de contas",
                "itens": relatorios,
            },
            "combinados": {
                "aparece_apos": "pi",
                "titulo": "Combinados",
                "detalhe": contratado_detalhado(cotacao, _linhas_cotacao(db, cotacao), linhas_campanhas),
                "pi": combinados_pi,
                "campanhas": combinados_campanhas,
            },
            "contatos": {
                "aparece_apos": "pi",
                "titulo": "Contatos",
                "centralcomm": centralcomm,
                "cliente": clientes,
            },
            "documentos": {
                "aparece_apos": "pi",
                "titulo": "Documentos",
                "itens": documentos,
            },
            "assistente": {
                "ativo": False,
                "aparece_apos": "no_ar",
                "titulo": "Pergunte sobre a campanha",
                "descricao": "Assistente com acesso aos dados da campanha. Em breve.",
            },
        },
    }


def montar_payload_acompanhamento_pi(id_pi, *, service=None, linhas_campanhas=None, diarios=None, link_token=None):
    """Página do PI: agrupa todas as campanhas do PI num único link."""
    from . import db

    if linhas_campanhas is None:
        linhas_campanhas = db.obter_campanhas_pi({"id_pi": id_pi}) or []
    linhas = sorted(linhas_campanhas, key=lambda r: int(r.get("id_campanha") or 0))
    if not linhas:
        raise LookupError("PI sem campanhas.")
    payload = montar_payload_acompanhamento_campanha(
        linhas[0]["id_campanha"],
        service=service,
        linhas_campanhas=linhas,
        escopo_pi=True,
        link_token=link_token,
    )
    if diarios is None:
        diarios = db.obter_atingido_diario_pi(id_pi) or []
    return anexar_series_entrega(payload, diarios)


def anexar_series_entrega(payload, diarios):
    """Anexa a cada campanha a série de entrega acumulada (data, atingido) dos diários."""
    por_campanha = {}
    for d in diarios or []:
        quando = _as_date(d.get("data_evento"))
        if not quando:
            continue
        por_campanha.setdefault(int(d.get("id_campanha") or 0), []).append(
            (quando.isoformat(), parse_volume_float(d.get("atingido")))
        )
    for r in payload.get("resultados") or []:
        r["serie"] = sorted(por_campanha.get(r["id"], []))
    return payload


def _num_curto(v):
    v = float(v or 0)
    if v >= 1_000_000:
        txt = f"{v / 1_000_000:.1f}".rstrip("0").rstrip(".")
        return f"{txt.replace('.', ',')} mi"
    if v >= 1_000:
        return f"{round(v / 1_000):d} mil"
    return f"{int(round(v))}"


def grafico_ritmo(r, hoje=None):
    """Gráfico "Evolução da entrega": só pontos reais (diários lançados + total de hoje).

    Sem reta "ideal" e sem projeção. Só aparece com pelo menos 2 diários; com menos que isso
    a curva seria uma reta inventada. A meta entra como linha de referência horizontal.
    Linhas em espaço 0–1000 (SVG sem escala de traço); eixos e pontos em % para HTML.
    """
    hoje = hoje or date.today()
    ini, fim = _as_date(r["periodo"]["inicio"]), _as_date(r["periodo"]["fim"])
    meta = r.get("meta") or 0
    serie = [(d, v) for d, v in ((_as_date(iso), val) for iso, val in r.get("serie") or []) if d]
    if not ini or not fim or fim <= ini or meta <= 0 or len(serie) < 2 or hoje < ini:
        return None
    total_dias = (fim - ini).days
    ref = min(max(hoje, ini), fim)
    atingido = float(r.get("atingido") or 0)
    pontos = sorted({d: v for d, v in serie if ini <= d <= ref}.items())
    if not pontos or pontos[-1][0] < ref:
        pontos.append((ref, atingido))
    topo = max(meta, atingido, max(v for _, v in pontos)) * 1.08

    def fx(d):
        return min(max((d - ini).days, 0), total_dias) / total_dias

    def fy(v):
        return 1 - min(v, topo) / topo

    def pt(d, v):
        return f"{round(fx(d) * 1000, 1)},{round(fy(v) * 1000, 1)}"

    if pontos[0][0] > ini:
        pontos.insert(0, (ini, 0.0))
    real = " ".join(f"{'M' if k == 0 else 'L'}{pt(d, v)}" for k, (d, v) in enumerate(pontos))
    meio = ini + timedelta(days=total_dias // 2)
    pct = lambda f: round(f * 100, 2)
    return {
        "real": real,
        "area": f"{real} L{round(fx(pontos[-1][0]) * 1000, 1)},1000 L{round(fx(pontos[0][0]) * 1000, 1)},1000 Z",
        "meta_y": pct(fy(meta)),
        "meta_rotulo": _num_curto(meta),
        "hoje": {"x": pct(fx(ref)), "y": pct(fy(atingido))},
        "eixo_y": [{"y": pct(fy(meta * f)), "rotulo": _num_curto(meta * f)} for f in (0, .5)],
        "eixo_x": [{"x": pct(fx(d)), "rotulo": d.strftime("%d/%m")} for d in (ini, meio, fim)],
        "n_diarios": len(serie),
    }

_UNIDADE_OBJETIVO = (
    ("cpm", "impressões"), ("cpc", "cliques"), ("cpcv", "visualizações completas"),
    ("cpv", "visualizações"), ("cpl", "leads"), ("cpe", "engajamentos"), ("cpi", "instalações"),
)


def unidade_entrega(objetivo):
    """Como o cliente chama o que foi comprado: CPM → impressões, CPC → cliques…"""
    obj = str(objetivo or "").strip().lower()
    for chave, nome in _UNIDADE_OBJETIVO:
        if obj == chave or obj.startswith(chave + " "):
            return nome
    return "entregas"


def ritmo_campanha(r, hoje=None):
    """Situação de entrega de uma campanha, só com fatos: entregue, tempo decorrido, média por
    dia até agora e quanto falta por dia para fechar a meta. Sem linha "ideal" nem projeção —
    a entrega não é linear e uma reta seria contestável. Nunca usa custo.
    """
    hoje = hoje or date.today()
    ini, fim = _as_date(r["periodo"]["inicio"]), _as_date(r["periodo"]["fim"])
    meta = r.get("meta") or 0
    if not ini or not fim or fim <= ini or meta <= 0:
        return None
    total = (fim - ini).days
    atingido = float(r.get("atingido") or 0)
    if hoje < ini:
        fase = "antes"
    elif hoje > fim:
        fase = "encerrada"
    else:
        fase = "no_ar"
    decorridos = min(max((hoje - ini).days, 0), total)
    restantes = max((fim - hoje).days, 0)
    media_dia = atingido / decorridos if decorridos else 0
    falta = max(meta - atingido, 0)
    necessario_dia = falta / restantes if restantes else 0
    pct = round(atingido / meta * 100)
    tempo_pct = round(decorridos / total * 100)
    inicio_recente = decorridos <= max(3, round(total * 0.15))
    un = unidade_entrega(r.get("objetivo"))
    data_fim = fim.strftime("%d/%m")

    if fase == "antes":
        estado, titulo = "antes", "A campanha começa em " + ini.strftime("%d/%m")
        texto = "Os números aparecem aqui a partir do primeiro dia de veiculação."
    elif atingido >= meta:
        estado, titulo = "concluida", "Meta entregue"
        texto = f"{_volume_label(atingido)} {un} entregues, {pct}% do contratado."
    elif fase == "no_ar" and (decorridos == 0 or atingido <= 0) and inicio_recente:
        estado, titulo = "inicio", "Campanha começando"
        texto = "A veiculação começou. Os primeiros números da plataforma aparecem aqui em até 24 horas."
    elif fase == "encerrada":
        estado, titulo = "encerrada", "Veiculação encerrada"
        texto = f"{_volume_label(atingido)} {un} entregues ({pct}% do contratado). O fechamento vem na prestação de contas."
    elif media_dia >= necessario_dia * 1.15:
        estado, titulo = "adiantado", "Entrega à frente do necessário"
        texto = (
            f"A média até agora ({_num_curto(media_dia)} {un}/dia) passa do que falta por dia para a meta "
            f"({_num_curto(necessario_dia)}/dia). A operação distribui o volume para a campanha seguir ativa até {data_fim}."
        )
    elif media_dia >= necessario_dia * 0.9:
        estado, titulo = "no_ritmo", "Entrega em dia"
        texto = (
            f"A média até agora ({_num_curto(media_dia)} {un}/dia) acompanha o que falta por dia para a meta "
            f"({_num_curto(necessario_dia)}/dia)."
        )
    else:
        estado, titulo = "otimizando", "Otimização em andamento"
        texto = (
            f"A média até agora é de {_num_curto(media_dia)} {un}/dia; para fechar a meta até {data_fim} são "
            f"{_num_curto(necessario_dia)}/dia. A operação acompanha a entrega todo dia e ajusta a campanha para recuperar o volume."
        )
        if inicio_recente:
            texto += " Nos primeiros dias as plataformas ainda estão calibrando a entrega."
    return {
        "fase": fase,
        "estado": estado,
        "titulo": titulo,
        "texto": texto,
        "unidade": un,
        "dia": min(decorridos + 1, total) if fase == "no_ar" else (total if fase == "encerrada" else 0),
        "dias_total": total,
        "dias_restantes": restantes,
        "media_dia": round(media_dia),
        "necessario_dia": round(necessario_dia),
        "pct": pct,
        "tempo_pct": tempo_pct,
        "falta": round(falta),
    }

ETAPAS_CLIENTE = ("pi", "materiais", "no_ar", "fim", "prestacao")

ROTULO_CURTO_MARCO = {
    "pi": "PI aprovado",
    "materiais": "Materiais",
    "setup": "Setup",
    "dashboard": "Dashboard",
    "no_ar": "No ar",
    "fim": "Encerramento",
    "prestacao": "Prestação",
    "faturamento": "Faturamento",
}


def contexto_pagina(payload, campanha_id=None, hoje=None):
    """Estado derivado da página: escopo (todas ou uma campanha), métricas e status do PI."""
    from .campanha_pi_metrics import calcular_periodo_progresso

    hoje = hoje or date.today()
    marcos = payload["marcos"]
    feitos = {m["id"] for m in marcos if m["realizado"]}
    atual_idx = next((i for i, m in enumerate(marcos) if not m["realizado"]), -1)
    # Durante a veiculação o passo atual é "No ar", não "Encerramento" (que só chega no fim).
    if 0 <= atual_idx and marcos[atual_idx]["id"] == "fim" and atual_idx > 0:
        fim_prev = _as_date(marcos[atual_idx]["previsto"])
        if fim_prev and hoje <= fim_prev and marcos[atual_idx - 1]["id"] == "no_ar":
            atual_idx -= 1
    for i, m in enumerate(marcos):
        prev = _as_date(m["previsto"])
        m["atrasado"] = bool(not m["realizado"] and prev and prev < hoje)
        m["estado"] = "current" if i == atual_idx else "done" if m["realizado"] else "todo"
        m["curto"] = ROTULO_CURTO_MARCO.get(m["id"], m["titulo"])
        m["data"] = m["realizado"] or m["previsto"]

    resultados = payload.get("resultados") or []
    sel = next((r for r in resultados if r["id"] == campanha_id), None)
    if sel is None and len(resultados) == 1:
        sel = resultados[0]
    escopo = [sel] if sel else resultados

    com_meta = [r for r in escopo if r.get("pct") is not None]
    periodo = (
        {"periodo_pct_elapsed": sel["tempo_pct"], "periodo_dias_restantes": sel["dias_restantes"]}
        if sel
        else calcular_periodo_progresso(payload["periodo"]["inicio"], payload["periodo"]["fim"], hoje=hoje)
    )
    tempo_pct = periodo.get("periodo_pct_elapsed")
    pct = (
        sel["pct"]
        if sel
        else (round(sum(r["pct"] for r in com_meta) / len(com_meta)) if com_meta else None)
    )
    desvio = pct - tempo_pct if pct is not None and tempo_pct is not None else None

    modulos = payload["modulos"]
    dash = resolver_dashboard_publico(payload.get("pi_dash") or {}, sel)
    tem_dash = bool(dash.get("dash_embed") or dash.get("dash_abrir")) or any(
        r.get("dash_embed") or r.get("dash_abrir") for r in resultados
    )
    paginas = [
        {"id": "geral", "rotulo": "Visão geral", "ok": True},
        {"id": "relatorios", "rotulo": "Relatórios", "ok": tem_dash},
        {"id": "documentos", "rotulo": "Documentos", "ok": True},
    ]
    return {
        "sel": sel,
        "escopo": escopo,
        "metricas": {
            "pct": pct,
            "tempo_pct": tempo_pct,
            "dias_restantes": periodo.get("periodo_dias_restantes"),
            "desvio": desvio,
            "n_com_meta": len(com_meta),
        },
        "grafico": grafico_ritmo(sel, hoje) if sel else None,
        "ritmo": ritmo_campanha(sel, hoje) if sel else None,
        "ritmos": {r["id"]: ritmo_campanha(r, hoje) for r in resultados},
        # Visão do cliente: 5 etapas; setup, dashboard e faturamento são internos.
        "etapas": [m for m in marcos if m["id"] in ETAPAS_CLIENTE],
        "atual": marcos[atual_idx] if atual_idx >= 0 else None,
        "feitos": feitos,
        "paginas": paginas,
        "relatorios_liberados": [
            r for r in modulos["relatorios"]["itens"] if not r.get("marco") or r["marco"] in feitos
        ],
        "dash": dash,
        "share": compartilhamento(payload, {"sel": sel}),
    }


def compartilhamento(payload, ctx):
    """Título, descrição e situação da prévia do link (WhatsApp, e-mail). Sem números de entrega."""
    sel = ctx.get("sel")
    titulo = (payload.get("pi_titulo") or payload.get("campanha") or f"PI {payload.get('pi')}").strip()
    escopo = [sel] if sel else (payload.get("resultados") or [])
    plataformas = []
    for r in escopo:
        p = (r.get("plataforma") or "").strip()
        if p and p not in plataformas:
            plataformas.append(p)
    ini = _as_date((sel or payload)["periodo"]["inicio"])
    fim = _as_date((sel or payload)["periodo"]["fim"])
    hoje = date.today()
    if ini and hoje < ini:
        situacao = f"Começa em {ini.strftime('%d/%m')}"
    elif fim and hoje > fim:
        situacao = f"Encerrada em {fim.strftime('%d/%m')}"
    elif fim:
        situacao = f"No ar até {fim.strftime('%d/%m')}"
    else:
        situacao = ""
    detalhe = " e ".join(plataformas[:3])
    descricao = (f"{situacao}. " if situacao else "") + (
        f"Entrega, etapas e documentos do PI {payload.get('pi')} com a Centralcomm."
    )
    return {
        "titulo": titulo,
        "cliente": payload.get("cliente") or "",
        "detalhe": detalhe,
        "situacao": situacao,
        "descricao": descricao,
    }


def _slug_palavras(value, limite=44):
    import unicodedata

    raw = unicodedata.normalize("NFKD", str(value or "").lower())
    raw = "".join(ch for ch in raw if not unicodedata.combining(ch))
    out = ""
    for palavra in (w for w in re.split(r"[^a-z0-9]+", raw) if w):
        candidato = f"{out}-{palavra}" if out else palavra
        if len(candidato) > limite:
            break
        out = candidato
    return out


def token_amigavel(cliente, campanha):
    """Link como o do Smart Planner: ``cliente-nome-da-campanha-k7m2qx``."""
    import secrets

    alfabeto = "abcdefghijkmnpqrstuvwxyz23456789"
    base = _slug_palavras(f"{cliente or ''} {campanha or ''}") or "campanha"
    return f"{base}-{''.join(secrets.choice(alfabeto) for _ in range(6))}"


_EXT_IMAGEM = (".png", ".jpg", ".jpeg", ".gif", ".webp")
_EXT_VIDEO = (".mp4", ".mov", ".webm")
_GRUPOS_ARQUIVO = (
    ("contrato", "PI e contrato"),
    ("proposta", "Proposta e plano de mídia"),
    ("criativos", "Criativos"),
    ("prestacao", "Prestação de contas"),
    ("outros", "Outros documentos"),
)


def _grupo_arquivo(secao, nome):
    """Classifica o arquivo pelo que ele é (nome/extensão), não pela pasta em que caiu."""
    baixo = nome.lower()
    if secao == "financeiro":
        return "prestacao"
    if baixo.endswith(_EXT_IMAGEM + _EXT_VIDEO):
        return "criativos"
    if re.search(r"(^|[^a-z])pi([^a-z]|$)|contrato|assinad", baixo):
        return "contrato"
    if re.search(r"propost|plano|midia|mídia", baixo):
        return "proposta"
    return "contrato" if secao in ("principal", "assinados") and baixo.endswith(".pdf") else "outros"


def _nome_legivel(nome):
    base = re.sub(r"\.[a-z0-9]{2,4}$", "", nome, flags=re.I)
    return re.sub(r"[_]+", " ", base).strip() or nome


def arquivos_publicos_pi(pi, token, *, listar=None):
    """Arquivos reais das pastas do PI, agrupados por tipo, sem LEIA-ME e sem pastas vazias.

    Devolve ``None`` quando o PI não usa armazenamento local (pastas no Drive): a página
    continua mostrando os links de pasta. ``False`` quando as pastas não puderam ser lidas.
    """
    from flask import url_for

    from .services.pi_local_storage import SECOES, is_local_arquivos_url, listar_arquivos_secao

    if not is_local_arquivos_url((pi or {}).get("googled_pi_princ")):
        return None
    listar = listar or listar_arquivos_secao
    grupos = {k: [] for k, _ in _GRUPOS_ARQUIVO}
    lidas = 0
    for secao in SECOES:
        try:
            itens = listar(pi, secao) or []
        except Exception:
            continue
        lidas += 1
        for it in itens:
            nome = str(it.get("name") or "")
            if not nome or nome.lower().startswith("leia-me") or nome.startswith("."):
                continue
            quando = it.get("modified_at")
            data = date.fromtimestamp(quando).isoformat() if isinstance(quando, (int, float)) else ""
            ext = nome.rsplit(".", 1)[-1].upper() if "." in nome else ""
            grupos[_grupo_arquivo(secao, nome)].append({
                "nome": _nome_legivel(nome),
                "arquivo": nome,
                "ext": ext,
                "tamanho": it.get("size") or 0,
                "data": data,
                "imagem": nome.lower().endswith(_EXT_IMAGEM),
                "url": url_for("campanha_publica_arquivo_download", token=token, secao=secao, filename=nome),
            })
    if not lidas:
        # Pastas ilegíveis daqui (ex.: cópia sem o disco de produção). Não cai nos links de
        # pasta: os nomes delas não batem com o conteúdo e confundem o cliente.
        return False
    return [
        {"id": k, "titulo": t, "itens": sorted(grupos[k], key=lambda a: a["nome"].lower())}
        for k, t in _GRUPOS_ARQUIVO
        if grupos[k]
    ]
