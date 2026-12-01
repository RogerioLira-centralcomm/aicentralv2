"""CRM v3 — camada de repositório com Postgres.

Fase 3 do plano CRM v3 UX Overhaul. Expõe uma superfície idêntica ao
`CrmTestStore` (em memória) mas resolve tudo em `db.py` / Postgres.

Feature flag `USE_CRM_V3_STORE` (default agora é REAL):
- não setado / "real" / "db" / "0" / "false"  → repositório Postgres.
- "mock" / "memory" / "1" / "true"            → store em memória (fixture).

Fallback automático: se o import do módulo `db` falhar (falta libpq,
ambiente sem banco) ou a primeira chamada básica quebrar, o
`get_store()` volta para o store em memória — evita derrubar a UI em
dev/sandbox e continua servindo o CRM v3.

Escopo desta iteração
---------------------
O repositório implementa (Fase 3.2b completa):
- Clientes (list/get/create/update) via `db.obter_clientes_paginado`,
  `db.obter_cliente_por_id`, `db.criar_cliente`, `db.atualizar_cliente`.
- Contatos via `db.obter_contatos_por_cliente`, `db.criar_contato`,
  `db.atualizar_contato`.
- Agencias vinculadas via `db.listar_agencias_vinculadas_cliente`,
  `db.listar_clientes_vinculados_agencia`, `db.salvar_agencias_vinculadas_cliente`.
- Atividades (leitura + create/update/delete) em `sales_atividades` via
  `db.obter/criar/atualizar/excluir_atividade_cliente`.
- Objetivos (leitura + create/update/delete + conquistar) em
  `sales_objetivos_cliente` via `db.obter/criar/atualizar/conquistar/excluir_objetivo_cliente`.
- Notas (leitura + create; histórico é append-only, sem PATCH/DELETE,
  espelhando o CRM legado) em `sales_historico_cliente` via
  `db.listar_historico_cliente` e `db.criar_historico_cliente`.
- Cotações (leitura + create/update/delete) em `cadu_cotacoes` via
  `db.obter_cotacoes_cliente`, `db.criar_cotacao`, `db.atualizar_cotacao`,
  `db.deletar_cotacao` (soft delete).

`update_nota` e `delete_nota` retornam `(None, None)` / `(False, None)`
propositalmente para preservar o contrato *append-only* do histórico.
"""

from __future__ import annotations

import os
import re
from datetime import date as _date, datetime as _datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple
from .crm_v3_helpers import (
    filtrar_vinculos_colisao_lookup,
    uf_por_capital_operacao,
    texto_sem_markdown,
    titulo_atividade_lista,
)


def _db():
    """Import lazy do módulo db, para não falhar em ambientes sem libpq.

    Se o processo nunca ativar `USE_CRM_V3_STORE=0` o import nunca é executado.
    """
    from . import db as _real_db
    return _real_db


def _rollback_if_failed(reason: str = "") -> None:
    """Faz ROLLBACK na conexão do request quando a transação está morta.

    Contexto crítico (set/2026): `db.get_db()` cria a conexão com
    `autocommit=False`. Toda a request compartilha essa MESMA conexão
    dentro de uma transação implícita. Se qualquer query falha
    (schema divergente, coluna inexistente, deadlock, etc.), o
    Postgres coloca a transação em `aborted` e devolve
    `InFailedSqlTransaction` em TODAS as queries seguintes — até
    que um ROLLBACK explícito seja executado.

    Sem essa recuperação, um único cliente com dados inconsistentes
    derrubava toda a listagem: try/except no repo capturava, mas a
    próxima iteração recebia InFailedSqlTransaction e recaptura, etc.
    O log ficava cheio de InFailedSqlTransaction em cascata.

    Uso: chamar dentro do `except Exception` sempre que uma query do
    módulo `db` falhar em cima de uma transação compartilhada.
    """
    try:
        conn = _db().get_db()
        if conn and not getattr(conn, "closed", True):
            conn.rollback()
    except Exception:
        # Se o rollback falhou, a conexão está perdida — o `close_db`
        # do teardown_request vai limpar e o próximo request começa
        # do zero. Não há muito o que fazer aqui.
        pass


# =============================================================================
# Feature flag
# =============================================================================

# Valores explícitos que forçam MOCK. Note: `1`/`true`/`yes` foram
# removidos propositalmente em set/2026 porque a semântica anterior era
# "ativa o store novo (=mock)" — muita gente ainda tem essas variáveis
# setadas na produção esperando "ligar o banco real". Agora só valores
# obviamente ligados a memória contam.
_MOCK_TOKENS = frozenset({"mock", "memory", "in-memory", "fake", "fixture"})
_REAL_TOKENS = frozenset({"real", "db", "postgres", "postgresql", "prod"})


def _flag_raw() -> str:
    return (
        os.environ.get("USE_CRM_V3_STORE")
        or os.environ.get("CRM_V3_STORE")  # alias mais claro (set/2026)
        or ""
    ).strip().lower()


def use_repository() -> bool:
    """Retorna True se o CRM v3 deve usar o banco real (default)."""
    raw = _flag_raw()
    if raw in _MOCK_TOKENS:
        return False
    return True  # default + qualquer valor não reconhecido → real


# Diagnóstico do último `get_store()` — usado por /api/_debug/store para
# expor no painel qual modo o processo está servindo e por quê.
_LAST_DIAGNOSTIC: Dict[str, Any] = {
    "mode": "unknown",  # "real" | "mock"
    "reason": "not-initialized",
    "flag_env": "",
    "flag_recognized": None,
    "db_error": None,
    "at": None,
}


def store_diagnostic() -> Dict[str, Any]:
    """Retorna dict do último diagnóstico decidido pelo get_store()."""
    return dict(_LAST_DIAGNOSTIC)


# =============================================================================
# Helpers de mapeamento (row → dict compatível com CrmTestStore)
# =============================================================================

_CLASSIFICACOES = ("Prospecção", "Ativo", "Geladeira")


def _safe_float(value: Any, default: float = 0.0) -> float:
    """Converte Decimal/str/int para float sem derrubar o GET do cliente."""
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _map_cliente(row: Dict[str, Any]) -> Dict[str, Any]:
    """Converte um registro de `tbl_cliente` para o formato usado pelo v3 UI."""
    if not row:
        return {}
    is_agencia = bool(row.get("agencia_key")) or (
        str(row.get("agencia_display") or "").strip().lower() in ("sim", "s")
    )
    tipo_display = row.get("tipo_cliente_display") or ""
    tipo_label = "Agência" if is_agencia else "Cliente final"
    classificacao = row.get("classificacao_cliente") or "Prospecção"
    if classificacao not in _CLASSIFICACOES:
        classificacao = "Prospecção"

    nome = row.get("nome_fantasia") or row.get("razao_social") or ""
    # UF de exibição: prefere a sigla oficial do JOIN (tbl_estado.sigla);
    # se ausente, tenta interpretar o campo bruto (`estado`) apenas quando
    # for uma string curta tipo "MG"/"SP".
    sigla_estado = (row.get("estado_sigla") or "").strip().upper()
    if not sigla_estado:
        raw_estado = row.get("estado")
        if isinstance(raw_estado, str) and len(raw_estado.strip()) <= 3:
            sigla_estado = raw_estado.strip().upper()
    endereco = {
        "cep": row.get("cep") or "",
        "uf": sigla_estado,
        # ID numérico do estado — útil para debug/consistência. O drawer
        # continua exibindo/enviando pela sigla; o backend resolve.
        "pk_id_aux_estado": row.get("pk_id_aux_estado") or None,
        "cidade": row.get("cidade") or "",
        "bairro": row.get("bairro") or "",
        "logradouro": row.get("logradouro") or "",
        "numero": row.get("numero") or "",
        "complemento": row.get("complemento") or "",
    }
    uf_capital = uf_por_capital_operacao(endereco["cidade"])
    if uf_capital:
        endereco["uf"] = uf_capital

    vinculos_src = row.get("agencias_vinculadas") or []
    lookup_ids = row.get("_agencia_lookup_ids")
    if lookup_ids is None:
        # tbl_agencia é lookup Sim/Não (ids 1/2 na base). Sem o id
        # explícito do lookup, ainda descartamos colisão clássica
        # quando existe outra agência no N:N.
        lookup_ids = {1, 2}
    vinculos_src = filtrar_vinculos_colisao_lookup(vinculos_src, lookup_ids)
    vinculos = []
    for v in vinculos_src:
        ag_id = v.get("id_agencia_cliente") or v.get("agencia_id") or ""
        # Não usar v["id_cliente"]: na tabela N:N esse campo (quando
        # existe) é o cliente-final, não a agência. Usá-lo como
        # fallback associava a agência errada (ex.: ADALA) em vários
        # clientes sem vínculo real.
        if not ag_id:
            continue
        if "agencia_key" in v or "agencia_display" in v:
            eh_agencia = v.get("agencia_key") is True or str(
                v.get("agencia_display") or ""
            ).strip().lower() in ("sim", "s")
            if not eh_agencia:
                continue
        vinculos.append({
            "agencia_id": str(ag_id),
            "is_principal": v.get("is_principal") is True or v.get("is_principal") == 1,
            "nome": (v.get("nome_fantasia") or v.get("razao_social") or v.get("nome") or "").strip(),
        })
    principal = next((v for v in vinculos if v.get("is_principal")), vinculos[0] if vinculos else None)

    def _fmt_iso(dt):
        return dt.isoformat() if hasattr(dt, "isoformat") else (dt or None)

    return {
        "id": str(row.get("id_cliente")),
        "nome": nome,
        "nome_fantasia": row.get("nome_fantasia") or nome,
        "razao_social": row.get("razao_social") or nome,
        "pessoa": row.get("pessoa") or "J",
        "cnpj": row.get("cnpj") or "",
        "inscricao_estadual": row.get("inscricao_estadual") or "",
        "inscricao_municipal": row.get("inscricao_municipal") or "",
        "tipo_label": tipo_label,
        "perfil": "agencia" if is_agencia else "direto",
        "is_agencia": is_agencia,
        "classificacao_cliente": classificacao,
        "classificacao": classificacao,
        "tipo": tipo_display or "",
        "categoria": tipo_display or "",
        "id_tipo_cliente": row.get("id_tipo_cliente"),
        "cidade": row.get("cidade") or "",
        "uf": endereco["uf"],
        "estado_nome": row.get("estado_nome") or "",
        "endereco": endereco,
        "fee": _safe_float(row.get("fee")),
        "fee_ag": _safe_float(row.get("fee")),
        "bv_percentual": _safe_float(row.get("fee")),
        "margem_cc": _safe_float(row.get("margem_cc")),
        "opera_midia": bool(row.get("opera_midia")),
        "demanda_dados": bool(row.get("demanda_dados")),
        "demanda_programatica_canais": bool(row.get("demanda_programatica_canais")),
        "observacoes_comerciais_adicionais": row.get("observacoes_comerciais_adicionais") or "",
        # Nota livre do executivo (tbl_cliente.nota_executivo_vendas) — pode
        # ser NULL em bases sem a coluna (SELECT já degrada para NULL).
        "nota_executivo": row.get("nota_executivo_vendas") or "",
        # Site do cliente (tbl_cliente.site_url) — usado no CRM v3 para
        # derivar o logo automaticamente via Clearbit. Ausente em bases
        # que ainda não rodaram `add_site_url_to_tbl_cliente.sql`.
        "site_url": row.get("site_url") or "",
        "responsavel": row.get("executivo_nome") or "",
        "responsavel_email": row.get("executivo_email") or "",
        # ID do executivo (vendas_central_comm) — usado por filtros
        # opcionais no frontend (data-executivo-id no <option>).
        "executivo_id": str(row.get("vendas_central_comm")) if row.get("vendas_central_comm") else "",
        "email": row.get("email") or "",
        "telefone": row.get("telefone") or "",
        "categoria_abc": row.get("categoria_abc") or "",
        "data_cadastro": _fmt_iso(row.get("data_cadastro")),
        "data_modificacao": _fmt_iso(row.get("data_modificacao")),
        "status": row.get("status") if row.get("status") is not None else True,
        "agencia_id": (principal["agencia_id"] if principal and not is_agencia else ""),
        # Nome só vem de tbl_cliente_agencia (vínculo real). Nunca de
        # pk_id_tbl_agencia, que é o lookup Sim/Não de "esta ficha é
        # agência" — JOIN por esse id apontava para outro cliente (ADALA).
        "agencia_nome": (principal.get("nome") or "") if principal and not is_agencia else "",
        "agencias_vinculadas": vinculos,
    }


