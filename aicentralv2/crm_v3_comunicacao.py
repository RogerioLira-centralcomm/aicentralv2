"""CRM v3 — comunicação em massa por carteira (plano: docs/plans/crm-v3-comunicacao-em-massa.md).

Fase 1: só leitura. Um executivo por vez: as contas da carteira dele (agências e clientes finais) e as
pessoas de cada conta com nome, e-mail e cargo, já dizendo quem pode receber e, se não pode, por quê.
"""
from __future__ import annotations

import logging
import re
from datetime import date as _date, datetime as _datetime, timedelta as _timedelta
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


# Operam a comunicação em massa. Os demais executivos continuam no cadastro, fora desta tela.
EXECUTIVOS_COMUNICACAO = (5, 52)  # João Figueiredo, Demetrius Decottignies


def _executivos() -> List[Dict[str, Any]]:
    from . import db
    try:
        rows = db.obter_vendedores_centralcomm() or []
    except Exception:  # noqa: BLE001 — a página abre mesmo sem a lista
        logger.warning("crm_v3_comunicacao: falha ao listar executivos", exc_info=True)
        return []
    lista = [{"id": int(r["id_contato_cliente"]), "nome": r.get("nome_completo") or "", "email": r.get("email") or ""}
             for r in rows]
    return [e for e in lista if e["id"] in EXECUTIVOS_COMUNICACAO]


