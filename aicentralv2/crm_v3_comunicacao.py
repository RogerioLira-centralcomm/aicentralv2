"""CRM v3 — comunicação em massa por carteira (plano: docs/plans/crm-v3-comunicacao-em-massa.md).

Fase 1: só leitura. Um executivo por vez: as contas da carteira dele (agências e clientes finais) e as
pessoas de cada conta com nome, e-mail e cargo, já dizendo quem pode receber e, se não pode, por quê.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, Iterable, List, Optional, Set

from flask import Blueprint, jsonify, render_template, request, session

from .auth import centralcomm_required, centralcomm_required_api, is_internal_admin

bp = Blueprint("crm_v3_comunicacao", __name__, url_prefix="/crm-v3")
logger = logging.getLogger(__name__)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DOMINIOS_INTERNOS = ("centralcomm.media", "centralcomm.com.br")

MOTIVOS = {
    "sem_email": "Sem e-mail",
    "email_invalido": "E-mail inválido",
    "interno": "E-mail interno Centralcomm",
    "descadastrado": "Pediu para não receber",
    "bounce": "E-mail voltou antes",
    "repetido": "E-mail repetido",
}


def _nome_conta(row: Dict[str, Any]) -> str:
    return (row.get("nome_fantasia") or row.get("razao_social") or "").strip() or "Sem nome"


def _is_agencia(row: Dict[str, Any]) -> bool:
    # Mesma regra do CRM v3 (crm_v3_repository._map_cliente).
    return row.get("agencia_key") is True or str(row.get("agencia_display") or "").strip().lower() in ("sim", "s")


def _motivo_exclusao(email: str, optout: Set[str], invalidos: Set[str]) -> Optional[str]:
    if not email:
        return "sem_email"
    if not _EMAIL_RE.match(email):
        return "email_invalido"
    dominio = email.rsplit("@", 1)[-1]
    if dominio in DOMINIOS_INTERNOS or "centralcomm" in dominio:
        return "interno"
    if email in optout:
        return "descadastrado"
    if email in invalidos:
        return "bounce"
    return None


def montar_carteira(
    contas: Iterable[Dict[str, Any]],
    pessoas: Iterable[Dict[str, Any]],
    vinculos: Iterable[Dict[str, Any]],
    optout: Iterable[str] = (),
    invalidos: Iterable[str] = (),
) -> Dict[str, Any]:
    """Junta as linhas do banco no formato da página. Função pura (testável sem banco).

    `vinculos`: linhas de tbl_cliente_agencia com id_agencia_cliente, id_cliente, agencia_nome, cliente_nome.
    Um e-mail que aparece em mais de uma pessoa só é elegível na primeira (ordem das contas por nome).
    """
    optout_set = {str(e).strip().lower() for e in optout if e}
    invalidos_set = {str(e).strip().lower() for e in invalidos if e}

    por_conta: Dict[int, Dict[str, Any]] = {}
    for row in contas:
        cid = int(row["id_cliente"])
        por_conta[cid] = {
            "id": cid,
            "nome": _nome_conta(row),
            "tipo": "agencia" if _is_agencia(row) else "cliente",
            "classificacao": row.get("classificacao_cliente") or "Prospecção",
            "vinculados": [],
            "pessoas": [],
        }

    for v in vinculos:
        ag, cf = int(v["id_agencia_cliente"]), int(v["id_cliente"])
        if ag in por_conta and por_conta[ag]["tipo"] == "agencia":
            nome = (v.get("cliente_nome") or "").strip()
            if nome and nome not in por_conta[ag]["vinculados"]:
                por_conta[ag]["vinculados"].append(nome)
        if cf in por_conta and por_conta[cf]["tipo"] == "cliente":
            nome = (v.get("agencia_nome") or "").strip()
            if nome and nome not in por_conta[cf]["vinculados"]:
                por_conta[cf]["vinculados"].append(nome)

    for p in pessoas:
        conta = por_conta.get(int(p["id_cliente"]))
        if not conta:
            continue
        email = str(p.get("email") or "").strip().lower()
        conta["pessoas"].append({
            "id": int(p["id_contato_cliente"]),
            "nome": (p.get("nome_completo") or "").strip() or "Sem nome",
            "email": email,
            "cargo": (p.get("cargo") or "").strip(),
            "motivo": _motivo_exclusao(email, optout_set, invalidos_set),
        })

    ordenadas = sorted(por_conta.values(), key=lambda c: c["nome"].casefold())
    vistos: Dict[str, str] = {}
    for conta in ordenadas:
        conta["vinculados"].sort(key=str.casefold)
        conta["pessoas"].sort(key=lambda p: (p["motivo"] is not None, p["nome"].casefold()))
        for pessoa in conta["pessoas"]:
            if pessoa["motivo"] is None:
                if pessoa["email"] in vistos:
                    pessoa["motivo"] = "repetido"
                    pessoa["repetido_em"] = vistos[pessoa["email"]]
                else:
                    vistos[pessoa["email"]] = conta["nome"]
            pessoa["elegivel"] = pessoa["motivo"] is None
            pessoa["motivo_rotulo"] = MOTIVOS.get(pessoa["motivo"], "") if pessoa["motivo"] else ""
        conta["elegiveis"] = sum(1 for p in conta["pessoas"] if p["elegivel"])

    resumo = {}
    for tipo in ("agencia", "cliente"):
        do_tipo = [c for c in ordenadas if c["tipo"] == tipo]
        resumo[tipo] = {
            "contas": len(do_tipo),
            "contas_com_email": sum(1 for c in do_tipo if c["elegiveis"]),
            "pessoas_elegiveis": sum(c["elegiveis"] for c in do_tipo),
        }
    return {"contas": ordenadas, "resumo": resumo}


# ---------------------------------------------------------------- banco (só leitura)

def _consultar(cur, sql: str, params=None) -> List[Dict[str, Any]]:
    cur.execute(sql, params or ())
    return [dict(r) for r in cur.fetchall()]


def _opcional(conn, sql: str, params, coluna: str) -> List[str]:
    """Listas de exclusão: se a tabela não existir nesta base, segue sem ela."""
    try:
        with conn.cursor() as cur:
            return [r[coluna] for r in _consultar(cur, sql, params) if r.get(coluna)]
    except Exception:  # noqa: BLE001
        logger.warning("crm_v3_comunicacao: consulta opcional falhou", exc_info=True)
        conn.rollback()
        return []


def carregar_carteira(executivo_id: int) -> Dict[str, Any]:
    from . import db

    conn = db.get_db()
    with conn.cursor() as cur:
        contas = _consultar(cur, """
            SELECT c.id_cliente, c.nome_fantasia, c.razao_social,
                   COALESCE(c.classificacao_cliente, 'Prospecção') AS classificacao_cliente,
                   ag.key AS agencia_key, ag.display AS agencia_display
              FROM tbl_cliente c
              LEFT JOIN tbl_agencia ag ON ag.id_agencia = c.pk_id_tbl_agencia
             WHERE c.vendas_central_comm = %s AND COALESCE(c.status, TRUE) = TRUE
        """, (executivo_id,))
        ids = [int(c["id_cliente"]) for c in contas]
        pessoas, vinculos = [], []
        if ids:
            pessoas = _consultar(cur, """
                SELECT ct.id_contato_cliente, ct.pk_id_tbl_cliente AS id_cliente, ct.nome_completo,
                       ct.email, car.descricao AS cargo
                  FROM tbl_contato_cliente ct
                  LEFT JOIN tbl_cargo_contato car ON car.id_cargo_contato = ct.pk_id_tbl_cargo
                 WHERE ct.pk_id_tbl_cliente = ANY(%s) AND COALESCE(ct.status, TRUE) = TRUE
            """, (ids,))
            vinculos = _consultar(cur, """
                SELECT ca.id_agencia_cliente, ca.id_cliente,
                       COALESCE(NULLIF(TRIM(ag.nome_fantasia), ''), ag.razao_social) AS agencia_nome,
                       COALESCE(NULLIF(TRIM(cf.nome_fantasia), ''), cf.razao_social) AS cliente_nome
                  FROM tbl_cliente_agencia ca
                  JOIN tbl_cliente ag ON ag.id_cliente = ca.id_agencia_cliente
                  JOIN tbl_cliente cf ON cf.id_cliente = ca.id_cliente
                 WHERE (ca.id_agencia_cliente = ANY(%s) OR ca.id_cliente = ANY(%s))
                   AND COALESCE(ag.status, TRUE) = TRUE AND COALESCE(cf.status, TRUE) = TRUE
            """, (ids, ids))
    optout = _opcional(conn, "SELECT LOWER(TRIM(valor)) AS email FROM cadu_lead_optout WHERE canal = 'email'",
                       None, "email")
    invalidos = _opcional(conn, """
        SELECT DISTINCT LOWER(TRIM(email)) AS email FROM cadu_lead_contatos
         WHERE email_status = 'invalido' AND COALESCE(TRIM(email), '') <> ''
    """, None, "email")
    return montar_carteira(contas, pessoas, vinculos, optout, invalidos)


def _executivos() -> List[Dict[str, Any]]:
    from . import db
    try:
        rows = db.obter_vendedores_centralcomm() or []
    except Exception:  # noqa: BLE001 — a página abre mesmo sem a lista
        logger.warning("crm_v3_comunicacao: falha ao listar executivos", exc_info=True)
        return []
    return [{"id": int(r["id_contato_cliente"]), "nome": r.get("nome_completo") or "", "email": r.get("email") or ""}
            for r in rows]


def executivos_visiveis(executivos: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Admin vê (e dispara por) todos os executivos; executivo sem papel de admin vê só a própria carteira."""
    executivos = _executivos() if executivos is None else executivos
    if is_internal_admin():
        return executivos
    user_id = session.get("user_id")
    return [e for e in executivos if e["id"] == user_id]