def _slug_status_cotacao(cot: Dict[str, Any]) -> str:
    from .crm_v3_data import COTACAO_STATUS_ALIASES

    raw = str(cot.get("status_descricao") or cot.get("status") or "").strip().casefold()
    if not raw:
        return ""
    return COTACAO_STATUS_ALIASES.get(raw) or raw.replace(" ", "-")


def _aplicar_filhos_agencia(mapped: Dict[str, Any], filhos: List[Dict[str, Any]]) -> None:
    mapped["clientes_finais_ids"] = [str(x["id_cliente"]) for x in filhos]
    mapped["clientes_finais_count"] = len(filhos)
    mapped["clientes_finais"] = [
        {
            "id": str(x["id_cliente"]),
            "nome": x.get("nome_fantasia") or x.get("razao_social"),
            "classificacao_cliente": x.get("classificacao_cliente"),
        }
        for x in filhos
    ]


def _stamp_atividade_badge(mapped: Dict[str, Any]) -> Dict[str, Any]:
    """Preenche badge / proxima_atividade a partir de metrics.

    Textos que o frontend (situacaoHtml) reconhece:
    Sem atividade, Concluída, N dia(s) atrasado, Hoje, Amanhã, Em N dias.
    """
    metrics = mapped.get("metrics") or {}
    proxima = metrics.get("proxima_atividade")
    mapped["proxima_atividade"] = proxima
    if not proxima:
        ultimo = metrics.get("ultimo_contato") or ""
        if ultimo and ultimo != "—":
            mapped["badge"] = "Concluída"
            mapped["badge_type"] = "success"
        else:
            mapped["badge"] = "Sem atividade"
            mapped["badge_type"] = "danger"
        return mapped
    dias = int(proxima.get("dias") or 0)
    if dias < 0:
        d_abs = abs(dias)
        mapped["badge"] = (
            f"{d_abs} dia atrasado" if d_abs == 1 else f"{d_abs} dias atrasado"
        )
        mapped["badge_type"] = "warning"
    elif dias == 0:
        mapped["badge"] = "Hoje"
        mapped["badge_type"] = "success"
    elif dias == 1:
        mapped["badge"] = "Amanhã"
        mapped["badge_type"] = "info"
    else:
        mapped["badge"] = f"Em {dias} dias"
        mapped["badge_type"] = "info"
    return mapped