def executivos_visiveis(executivos: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Admin vê (e dispara por) todos os executivos; executivo sem papel de admin vê só a própria carteira."""
    executivos = _executivos() if executivos is None else executivos
    if is_internal_admin():
        return executivos
    user_id = session.get("user_id")
    return [e for e in executivos if e["id"] == user_id]


MESES = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")


def _periodo(row: Dict[str, Any]) -> str:
    data = row.get("periodo_fim") or row.get("periodo_inicio")
    return f"{MESES[data.month - 1]}/{data.year}" if data else ""


def conta_e_do_executivo(id_cliente: int, executivo_id: int) -> bool:
    from . import db

    with db.get_db().cursor() as cur:
        cur.execute("""
            SELECT 1 FROM tbl_cliente
             WHERE id_cliente = %s AND vendas_central_comm = %s AND COALESCE(status, TRUE) = TRUE
        """, (id_cliente, executivo_id))
        return cur.fetchone() is not None


def _so_data(valor):
    """datetime → date (as colunas de período do PI podem vir como uma ou outra)."""
    return valor.date() if isinstance(valor, _datetime) else valor


def contexto_conta(id_cliente: int, executivo_id: int) -> Optional[Dict[str, Any]]:
    """A conta como a IA a vê: tipo, classificação, clientes/agências vinculados e campanhas recentes.
    None se a conta não for da carteira do executivo."""
    from . import db

    conn = db.get_db()
    with conn.cursor() as cur:
        contas = _consultar(cur, """
            SELECT c.id_cliente, c.nome_fantasia, c.razao_social,
                   COALESCE(c.classificacao_cliente, 'Prospecção') AS classificacao_cliente,
                   ag.key AS agencia_key, ag.display AS agencia_display
              FROM tbl_cliente c
              LEFT JOIN tbl_agencia ag ON ag.id_agencia = c.pk_id_tbl_agencia
             WHERE c.id_cliente = %s AND c.vendas_central_comm = %s AND COALESCE(c.status, TRUE) = TRUE
        """, (id_cliente, executivo_id))
        if not contas:
            return None
        vinculos = _consultar(cur, """
            SELECT ca.id_agencia_cliente, ca.id_cliente,
                   COALESCE(NULLIF(TRIM(ag.nome_fantasia), ''), ag.razao_social) AS agencia_nome,
                   COALESCE(NULLIF(TRIM(cf.nome_fantasia), ''), cf.razao_social) AS cliente_nome
              FROM tbl_cliente_agencia ca
              JOIN tbl_cliente ag ON ag.id_cliente = ca.id_agencia_cliente
              JOIN tbl_cliente cf ON cf.id_cliente = ca.id_cliente
             WHERE (ca.id_agencia_cliente = %s OR ca.id_cliente = %s)
               AND COALESCE(ag.status, TRUE) = TRUE AND COALESCE(cf.status, TRUE) = TRUE
        """, (id_cliente, id_cliente))
    conta = montar_carteira(contas, [], vinculos)["contas"][0]
    conta.pop("pessoas", None)
    historico: List[Dict[str, Any]] = []
    parceira = recente = False
    try:
        with conn.cursor() as cur:
            linhas = _consultar(cur, """
                SELECT DISTINCT ON (titulo_pi) titulo_pi, plataforma_campanha, periodo_inicio, periodo_fim
                  FROM cadu_pi
                 WHERE (id_cliente = %s OR id_agencia = %s) AND COALESCE(TRIM(titulo_pi), '') <> ''
                 ORDER BY titulo_pi, periodo_fim DESC NULLS LAST
            """, (id_cliente, id_cliente))
        linhas.sort(key=lambda r: (r.get("periodo_fim") or r.get("periodo_inicio") or _date.min), reverse=True)
        historico = [{"titulo": r["titulo_pi"].strip(), "plataforma": r.get("plataforma_campanha") or "",
                      "periodo": _periodo(r)} for r in linhas[:3]]
        # Parceira do ano: algum PI rodando no ano corrente. A mensagem agradece o ano em vez de vender.
        ano = _date.today().year
        parceira = any(any(d and d.year == ano for d in (r.get("periodo_inicio"), r.get("periodo_fim"))) for r in linhas)
        # Comprou nos últimos 6 meses: a mensagem é quase só agradecimento, com a oferta como lembrete.
        corte = _date.today() - _timedelta(days=183)
        recente = parceira and any(any(d and _so_data(d) >= corte for d in (r.get("periodo_inicio"), r.get("periodo_fim")))
                                   for r in linhas)
    except Exception:  # noqa: BLE001 — sem histórico a mensagem ainda sai
        logger.warning("crm_v3_comunicacao: histórico de PIs indisponível", exc_info=True)
        conn.rollback()
    conta["historico"] = historico
    conta["parceira_no_ano"] = parceira
    conta["parceira_recente"] = recente
    return conta


# ---------------------------------------------------------------- ofertas e rascunho (tabelas da fase 2)

class MigracaoPendente(RuntimeError):
    """As tabelas crm_v3_* ainda não existem neste banco (create_crm_v3_comunicacao.sql)."""


def _e_tabela_ausente(exc: Exception) -> bool:
    import psycopg
    return isinstance(exc, psycopg.errors.UndefinedTable)


def _transacao(fn):
    """Roda fn(cur) e confirma; tabela ausente vira MigracaoPendente."""
    from . import db

    conn = db.get_db()
    try:
        with conn.cursor() as cur:
            resultado = fn(cur)
        conn.commit()
        return resultado
    except Exception as exc:
        conn.rollback()
        if _e_tabela_ausente(exc):
            raise MigracaoPendente() from exc
        raise


def normalizar_oferta(data: Dict[str, Any]) -> Dict[str, Any]:
    nome = str(data.get("nome") or "").strip()[:120]
    resumo = str(data.get("resumo") or "").strip()[:2000]
    provas = str(data.get("provas") or "").strip()[:4000]
    link = str(data.get("link") or "").strip()[:500]
    if not nome:
        raise ValueError("Dê um nome à oferta.")
    if not (resumo or provas):
        raise ValueError("Descreva a oferta ou liste os dados dela.")
    if link and not re.match(r"^https?://", link, re.I):
        raise ValueError("O link precisa começar com http:// ou https://.")
    return {"nome": nome, "resumo": resumo, "provas": provas, "link": link or None}


def listar_ofertas() -> List[Dict[str, Any]]:
    return _transacao(lambda cur: _consultar(cur, """
        SELECT id, nome, resumo, provas, link FROM crm_v3_ofertas WHERE ativo ORDER BY LOWER(nome)
    """))


def salvar_oferta(oferta: Dict[str, Any], usuario_id: Optional[int]) -> Dict[str, Any]:
    def run(cur):
        cur.execute("""
            INSERT INTO crm_v3_ofertas (nome, resumo, provas, link, criado_por)
            VALUES (%(nome)s, %(resumo)s, %(provas)s, %(link)s, %(usuario)s)
            ON CONFLICT (LOWER(nome)) DO UPDATE
               SET nome = EXCLUDED.nome, resumo = EXCLUDED.resumo, provas = EXCLUDED.provas,
                   link = EXCLUDED.link, ativo = TRUE, atualizado_em = NOW()
            RETURNING id, nome, resumo, provas, link
        """, {**oferta, "usuario": usuario_id})
        return dict(cur.fetchone())
    return _transacao(run)


_COLUNAS_CONTA = "id_cliente, segmento, assunto, corpo, status_ia, avisos, editado_manual, selecionados"


QUALQUER = object()


def carregar_rascunho(executivo_id: int, id_oferta: Any = QUALQUER) -> Optional[Dict[str, Any]]:
    """Rascunho do executivo. Cada ficha tem o seu (mensagens, seleção, CTA): `id_oferta` escolhe a ficha,
    None é o roteiro sem ficha e QUALQUER devolve o mais recente (abertura da página).
    Campanha em preparo, pronta ou enviando também volta: sem isso, recarregar a página depois de preparar
    escondia a campanha e o botão de confirmar o envio. Só a enviada sai daqui (a próxima começa do zero)."""
    def run(cur):
        filtro, params = "", [executivo_id]
        if id_oferta is None:
            filtro = "AND id_oferta IS NULL"
        elif id_oferta is not QUALQUER:
            filtro, params = "AND id_oferta = %s", [executivo_id, int(id_oferta)]
        campanhas = _consultar(cur, f"""
            SELECT id, id_executivo, id_oferta, oferta, cta, status, atualizado_em
              FROM crm_v3_campanhas
             WHERE id_executivo = %s AND status IN ('rascunho', 'preparando', 'pronta', 'enviando') {filtro}
             ORDER BY atualizado_em DESC LIMIT 1
        """, params)
        if not campanhas:
            return None
        campanha = campanhas[0]
        campanha["atualizado_em"] = campanha["atualizado_em"].isoformat(timespec="seconds")
        campanha["contas"] = _consultar(
            cur, f"SELECT {_COLUNAS_CONTA} FROM crm_v3_campanha_contas WHERE id_campanha = %s", (campanha["id"],))
        return campanha
    return _transacao(run)


def salvar_rascunho(executivo_id: int, campanha_id: Optional[int], oferta: Dict[str, Any], id_oferta: Optional[int],
                    cta: str, usuario_id: Optional[int]) -> int:
    from psycopg.types.json import Json

    def run(cur):
        if campanha_id:
            cur.execute("""
                UPDATE crm_v3_campanhas
                   SET oferta = %s, id_oferta = COALESCE(id_oferta, %s), cta = %s, atualizado_em = NOW()
                 WHERE id = %s AND id_executivo = %s AND status = 'rascunho' RETURNING id
            """, (Json(oferta), id_oferta, cta, campanha_id, executivo_id))
            row = cur.fetchone()
            if not row:
                raise LookupError("Rascunho não encontrado.")
            return int(row["id"])
        cur.execute("""
            INSERT INTO crm_v3_campanhas (id_executivo, criado_por, id_oferta, oferta, cta)
            VALUES (%s, %s, %s, %s, %s) RETURNING id
        """, (executivo_id, usuario_id, id_oferta, Json(oferta), cta))
        return int(cur.fetchone()["id"])
    return _transacao(run)


def executivo_do_rascunho(campanha_id: int) -> Optional[int]:
    def run(cur):
        cur.execute("SELECT id_executivo FROM crm_v3_campanhas WHERE id = %s AND status = 'rascunho'", (campanha_id,))
        row = cur.fetchone()
        return int(row["id_executivo"]) if row else None
    return _transacao(run)


def salvar_conta_rascunho(campanha_id: int, id_cliente: int, dados: Dict[str, Any]) -> None:
    from psycopg.types.json import Json

    def run(cur):
        cur.execute(f"""
            INSERT INTO crm_v3_campanha_contas (id_campanha, {_COLUNAS_CONTA})
            VALUES (%(campanha)s, %(id_cliente)s, %(segmento)s, %(assunto)s, %(corpo)s, %(status_ia)s,
                    %(avisos)s, %(editado_manual)s, %(selecionados)s)
            ON CONFLICT (id_campanha, id_cliente) DO UPDATE
               SET segmento = EXCLUDED.segmento, assunto = EXCLUDED.assunto, corpo = EXCLUDED.corpo,
                   status_ia = EXCLUDED.status_ia, avisos = EXCLUDED.avisos,
                   editado_manual = EXCLUDED.editado_manual, selecionados = EXCLUDED.selecionados,
                   atualizado_em = NOW()
        """, {**dados, "campanha": campanha_id, "id_cliente": id_cliente,
              "avisos": Json(dados["avisos"]), "selecionados": Json(dados["selecionados"])})
        cur.execute("UPDATE crm_v3_campanhas SET atualizado_em = NOW() WHERE id = %s", (campanha_id,))
    _transacao(run)


def normalizar_conta(data: Dict[str, Any]) -> Dict[str, Any]:
    segmento = data.get("segmento")
    if segmento not in ("agencia", "cliente"):
        raise ValueError("Segmento inválido.")
    status_ia = data.get("status_ia") or "pendente"
    if status_ia not in ("pendente", "ok", "revisar", "erro"):
        raise ValueError("Status inválido.")
    avisos = [str(a)[:300] for a in (data.get("avisos") or [])][:20]
    try:
        selecionados = sorted({int(x) for x in (data.get("selecionados") or [])})
    except (TypeError, ValueError) as exc:
        raise ValueError("Seleção inválida.") from exc
    return {
        "segmento": segmento,
        "assunto": str(data.get("assunto") or "")[:300],
        "corpo": str(data.get("corpo") or "")[:6000],
        "status_ia": status_ia,
        "avisos": avisos,
        "editado_manual": bool(data.get("editado_manual")),
        "selecionados": selecionados,
    }


# ---------------------------------------------------------------- rotas

@bp.route("/comunicacao")
@centralcomm_required
def pagina():
    executivos = executivos_visiveis()
    user_id = session.get("user_id")
    inicial = next((e["id"] for e in executivos if e["id"] == user_id), None)
    return render_template("crm_v3_comunicacao.html", executivos=executivos, executivo_inicial=inicial)


def _erro(mensagem: str, status: int = 400, **extra):
    return jsonify({"success": False, "error": mensagem, **extra}), status


def _migracao_pendente():
    return _erro("As tabelas da comunicação ainda não foram criadas neste banco (migração pendente).", 503,
                 migracao_pendente=True)


def _resolver_executivo(valor):
    """(executivo, None) se quem está logado pode agir por ele; (None, resposta de erro) se não."""
    try:
        executivo_id = int(valor or "")
    except (TypeError, ValueError):
        return None, _erro("Escolha um executivo.")
    todos = _executivos()
    executivo = next((e for e in executivos_visiveis(todos) if e["id"] == executivo_id), None)
    if executivo:
        return executivo, None
    if not is_internal_admin() and any(e["id"] == executivo_id for e in todos):
        return None, _erro("Você só pode abrir a sua própria carteira.", 403)
    return None, _erro("Executivo não encontrado.", 404)


def _rollback():
    try:
        from . import db
        db.get_db().rollback()
    except Exception:  # noqa: BLE001
        pass


@bp.route("/api/comunicacao/carteira")
@centralcomm_required_api
def api_carteira():
    executivo, erro = _resolver_executivo(request.args.get("executivo"))
    if erro:
        return erro
    try:
        carteira = carregar_carteira(executivo["id"])
    except Exception:  # noqa: BLE001
        logger.exception("crm_v3_comunicacao: falha ao carregar carteira %s", executivo["id"])
        _rollback()
        return _erro("Não foi possível carregar a carteira agora.", 500)
    return jsonify({"success": True, "data": {"executivo": executivo, **carteira}})


@bp.route("/api/comunicacao/ofertas")
@centralcomm_required_api
def api_ofertas():
    try:
        return jsonify({"success": True, "data": listar_ofertas()})
    except MigracaoPendente:
        return jsonify({"success": True, "data": [], "migracao_pendente": True})


@bp.route("/api/comunicacao/ofertas", methods=["POST"])
@centralcomm_required_api
def api_salvar_oferta():
    try:
        oferta = normalizar_oferta(request.get_json(silent=True) or {})
        return jsonify({"success": True, "data": salvar_oferta(oferta, session.get("user_id"))})
    except ValueError as exc:
        return _erro(str(exc))
    except MigracaoPendente:
        return _migracao_pendente()


@bp.route("/api/comunicacao/ia", methods=["POST"])
@centralcomm_required_api
def api_ia():
    """Escreve, melhora ou corrige a mensagem de UMA conta. Não grava: a tela salva no rascunho depois."""
    from . import crm_v3_comunicacao_ia as ia

    data = request.get_json(silent=True) or {}
    executivo, erro = _resolver_executivo(data.get("executivo"))
    if erro:
        return erro
    try:
        id_cliente = int(data.get("id_cliente") or "")
    except (TypeError, ValueError):
        return _erro("Conta inválida.")
    try:
        oferta = normalizar_oferta(data.get("oferta") or {})
    except ValueError as exc:
        return _erro(str(exc))
    try:
        conta = contexto_conta(id_cliente, executivo["id"])
    except Exception:  # noqa: BLE001
        logger.exception("crm_v3_comunicacao: falha ao montar contexto da conta %s", id_cliente)
        _rollback()
        return _erro("Não foi possível ler a conta agora.", 500)
    if not conta:
        return _erro("Esta conta não é da carteira do executivo.", 404)
    try:
        resultado = ia.gerar(
            conta, oferta, str(data.get("cta") or "").strip()[:300],
            executivo_nome=executivo["nome"], chamar=ia.chamar_openrouter,
            acao=str(data.get("acao") or "escrever"),
            assunto=str(data.get("assunto") or ""), corpo=str(data.get("corpo") or ""),
        )
    except ValueError as exc:
        return _erro(str(exc))
    except ia.ErroIA as exc:
        return _erro(str(exc), 502)
    return jsonify({"success": True, "data": {**resultado, "id_cliente": id_cliente, "segmento": conta["tipo"]}})


@bp.route("/api/comunicacao/rascunho")
@centralcomm_required_api
def api_rascunho():
    executivo, erro = _resolver_executivo(request.args.get("executivo"))
    if erro:
        return erro
    oferta = request.args.get("oferta")  # ausente: o mais recente; "" ou "sem": sem ficha; número: a ficha
    try:
        if oferta is None:
            alvo = QUALQUER
        elif oferta in ("", "sem"):
            alvo = None
        else:
            alvo = int(oferta)
    except ValueError:
        return _erro("Ficha inválida.")
    try:
        return jsonify({"success": True, "data": carregar_rascunho(executivo["id"], alvo)})
    except MigracaoPendente:
        return jsonify({"success": True, "data": None, "migracao_pendente": True})


@bp.route("/api/comunicacao/rascunho", methods=["POST"])
@centralcomm_required_api
def api_salvar_rascunho():
    data = request.get_json(silent=True) or {}
    executivo, erro = _resolver_executivo(data.get("executivo"))
    if erro:
        return erro
    try:
        oferta = normalizar_oferta(data.get("oferta") or {})
    except ValueError as exc:
        return _erro(str(exc))
    try:
        campanha_id = int(data["id"]) if data.get("id") else None
        id_oferta = int(data["id_oferta"]) if data.get("id_oferta") else None
    except (TypeError, ValueError):
        return _erro("Dados inválidos.")
    try:
        novo_id = salvar_rascunho(executivo["id"], campanha_id, oferta, id_oferta,
                                  str(data.get("cta") or "").strip()[:300], session.get("user_id"))
    except LookupError as exc:
        return _erro(str(exc), 404)
    except MigracaoPendente:
        return _migracao_pendente()
    return jsonify({"success": True, "data": {"id": novo_id}})


@bp.route("/api/comunicacao/rascunho/<int:campanha_id>/contas/<int:id_cliente>", methods=["PUT"])
@centralcomm_required_api
def api_salvar_conta(campanha_id, id_cliente):
    try:
        executivo_id = executivo_do_rascunho(campanha_id)
    except MigracaoPendente:
        return _migracao_pendente()
    if executivo_id is None:
        return _erro("Rascunho não encontrado.", 404)
    executivo, erro = _resolver_executivo(executivo_id)
    if erro:
        return erro
    try:
        dados = normalizar_conta(request.get_json(silent=True) or {})
    except ValueError as exc:
        return _erro(str(exc))
    try:
        if not conta_e_do_executivo(id_cliente, executivo["id"]):
            return _erro("Esta conta não é da carteira do executivo.", 404)
        salvar_conta_rascunho(campanha_id, id_cliente, dados)
    except MigracaoPendente:
        return _migracao_pendente()
    except Exception:  # noqa: BLE001
        logger.exception("crm_v3_comunicacao: falha ao salvar conta %s do rascunho %s", id_cliente, campanha_id)
        _rollback()
        return _erro("Não foi possível salvar agora.", 500)
    return jsonify({"success": True})


@bp.route("/api/comunicacao/validar", methods=["POST"])
@centralcomm_required_api
def api_validar():
    """Valida um texto editado à mão com as mesmas regras da IA (ficha + histórico da conta). Não grava."""
    from . import crm_v3_comunicacao_ia as ia

    data = request.get_json(silent=True) or {}
    executivo, erro = _resolver_executivo(data.get("executivo"))
    if erro:
        return erro
    try:
        id_cliente = int(data.get("id_cliente") or "")
    except (TypeError, ValueError):
        return _erro("Conta inválida.")
    try:
        oferta = normalizar_oferta(data.get("oferta") or {})
    except ValueError as exc:
        return _erro(str(exc))
    try:
        conta = contexto_conta(id_cliente, executivo["id"])
    except Exception:  # noqa: BLE001
        logger.exception("crm_v3_comunicacao: falha ao validar conta %s", id_cliente)
        _rollback()
        return _erro("Não foi possível validar agora.", 500)
    if not conta:
        return _erro("Esta conta não é da carteira do executivo.", 404)
    assunto, corpo = str(data.get("assunto") or ""), str(data.get("corpo") or "")
    cta = str(data.get("cta") or "").strip()[:300]
    avisos = ia.validar(assunto, corpo, fontes_numericas=ia.fontes_numericas(conta, oferta, cta),
                        ficha=ia.texto_ficha(oferta, cta),
                        ancoras=ia.ancoras_da_conta(conta))
    return jsonify({"success": True, "data": {
        "status_ia": "revisar" if avisos else "ok", "avisos": avisos,
        "palavras": ia.contar_palavras(corpo), "paragrafos": len(ia.paragrafos(corpo)),
    }})


# ---------------------------------------------------------------- assinatura do executivo selecionado

_COLUNAS_ASSINATURA = "modelo_assinatura, nome_assinatura, cargo, telefone, linkedin_url"


def _pref_assinatura(executivo_id: int) -> Dict[str, Any]:
    from . import db

    with db.get_db().cursor() as cur:
        cur.execute(f"SELECT {_COLUNAS_ASSINATURA} FROM cadu_lead_preferencias WHERE id_usuario = %s", (executivo_id,))
        return dict(cur.fetchone() or {"modelo_assinatura": "essencial"})


def _resposta_assinatura(executivo: Dict[str, Any], prefs: Dict[str, Any]) -> Dict[str, Any]:
    from . import leads_v3_email as email_mail

    texto, html_ = email_mail.assinatura(prefs, nome_usuario=executivo["nome"], email=executivo["email"])
    return {
        "executivo": executivo,
        "campos": {k: prefs.get(k) or "" for k in ("nome_assinatura", "cargo", "telefone", "linkedin_url")},
        "modelo": prefs.get("modelo_assinatura") or "essencial",
        "modelos": [{"id": k, "rotulo": v["rotulo"]} for k, v in email_mail.MODELOS_ASSINATURA.items()],
        "html": html_,
        "texto": texto,
    }


@bp.route("/api/comunicacao/assinatura", methods=["GET", "PUT"])
@centralcomm_required_api
def api_assinatura():
    from . import leads_v3_email as email_mail
    from . import db

    executivo, erro = _resolver_executivo(request.args.get("executivo"))
    if erro:
        return erro
    if request.method == "GET":
        try:
            return jsonify({"success": True, "data": _resposta_assinatura(executivo, _pref_assinatura(executivo["id"]))})
        except Exception:  # noqa: BLE001
            logger.exception("crm_v3_comunicacao: falha ao ler assinatura %s", executivo["id"])
            _rollback()
            return _erro("Não foi possível ler a assinatura agora.", 500)

    payload = request.get_json(silent=True) or {}
    atual = _pref_assinatura(executivo["id"])
    try:
        campos = email_mail.normalizar_preferencias({**atual, **payload})
    except email_mail.ProspeccaoError as exc:
        return _erro(str(exc))
    try:
        with db.get_db().cursor() as cur:
            cur.execute("""
                INSERT INTO cadu_lead_preferencias (id_usuario, dispositivo, modelo_assinatura, nome_assinatura, cargo, telefone, linkedin_url)
                VALUES (%(id)s, 'nenhum', %(modelo_assinatura)s, %(nome_assinatura)s, %(cargo)s, %(telefone)s, %(linkedin_url)s)
                ON CONFLICT (id_usuario) DO UPDATE SET modelo_assinatura = EXCLUDED.modelo_assinatura,
                    nome_assinatura = EXCLUDED.nome_assinatura, cargo = EXCLUDED.cargo,
                    telefone = EXCLUDED.telefone, linkedin_url = EXCLUDED.linkedin_url, updated_at = now()
            """, {"id": executivo["id"], **campos})
        db.get_db().commit()
    except Exception:  # noqa: BLE001
        logger.exception("crm_v3_comunicacao: falha ao gravar assinatura %s", executivo["id"])
        _rollback()
        return _erro("Não foi possível salvar a assinatura agora.", 500)
    return jsonify({"success": True, "data": _resposta_assinatura(executivo, {**atual, **campos})})


# ---------------------------------------------------------------- envio (fase 4)

def _executivo_completo(executivo_id: int) -> Optional[Dict[str, Any]]:
    return next((e for e in _executivos() if e["id"] == int(executivo_id)), None)


def _dono_campanha(campanha_id: int):
    """id_executivo da campanha em qualquer status (rascunho, preparando, pronta, enviando...). None se não existe."""
    from . import db

    with db.get_db().cursor() as cur:
        cur.execute("SELECT id_executivo FROM crm_v3_campanhas WHERE id = %s", (campanha_id,))
        row = cur.fetchone()
    return row["id_executivo"] if row else None


@bp.route("/api/comunicacao/campanhas/<int:campanha_id>/enviar", methods=["POST"])
@centralcomm_required_api
def api_enviar(campanha_id):
    """Etapa 1: escreve o texto de cada pessoa (IA, em segundo plano). Não envia nada."""
    from . import crm_v3_envio as envio
    from . import db

    dono = _dono_campanha(campanha_id)
    if dono is None:
        return _erro("Campanha não encontrada.", 404)
    executivo, erro = _resolver_executivo(dono)
    if erro:
        return erro
    with db.get_db().cursor() as cur:
        cur.execute("SELECT status FROM crm_v3_campanhas WHERE id = %s", (campanha_id,))
        status = (cur.fetchone() or {}).get("status")
    if status == "preparando":
        # Preparo interrompido (erro ou reinício): retoma sem recriar a fila.
        envio.iniciar_preparo(campanha_id)
        return jsonify({"success": True, "data": {"retomado": True}})
    if status != "rascunho":
        return _erro("Esta campanha já foi preparada ou enviada.", 409)
    try:
        conn = db.get_db()
        with conn.cursor() as cur:
            contagem = envio.enfileirar(cur, campanha_id, executivo, _pref_assinatura(executivo["id"]))
        if contagem["preparando"] == 0:
            conn.rollback()
            return _erro("Nenhuma pessoa para preparar: confira se as mensagens estão prontas e se há pessoas marcadas.")
        conn.commit()
    except LookupError as exc:
        return _erro(str(exc), 404)
    except Exception:  # noqa: BLE001
        logger.exception("crm_v3_comunicacao: falha ao preparar campanha %s", campanha_id)
        _rollback()
        return _erro("Não foi possível preparar os envios agora.", 500)
    envio.iniciar_preparo(campanha_id)
    return jsonify({"success": True, "data": contagem})


@bp.route("/api/comunicacao/campanhas/<int:campanha_id>/confirmar", methods=["POST"])
@centralcomm_required_api
def api_confirmar(campanha_id):
    """Etapa 2: só depois de revisar a lista, o executivo confirma e o envio começa."""
    from . import crm_v3_envio as envio
    from . import db

    dono = _dono_campanha(campanha_id)
    if dono is None:
        return _erro("Campanha não encontrada.", 404)
    executivo, erro = _resolver_executivo(dono)
    if erro:
        return erro
    try:
        with db.get_db().cursor() as cur:
            cur.execute("UPDATE crm_v3_campanhas SET status = 'enviando', atualizado_em = NOW() "
                        "WHERE id = %s AND status = 'pronta' RETURNING id", (campanha_id,))
            ok = cur.fetchone()
        if not ok:
            db.get_db().rollback()
            return _erro("Esta campanha ainda não está pronta para envio.", 409)
        db.get_db().commit()
    except Exception:  # noqa: BLE001
        logger.exception("crm_v3_comunicacao: falha ao confirmar campanha %s", campanha_id)
        _rollback()
        return _erro("Não foi possível confirmar agora.", 500)
    envio.iniciar(campanha_id)
    return jsonify({"success": True})


@bp.route("/api/comunicacao/envios/<int:envio_id>/sair", methods=["POST"])
@centralcomm_required_api
def api_sair(envio_id):
    """A pessoa respondeu 'sair' ao e-mail: registra na lista de não envio e tira da fila."""
    from . import crm_v3_envio as envio
    from . import db

    with db.get_db().cursor() as cur:
        cur.execute("SELECT c.id_executivo FROM crm_v3_campanha_envios e JOIN crm_v3_campanhas c ON c.id = e.id_campanha "
                    "WHERE e.id = %s", (envio_id,))
        row = cur.fetchone()
    if not row:
        return _erro("Envio não encontrado.", 404)
    executivo, erro = _resolver_executivo(row["id_executivo"])
    if erro:
        return erro
    try:
        with db.get_db().cursor() as cur:
            email = envio.sair(cur, envio_id)
        db.get_db().commit()
    except Exception:  # noqa: BLE001
        logger.exception("crm_v3_comunicacao: falha ao registrar saída %s", envio_id)
        _rollback()
        return _erro("Não foi possível registrar agora.", 500)
    return jsonify({"success": True, "data": {"email": email}})


@bp.route("/api/comunicacao/campanhas/<int:campanha_id>/teste", methods=["POST"])
@centralcomm_required_api
def api_teste(campanha_id):
    """Envia uma mensagem pronta só para quem está logado. Não cria fila e não conta no limite."""
    from . import crm_v3_envio as envio
    from . import db

    try:
        executivo_id = executivo_do_rascunho(campanha_id)
    except MigracaoPendente:
        return _migracao_pendente()
    if executivo_id is None:
        return _erro("Campanha não encontrada.", 404)
    executivo, erro = _resolver_executivo(executivo_id)
    if erro:
        return erro
    destino = (session.get("user_email") or "").strip().lower()
    if not destino:
        return _erro("Não encontrei o e-mail de quem está logado.")
    with db.get_db().cursor() as cur:
        cur.execute("SELECT id_cliente, assunto, corpo FROM crm_v3_campanha_contas WHERE id_campanha = %s AND status_ia = 'ok' "
                    "AND COALESCE(TRIM(corpo), '') <> '' ORDER BY id_cliente LIMIT 1", (campanha_id,))
        conta = cur.fetchone()
        cur.execute("SELECT oferta FROM crm_v3_campanhas WHERE id = %s", (campanha_id,))
        oferta = (cur.fetchone() or {}).get("oferta") or {}
    if not conta:
        return _erro("Não há mensagem pronta nesta campanha para testar.")
    from . import crm_v3_comunicacao_ia as ia
    contexto = contexto_conta(conta["id_cliente"], executivo["id"]) or {}
    destaques = ([ia.nome_legivel(contexto.get("nome") or "")] + [ia.nome_legivel(v) for v in contexto.get("vinculados") or []]
                 + [oferta.get("nome") or ""])
    try:
        resultado = envio.enviar_teste(destino, conta["corpo"], conta["assunto"], _pref_assinatura(executivo["id"]),
                                       executivo["nome"], executivo["email"], session.get("user_name") or destino,
                                       destaques=destaques)
    except Exception:  # noqa: BLE001
        logger.exception("crm_v3_comunicacao: falha no teste da campanha %s", campanha_id)
        return _erro("Não foi possível enviar o teste agora.", 502)
    if not resultado.get("success"):
        return _erro("A Brevo não aceitou o teste: " + str(resultado.get("error") or "erro desconhecido"), 502)
    return jsonify({"success": True, "data": {"enviado_para": destino}})


@bp.route("/api/comunicacao/campanhas/<int:campanha_id>/progresso")
@centralcomm_required_api
def api_progresso(campanha_id):
    from . import crm_v3_envio as envio
    from . import db

    executivo_id = _dono_campanha(campanha_id)
    if executivo_id is None:
        return _erro("Campanha não encontrada.", 404)
    executivo, erro = _resolver_executivo(executivo_id)
    if erro:
        return erro
    with db.get_db().cursor() as cur:
        return jsonify({"success": True, "data": envio.progresso(cur, campanha_id)})


@bp.route("/api/comunicacao/campanhas")
@centralcomm_required_api
def api_campanhas():
    """Campanhas do executivo que já saíram do rascunho, com os resultados de cada uma."""
    from . import crm_v3_envio as envio
    from . import db

    executivo, erro = _resolver_executivo(request.args.get("executivo"))
    if erro:
        return erro
    try:
        with db.get_db().cursor() as cur:
            return jsonify({"success": True, "data": envio.listar_campanhas(cur, executivo["id"])})
    except Exception:  # noqa: BLE001
        logger.exception("crm_v3_comunicacao: falha ao listar campanhas do executivo %s", executivo["id"])
        _rollback()
        return _erro("Não foi possível listar as campanhas agora.", 500)


@bp.route("/api/comunicacao/contatos/<int:id_contato>/historico")
@centralcomm_required_api
def api_historico_contato(id_contato):
    """Linha do tempo da pessoa nas campanhas do executivo."""
    from . import crm_v3_envio as envio
    from . import db

    executivo, erro = _resolver_executivo(request.args.get("executivo"))
    if erro:
        return erro
    try:
        with db.get_db().cursor() as cur:
            return jsonify({"success": True, "data": envio.historico_contato(cur, id_contato, executivo["id"])})
    except Exception:  # noqa: BLE001
        logger.exception("crm_v3_comunicacao: falha no histórico do contato %s", id_contato)
        _rollback()
        return _erro("Não foi possível abrir o histórico agora.", 500)


@bp.route("/api/comunicacao/envios/<int:envio_id>/respondeu", methods=["POST"])
@centralcomm_required_api
def api_respondeu(envio_id):
    from . import db

    with db.get_db().cursor() as cur:
        cur.execute("SELECT e.id_campanha, c.id_executivo FROM crm_v3_campanha_envios e "
                    "JOIN crm_v3_campanhas c ON c.id = e.id_campanha WHERE e.id = %s", (envio_id,))
        row = cur.fetchone()
    if not row:
        return _erro("Envio não encontrado.", 404)
    executivo, erro = _resolver_executivo(row["id_executivo"])
    if erro:
        return erro
    try:
        with db.get_db().cursor() as cur:
            cur.execute("UPDATE crm_v3_campanha_envios SET respondeu_em = COALESCE(respondeu_em, NOW()) WHERE id = %s", (envio_id,))
        db.get_db().commit()
    except Exception:  # noqa: BLE001
        logger.exception("crm_v3_comunicacao: falha ao marcar resposta %s", envio_id)
        _rollback()
        return _erro("Não foi possível marcar agora.", 500)
    return jsonify({"success": True})


@bp.route("/descadastro/<token>")
def descadastro(token):
    """Link do rodapé: público (quem recebe não tem login). Grava na lista de não envio."""
    from . import crm_v3_envio as envio
    from . import db
    from flask import Response

    email = envio.email_do_token(token)
    if not email:
        return Response("<p>Link inválido.</p>", status=400, mimetype="text/html; charset=utf-8")
    try:
        with db.get_db().cursor() as cur:
            envio.registrar_descadastro(cur, email, origem="link_descadastro")
        db.get_db().commit()
    except Exception:  # noqa: BLE001
        logger.exception("crm_v3_comunicacao: falha no descadastro")
        _rollback()
        return Response("<p>Não foi possível registrar agora. Tente de novo em instantes.</p>", status=500,
                        mimetype="text/html; charset=utf-8")
    return Response("<p style='font-family:Arial,sans-serif'>Pronto: você não receberá mais estes e-mails.</p>",
                    mimetype="text/html; charset=utf-8")


@bp.route("/api/comunicacao/envios/<int:envio_id>/refazer", methods=["POST"])
@centralcomm_required_api
def api_refazer(envio_id):
    """Pessoa com erro no preparo: volta para 'preparando' e a IA escreve de novo. Só antes do envio."""
    from . import crm_v3_envio as envio
    from . import db

    with db.get_db().cursor() as cur:
        cur.execute("SELECT e.id_campanha, e.status, c.id_executivo, c.status AS campanha FROM crm_v3_campanha_envios e "
                    "JOIN crm_v3_campanhas c ON c.id = e.id_campanha WHERE e.id = %s", (envio_id,))
        row = cur.fetchone()
    if not row:
        return _erro("Envio não encontrado.", 404)
    executivo, erro = _resolver_executivo(row["id_executivo"])
    if erro:
        return erro
    if row["status"] != "erro" or row["campanha"] not in ("pronta", "preparando"):
        return _erro("Só dá para escrever de novo uma mensagem com erro, antes do envio.", 409)
    try:
        with db.get_db().cursor() as cur:
            cur.execute("UPDATE crm_v3_campanha_envios SET status = 'preparando', erro = NULL WHERE id = %s", (envio_id,))
            cur.execute("UPDATE crm_v3_campanhas SET status = 'preparando', atualizado_em = NOW() WHERE id = %s",
                        (row["id_campanha"],))
        db.get_db().commit()
    except Exception:  # noqa: BLE001
        logger.exception("crm_v3_comunicacao: falha ao refazer envio %s", envio_id)
        _rollback()
        return _erro("Não foi possível agora.", 500)
    envio.iniciar_preparo(row["id_campanha"])
    return jsonify({"success": True})