# ---------------------------------------------------------------- rotas

@bp.route("/comunicacao")
@centralcomm_required
def pagina():
    executivos = executivos_visiveis()
    user_id = session.get("user_id")
    inicial = next((e["id"] for e in executivos if e["id"] == user_id), None)
    return render_template("crm_v3_comunicacao.html", executivos=executivos, executivo_inicial=inicial)


@bp.route("/api/comunicacao/carteira")
@centralcomm_required_api
def api_carteira():
    try:
        executivo_id = int(request.args.get("executivo") or "")
    except ValueError:
        return jsonify({"success": False, "error": "Escolha um executivo."}), 400
    todos = _executivos()
    executivo = next((e for e in executivos_visiveis(todos) if e["id"] == executivo_id), None)
    if not executivo:
        if not is_internal_admin() and any(e["id"] == executivo_id for e in todos):
            return jsonify({"success": False, "error": "Você só pode abrir a sua própria carteira."}), 403
        return jsonify({"success": False, "error": "Executivo não encontrado."}), 404
    try:
        carteira = carregar_carteira(executivo_id)
    except Exception:  # noqa: BLE001
        logger.exception("crm_v3_comunicacao: falha ao carregar carteira %s", executivo_id)
        try:
            from . import db
            db.get_db().rollback()
        except Exception:  # noqa: BLE001
            pass
        return jsonify({"success": False, "error": "Não foi possível carregar a carteira agora."}), 500
    return jsonify({"success": True, "data": {"executivo": executivo, **carteira}})