class CrmV3Repository:
    """Superfície igual ao CrmTestStore, mas conectada ao Postgres."""

    # ---------------- Clientes ------------------------------------------------

    def reset(self) -> None:  # pragma: no cover — não faz sentido em produção
        raise NotImplementedError("reset() só existe no store em memória")

    def _sem_clientes_que_voltaram_para_lead(self, rows):
        """Cliente inativo que voltou para leads (Leads v3) sai da lista; volta quando o lead reconverte."""
        inativos = [r.get("id_cliente") for r in rows if r.get("status") is False and r.get("id_cliente") is not None]
        if not inativos:
            return rows
        try:
            conn = _db().get_db()
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT DISTINCT cliente_origem_id FROM cadu_leads WHERE cliente_origem_id = ANY(%s) AND convertido_cliente_id IS NULL",
                    (inativos,),
                )
                voltaram = {r["cliente_origem_id"] for r in cur.fetchall()}
        except Exception as e:  # noqa: BLE001 — sem a migração do Leads v3, a lista segue completa
            import logging
            logging.getLogger("aicentral.crm_v3").info("filtro de clientes que voltaram para lead indisponível: %s", e)
            _rollback_if_failed("clientes que voltaram para lead")
            return rows
        return [r for r in rows if r.get("id_cliente") not in voltaram]

    def list_clientes(self) -> List[Dict[str, Any]]:
        # per_page alto: a UI já pagina em memória (8 por página) e faz o
        # filtro cliente-side por executivo/tipo/perfil/pill/busca. 1000 é
        # confortável para a base atual; se crescer, movemos a paginação
        # para server-side via query params.
        import time
        t0 = time.perf_counter()
        page = _db().obter_clientes_paginado(page=1, per_page=1000) or {}
        rows = page.get("clientes", []) or []
        rows = self._sem_clientes_que_voltaram_para_lead(rows)
        ids_lote = [r.get("id_cliente") for r in rows if r.get("id_cliente") is not None]
        vinculos_lote = {}
        try:
            vinculos_lote = _db().listar_agencias_vinculadas_lote(ids_lote) or {}
        except Exception as e:  # noqa: BLE001
            import logging
            logging.getLogger("aicentral.crm_v3").info(
                "lote agencias_vinculadas falhou: %s: %s", type(e).__name__, e,
            )
            _rollback_if_failed("agencias_vinculadas lote")
        items = []
        metrics_lote = {}
        try:
            metrics_lote = self._metrics_lote(ids_lote) or {}
        except Exception as e:  # noqa: BLE001
            import logging
            logging.getLogger("aicentral.crm_v3").warning(
                "_metrics_lote falhou: %s: %s", type(e).__name__, e,
            )
            _rollback_if_failed("_metrics_lote")
        for row in rows:
            row = dict(row)
            cid = row.get("id_cliente")
            row["agencias_vinculadas"] = (
                vinculos_lote.get(cid) or vinculos_lote.get(str(cid)) or []
            )
            mapped = _map_cliente(row)
            mapped["metrics"] = metrics_lote.get(str(mapped["id"])) or self._metrics_vazio()
            _stamp_atividade_badge(mapped)
            items.append(mapped)

        # Negócio próprio (PI ou cotação, como cliente ou como agência): a aba Prospecção usa para
        # tirar da lista os clientes finais de agência sem negócio, que aparecem dentro da agência.
        # Sem a informação (consulta falhou), fica None e a tela não esconde ninguém.
        negocio = self._negocio_proprio_lote(ids_lote)
        for mapped in items:
            mapped["tem_negocio"] = None if negocio is None else (mapped["id"] in negocio)

        agencia_ids = [m["id"] for m in items if m.get("is_agencia")]
        filhos_lote = {}
        if agencia_ids:
            try:
                filhos_lote = _db().listar_clientes_vinculados_agencia_lote(agencia_ids) or {}
            except Exception as e:  # noqa: BLE001
                import logging
                logging.getLogger("aicentral.crm_v3").warning(
                    "listar_clientes_vinculados_agencia_lote falhou: %s: %s",
                    type(e).__name__, e,
                )
                _rollback_if_failed("listar_clientes_vinculados_agencia_lote")
        for mapped in items:
            if not mapped.get("is_agencia"):
                continue
            try:
                key = int(mapped["id"])
            except (TypeError, ValueError):
                key = mapped["id"]
            filhos = filhos_lote.get(key) or []
            _aplicar_filhos_agencia(mapped, filhos)

        # Enriquecer com logo canônico do `cliente_web_info` — set/2026.
        # Motivo: na lista de clientes (coluna 1 do CRM v3) queremos
        # mostrar a logo real do site (og:image scrapeado) em vez de
        # só as iniciais. Antes o frontend usava `state.webInfoCache`,
        # mas esse cache só era populado ao selecionar o cliente — na
        # lista sempre aparecia só iniciais.
        #
        # Estratégia: uma única query batch (IN(...)) que traz todos
        # os logos de uma vez, em vez de N chamadas separadas. O
        # `web_logo_url` fica direto no dict do cliente, sem depender
        # do webInfoCache.
        #
        # Silencioso em caso de erro: se `cliente_web_info` não existe
        # (base antiga sem migration) ou a query falha, seguimos sem
        # logo — o frontend cai no Clearbit como sempre.
        try:
            ids_int = []
            for m in items:
                try:
                    ids_int.append(int(m["id"]))
                except (ValueError, TypeError):
                    pass
            if ids_int:
                # Usa a conexão gerenciada pelo Flask (g.db) — NÃO
                # fechamos aqui, quem fecha é `close_db` no teardown.
                conn = _db().get_db()
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT id_cliente, logo_url, favicon_url, dominio "
                        "FROM cliente_web_info "
                        "WHERE id_cliente = ANY(%s) AND status = 'ok'",
                        (ids_int,),
                    )
                    rows = cur.fetchall()
                logos = {}
                for r in rows:
                    if isinstance(r, dict):
                        cid = r.get("id_cliente")
                        logo = r.get("logo_url")
                        dom = r.get("dominio")
                    else:
                        cid, logo, _fav, dom = r[0], r[1], r[2], r[3]
                    if cid is not None:
                        logos[str(cid)] = {"logo_url": logo, "dominio": dom}
                for m in items:
                    info = logos.get(str(m["id"]))
                    if info:
                        if info.get("logo_url"):
                            m["web_logo_url"] = info["logo_url"]
                        # Preenche site_url quando o cadastro estava
                        # vazio mas o scout descobriu o domínio real.
                        if info.get("dominio") and not m.get("site_url"):
                            m["site_url"] = info["dominio"]
        except Exception as e:  # noqa: BLE001
            import logging
            logging.getLogger("aicentral.crm_v3").info(
                "enriquecimento web_logo_url falhou (base sem cliente_web_info?): %s: %s",
                type(e).__name__, e,
            )
            _rollback_if_failed("web_logo_url batch")

        import logging
        logging.getLogger("aicentral.crm_v3").info(
            "list_clientes → %d clientes em %.2fs",
            len(items), time.perf_counter() - t0,
        )
        return items

    def search_clientes(
        self, query: str, limit: int = 20, executivo_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """Busca paginada para consumidores server-side, sem carregar toda a base."""
        term = (query or "").strip()
        if not term:
            return []
        filtros = {"search": term}
        if executivo_id:
            filtros["executivo_id"] = int(executivo_id)
        page = _db().obter_clientes_paginado(
            page=1,
            per_page=max(1, min(int(limit or 20), 20)),
            filtros=filtros,
        ) or {}
        return [_map_cliente(dict(row)) for row in (page.get("clientes") or [])]

    def search_cotacoes(
        self, query: str, limit: int = 20, executivo_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """Busca comercial rasa por número, campanha ou cliente."""
        term = (query or "").strip()
        if not term:
            return []
        conn = _db().get_db()
        match_unaccent = """
                    unaccent(COALESCE(c.numero_cotacao, '')) ILIKE unaccent(%s)
                    OR unaccent(COALESCE(c.nome_campanha, '')) ILIKE unaccent(%s)
                    OR unaccent(COALESCE(cli.nome_fantasia, '')) ILIKE unaccent(%s)
                    OR unaccent(COALESCE(cli.razao_social, '')) ILIKE unaccent(%s)
        """
        match_plain = """
                    COALESCE(c.numero_cotacao, '') ILIKE %s
                    OR COALESCE(c.nome_campanha, '') ILIKE %s
                    OR COALESCE(cli.nome_fantasia, '') ILIKE %s
                    OR COALESCE(cli.razao_social, '') ILIKE %s
        """
        sql_tail = ""
        params: List[Any] = [f"%{term}%"] * 4
        if executivo_id:
            sql_tail += " AND c.responsavel_comercial = %s"
            params.append(int(executivo_id))
        sql_tail += " ORDER BY c.updated_at DESC NULLS LAST, c.created_at DESC LIMIT %s"
        params.append(max(1, min(int(limit or 20), 20)))
        select_sql = """
            SELECT c.*, cli.nome_fantasia AS cliente_nome,
                   cont.nome_completo AS contato_nome,
                   vend.nome_completo AS vendedor_nome,
                   c.status AS status_descricao
              FROM cadu_cotacoes c
              LEFT JOIN tbl_cliente cli ON cli.id_cliente = c.client_id
              LEFT JOIN tbl_contato_cliente cont
                ON cont.id_contato_cliente = c.client_user_id
              LEFT JOIN tbl_contato_cliente vend
                ON vend.id_contato_cliente = c.responsavel_comercial
             WHERE c.deleted_at IS NULL
               AND (
                    {match}
               )
        """
        try:
            with conn.cursor() as cursor:
                cursor.execute(select_sql.format(match=match_unaccent) + sql_tail, params)
                rows = cursor.fetchall() or []
        except Exception:
            conn.rollback()
            with conn.cursor() as cursor:
                cursor.execute(select_sql.format(match=match_plain) + sql_tail, params)
                rows = cursor.fetchall() or []
        return [self._map_cotacao(dict(row)) for row in rows]

    def list_lookups(self) -> Dict[str, Any]:
        """Consolida todos os combos "de dominio" usados pela UI (drawers,
        modais, filtros) em UMA única chamada.

        Motivo (set/2026): o CRM v3 tinha vários `<option>` hardcoded
        (tipo Público/Privado, UF, executivos "Luisa Santana", "João Paulo"
        etc.) que não refletiam a base real. Um endpoint agregado evita
        N+1 chamadas e simplifica o cache no frontend.

        Retorna:
          - tipos_cliente : [{id, label}] via db.obter_tipos_cliente
          - estados       : [{id, sigla, nome}] via db.obter_estados
          - setores       : [{id, nome}] via db.obter_setores
          - cargos        : [{id, nome, setor_id}] via db.obter_cargos
          - executivos    : [{id, nome, email}] via db.obter_vendedores_centralcomm
          - plataformas   : [{id, nome}] via db.obter_plataformas_campanha
          - classificacoes: enum fixo (Prospecção/Ativo/Geladeira)
        """
        db = _db()

        def _safe(fn, default=None):
            try:
                return fn() or default or []
            except Exception:
                return default if default is not None else []

        tipos = [
            {"id": str(r.get("id_tipo_cliente")), "label": r.get("display") or ""}
            for r in _safe(db.obter_tipos_cliente)
            if r.get("id_tipo_cliente") is not None
        ]
        estados = [
            {
                "id": str(r.get("id_estado")),
                "sigla": (r.get("sigla") or "").strip(),
                "nome": r.get("descricao") or "",
            }
            for r in _safe(db.obter_estados)
            if r.get("id_estado") is not None
        ]
        setores = [
            {"id": str(r.get("id_setor")), "nome": r.get("display") or r.get("nome") or ""}
            for r in _safe(db.obter_setores)
            if r.get("id_setor") is not None
        ]
        cargos = [
            {
                "id": str(r.get("id_cargo")),
                "nome": r.get("display") or r.get("nome") or "",
                "setor_id": str(r.get("pk_id_tbl_setor")) if r.get("pk_id_tbl_setor") else "",
            }
            for r in _safe(db.obter_cargos)
            if r.get("id_cargo") is not None
        ]
        executivos = [
            {
                "id": str(r.get("id_contato_cliente")),
                "nome": r.get("nome_completo") or "",
                "email": r.get("email") or "",
                "foto_url": r.get("foto_url") or "",
            }
            for r in _safe(db.obter_vendedores_centralcomm)
            if r.get("id_contato_cliente") is not None
        ]
        plataformas = [
            {"id": str(r.get("id_plataforma_campanha")), "nome": r.get("display") or r.get("nome") or ""}
            for r in _safe(db.obter_plataformas_campanha)
            if r.get("id_plataforma_campanha") is not None
        ]

        return {
            "tipos_cliente": tipos,
            "estados": estados,
            "setores": setores,
            "cargos": cargos,
            "executivos": executivos,
            "plataformas": plataformas,
            "classificacoes": [
                {"id": "Prospecção", "nome": "Prospecção"},
                {"id": "Ativo", "nome": "Ativo"},
                {"id": "Geladeira", "nome": "Geladeira"},
            ],
        }

    def list_agencias(self) -> List[Dict[str, Any]]:
        """Retorna TODAS as agências reais da base (não só as que estão
        na página atual de clientes carregada no frontend).

        Motivo (set/2026): o drawer de editar cliente precisa exibir
        todas as agências disponíveis no dropdown "Vínculos com agência".
        Antes o frontend derivava a lista de `state.clientes` (paginado),
        o que fazia aparecer só 2–3 agências mesmo com a base tendo
        dezenas. Agora usamos `db.obter_clientes_agencias()`, que já é
        a fonte oficial usada pelas telas de agência do CRM legado.

        Retorna os dados mínimos para o gerenciador pesquisável:
          {"id": "<id_cliente>", "nome": "<nome_fantasia_ou_razao>",
           "cnpj": "<documento_quando_disponivel>"}
        """
        rows = _db().obter_clientes_agencias() or []
        out = []
        for r in rows:
            nome = (r.get("nome_fantasia") or r.get("razao_social") or "").strip()
            if not nome:
                continue
            out.append({
                "id": str(r["id_cliente"]),
                "nome": nome,
                "cnpj": str(r.get("cnpj") or "").strip(),
            })
        return out

    def get_cliente(self, cliente_id: str) -> Optional[Dict[str, Any]]:
        row = _db().obter_cliente_por_id(cliente_id)
        if not row:
            return None
        mapped = _map_cliente(row)
        # Área do Cliente: aberta por padrão; a equipe pode bloquear a empresa inteira.
        from .area_cliente.acesso import cliente_bloqueado
        mapped["area_cliente_ativa"] = not cliente_bloqueado(cliente_id)
        uf_capital = uf_por_capital_operacao(mapped.get("cidade"))
        sigla_db = (row.get("estado_sigla") or "").strip().upper()
        if not sigla_db:
            raw_estado = row.get("estado")
            if isinstance(raw_estado, str) and len(raw_estado.strip()) <= 3:
                sigla_db = raw_estado.strip().upper()
        if uf_capital and sigla_db != uf_capital:
            try:
                _db().atualizar_campos_cliente(cliente_id, {"uf": uf_capital})
            except Exception:  # noqa: BLE001 — a tela já mostra a sigla
                pass
            mapped["uf"] = uf_capital
            if isinstance(mapped.get("endereco"), dict):
                mapped["endereco"]["uf"] = uf_capital
        try:
            mapped["metrics"] = self._metrics_for(cliente_id)
        except Exception as e:  # noqa: BLE001
            import logging
            logging.getLogger("aicentral.crm_v3").warning(
                "_metrics_for (detalhe) falhou para cliente %s: %s: %s",
                cliente_id, type(e).__name__, e,
            )
            _rollback_if_failed("_metrics_for")
            mapped["metrics"] = {
                "faturamento": 0.0, "pipeline": 0.0,
                "cotacoes_abertas": 0, "cotacoes_aprovadas": 0,
                "contatos_total": 0, "tarefas_abertas": 0,
                "ultimo_contato": "—",
            }
        _stamp_atividade_badge(mapped)
        if mapped["is_agencia"]:
            try:
                filhos = _db().listar_clientes_vinculados_agencia(cliente_id) or []
                _aplicar_filhos_agencia(mapped, filhos)
            except Exception as e:  # noqa: BLE001
                import logging
                logging.getLogger("aicentral.crm_v3").warning(
                    "listar_clientes_vinculados_agencia (detalhe) falhou para %s: %s: %s",
                    cliente_id, type(e).__name__, e,
                )
                _rollback_if_failed("listar_clientes_vinculados_agencia")
                _aplicar_filhos_agencia(mapped, [])
        return mapped

    def create_cliente(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Cria cliente real via `db.criar_cliente`.

        Não expõe TODOS os campos ainda (BV/margem/opera_midia ficam para
        Fase 3.2b via db.atualizar_cliente separado).
        """
        razao = str(data.get("razao_social") or data.get("nome") or "").strip()
        nome_fantasia = str(data.get("nome") or data.get("nome_fantasia") or razao).strip()
        if not razao:
            raise ValueError("razao_social é obrigatório")

        id_tipo_cliente = data.get("id_tipo_cliente") or None
        try:
            id_tipo_cliente_int = int(id_tipo_cliente) if id_tipo_cliente else None
        except (TypeError, ValueError):
            id_tipo_cliente_int = None

        new_id = _db().criar_cliente(
            razao_social=razao,
            nome_fantasia=nome_fantasia,
            id_tipo_cliente=id_tipo_cliente_int or 1,
            pessoa=data.get("pessoa") or "J",
            cnpj=data.get("cnpj") or None,
            inscricao_municipal=data.get("inscricao_municipal") or None,
            inscricao_estadual=data.get("inscricao_estadual") or None,
        )
        # Vínculos com agências (N:N)
        vinculos = data.get("agencias_vinculadas") or []
        agencia_ids = [v.get("agencia_id") for v in vinculos if v.get("agencia_id")]
        principal = next((v.get("agencia_id") for v in vinculos if v.get("is_principal")), None)
        if agencia_ids:
            _db().salvar_agencias_vinculadas_cliente(new_id, agencia_ids, principal)
        return self.get_cliente(new_id) or {}

    def update_cliente(self, cliente_id: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """PATCH parcial no cliente.

        Aceita qualquer subconjunto dos campos suportados pelo edit-in-place
        (ver `_CLIENTE_INLINE_EDITABLE` em `db.py`), incluindo o
        alias `nome` → `nome_fantasia`. Só chama `db.atualizar_campos_cliente`
        quando há campos válidos; assim, um PATCH que envia só
        `agencias_vinculadas` (sem tocar em outros campos) atualiza
        apenas os vínculos, sem gerar UPDATE ruidoso em tbl_cliente.
        """
        atual = _db().obter_cliente_por_id(cliente_id)
        if not atual:
            return None
        # Campos individuais → PATCH parcial (whitelist em db.py).
        try:
            _db().atualizar_campos_cliente(cliente_id, data)
        except Exception:
            # Se a assinatura antiga estiver em uso (raro), tenta o fallback
            # completo com merge — preserva estabilidade em bases legadas.
            _db().atualizar_cliente(
                id_cliente=cliente_id,
                razao_social=data.get("razao_social") or atual.get("razao_social"),
                nome_fantasia=data.get("nome") or data.get("nome_fantasia") or atual.get("nome_fantasia"),
                id_tipo_cliente=data.get("id_tipo_cliente") or atual.get("id_tipo_cliente"),
                pessoa=data.get("pessoa") or atual.get("pessoa") or "J",
                cnpj=data.get("cnpj") if "cnpj" in data else atual.get("cnpj"),
                inscricao_municipal=data.get("inscricao_municipal") if "inscricao_municipal" in data else atual.get("inscricao_municipal"),
                inscricao_estadual=data.get("inscricao_estadual") if "inscricao_estadual" in data else atual.get("inscricao_estadual"),
            )
        # Reconciliar vínculos, se enviados
        if "agencias_vinculadas" in data:
            vinculos = data.get("agencias_vinculadas") or []
            agencia_ids = [v.get("agencia_id") for v in vinculos if v.get("agencia_id")]
            principal = next((v.get("agencia_id") for v in vinculos if v.get("is_principal")), None)
            _db().salvar_agencias_vinculadas_cliente(cliente_id, agencia_ids, principal)
        return self.get_cliente(cliente_id)

    def set_agencia_cliente_vinculo(
        self, agencia_id: str, cliente_id: str, ativo: bool
    ) -> Dict[str, Any]:
        """Adiciona ou remove um cliente final da carteira de uma agência.

        A gravação continua sendo feita pelo replace transacional existente,
        mas a operação preserva as outras agências do cliente. Se a agência
        principal for removida, o primeiro vínculo restante assume esse papel.
        """
        agencia = self.get_cliente(agencia_id)
        if not agencia:
            raise ValueError("Agência não encontrada")
        if not agencia.get("is_agencia"):
            raise ValueError("A empresa informada não possui perfil de agência")

        cliente = self.get_cliente(cliente_id)
        if not cliente:
            raise ValueError("Cliente não encontrado")
        if cliente.get("is_agencia"):
            raise ValueError("Uma agência não pode ser adicionada como cliente final")
        if str(agencia_id) == str(cliente_id):
            raise ValueError("A agência não pode ser vinculada a si mesma")

        vinculos = []
        for item in cliente.get("agencias_vinculadas") or []:
            aid = item.get("agencia_id") or item.get("id_agencia_cliente")
            if not aid:
                continue
            vinculos.append({
                "agencia_id": str(aid),
                "is_principal": bool(item.get("is_principal")),
            })

        existe = any(str(v["agencia_id"]) == str(agencia_id) for v in vinculos)
        if ativo and not existe:
            vinculos.append({
                "agencia_id": str(agencia_id),
                "is_principal": not vinculos,
            })
        elif not ativo and existe:
            vinculos = [
                v for v in vinculos
                if str(v["agencia_id"]) != str(agencia_id)
            ]

        if vinculos and not any(v["is_principal"] for v in vinculos):
            vinculos[0]["is_principal"] = True

        atualizado = self.update_cliente(
            cliente_id, {"agencias_vinculadas": vinculos}
        )
        if not atualizado:
            raise ValueError("Cliente não encontrado")

        agencia_atualizada = self.get_cliente(agencia_id) or agencia
        return {
            "agencia": agencia_atualizada,
            "cliente": atualizado,
            "clientes": agencia_atualizada.get("clientes_finais") or [],
        }

    # ---------------- Contatos ------------------------------------------------

    def list_contatos(self, cliente_id: str) -> Optional[List[Dict[str, Any]]]:
        cliente = _db().obter_cliente_por_id(cliente_id)
        if not cliente:
            return None
        rows = _db().obter_contatos_por_cliente(cliente_id) or []
        contatos = [self._map_contato(r) for r in rows]
        # Área do Cliente: aberta por padrão; bloqueio por contato ou da empresa (tolera banco sem migração).
        from .area_cliente.acesso import cliente_bloqueado, flags_por_cliente, liberacoes_por_cliente
        flags = flags_por_cliente(cliente_id)
        empresa_bloqueada = cliente_bloqueado(cliente_id)
        liberacoes = liberacoes_por_cliente(cliente_id)
        for contato in contatos:
            contato["area_cliente_acesso"] = bool(flags.get(contato["id"], True))
            contato["area_cliente_empresa_bloqueada"] = empresa_bloqueada
            contato["area_cliente_liberacao"] = liberacoes.get(contato["id"])
        return contatos

    def get_contato(self, contato_id: str) -> Optional[Dict[str, Any]]:
        return self._map_contato(_db().obter_contato_por_id(contato_id))

    def search_contatos(
        self, query: str, limit: int = 8, executivo_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        query = str(query or "").strip()
        if len(query) < 2:
            return []
        conn = _db().get_db()
        params: List[Any] = [f"%{query}%", f"%{query}%", f"%{query}%", f"%{query}%"]
        owner_clause = ""
        if executivo_id is not None:
            owner_clause = "AND cli.vendas_central_comm = %s"
            params.append(executivo_id)
        params.append(max(1, min(int(limit or 8), 20)))
        with conn.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT contato.*, cli.nome_fantasia AS cliente_nome
                  FROM tbl_contato_cliente contato
                  JOIN tbl_cliente cli
                    ON cli.id_cliente = contato.pk_id_tbl_cliente
                 WHERE (
                       COALESCE(contato.nome_completo, '') ILIKE %s
                    OR COALESCE(contato.email, '') ILIKE %s
                    OR COALESCE(contato.telefone, '') ILIKE %s
                    OR COALESCE(contato.telefone_secundario, '') ILIKE %s
                 )
                   {owner_clause}
                 ORDER BY contato.nome_completo
                 LIMIT %s
                """,
                tuple(params),
            )
            return [self._map_contato(row) for row in cursor.fetchall()]

    def create_contato(self, cliente_id: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        cliente = _db().obter_cliente_por_id(cliente_id)
        if not cliente:
            return None
        new_id = _db().criar_contato(
            nome_completo=data.get("nome") or "",
            email=data.get("email") or "",
            senha=data.get("senha"),
            pk_id_tbl_cliente=cliente_id,
            telefone=data.get("telefone"),
            id_centralx=data.get("id_centralx"),
            status=True,
            telefone_secundario=data.get("telefone_secundario"),
        )
        row = _db().obter_contato_por_id(new_id)
        return self._map_contato(row) if row else None

    def update_contato(self, contato_id: str, data: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        row = _db().obter_contato_por_id(contato_id)
        if not row:
            return None, None
        _db().atualizar_contato(
            contato_id=contato_id,
            nome_completo=data.get("nome") or row.get("nome_completo"),
            email=data.get("email") or row.get("email"),
            telefone=data.get("telefone") if "telefone" in data else row.get("telefone"),
            pk_id_tbl_cliente=row.get("pk_id_tbl_cliente"),
            telefone_secundario=data.get("telefone_secundario") if "telefone_secundario" in data else row.get("telefone_secundario"),
        )
        updated = _db().obter_contato_por_id(contato_id)
        return self._map_contato(updated), str(updated.get("pk_id_tbl_cliente")) if updated else None

    def _map_contato(self, row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if not row:
            return None
        nome = row.get("nome_completo") or ""
        parts = nome.split()
        avatar = (parts[0][:1] + (parts[1][:1] if len(parts) > 1 else "")).upper() if parts else "?"
        access_enabled = bool(row.get("cadu_access_enabled"))
        cadu_tokens_used = max(0, int(row.get("cadu_tokens_used") or 0))
        if not access_enabled:
            cadu_usage_level = "sem_acesso"
        elif cadu_tokens_used == 0:
            cadu_usage_level = "nunca_usou"
        elif cadu_tokens_used < 10_000:
            cadu_usage_level = "pouco_uso"
        else:
            cadu_usage_level = "muito_uso"
        return {
            "id": str(row.get("id_contato_cliente") or row.get("id")),
            "cliente_id": str(row.get("pk_id_tbl_cliente") or row.get("cliente_id") or ""),
            "cliente_nome": row.get("cliente_nome") or "",
            "nome": nome,
            "email": row.get("email") or "",
            "telefone": row.get("telefone") or "",
            "telefone_secundario": row.get("telefone_secundario") or "",
            "cargo": row.get("cargo") or "",
            "setor": row.get("setor") or "",
            "status": "Ativo" if row.get("status") else "Inativo",
            "principal": bool(row.get("principal")),
            "avatar": avatar,
            "cadu_access_enabled": access_enabled,
            "cadu_usage_level": cadu_usage_level,
            "cadu_tokens_used": cadu_tokens_used,
            "cadu_last_access": row.get("ultimo_acesso"),
        }

    # ---------------- Atividades / Objetivos / Notas / Cotações --------------
    # Fase 3.2b: leitura + writes reais em `sales_atividades`,
    # `sales_objetivos_cliente`, `sales_historico_cliente` e `cadu_cotacoes`.
    # Toda validação de campos obrigatórios acontece aqui (o mesmo contrato do
    # CrmTestStore) para preservar as respostas 400 esperadas pelo frontend.

    # -- utilitários privados -------------------------------------------------

    def _current_executivo_id(self) -> Optional[int]:
        """Retorna o `user_id` da sessão Flask (o executivo autor).

        Falha silenciosa fora de contexto de request (scripts/tests).
        """
        try:
            from flask import session  # import local para evitar side-effects
            uid = session.get("user_id")
            return int(uid) if uid else None
        except Exception:
            return None

    def _iso_date(self, value: Any) -> str:
        """Converte date/datetime/string para 'YYYY-MM-DD'. Falha silenciosa → ''."""
        if not value:
            return ""
        if hasattr(value, "isoformat"):
            try:
                return value.isoformat()[:10]
            except Exception:
                return str(value)[:10]
        s = str(value).strip()
        # Aceita 'YYYY-MM-DD' e 'DD/MM/YYYY'
        if re.match(r"^\d{4}-\d{2}-\d{2}", s):
            return s[:10]
        m = re.match(r"^(\d{2})/(\d{2})/(\d{4})", s)
        if m:
            return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
        return s

    def _validate_iso_date(self, value: Any, field: str = "data") -> Optional[str]:
        """Valida e normaliza data ISO. Retorna None quando vazio; ValueError se inválido."""
        if value in (None, ""):
            return None
        iso = self._iso_date(value)
        try:
            _datetime.strptime(iso, "%Y-%m-%d")
        except Exception:
            raise ValueError(f"{field} inválida (use YYYY-MM-DD)")
        return iso

    @staticmethod
    def _initials(name: str) -> str:
        parts = [p for p in str(name or "").split() if p]
        if not parts:
            return "?"
        return (parts[0][:1] + (parts[1][:1] if len(parts) > 1 else "")).upper()

    @staticmethod
    def _brl(v: float) -> str:
        return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    def _metrics_vazio(self) -> Dict[str, Any]:
        return {
            "contatos": 0,
            "contatos_total": 0,
            "oportunidades": 0,
            "faturamento": self._brl(0.0),
            "valor_pis": self._brl(0.0),
            "pipeline": 0.0,
            "cotacoes_abertas": 0,
            "cotacoes_aprovadas": 0,
            "tarefas_abertas": 0,
            "ultimo_contato": "—",
            "proxima_atividade": None,
        }

    def _resumo_atividades(self, atividades: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Badge / último contato / tarefas a partir de um lote de atividades."""
        tarefas_abertas = sum(
            1 for a in atividades
            if str(a.get("status") or "").casefold() != "concluida"
        )
        ultimo_contato = "—"
        proxima_atividade = None
        concluidas = sorted(
            [
                a for a in atividades
                if str(a.get("status") or "").casefold() == "concluida"
                and a.get("data_atividade")
            ],
            key=lambda a: a.get("data_atividade"),
            reverse=True,
        )
        if concluidas:
            iso = self._iso_date(concluidas[0].get("data_atividade"))
            if iso:
                try:
                    d = _datetime.strptime(iso, "%Y-%m-%d").date()
                    diff = (_date.today() - d).days
                    ultimo_contato = (
                        "Hoje" if diff == 0 else
                        "Ontem" if diff == 1 else
                        f"{diff}d atrás"
                    )
                except Exception:
                    ultimo_contato = iso

        hoje = _date.today()
        atrasadas: List[Dict[str, Any]] = []
        hoje_list: List[Dict[str, Any]] = []
        futuras: List[Dict[str, Any]] = []
        for a in atividades:
            if str(a.get("status") or "").casefold() == "concluida":
                continue
            dt_alvo = a.get("data_prazo") or a.get("data_atividade")
            iso = self._iso_date(dt_alvo)
            if not iso:
                continue
            try:
                d = _datetime.strptime(iso, "%Y-%m-%d").date()
            except Exception:
                continue
            diff = (d - hoje).days
            reg = {
                "id": a.get("id"),
                "data": iso,
                "titulo": (a.get("titulo") or a.get("descricao") or "").strip()[:120],
                "dias": diff,
            }
            if diff < 0:
                atrasadas.append(reg)
            elif diff == 0:
                hoje_list.append(reg)
            else:
                futuras.append(reg)
        if atrasadas:
            proxima_atividade = min(atrasadas, key=lambda r: r["dias"])
        elif hoje_list:
            proxima_atividade = hoje_list[0]
        elif futuras:
            proxima_atividade = min(futuras, key=lambda r: r["dias"])
        return {
            "tarefas_abertas": tarefas_abertas,
            "ultimo_contato": ultimo_contato,
            "proxima_atividade": proxima_atividade,
        }

    def _negocio_proprio_lote(self, cliente_ids: Iterable[Any]) -> Optional[set]:
        """Ids (str) dos clientes com algum PI ou cotação, como cliente ou como agência. None se falhar."""
        ids = []
        for cid in cliente_ids or []:
            try:
                ids.append(int(cid))
            except (TypeError, ValueError):
                pass
        if not ids:
            return set()
        try:
            conn = _db().get_db()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id_cliente AS id FROM cadu_pi WHERE id_cliente = ANY(%s)
                    UNION SELECT id_agencia FROM cadu_pi WHERE id_agencia = ANY(%s)
                    UNION SELECT client_id FROM cadu_cotacoes WHERE client_id = ANY(%s) AND deleted_at IS NULL
                    UNION SELECT agencia_id FROM cadu_cotacoes WHERE agencia_id = ANY(%s) AND deleted_at IS NULL
                    """,
                    (ids, ids, ids, ids),
                )
                return {str(r["id"] if isinstance(r, dict) else r[0]) for r in cur.fetchall()}
        except Exception as e:  # noqa: BLE001
            import logging
            logging.getLogger("aicentral.crm_v3").warning("negócio próprio em lote falhou: %s: %s", type(e).__name__, e)
            _rollback_if_failed("_negocio_proprio_lote")
            return None

    def _metrics_lote(self, cliente_ids: Iterable[Any]) -> Dict[str, Dict[str, Any]]:
        """Métricas da lista em poucas queries (não 1 round-trip por card)."""
        import logging

        ids = []
        for x in cliente_ids or []:
            try:
                ids.append(int(x))
            except (TypeError, ValueError):
                pass
        if not ids:
            return {}

        try:
            cotacoes_por = _db().obter_cotacoes_resumo_lote(ids) or {}
        except Exception as e:  # noqa: BLE001
            _rollback_if_failed("obter_cotacoes_resumo_lote")
            logging.getLogger("aicentral.crm_v3").warning(
                "obter_cotacoes_resumo_lote falhou: %s: %s", type(e).__name__, e,
            )
            cotacoes_por = {}
        try:
            contatos_por = _db().contar_contatos_lote(ids) or {}
        except Exception as e:  # noqa: BLE001
            _rollback_if_failed("contar_contatos_lote")
            logging.getLogger("aicentral.crm_v3").warning(
                "contar_contatos_lote falhou: %s: %s", type(e).__name__, e,
            )
            contatos_por = {}
        try:
            atividades_por = _db().obter_atividades_resumo_lote(ids) or {}
        except Exception as e:  # noqa: BLE001
            _rollback_if_failed("obter_atividades_resumo_lote")
            logging.getLogger("aicentral.crm_v3").warning(
                "obter_atividades_resumo_lote falhou: %s: %s", type(e).__name__, e,
            )
            atividades_por = {}

        status_abertas = {
            "rascunho", "enviada", "em-acompanhamento", "proximo-de-aprovar"
        }
        out: Dict[str, Dict[str, Any]] = {}
        for cid in ids:
            cotacoes = cotacoes_por.get(cid) or []
            from .cotacao_plano import metricas_por_plano

            def _aberta(item):
                return _slug_status_cotacao(item) in status_abertas

            def _aprovada(item):
                return _slug_status_cotacao(item) == "aprovada"

            resumo = metricas_por_plano(
                cotacoes,
                aberta_fn=_aberta,
                aprovada_fn=_aprovada,
            )
            n_contatos = int(contatos_por.get(cid) or 0)
            atv = self._resumo_atividades(atividades_por.get(cid) or [])
            out[str(cid)] = {
                "contatos": n_contatos,
                "contatos_total": n_contatos,
                "oportunidades": resumo["oportunidades"],
                "faturamento": self._brl(resumo["faturamento"]),
                "valor_pis": self._brl(resumo["pipeline"]),
                "pipeline": resumo["pipeline"],
                "cotacoes_abertas": resumo["oportunidades"],
                "cotacoes_aprovadas": resumo["aprovadas"],
                "tarefas_abertas": atv["tarefas_abertas"],
                "ultimo_contato": atv["ultimo_contato"],
                "proxima_atividade": atv["proxima_atividade"],
            }
        return out

    def _metrics_for(self, cliente_id: str) -> Dict[str, Any]:
        """Métricas resumidas do cliente para o header do CRM v3.

        Não é a fonte da verdade final — o frontend recomputa a partir das
        listas carregadas (contatos, atividades, cotações) via
        `computeMetricas`. Este método é o fallback para renderização
        inicial e para casos em que a UI ainda não puxou relacionamentos.

        Cotações entram pela mesma regra da lista: `client_id` (e
        `agencia_id`) das empresas vinculadas N:N, não por contato.
        """
        lote = self._metrics_lote([cliente_id])
        try:
            return lote.get(str(int(cliente_id))) or self._metrics_vazio()
        except (TypeError, ValueError):
            return lote.get(str(cliente_id)) or self._metrics_vazio()

    # ---------------- Atividades (sales_atividades) --------------------------

    def _map_atividade(self, row: Dict[str, Any]) -> Dict[str, Any]:
        """Converte um registro de `sales_atividades` para o shape do v3 UI.

        - `data_atividade` → `data` (ISO YYYY-MM-DD).
        - `descricao` mantém o texto; `titulo` cai de volta para `descricao`
          quando ausente (colunas novas podem estar vazias em bases antigas).
        - `responsavel_nome` vira `responsavel` (apenas exibição). O
          `executivo_id` continua disponível para lógica futura.
        """
        if not row:
            return {}
        data_iso = self._iso_date(row.get("data_atividade"))
        titulo = titulo_atividade_lista(row.get("titulo"), row.get("descricao"))
        descricao = texto_sem_markdown(row.get("descricao") or "")
        # hora_atividade é opcional (coluna nova em set/2026). Retorna
        # string vazia quando a base não tem a coluna ou o registro
        # ficou sem hora — a UI só exibe hora quando não-vazia.
        hora_raw = row.get("hora_atividade")
        hora_str = ""
        if hora_raw is not None:
            try:
                # `psycopg` devolve `datetime.time`; `strftime` mantém
                # somente HH:MM (o input `type=time` do drawer é HH:MM).
                hora_str = hora_raw.strftime("%H:%M") if hasattr(hora_raw, "strftime") else str(hora_raw)[:5]
            except Exception:
                hora_str = str(hora_raw)[:5]
        return {
            "id": str(row.get("id")),
            "titulo": titulo,
            "descricao": descricao,
            "data": data_iso,
            "data_label": "",  # UI computa o rótulo (Hoje/Amanhã/etc.)
            "hora": hora_str,
            "prioridade": "Média",  # tabela não persiste prioridade
            "status": row.get("status") or "pendente",
            "tipo": row.get("tipo") or "atividade",
            "responsavel": row.get("responsavel_nome") or "",
            "responsavel_iniciais": self._initials(row.get("responsavel_nome") or ""),
            "responsavel_foto_url": (row.get("responsavel_foto_url") or "").strip(),
            "executivo_id": (
                str(row.get("executivo_id")) if row.get("executivo_id") is not None else ""
            ),
            "contato_id": (
                str(row.get("contato_id")) if row.get("contato_id") is not None else ""
            ),
            "contato_nome": row.get("contato_nome") or "",
            "cotacao_id": (
                str(row.get("cotacao_id")) if row.get("cotacao_id") is not None else ""
            ),
            "data_prazo": self._iso_date(row.get("data_prazo")) or "",
            "created_at": self._iso_date(row.get("created_at")) or "",
            "cliente_id": (
                str(row.get("cliente_id")) if row.get("cliente_id") is not None else ""
            ),
            "cliente_nome": row.get("cliente_nome") or "",
        }

    def list_atividades(self, cliente_id: str) -> Optional[List[Dict[str, Any]]]:
        cliente = _db().obter_cliente_por_id(cliente_id)
        if not cliente:
            return None
        try:
            rows = _db().obter_atividades_cliente(cliente_id) or []
        except Exception:
            return []
        mapped = [self._map_atividade(r) for r in rows]
        nome = cliente.get("nome_fantasia") or cliente.get("nome") or ""
        for item in mapped:
            item.setdefault("cliente_id", str(cliente_id))
            item.setdefault("cliente_nome", nome)
        return mapped

    def list_atividades_responsavel(self, executivo_id=None, cliente_id=None):
        try:
            rows = _db().obter_atividades_responsavel(
                executivo_id=executivo_id, cliente_id=cliente_id, abertas=True
            ) or []
        except Exception:
            return []
        return [self._map_atividade(r) for r in rows]

    def get_atividade(self, atividade_id: str) -> Optional[Dict[str, Any]]:
        row = _db().obter_atividade_cliente_por_id(atividade_id)
        return self._map_atividade(row) if row else None

    def get_google_connection(self, user_id, include_token=False):
        return _db().obter_conexao_google_usuario(user_id, incluir_token=include_token)

    def save_activity_meeting(self, activity_id, user_id, starts_at, ends_at,
                              timezone, attendees):
        _db().salvar_reuniao_atividade(
            activity_id, user_id, starts_at, ends_at, timezone, attendees
        )
        return self.get_activity_meeting(activity_id)

    def get_activity_meeting(self, activity_id):
        meeting = _db().obter_reuniao_atividade(activity_id)
        if not meeting:
            return None
        return self._map_meeting(meeting)

    def update_activity_meeting_sync(self, activity_id, status, event_id=None,
                                     meet_url=None, error=None):
        _db().atualizar_sync_reuniao(
            activity_id, status, event_id=event_id, meet_url=meet_url, error=error
        )
        return self.get_activity_meeting(activity_id)

    @staticmethod
    def _map_meeting(meeting):
        item = dict(meeting)
        for field in ("starts_at", "ends_at", "last_synced_at"):
            value = item.get(field)
            item[field] = value.isoformat() if hasattr(value, "isoformat") else value
        item["activity_id"] = str(item.get("activity_id"))
        item["user_id"] = str(item.get("user_id"))
        item["attendees"] = [dict(attendee) for attendee in item.get("attendees") or []]
        return item

    def create_atividade(self, cliente_id: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        cliente = _db().obter_cliente_por_id(cliente_id)
        if not cliente:
            return None
        titulo = texto_sem_markdown(data.get("titulo") or "").strip()
        descricao = texto_sem_markdown(data.get("descricao") or "").strip() or titulo
        if not descricao:
            raise ValueError("Título é obrigatório")
        data_iso = self._validate_iso_date(data.get("data"), "data")
        if not data_iso:
            # Fallback: hoje se o UI não enviar (composer inline pode omitir)
            data_iso = _date.today().isoformat()
        tipo = (data.get("tipo") or "atividade").strip() or "atividade"
        contato_raw = data.get("contato_id")
        contato_id = None
        if contato_raw not in (None, "", 0, "0"):
            try:
                contato_id = int(contato_raw)
            except (TypeError, ValueError):
                contato_id = None
        # Hora é opcional. Aceita "HH:MM" ou "HH:MM:SS". Vazio → None.
        hora_raw = (data.get("hora") or "").strip()
        hora_val = hora_raw or None
        status = (data.get("status") or "pendente").strip()
        if status not in ("pendente", "em_andamento", "concluida"):
            raise ValueError("status inválido")
        executivo_id = self._current_executivo_id()
        executivo_raw = data.get("executivo_id")
        if executivo_raw not in (None, "", 0, "0"):
            try:
                executivo_id = int(executivo_raw)
            except (TypeError, ValueError):
                raise ValueError("responsável inválido")
        row = _db().criar_atividade_cliente(
            cliente_id=cliente_id,
            executivo_id=executivo_id,
            descricao=descricao,
            data_atividade=data_iso,
            contato_id=contato_id,
            tipo=tipo,
            titulo=titulo or None,
            data_prazo=self._validate_iso_date(data.get("data_prazo"), "data_prazo"),
            hora_atividade=hora_val,
            status=status,
        )
        if not row:
            return None
        detail = _db().obter_atividade_cliente_por_id(row["id"])
        return self._map_atividade(detail) if detail else None

    def update_atividade(self, atividade_id: str, data: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        # Mapeamento shape v3 → colunas do banco:
        payload: Dict[str, Any] = {}
        if "titulo" in data:
            titulo = texto_sem_markdown(data.get("titulo") or "").strip()
            payload["titulo"] = titulo or None
            # Quando o UI edita só o título, mantemos `descricao` sincronizada
            # (base legada usa descricao como texto principal).
            if titulo and "descricao" not in data:
                payload["descricao"] = titulo
        if "descricao" in data:
            payload["descricao"] = texto_sem_markdown(data.get("descricao") or "").strip()
        if "data" in data:
            payload["data_atividade"] = self._validate_iso_date(data.get("data"), "data")
        if "data_prazo" in data:
            payload["data_prazo"] = self._validate_iso_date(data.get("data_prazo"), "data_prazo")
        if "tipo" in data:
            payload["tipo"] = (data.get("tipo") or "atividade").strip() or "atividade"
        if "status" in data:
            status = (data.get("status") or "").strip()
            if status not in ("pendente", "em_andamento", "concluida"):
                raise ValueError("status inválido")
            payload["status"] = status
        if "executivo_id" in data:
            executivo_raw = data.get("executivo_id")
            if executivo_raw in (None, "", 0, "0"):
                payload["executivo_id"] = None
            else:
                try:
                    payload["executivo_id"] = int(executivo_raw)
                except (TypeError, ValueError):
                    raise ValueError("responsável inválido")
        if "contato_id" in data:
            payload["contato_id"] = data.get("contato_id")
        if "hora" in data:
            # Vazio → None (limpa a hora). Backend só persiste se a coluna
            # hora_atividade existir; caso contrário ignora silenciosamente.
            hora_raw = (data.get("hora") or "").strip()
            payload["hora_atividade"] = hora_raw or None
        if not payload:
            return None, None
        try:
            row = _db().atualizar_atividade_cliente(atividade_id, payload)
        except ValueError as e:
            raise
        if not row:
            return None, None
        detail = _db().obter_atividade_cliente_por_id(atividade_id)
        if not detail:
            return None, None
        return self._map_atividade(detail), str(detail.get("cliente_id"))

    def delete_atividade(self, atividade_id: str) -> Tuple[bool, Optional[str]]:
        # Precisamos do cliente_id antes do DELETE para o response payload.
        detail = _db().obter_atividade_cliente_por_id(atividade_id)
        if not detail:
            return False, None
        cliente_id = str(detail.get("cliente_id")) if detail.get("cliente_id") else None
        row = _db().excluir_atividade_cliente(atividade_id)
        return (row is not None), cliente_id

    # ---------------- Objetivos (sales_objetivos_cliente) --------------------

    def _map_objetivo(self, row: Dict[str, Any]) -> Dict[str, Any]:
        """DB → shape v3. Mapeia `conquistado` → `concluido`, `data_prazo` → `prazo`."""
        if not row:
            return {}
        return {
            "id": str(row.get("id")),
            "texto": row.get("texto") or "",
            "prazo": self._iso_date(row.get("data_prazo")) or "",
            "concluido": bool(row.get("conquistado")),
            "data_conquista": self._iso_date(row.get("data_conquista")) or "",
            "created_at": self._iso_date(row.get("created_at")) or "",
        }

    def list_objetivos(self, cliente_id: str) -> Optional[List[Dict[str, Any]]]:
        cliente = _db().obter_cliente_por_id(cliente_id)
        if not cliente:
            return None
        try:
            rows = _db().obter_objetivos_cliente(cliente_id) or []
        except Exception:
            return []
        return [self._map_objetivo(r) for r in rows]

    def create_objetivo(self, cliente_id: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        cliente = _db().obter_cliente_por_id(cliente_id)
        if not cliente:
            return None
        texto = (data.get("texto") or "").strip()
        if not texto:
            raise ValueError("Texto é obrigatório")
        prazo = self._validate_iso_date(data.get("prazo") or data.get("data_prazo"), "prazo")
        row = _db().criar_objetivo_cliente(
            cliente_id=cliente_id,
            executivo_id=self._current_executivo_id(),
            texto=texto,
            data_prazo=prazo,
        )
        if not row:
            return None
        detail = _db().obter_objetivo_cliente_por_id(row["id"])
        return self._map_objetivo(detail) if detail else None

    def update_objetivo(self, objetivo_id: str, data: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        # Atualiza texto/prazo via um caminho, `concluido` via outro (a
        # coluna `conquistado` tem seu próprio update com data_conquista).
        detail_before = _db().obter_objetivo_cliente_por_id(objetivo_id)
        if not detail_before:
            return None, None

        # 1) update de texto/prazo
        payload: Dict[str, Any] = {}
        if "texto" in data:
            texto = (data.get("texto") or "").strip()
            if not texto:
                raise ValueError("Texto é obrigatório")
            payload["texto"] = texto
        if "prazo" in data or "data_prazo" in data:
            payload["data_prazo"] = self._validate_iso_date(
                data.get("prazo") or data.get("data_prazo"), "prazo"
            )
        if payload:
            _db().atualizar_objetivo_cliente(objetivo_id, payload)

        # 2) update de concluido (mapeia para conquistado)
        if "concluido" in data:
            concluido = data.get("concluido")
            if not isinstance(concluido, bool):
                raise ValueError("concluido deve ser booleano")
            _db().conquistar_objetivo_cliente(objetivo_id, concluido)

        detail = _db().obter_objetivo_cliente_por_id(objetivo_id)
        if not detail:
            return None, None
        return self._map_objetivo(detail), str(detail.get("cliente_id"))

    def delete_objetivo(self, objetivo_id: str) -> Tuple[bool, Optional[str]]:
        detail = _db().obter_objetivo_cliente_por_id(objetivo_id)
        if not detail:
            return False, None
        cliente_id = str(detail.get("cliente_id")) if detail.get("cliente_id") else None
        row = _db().excluir_objetivo_cliente(objetivo_id)
        return (row is not None), cliente_id

    def get_incentivo_agencia(self, cliente_id: str) -> Optional[Dict[str, Any]]:
        """Incentivos PI da agência para a sidebar Info (Perfil comercial).

        Resolve o id_cliente da agência a partir do cliente selecionado:
        - Se o cliente É agência → usa o próprio id.
        - Se é cliente final com vínculo → usa agencia_id do vínculo.

        Retorna None quando o cliente não existe. Retorna dict com
        `incentivo: null` quando não há cadastro em cadu_pi_incentivos
        (a UI não exibe nada extra nesse caso).
        """
        cliente = self.get_cliente(cliente_id)
        if not cliente:
            return None

        agencia_id: Optional[str] = None
        agencia_nome = ""
        via_vinculo = False

        if cliente.get("is_agencia"):
            agencia_id = str(cliente_id)
            agencia_nome = cliente.get("nome") or ""
        elif cliente.get("agencia_id"):
            agencia_id = str(cliente["agencia_id"])
            agencia_nome = cliente.get("agencia_nome") or ""
            via_vinculo = True
        else:
            return {"incentivo": None}

        try:
            row = _db().obter_incentivo_por_cliente_id(agencia_id)
        except Exception as e:  # noqa: BLE001
            _rollback_if_failed("get_incentivo_agencia")
            import logging
            logging.getLogger("aicentral.crm_v3").warning(
                "get_incentivo_agencia agencia=%s falhou: %s: %s",
                agencia_id, type(e).__name__, e,
            )
            return {"incentivo": None}

        if not row:
            return {"incentivo": None}

        from . import db as _db_mod
        faixas: List[Dict[str, Any]] = []
        for f in _db_mod.INCENTIVOS_FAIXAS:
            key = f"pct_{f}"
            raw = row.get(key)
            if raw is None or str(raw).strip() == "":
                continue
            faixas.append({
                "faixa": f,
                "label": f"Até {f.upper()}",
                "percentual": str(raw).strip(),
            })

        if not faixas:
            return {"incentivo": None}

        bv = row.get("bv")
        bv_fmt = None
        if bv is not None and str(bv).strip() != "":
            try:
                bv_fmt = f"{float(bv):.2f}".replace(".", ",") + "%"
            except (TypeError, ValueError):
                bv_fmt = str(bv)

        return {
            "incentivo": {
                "id": str(row.get("id")),
                "agencia_id": agencia_id,
                "agencia_nome": agencia_nome or row.get("cliente_nome") or "",
                "via_vinculo": via_vinculo,
                "fee_ag": bv_fmt,
                "bv": bv_fmt,
                "faixas": faixas,
            },
        }

    def list_cotacoes(self, cliente_id: str, include_vinculados: bool = True) -> Optional[List[Dict[str, Any]]]:
        """Cotações reais do cliente (tabela `cadu_cotacoes`).

        Consome `db.obter_cotacoes_cliente_com_vinculos` para incluir também
        cotações de clientes vinculados (agência ↔ clientes finais).
        Mapeia os campos para o formato usado pelo v3 UI, normalizando o
        status (aliases em `crm_v3_data`).

        Se `include_vinculados=False`, usa a função original sem vínculos.

        Set/2026: antes engolíamos qualquer exceção com `return []`, o que
        fazia o UI mostrar "Nenhuma cotação registrada" indistinguível de
        "não conseguimos falar com o banco". Agora logamos WARNING com o
        tipo de exceção e mensagem antes de degradar — se o usuário vê
        vazio no CRM mas sabe que existe cotação, o log em journalctl
        mostra o motivo real. Adicionamos também `_rollback_if_failed`
        para evitar cascata de InFailedSqlTransaction.
        """
        import logging
        cliente = _db().obter_cliente_por_id(cliente_id)
        if not cliente:
            return None
        try:
            if include_vinculados:
                rows = _db().obter_cotacoes_cliente_com_vinculos(cliente_id) or []
            else:
                rows = _db().obter_cotacoes_cliente(cliente_id) or []
        except Exception as e:  # noqa: BLE001
            _rollback_if_failed("list_cotacoes")
            logging.getLogger("aicentral.crm_v3").warning(
                "list_cotacoes cliente=%s include_vinculados=%s falhou: %s: %s",
                cliente_id, include_vinculados, type(e).__name__, e,
            )
            return []
        logging.getLogger("aicentral.crm_v3").info(
            "list_cotacoes cliente=%s → %d cotações (com_vinculos=%s)",
            cliente_id, len(rows), include_vinculados,
        )
        return [self._map_cotacao(r) for r in rows]

    def get_cotacao(self, cotacao_id: str) -> Optional[Dict[str, Any]]:
        """Obtém uma cotação usando a mesma normalização da listagem CRM v3."""
        row = _db().obter_cotacao_por_id(cotacao_id)
        if not row:
            return None
        cliente_id = row.get("client_id")
        if cliente_id is not None:
            cotacoes = self.list_cotacoes(str(cliente_id), include_vinculados=False) or []
            found = next((item for item in cotacoes if str(item.get("id")) == str(cotacao_id)), None)
            if found:
                return found
        raw = dict(row)
        raw["vendedor_nome"] = raw.get("responsavel_nome") or ""
        raw["contato_nome"] = raw.get("contato_cliente_nome") or ""
        return self._map_cotacao(raw)

    def _prepare_cotacao_payload(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Normaliza o JSON do frontend v3 para os kwargs de `db.criar/atualizar_cotacao`.

        Regras:
        - `titulo` funciona como fallback de `nome_campanha`.
        - `valor_total` / `valor` (string BRL) → `valor_total_proposta` (float).
        - `status` (slug do v3) → label do banco via `COTACAO_STATUS`.
        - `plataformas` (lista) → string CSV em `plataforma_campanha`.
        - Datas: aceita YYYY-MM-DD ou DD/MM/YYYY.
        """
        from .contrato_tipos import normalizar_tipo_de_contrato
        from .cotacao_tipos import normalizar_tipo_comercial
        from .crm_v3_data import COTACAO_STATUS, COTACAO_STATUS_ALIASES

        payload: Dict[str, Any] = {}
        titulo = (data.get("titulo") or "").strip()
        nome_campanha = (data.get("nome_campanha") or titulo).strip()
        if nome_campanha:
            payload["nome_campanha"] = nome_campanha
        if "objetivo" in data:
            payload["objetivo_campanha"] = (data.get("objetivo") or "").strip()
        for frontend_key, db_key in (
            ("apresentacao_dados", "apresentacao_dados"),
            ("premissas", "premissas"),
            ("observacoes_gerais", "observacoes_gerais"),
        ):
            if frontend_key in data:
                payload[db_key] = str(data.get(frontend_key) or "").strip()
        if "periodo_inicio" in data:
            payload["periodo_inicio"] = self._validate_iso_date(
                data.get("periodo_inicio"), "periodo_inicio"
            )
        if "periodo_fim" in data:
            payload["periodo_fim"] = self._validate_iso_date(
                data.get("periodo_fim"), "periodo_fim"
            )
        # Validação cruzada de período
        if (
            payload.get("periodo_inicio")
            and payload.get("periodo_fim")
            and payload["periodo_fim"] < payload["periodo_inicio"]
        ):
            raise ValueError("Período final não pode ser anterior ao período inicial")
        if "status" in data or "status_canonico" in data:
            raw = str(data.get("status_canonico") or data.get("status") or "").strip()
            slug = COTACAO_STATUS_ALIASES.get(raw.casefold())
            if slug is None and raw:
                raise ValueError("Status de cotação inválido")
            if slug:
                payload["status"] = COTACAO_STATUS[slug]  # armazena label canônico
        if "numero_cotacao" in data and str(data.get("numero_cotacao") or "").strip():
            payload["numero_cotacao"] = str(data["numero_cotacao"]).strip()
        # Valor: aceita `valor_total` (número) ou `valor` (BRL string "R$ 1.234,56").
        if "valor_total" in data and data["valor_total"] not in (None, ""):
            try:
                payload["valor_total_proposta"] = float(data["valor_total"])
            except (TypeError, ValueError):
                raise ValueError("valor_total inválido")
        elif "valor" in data and data["valor"]:
            raw_val = str(data["valor"]).strip()
            # "R$ 1.234,56" → 1234.56
            cleaned = re.sub(r"[^\d,\.\-]", "", raw_val).replace(".", "").replace(",", ".")
            try:
                payload["valor_total_proposta"] = float(cleaned) if cleaned else 0.0
            except ValueError:
                raise ValueError("valor inválido")
        if "plataformas" in data:
            plats = data.get("plataformas") or []
            if isinstance(plats, str):
                plats = [p.strip() for p in plats.split(",") if p.strip()]
            elif isinstance(plats, (list, tuple)):
                plats = [str(p).strip() for p in plats if str(p).strip()]
            else:
                plats = []
            payload["plataforma_campanha"] = ", ".join(plats)
        if "tipo_comercial" in data:
            payload["tipo_comercial"] = normalizar_tipo_comercial(
                data.get("tipo_comercial")
            )
        if "tipo_de_contrato" in data:
            payload["tipo_de_contrato"] = normalizar_tipo_de_contrato(
                data.get("tipo_de_contrato")
            )
        for frontend_key, db_key in (
            ("agencia_id", "agencia_id"),
            ("client_user_id", "client_user_id"),
            ("agencia_user_id", "agencia_user_id"),
            ("id_parceiro", "id_parceiro"),
            ("parceiro_user_id", "parceiro_user_id"),
            ("responsavel_comercial", "responsavel_comercial"),
        ):
            if frontend_key not in data:
                continue
            raw_id = data.get(frontend_key)
            if raw_id in (None, ""):
                payload[db_key] = None
                continue
            try:
                payload[db_key] = int(raw_id)
            except (TypeError, ValueError):
                raise ValueError(f"{frontend_key} inválido")
        for frontend_key, db_key in (
            ("budget_estimado", "budget_estimado"),
            ("frequencia_impacto", "frequencia_impacto"),
        ):
            if frontend_key not in data or data.get(frontend_key) in (None, ""):
                continue
            try:
                value = float(data[frontend_key])
                payload[db_key] = int(value) if frontend_key == "frequencia_impacto" else value
            except (TypeError, ValueError):
                raise ValueError(f"{frontend_key} inválido")
            if value < 0 or (frontend_key == "frequencia_impacto" and value < 1):
                raise ValueError(f"{frontend_key} inválido")
        return payload

    def create_cotacao(self, cliente_id: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        data = dict(data or {})
        ficha_id = str(cliente_id)
        target_id = str(data.get("client_id") or cliente_id).strip() or ficha_id
        if target_id != ficha_id:
            filhos = _db().listar_clientes_vinculados_agencia(ficha_id) or []
            allowed = {str(x.get("id_cliente")) for x in filhos}
            if target_id not in allowed:
                raise ValueError("Selecione um cliente vinculado a esta agência")
            if not data.get("agencia_id"):
                data["agencia_id"] = ficha_id
            cliente_id = target_id
        cliente = _db().obter_cliente_por_id(cliente_id)
        if not cliente:
            return None
        payload = self._prepare_cotacao_payload(data)
        nome = payload.pop("nome_campanha", None)
        periodo_inicio = payload.pop("periodo_inicio", None)
        if not nome:
            raise ValueError("Título é obrigatório")
        if not periodo_inicio:
            # UI do CRM v3 pode não pedir período; assumimos hoje como default
            # para satisfazer o NOT NULL de `cadu_cotacoes.periodo_inicio`.
            periodo_inicio = _date.today().isoformat()
        # Se status não veio, usa Rascunho (mesmo default do CRM legado).
        payload.setdefault("status", "Rascunho")
        # Assina o executivo responsável (mesma regra do form legado)
        responsavel = self._current_executivo_id()
        if responsavel:
            payload.setdefault("responsavel_comercial", responsavel)
        try:
            new_id, _numero = _db().criar_cotacao(
                client_id=cliente_id,
                nome_campanha=nome,
                periodo_inicio=periodo_inicio,
                **payload,
            )
        except TypeError:
            # Assinatura antiga (retorno único) — segurança extra.
            new_id = _db().criar_cotacao(
                client_id=cliente_id,
                nome_campanha=nome,
                periodo_inicio=periodo_inicio,
                **payload,
            )
        if not new_id:
            return None
        # Rebusca via `obter_cotacoes_cliente` para manter o mesmo shape
        # do `list_cotacoes` (evita divergência entre create e list).
        rows = _db().obter_cotacoes_cliente(cliente_id) or []
        row = next((r for r in rows if str(r.get("id")) == str(new_id)), None)
        return self._map_cotacao(row) if row else {"id": str(new_id)}

    def update_cotacao(self, cotacao_id: str, data: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        # `db.atualizar_cotacao` aceita kwargs; primeiro precisamos localizar
        # o cliente da cotação para devolver no payload de resposta.
        payload = self._prepare_cotacao_payload(data)
        if not payload:
            return None, None
        try:
            ok = _db().atualizar_cotacao(cotacao_id, **payload)
        except ValueError:
            raise
        except Exception:
            return None, None
        if not ok:
            return None, None
        # Busca a linha atualizada — precisa do client_id para popular a resposta.
        conn = _db().get_db()
        with conn.cursor() as cur:
            cur.execute(
                "SELECT client_id FROM cadu_cotacoes WHERE id = %s",
                (cotacao_id,),
            )
            row = cur.fetchone()
        if not row:
            return None, None
        cliente_id = str(row.get("client_id"))
        rows = _db().obter_cotacoes_cliente(cliente_id) or []
        detail = next((r for r in rows if str(r.get("id")) == str(cotacao_id)), None)
        return (self._map_cotacao(detail) if detail else {"id": str(cotacao_id)}), cliente_id

    def delete_cotacao(self, cotacao_id: str) -> Tuple[bool, Optional[str]]:
        # Descobre o cliente antes do soft-delete.
        conn = _db().get_db()
        with conn.cursor() as cur:
            cur.execute(
                "SELECT client_id FROM cadu_cotacoes WHERE id = %s",
                (cotacao_id,),
            )
            row = cur.fetchone()
        if not row:
            return False, None
        cliente_id = str(row.get("client_id")) if row.get("client_id") else None
        try:
            ok = _db().deletar_cotacao(cotacao_id, soft_delete=True)
        except Exception:
            return False, None
        return bool(ok), cliente_id

    def _map_cotacao(self, row: Dict[str, Any]) -> Dict[str, Any]:
        """Converte um registro de `cadu_cotacoes` para o shape do v3 UI."""
        from .contrato_tipos import (
            normalizar_tipo_de_contrato,
            rotulo_tipo_de_contrato,
        )
        from .cotacao_tipos import (
            normalizar_tipo_comercial,
            rotulo_tipo_comercial,
        )
        from .crm_v3_data import COTACAO_STATUS, COTACAO_STATUS_ALIASES

        # Set/2026 — bug corrigido: `cadu_cotacoes.status` é FK numérica
        # para `cadu_cotacoes_status.id`, então `row["status"]` costuma
        # ser "3" e não "Aprovada". O valor textual está em
        # `status_descricao` (LEFT JOIN em `obter_cotacoes_cliente*`).
        # Priorizamos ele para achar o slug canônico; caímos em
        # `status` só quando a query não fez o JOIN (retro-compat com
        # mocks e testes que passam string direto).
        raw_status = str(row.get("status_descricao") or row.get("status") or "").strip()
        slug = (
            COTACAO_STATUS_ALIASES.get(raw_status.casefold())
            or raw_status.casefold().replace(" ", "-")
        )
        status_label = (
            row.get("status_descricao")
            or COTACAO_STATUS.get(slug)
            or (raw_status or "—")
        )
        valor_total = row.get("valor_total_proposta") or 0
        try:
            valor_num = float(valor_total)
        except (TypeError, ValueError):
            valor_num = 0.0

        # Plataformas: db armazena string única em `plataforma_campanha`.
        plat_raw = row.get("plataforma_campanha") or ""
        plataformas = [p.strip() for p in str(plat_raw).split(",") if p.strip()]

        created = row.get("created_at")
        data_display = created.strftime("%d/%m/%Y") if hasattr(created, "strftime") else ""
        tipo_comercial = normalizar_tipo_comercial(
            row.get("tipo_comercial"), estrito=False
        )
        tipo_de_contrato = normalizar_tipo_de_contrato(
            row.get("tipo_de_contrato"), estrito=False
        )

        return {
            "id": str(row.get("id")),
            "cliente_id": str(row.get("client_id")) if row.get("client_id") else "",
            "numero_cotacao": row.get("numero_cotacao") or "",
            "nome_campanha": row.get("nome_campanha") or "",
            "titulo": row.get("nome_campanha") or "Cotação sem título",
            "valor_total": valor_num,
            "valor": f"R$ {valor_num:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
            "status": slug,
            "status_canonico": status_label,
            "status_label": status_label,
            "periodo_inicio": row.get("periodo_inicio").isoformat() if hasattr(row.get("periodo_inicio"), "isoformat") else (row.get("periodo_inicio") or ""),
            "periodo_fim": row.get("periodo_fim").isoformat() if hasattr(row.get("periodo_fim"), "isoformat") else (row.get("periodo_fim") or ""),
            "data": data_display,
            "objetivo": row.get("objetivo_campanha") or "",
            "plataformas": plataformas,
            "apresentacao_dados": row.get("apresentacao_dados") or "",
            "budget_estimado": float(row.get("budget_estimado") or 0),
            "frequencia_impacto": int(row.get("frequencia_impacto") or 3),
            "premissas": row.get("premissas") or "",
            "observacoes_gerais": row.get("observacoes_gerais") or "",
            "vendedor_nome": row.get("vendedor_nome") or "",
            "executivo_id": (
                str(row.get("responsavel_comercial"))
                if row.get("responsavel_comercial")
                else ""
            ),
            "contato_nome": row.get("contato_nome") or "",
            "client_user_id": str(row.get("client_user_id") or ""),
            "agencia_id": str(row.get("agencia_id") or ""),
            "agencia_user_id": str(row.get("agencia_user_id") or ""),
            "id_parceiro": str(row.get("id_parceiro") or ""),
            "parceiro_user_id": str(row.get("parceiro_user_id") or ""),
            "origem": row.get("origem") or "proprio",
            "cliente_nome": row.get("cliente_nome") or "",
            "cliente_final_nome": (
                row.get("cliente_final_nome")
                or row.get("cliente_nome")
                or ""
            ),
            "cliente_logo_url": row.get("cliente_logo_url") or "",
            "agencia_nome": row.get("agencia_nome") or "",
            "agencia_logo_url": row.get("agencia_logo_url") or "",
            "tipo_comercial": tipo_comercial,
            "tipo_comercial_label": rotulo_tipo_comercial(tipo_comercial),
            "tipo_de_contrato": tipo_de_contrato,
            "tipo_de_contrato_label": rotulo_tipo_de_contrato(tipo_de_contrato),
            "grupo_plano_id": str(row.get("grupo_plano_id") or row.get("id") or ""),
            "eh_principal": bool(row.get("eh_principal") if row.get("eh_principal") is not None else True),
        }

    # ---------------- Notas / histórico (sales_historico_cliente) ------------

    def _map_nota(self, row: Dict[str, Any]) -> Dict[str, Any]:
        """DB (sales_historico_cliente) → shape v3 UI.

        Frontend consome: id, texto, autor, data.
        """
        if not row:
            return {}
        return {
            "id": str(row.get("id")),
            "texto": row.get("texto") or "",
            "autor": row.get("autor") or "",
            "data": (
                self._iso_date(row.get("data_registro"))
                or self._iso_date(row.get("created_at"))
                or ""
            ),
        }

    def list_notas(self, cliente_id: str) -> Optional[List[Dict[str, Any]]]:
        cliente = _db().obter_cliente_por_id(cliente_id)
        if not cliente:
            return None
        try:
            # Paginação server-side rasa: pegamos as 100 mais recentes.
            # O CRM legado (`/crm/api/cliente/<id>/historico`) usa 10/página,
            # mas o v3 renderiza tudo na sidebar; um cap alto evita 2ª chamada.
            data = _db().listar_historico_cliente(cliente_id, page=1, per_page=100)
        except Exception:
            return []
        return [self._map_nota(r) for r in (data.get("registros") if data else []) or []]

    def get_ai_context(
        self, cliente_id: str, profile: str = "next_action",
        contato_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Contexto comercial minimizado para as funções de IA.

        Centraliza a seleção de dados para evitar que cada prompt faça queries
        e regras diferentes. O retorno nunca inclui CNPJ, e-mail ou telefone.
        """
        cliente = self.get_cliente(cliente_id)
        if not cliente:
            return None

        def _safe(fn, default):
            try:
                return fn() or default
            except Exception:
                _rollback_if_failed("get_ai_context")
                return default

        contatos = _safe(lambda: self.list_contatos(cliente_id), [])
        contato = next(
            (c for c in contatos if contato_id and str(c.get("id")) == str(contato_id)),
            next((c for c in contatos if c.get("principal")), contatos[0] if contatos else {}),
        )
        atividades = _safe(lambda: self.list_atividades(cliente_id), [])
        objetivos = _safe(lambda: self.list_objetivos(cliente_id), [])
        notas = _safe(lambda: self.list_notas(cliente_id), [])
        cotacoes = _safe(lambda: self.list_cotacoes(cliente_id), [])

        def _faixa(valor):
            try:
                n = float(valor or 0)
            except (TypeError, ValueError):
                n = 0
            if n <= 0:
                return "não informado"
            if n < 10000:
                return "até R$ 10 mil"
            if n < 50000:
                return "R$ 10–50 mil"
            if n < 100000:
                return "R$ 50–100 mil"
            return "acima de R$ 100 mil"

        web_info = {}
        if profile in ("next_action", "roteiro", "comunicacao", "objetivos"):
            try:
                from .crm_v3_web_scout import obter_web_info
                web_info = obter_web_info(cliente_id) or {}
            except Exception:
                web_info = {}

        return {
            "profile": profile,
            "cliente": {
                "id": str(cliente.get("id") or cliente_id),
                "nome": cliente.get("nome") or "",
                "classificacao": cliente.get("classificacao_cliente") or "",
                "tipo": cliente.get("tipo_label") or cliente.get("tipo") or "",
                "cidade": cliente.get("cidade") or "",
                "uf": cliente.get("uf") or "",
                "responsavel": cliente.get("responsavel") or "",
                "agencia": (
                    cliente.get("nome") if cliente.get("is_agencia")
                    else (cliente.get("agencia_nome") or "")
                ),
                "eh_agencia": bool(cliente.get("is_agencia")),
                "clientes_da_agencia": [
                    item.get("nome")
                    for item in (cliente.get("clientes_finais") or [])
                    if item.get("nome")
                ][:12],
                "observacoes": str(
                    cliente.get("observacoes_comerciais_adicionais")
                    or cliente.get("nota_executivo")
                    or ""
                )[:700],
                "opera_midia": bool(cliente.get("opera_midia")),
                "demanda_dados": bool(cliente.get("demanda_dados")),
                "demanda_programatica": bool(cliente.get("demanda_programatica_canais")),
                "metrics": cliente.get("metrics") or {},
            },
            "contato": {
                "id": str(contato.get("id") or ""),
                "nome": contato.get("nome") or "",
                "cargo": contato.get("cargo") or "",
                "setor": contato.get("setor") or "",
            } if contato else {},
            "atividades": [
                {
                    "titulo": a.get("titulo") or a.get("descricao") or "",
                    "tipo": a.get("tipo") or "atividade",
                    "status": a.get("status") or "",
                    "data": a.get("data") or "",
                }
                for a in atividades[:5]
            ],
            "notas": [
                {"texto": str(n.get("texto") or "")[:350], "data": n.get("data") or ""}
                for n in notas[:3]
            ],
            "objetivos": [
                {"texto": o.get("texto") or "", "prazo": o.get("prazo") or ""}
                for o in objetivos if not o.get("concluido")
            ][:5],
            "cotacoes": [
                {
                    "titulo": c.get("titulo") or "",
                    "status": c.get("status_label") or c.get("status") or "",
                    "valor_faixa": _faixa(c.get("valor_total")),
                    "plataformas": (c.get("plataformas") or [])[:4],
                }
                for c in cotacoes[:3]
            ],
            "web": {
                "titulo": str(web_info.get("titulo") or "")[:180],
                "descricao": str(web_info.get("descricao") or "")[:450],
                "dominio": web_info.get("dominio") or "",
            } if web_info and web_info.get("status") == "ok" else {},
        }

    def create_nota(self, cliente_id: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        cliente = _db().obter_cliente_por_id(cliente_id)
        if not cliente:
            return None
        texto = (data.get("texto") or "").strip()
        if not texto:
            raise ValueError("Texto é obrigatório")
        row = _db().criar_historico_cliente(
            cliente_id=cliente_id,
            executivo_id=self._current_executivo_id(),
            texto=texto,
        )
        if not row:
            return None
        # Rebuscar em SELECT para pegar o autor via JOIN.
        conn = _db().get_db()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT h.id, h.texto, h.data_registro, h.created_at,
                       c.nome_completo AS autor
                FROM sales_historico_cliente h
                LEFT JOIN tbl_contato_cliente c ON c.id_contato_cliente = h.executivo_id
                WHERE h.id = %s
                """,
                (row["id"],),
            )
            detail = cur.fetchone()
        return self._map_nota(detail) if detail else self._map_nota(
            {"id": row["id"], "texto": texto, "data_registro": row.get("data_registro")}
        )

    def update_nota(self, nota_id: str, data: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        # `sales_historico_cliente` é append-only no CRM legado (não há PATCH).
        # Preservamos esse contrato para não vazar edições reversíveis por
        # histórico. Retornamos 404-like via (None, None).
        return None, None

    def delete_nota(self, nota_id: str) -> Tuple[bool, Optional[str]]:
        # Idem update_nota: histórico não é apagável pelo CRM v3.
        return False, None

    def import_contatos(self, cliente_id: str, rows: Iterable[Dict[str, Any]]) -> Optional[List[Dict[str, Any]]]:
        cliente = _db().obter_cliente_por_id(cliente_id)
        if not cliente:
            return None
        created: List[Dict[str, Any]] = []
        for r in rows or []:
            try:
                c = self.create_contato(cliente_id, r)
                if c:
                    created.append(c)
            except Exception:
                continue
        return created

    # ---------------- Copiloto: histórico e sequências -----------------------

    def register_ai_interaction(self, cliente_id: str, function: str, data: Dict[str, Any]):
        """Registra saída sanitizada; retorna None quando a migration não existe."""
        allowed = {
            "texto", "mensagem", "assunto", "titulo", "tipo", "prioridade",
            "descricao", "acao_sugerida", "data_sugerida", "motivo",
            "contexto_utilizado", "touchpoints", "objetivos", "source",
            "abertura", "perguntas", "fechamento", "objetivo",
            "canal_produto",
        }
        conteudo = {k: data.get(k) for k in allowed if k in data}
        row = _db().registrar_interacao_ia(
            cliente_id=cliente_id,
            executivo_id=self._current_executivo_id(),
            funcao=function,
            origem=data.get("source") or "fallback",
            modelo=(
                data.get("modelo")
                or "openai/gpt-4o-mini"
            ) if data.get("source") == "openrouter" else None,
            conteudo=conteudo,
            atividade_id=data.get("atividade_id") or None,
        )
        return str(row.get("id")) if row else None

    def list_ai_history(self, cliente_id: str, limit: int = 20, atividade_id=None):
        if not self.get_cliente(cliente_id):
            return None
        try:
            limit = int(limit or 20)
        except (TypeError, ValueError):
            limit = 20
        rows = _db().listar_interacoes_ia(
            cliente_id, limit=limit, atividade_id=atividade_id
        ) or []
        items = []
        for r in rows:
            content = r.get("conteudo") or {}
            if content.get("oculto"):
                continue
            items.append({
                "id": str(r.get("id")),
                "function": r.get("funcao") or "",
                "source": r.get("origem") or "fallback",
                "model": r.get("modelo"),
                "content": content,
                "applied": bool(r.get("aplicado")),
                "atividade_id": str(r.get("atividade_id")) if r.get("atividade_id") else None,
                "created_at": self._iso_date(r.get("criado_em")) or "",
            })
        return items

    def mark_ai_interaction_applied(self, interaction_id: str, atividade_id=None):
        return bool(_db().marcar_interacao_ia_aplicada(interaction_id, atividade_id))

    def update_ai_interaction(self, interaction_id: str, data: Dict[str, Any]):
        texto = str(data.get("texto") or data.get("mensagem") or "").strip()[:8000]
        if not texto:
            return None
        campos = {"texto": texto, "mensagem": texto}
        assunto = str(data.get("assunto") or "").strip()[:300]
        if assunto:
            campos["assunto"] = assunto
        row = _db().atualizar_interacao_ia(
            interaction_id, campos, self._current_executivo_id()
        )
        if not row:
            return None
        return {"id": str(row.get("id")), "content": row.get("conteudo") or campos}

    def delete_ai_interaction(self, interaction_id: str):
        return bool(_db().excluir_interacao_ia(
            interaction_id, self._current_executivo_id()
        ))

    def get_style_model(self):
        row = _db().obter_modelo_estilo_ia(self._current_executivo_id())
        if not row:
            return None
        return {
            "texto": row.get("texto") or "",
            "formato": row.get("formato") or "roteiro",
            "atualizado_em": self._iso_date(row.get("atualizado_em")) or "",
        }

    def upsert_style_model(self, data: Dict[str, Any]):
        texto = str(data.get("texto") or "").strip()[:4000]
        formato = str(data.get("formato") or "roteiro").strip().lower()[:20]
        if formato not in ("roteiro", "email", "whatsapp", "ligacao", "reuniao"):
            formato = "roteiro"
        row = _db().upsert_modelo_estilo_ia(
            self._current_executivo_id(), texto, formato
        )
        if not row:
            return None
        return {
            "texto": row.get("texto") or texto,
            "formato": row.get("formato") or formato,
            "atualizado_em": self._iso_date(row.get("atualizado_em")) or "",
        }

    def delete_style_model(self):
        return bool(_db().excluir_modelo_estilo_ia(self._current_executivo_id()))

    def create_activity_sequence(self, cliente_id: str, data: Dict[str, Any]):
        if not self.get_cliente(cliente_id):
            return None
        result = _db().criar_sequencia_atividades(
            cliente_id=cliente_id,
            executivo_id=data.get("executivo_id") or self._current_executivo_id(),
            titulo=data.get("titulo") or "Sequência comercial",
            origem=data.get("source") or "fallback",
            itens=data.get("itens") or [],
        )
        atividades = self.list_atividades(cliente_id) or []
        ids = {str(x) for x in result.get("atividade_ids", [])}
        return {
            "id": str(result.get("id")) if result.get("id") is not None else None,
            "migration_applied": result.get("id") is not None,
            "atividades": [a for a in atividades if str(a.get("id")) in ids],
        }


# Instância única — segue o padrão do CrmTestStore.
repository = CrmV3Repository()


def _memory_store():
    from .crm_v3_data import store as _memory_store_obj
    return _memory_store_obj


class StoreUnavailable(RuntimeError):
    """Sinaliza que o banco real do CRM v3 está indisponível.

    A partir de set/2026 o CRM v3 **não faz mais fallback silencioso**
    para o store em memória em produção. Se o Postgres estiver fora do
    ar ou o schema estiver divergente, a UI mostra um erro claro e não
    inventa dados fictícios. O CRM antigo já usa as mesmas funções em
    `db.py` (`obter_clientes_paginado`, `obter_cliente_por_id`, etc.),
    então quando o v3 falha o legado tende a falhar do mesmo jeito —
    a solução é resolver o banco, não mascarar com mock.
    """


def get_store():
    """Fábrica escolhe repositório real (default) ou store em memória.

    Regras (set/2026):
    - Default (sem env var) e qualquer valor não reconhecido → repositório
      real. Se o smoke test do banco falhar, **lança `StoreUnavailable`**
      em vez de retornar o mock. O caller (rotas) traduz para 503.
    - `USE_CRM_V3_STORE=mock|memory|in-memory|fake|fixture` → mock em
      memória (apenas dev). Nunca use em produção.

    Cada chamada atualiza `_LAST_DIAGNOSTIC` para debug via
    /crm-v3/api/_debug/store e para o banner de erro do template.
    """
    flag = _flag_raw()
    diag: Dict[str, Any] = {
        "flag_env": flag,
        "flag_recognized": (
            "mock" if flag in _MOCK_TOKENS
            else "real" if flag in _REAL_TOKENS
            else ("unknown-defaulted-to-real" if flag else "empty-defaulted-to-real")
        ),
        "at": _datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "db_error": None,
    }

    if not use_repository():
        diag.update({
            "mode": "mock",
            "reason": f"flag USE_CRM_V3_STORE='{flag}' explicitamente pede mock (dev only)",
        })
        _LAST_DIAGNOSTIC.update(diag)
        return _memory_store()

    # Smoke test: se o banco não responder, propagamos o erro. A rota
    # captura e devolve 503 com mensagem clara. Nunca mascaramos com mock.
    try:
        _db().obter_clientes_paginado(page=1, per_page=1)
        diag.update({"mode": "real", "reason": "smoke test OK"})
        _LAST_DIAGNOSTIC.update(diag)
        return repository
    except Exception as e:
        import sys, traceback
        try:
            conn = _db().get_db()
            if conn is not None and not conn.closed:
                conn.rollback()
        except Exception:
            pass
        err_short = f"{type(e).__name__}: {str(e).splitlines()[0][:240]}"
        diag.update({
            "mode": "unavailable",
            "reason": "banco indisponível ou schema divergente — o CRM v3 usa exatamente as mesmas funções do CRM legado, então verifique o Postgres/schema",
            "db_error": err_short,
        })
        _LAST_DIAGNOSTIC.update(diag)
        print(f"[crm_v3] Banco real indisponível: {err_short}", file=sys.stderr)
        print("[crm_v3] traceback do smoke test:", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        raise StoreUnavailable(err_short) from e
