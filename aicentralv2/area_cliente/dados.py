"""Dados da Área do Cliente. Cada PI é um projeto.

Regra da casa: nada de custo, margem, fee ou valor de PI. Só períodos,
status, metas, atingido e percentuais, como na página pública do PI.
"""

from __future__ import annotations

import logging
from datetime import date

from . import demo

logger = logging.getLogger(__name__)

SUB_STATUS_CANCELADO = 6
SUB_STATUS_FINALIZADO = 5
SUB_STATUS_ATIVOS = (2, 3)  # Em configuração, Em andamento
STATUS_CAMPANHA_NO_AR = ("ativa", "ativo", "em andamento")

ETAPAS_CLIENTE = {
    "dados_validados": "PI aprovado e dados validados",
    "campanhas_configuradas": "Campanhas configuradas nas plataformas",
    "materiais_recebidos": "Materiais recebidos",
    "campanha_iniciada": "Campanha no ar",
    "otimizacao_enviada": "Otimização aplicada",
    "fechamento_comunicado": "Fechamento comunicado",
    "enviado_financeiro": "Enviado ao faturamento",
}


def _db():
    from .. import db
    return db


def _fetch(sql, params):
    conn = _db().get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(sql, params)
            return [dict(r) for r in cursor.fetchall()]
    except Exception:
        conn.rollback()
        raise


def _iso(value):
    if not value:
        return ""
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _limpo(valor):
    """Texto do cadastro sem lixo: vazio, "None" ou "null" gravados como texto viram None."""
    texto = str(valor).strip() if valor is not None else ""
    return None if texto.lower() in ("", "none", "null") else texto


def marcar_encerradas(itens) -> list:
    """Dias restantes = -1 quando o período já terminou (o cálculo base nunca fica abaixo de 0)."""
    hoje = date.today().isoformat()
    for item in itens or []:
        fim = ((item.get("periodo") or {}).get("fim") or "")[:10]
        if fim and fim < hoje:
            item["dias_restantes"] = -1
    return itens


def _pi_label(row):
    return _limpo(row.get("codigo_pi_cc")) or _limpo(row.get("codigo_pi_ag")) or f"PI #{row['id_pi']}"


def _pi_titulo(row):
    return _limpo(row.get("titulo_pi")) or _pi_label(row)


def contraparte(row, cliente_id) -> dict:
    """A outra parte do PI para quem está vendo: a agência vê o cliente; o cliente vê a agência
    (ou "Direto", quando o PI não tem agência)."""
    try:
        sou_agencia = row.get("id_agencia") is not None and int(row["id_agencia"]) == int(cliente_id) \
            and row.get("id_cliente") != row.get("id_agencia")
    except (TypeError, ValueError):
        sou_agencia = False
    if sou_agencia:
        return {"rotulo": "Cliente", "nome": row.get("cliente_nome") or "—"}
    agencia = row.get("agencia_nome") if row.get("pi_tem_agencia") else ""
    return {"rotulo": "Agência", "nome": agencia or "Direto"}


def listar_projetos(cliente_id, busca: str = "", id_pi=None) -> list[dict]:
    """PIs do cliente (como cliente final ou como agência), sem os cancelados."""
    if demo.ativo(cliente_id):
        return demo.projetos(busca, id_pi)                      # conta de demonstração: dados fictícios, nada do banco
    params: list = [cliente_id, cliente_id, SUB_STATUS_CANCELADO]
    filtro = ""
    if id_pi is not None:
        filtro += " AND pi.id_pi = %s"
        params.append(int(id_pi))
    termo = (busca or "").strip()
    if termo:
        filtro += " AND (pi.titulo_pi ILIKE %s OR pi.codigo_pi_cc ILIKE %s OR pi.codigo_pi_ag ILIKE %s)"
        params += [f"%{termo}%"] * 3
    rows = _fetch(
        f"""
        SELECT pi.id_pi, pi.codigo_pi_cc, pi.codigo_pi_ag, pi.titulo_pi,
               pi.periodo_inicio, pi.periodo_fim, pi.updated_at, pi.created_at,
               pi.id_sub_status_pi, ss.display AS sub_status,
               pi.id_cliente, pi.id_agencia, pi.pi_tem_agencia,
               cli.nome_fantasia AS cliente_nome, ag.nome_fantasia AS agencia_nome
          FROM cadu_pi pi
          LEFT JOIN cadu_pi_sub_status ss ON ss.key = pi.id_sub_status_pi
          LEFT JOIN tbl_cliente cli ON cli.id_cliente = pi.id_cliente
          LEFT JOIN tbl_cliente ag ON ag.id_cliente = pi.id_agencia
         WHERE (pi.id_cliente = %s OR pi.id_agencia = %s)
           AND COALESCE(pi.id_sub_status_pi, 0) <> %s
           {filtro}
         ORDER BY COALESCE(pi.periodo_inicio, pi.created_at::date) DESC NULLS LAST, pi.id_pi DESC
        """,
        tuple(params),
    )
    campanhas = campanhas_dos_pis([r["id_pi"] for r in rows])
    from ..campanha_pi_metrics import calcular_periodo_progresso
    projetos = []
    for row in rows:
        das_campanhas = [c for c in campanhas if c["id_pi"] == row["id_pi"]]
        pcts = [c["pct"] for c in das_campanhas if c["pct"] is not None]
        prog = calcular_periodo_progresso(row["periodo_inicio"], row["periodo_fim"])
        projetos.append({
            "id": row["id_pi"],
            "titulo": _pi_titulo(row),
            "pi": _pi_label(row),
            "cliente": row["cliente_nome"] or "",
            "contraparte": contraparte(row, cliente_id),
            "status": row["sub_status"] or "Em preparação",
            "status_id": row["id_sub_status_pi"],
            "ativo": row["id_sub_status_pi"] in SUB_STATUS_ATIVOS,
            "periodo": {"inicio": _iso(row["periodo_inicio"]), "fim": _iso(row["periodo_fim"])},
            "atualizado_em": _iso(row["updated_at"] or row["created_at"]),
            "n_campanhas": len(das_campanhas),
            "plataformas": sorted({c["plataforma"] for c in das_campanhas if c["plataforma"]}),
            "pct": round(sum(pcts) / len(pcts)) if pcts else None,
            "tempo_pct": prog.get("periodo_pct_elapsed"),
            "dias_restantes": prog.get("periodo_dias_restantes"),
            "campanhas": das_campanhas,
            "dash_pi": dash_do_pi(das_campanhas),
        })
        projetos[-1]["ritmo"] = _ritmo(projetos[-1]["pct"], projetos[-1]["tempo_pct"])
    return marcar_encerradas(projetos)


def campanhas_dos_pis(ids_pi) -> list[dict]:
    """Entregas por campanha (meta, atingido, %), no formato da página do PI."""
    ids = [int(i) for i in ids_pi or []]
    if not ids:
        return []
    if any(demo.eh_pi_demo(i) for i in ids):
        return demo.campanhas(ids)
    from ..campanha_acompanhamento_publico import _resultado_campanha

    rows = _fetch(
        """
        SELECT c.id_campanha, c.id_pi, c.nome_campanha, c.obj_contratados,
               c.totalizador_atingido, c.periodo_inicio, c.periodo_fim,
               c.link_dash, c.link_dash_incorporar, c.updated_at,
               plt.descricao AS plataforma_nome, obj.descricao AS objetivo_nome,
               st.descricao AS status_nome, resp.nome_completo AS responsavel_nome
          FROM cadu_pi_campanha c
          LEFT JOIN tbl_contato_cliente resp ON resp.id_contato_cliente = c.id_responsavel_operacao
          LEFT JOIN cadu_pi_camp_plataforma plt ON plt.id_plataforma = c.id_plataforma
          LEFT JOIN cadu_pi_camp_objetivos obj ON obj.id_objetivos_campanha = c.id_objetivos_campanha
          LEFT JOIN cadu_pi_camp_status st ON st.id = c.id_status
         WHERE c.id_pi = ANY(%s)
         ORDER BY c.periodo_inicio DESC NULLS LAST, c.id_campanha
        """,
        (ids,),
    )
    saida = []
    for row in rows:
        resultado = _resultado_campanha(row, 0)
        resultado["id_pi"] = row["id_pi"]
        resultado["no_ar"] = (resultado["status"] or "").strip().lower() in STATUS_CAMPANHA_NO_AR
        marcar_encerradas([resultado])
        resultado["responsavel"] = row.get("responsavel_nome") or ""
        from .plataformas import iniciais, logo
        resultado["plataforma_logo"] = logo(resultado["plataforma"])
        resultado["plataforma_iniciais"] = iniciais(resultado["plataforma"])
        saida.append(resultado)
    # Muitos PIs usam um só dashboard para todas as campanhas: marca o link repetido para a tela
    # mostrar "Dashboard do PI" uma vez, em vez do mesmo botão em cada campanha.
    from collections import Counter
    usos = Counter((c["id_pi"], c["dash_abrir"]) for c in saida if c["dash_abrir"])
    for c in saida:
        c["dash_compartilhado"] = bool(c["dash_abrir"]) and usos[(c["id_pi"], c["dash_abrir"])] > 1
    return saida


def dash_do_pi(campanhas) -> str:
    """O dashboard do PI quando todas as campanhas com link usam o mesmo; senão, vazio."""
    links = {c["dash_abrir"] for c in campanhas if c.get("dash_abrir")}
    return next(iter(links)) if len(links) == 1 else ""


def n_dashboards(campanhas) -> int:
    """Dashboards distintos (o mesmo link em várias campanhas conta uma vez)."""
    return len({c["dash_abrir"] for c in campanhas if c.get("dash_abrir")})


def projecao(c) -> int | None:
    """Entrega prevista no fim do período, no ritmo atual (só com 5%+ do tempo decorrido)."""
    pct, tempo = c.get("pct"), c.get("tempo_pct")
    if not c.get("no_ar") or pct is None or not tempo or tempo < 5:
        return None
    return round(pct * 100 / tempo)


def historico_plataformas(projetos) -> dict:
    """Entrega final média das campanhas encerradas do cliente, por plataforma: a régua de comparação."""
    hoje = date.today().isoformat()
    soma: dict[str, list] = {}
    for p in projetos:
        for c in p["campanhas"]:
            fim = (c["periodo"]["fim"] or "")[:10]
            if c["no_ar"] or c["pct"] is None or not c["meta"] or not fim or fim >= hoje:
                continue
            soma.setdefault(c["plataforma"] or "Outras", []).append(c["pct"])
    return {k: {"media": round(sum(v) / len(v)), "n": len(v)} for k, v in soma.items()}


def media_pis_encerrados(projetos) -> int | None:
    return _media([p["pct"] for p in projetos if p.get("status_id") == SUB_STATUS_FINALIZADO and p.get("pct") is not None])


def atividades_recentes(ids_pi, projetos_por_id, limite=6) -> list[dict]:
    """Etapas concluídas da operação, com rótulos para o cliente."""
    ids = [int(i) for i in ids_pi or []]
    if not ids:
        return []
    if any(demo.eh_pi_demo(i) for i in ids):
        return demo.atividades(ids, projetos_por_id, limite)
    try:
        rows = _fetch(
            """
            SELECT id_pi, etapa, concluida_em
              FROM cadu_pi_operacao_etapa
             WHERE id_pi = ANY(%s) AND concluida_em IS NOT NULL
             ORDER BY concluida_em DESC
             LIMIT %s
            """,
            (ids, limite),
        )
    except Exception:
        logger.warning("Etapas da operação indisponíveis.", exc_info=True)
        return []
    saida = []
    for row in rows:
        projeto = projetos_por_id.get(row["id_pi"]) or {}
        saida.append({
            "titulo": ETAPAS_CLIENTE.get(row["etapa"], "Atualização da operação"),
            "projeto": projeto.get("titulo") or f"PI #{row['id_pi']}",
            "projeto_id": row["id_pi"],
            "em": row["concluida_em"],
        })
    return saida


def _numero(valor) -> float:
    """Converte o atingido guardado como texto: aceita '11184' e '1.234.567' (ponto de milhar), vírgula decimal."""
    if valor in (None, ""):
        return 0.0
    texto = str(valor).strip().replace(".", "").replace(",", ".")
    try:
        return float(texto)
    except ValueError:
        return 0.0


def entregas_diarias(id_pi, limite=60) -> list[dict]:
    """Diários de entrega das campanhas do PI (o que o time lançou no centralx), do mais recente ao mais antigo."""
    if demo.eh_pi_demo(id_pi):
        return []
    try:
        rows = _fetch(
            """
            SELECT d.data_evento, d.atingido, d.dif_atingido, c.nome_campanha
              FROM cadu_pi_camp_diarios d
              JOIN cadu_pi_campanha c ON c.id_campanha = d.id_campanha
             WHERE d.id_pi = %s AND d.data_evento IS NOT NULL
             ORDER BY d.data_evento DESC, c.id_campanha
             LIMIT %s
            """,
            (int(id_pi), limite),
        )
    except Exception:
        logger.warning("Diários de entrega indisponíveis.", exc_info=True)
        return []
    return [{
        "data": _iso(r["data_evento"]),
        "campanha": r["nome_campanha"] or "Campanha",
        "incremento": _numero(r["dif_atingido"]),
        "acumulado": _numero(r["atingido"]),
    } for r in rows]


def resumo_projeto(cliente_id, id_pi) -> dict | None:
    """Cartão-resumo de um PI do cliente (mesmo formato da lista)."""
    projetos = listar_projetos(cliente_id, id_pi=id_pi)
    return projetos[0] if projetos else None


def _media(valores):
    return round(sum(valores) / len(valores)) if valores else None


def _ritmo(pct, tempo):
    """Mesma régua das campanhas: adiantado, no ritmo ou atenção."""
    if pct is None or not tempo:
        return ""
    return "adiantado" if pct >= tempo + 5 else "no_ritmo" if pct >= tempo - 10 else "atencao"


_ORDEM_RITMO = {"atencao": 0, "no_ritmo": 1, "adiantado": 2, "": 3}


def _campanhas_acompanhar(campanhas) -> dict:
    """Campanhas da tela inicial: as no ar (atenção primeiro, menor entrega antes);
    sem nenhuma no ar, as 3 mais recentes com meta, para o cliente ver como terminaram."""
    no_ar = sorted((c for c in campanhas if c["no_ar"]),
                   key=lambda c: (_ORDEM_RITMO.get(c["ritmo"] or "", 3), c["pct"] if c["pct"] is not None else -1))
    if no_ar:
        return {"itens": no_ar[:6], "mais": max(len(no_ar) - 6, 0), "no_ar": True}
    recentes = sorted((c for c in campanhas if c["meta"]), key=lambda c: c["periodo"]["fim"] or "", reverse=True)[:3]
    return {"itens": recentes, "mais": 0, "no_ar": False}


def _aviso(acompanhar: dict) -> dict:
    """Recado curto ao lado das campanhas. A operação é da Centralcomm: o que está abaixo do ritmo
    já foi identificado e está sendo otimizado pela equipe, então o tom é sempre positivo e sem pedido."""
    itens = acompanhar["itens"]
    pcts = [c["pct"] for c in itens if c["pct"] is not None]
    media = _media(pcts)
    if not itens:
        return {"tom": "neutro", "titulo": "Tudo pronto", "frase": "As campanhas aparecem aqui assim que entrarem no ar."}
    atencao = [c for c in itens if c["ritmo"] == "atencao"] if acompanhar["no_ar"] else []
    if atencao:
        n = len(atencao)
        return {"tom": "bom", "titulo": "Em otimização",
                "frase": f"{n} {'campanha está' if n == 1 else 'campanhas estão'} sendo {'otimizada' if n == 1 else 'otimizadas'} "
                         "pela equipe Centralcomm para recuperar o ritmo."}
    if pcts and all(p >= 100 for p in pcts):
        quando = "Todas as campanhas" if acompanhar["no_ar"] else "As últimas campanhas"
        return {"tom": "bom", "titulo": "Acima da meta", "frase": f"{quando} entregaram acima da meta ({media}%)."}
    if acompanhar["no_ar"]:
        return {"tom": "bom", "titulo": "No ritmo",
                "frase": f"As campanhas acompanham o tempo decorrido{f' ({media}% de entrega média)' if media is not None else ''}."}
    return {"tom": "neutro", "titulo": "Resumo",
            "frase": f"As últimas campanhas entregaram {media}% da meta em média." if media is not None else "Sem campanhas no ar agora."}


def _campanhas_coluna(campanhas, limite=5) -> list[dict]:
    """Coluna Campanhas do Início: as no ar primeiro (atenção antes, menor entrega antes), depois as finalizadas mais recentes.
    As finalizadas só mostram o resultado: ritmo e barra de acompanhamento só fazem sentido para quem está no ar."""
    no_ar = sorted((c for c in campanhas if c["no_ar"]),
                   key=lambda c: (_ORDEM_RITMO.get(c["ritmo"] or "", 3), c["pct"] if c["pct"] is not None else -1))
    fim = sorted((c for c in campanhas if not c["no_ar"]), key=lambda c: c["periodo"]["fim"] or "", reverse=True)
    return (no_ar + fim)[:limite]


def _plataformas_no_ar(campanhas) -> list[dict]:
    from . import plataformas
    return [{"nome": g["nome"], "logo": g["logo"], "iniciais": g["iniciais"], "no_ar": g["no_ar"]}
            for g in plataformas.resumo([c for c in campanhas if c["no_ar"]]) if g["no_ar"]]


def resumo_inicio(cliente_id) -> dict:
    """Tudo o que a tela Início mostra, em uma chamada."""
    projetos = listar_projetos(cliente_id)
    campanhas = [c for p in projetos for c in p["campanhas"]]
    pcts = [c["pct"] for c in campanhas if c["no_ar"] and c["pct"] is not None]
    acompanhar = _campanhas_acompanhar(campanhas)
    # PIs recentes: os em andamento primeiro, depois os mais atualizados.
    recentes = [p for p in projetos if p["ativo"]] + sorted((p for p in projetos if not p["ativo"]),
                                                            key=lambda p: p["atualizado_em"] or "", reverse=True)
    resumo = {
        "kpis": {
            "projetos_ativos": sum(1 for p in projetos if p["ativo"]),
            "projetos_total": len(projetos),
            "campanhas_no_ar": sum(1 for c in campanhas if c["no_ar"]),
            "campanhas_total": len(campanhas),
            "entrega_media": round(sum(pcts) / len(pcts)) if pcts else None,
            "tempo_medio": _media([c["tempo_pct"] for c in campanhas if c["no_ar"] and c["tempo_pct"] is not None]),
            "dashboards": n_dashboards([c for c in campanhas if c["no_ar"]]),
        },
        "acompanhar": acompanhar,
        # A barra de aviso só existe com campanha no ar: sem operação em andamento não há o que avisar.
        "aviso": _aviso(acompanhar) if acompanhar["no_ar"] else None,
        "campanhas": _campanhas_coluna(campanhas),
        "campanhas_mais": max(len(campanhas) - 5, 0),
        "plataformas_no_ar": _plataformas_no_ar(campanhas),
        "ritmos": {r: sum(1 for c in campanhas if c["no_ar"] and c["ritmo"] == r) for r in ("adiantado", "no_ritmo", "atencao")},
        "vazio": not projetos,
        "plataformas": sorted({c["plataforma"] for c in campanhas if c["plataforma"]}),
        "pis": recentes[:5],
        "pis_mais": max(len(recentes) - 5, 0),
        "atividades": atividades_recentes([p["id"] for p in projetos], {p["id"]: p for p in projetos}, limite=12),
        "hoje": date.today(),
    }
    k = resumo["kpis"]
    k["ritmo"] = _ritmo(k["entrega_media"], k["tempo_medio"])
    return resumo


def projeto_do_cliente(cliente_id, id_pi) -> dict | None:
    """Payload 360° do PI, só se o PI for deste cliente e não estiver cancelado."""
    if demo.eh_pi_demo(id_pi):
        return {"vazio": True, "id_pi": id_pi}
    rows = _fetch(
        """
        SELECT id_pi FROM cadu_pi
         WHERE id_pi = %s AND (id_cliente = %s OR id_agencia = %s)
           AND COALESCE(id_sub_status_pi, 0) <> %s
        """,
        (id_pi, cliente_id, cliente_id, SUB_STATUS_CANCELADO),
    )
    if not rows:
        return None
    from ..campanha_acompanhamento_publico import contexto_pagina, montar_payload_acompanhamento_pi

    try:
        payload = montar_payload_acompanhamento_pi(id_pi)
    except LookupError:
        return {"vazio": True, "id_pi": id_pi}
    return {"vazio": False, "payload": payload, "ctx": contexto_pagina(payload)}


# ---------- PIs: histórico, faturamento e notas fiscais (só valores de venda) ----------

ETAPAS_PI = ("Em aprovação", "Em configuração", "Em andamento", "Em faturamento", "Finalizado")


def _brl(valor):
    from flask import current_app
    if valor in (None, ""):
        return None
    parse = current_app.jinja_env.filters["parse_brl"]
    numero = parse(valor) if isinstance(valor, str) else float(valor)
    return numero


def listar_pis(cliente_id, id_pi=None) -> list[dict]:
    """PIs do cliente com valores de venda e o resumo das notas fiscais."""
    if demo.ativo(cliente_id):
        return demo.pis(id_pi)
    filtro_pi = "AND pi.id_pi = %s" if id_pi is not None else ""
    params = (cliente_id, cliente_id, SUB_STATUS_CANCELADO) + ((int(id_pi),) if id_pi is not None else ())
    rows = _fetch(
        f"""
        SELECT pi.id_pi, pi.codigo_pi_cc, pi.codigo_pi_ag, pi.titulo_pi, pi.periodo_inicio, pi.periodo_fim,
               pi.created_at, pi.updated_at, pi.id_sub_status_pi, ss.display AS sub_status,
               pi.vr_bruto_pi, pi.vr_cms_agencia, pi.vr_liquido_pi, pi.pi_tem_agencia, pi.id_cliente, pi.id_agencia,
               pi.googled_pi_princ, pi.googled_pi_pecas, pi.googled_pi_arq_ass,
               cli.nome_fantasia AS cliente_nome, ag.nome_fantasia AS agencia_nome,
               COUNT(nf.id) AS n_notas,
               COUNT(nf.id) FILTER (WHERE nf.data_pag_realizado IS NOT NULL OR nfs.descricao ILIKE 'pagamento%%') AS n_pagas
          FROM cadu_pi pi
          LEFT JOIN cadu_pi_sub_status ss ON ss.key = pi.id_sub_status_pi
          LEFT JOIN tbl_cliente cli ON cli.id_cliente = pi.id_cliente
          LEFT JOIN tbl_cliente ag ON ag.id_cliente = pi.id_agencia
          LEFT JOIN cadu_pi_nota_fiscal nf ON nf.id_pi = pi.id_pi
          LEFT JOIN cadu_pi_nota_fiscal_status nfs ON nfs.id = nf.status
         WHERE (pi.id_cliente = %s OR pi.id_agencia = %s)
           AND COALESCE(pi.id_sub_status_pi, 0) <> %s
           {filtro_pi}
         GROUP BY pi.id_pi, ss.display, cli.nome_fantasia, ag.nome_fantasia
         ORDER BY COALESCE(pi.periodo_inicio, pi.created_at::date) DESC NULLS LAST, pi.id_pi DESC
        """,
        params,
    )
    return [dict(_pi_resumo(r), contraparte=contraparte(r, cliente_id)) for r in rows]


def _pi_documentos_cliente(r) -> list[dict]:
    """Links de arquivo para o cliente (público); não expõe /cadu_pi/."""
    from aicentralv2.services.pi_local_storage import itens_documentos_pi_publicos

    pi = {
        "id_pi": r["id_pi"],
        "codigo_pi_cc": r.get("codigo_pi_cc"),
        "googled_pi_princ": r.get("googled_pi_princ"),
        "googled_pi_pecas": r.get("googled_pi_pecas"),
        "googled_pi_arq_ass": r.get("googled_pi_arq_ass"),
    }
    titulos = {
        "principal": "PI e pasta principal",
        "pecas": "Plano de mídia e peças",
        "assinados": "Documentos assinados",
    }
    out: list[dict] = []
    for item in itens_documentos_pi_publicos(pi):
        titulo = titulos.get(item.get("secao"), item["titulo"])
        url = item.get("url")
        if url and str(url).startswith(("http://", "https://", "/")):
            out.append({"titulo": titulo, "url": url})
    return out


def _pi_resumo(r) -> dict:
    return {
        "id": r["id_pi"],
        "pi": _pi_label(r),
        "titulo": _pi_titulo(r),
        "status": r["sub_status"] or "Em preparação",
        "status_id": r["id_sub_status_pi"],
        "periodo": {"inicio": _iso(r["periodo_inicio"]), "fim": _iso(r["periodo_fim"])},
        "cliente": r.get("cliente_nome") or "",
        "agencia": r.get("agencia_nome") if r.get("pi_tem_agencia") else "",
        "bruto": _brl(r["vr_bruto_pi"]),
        "comissao": _brl(r["vr_cms_agencia"]) if r.get("pi_tem_agencia") else None,
        "liquido": _brl(r["vr_liquido_pi"]),
        "n_notas": int(r.get("n_notas") or 0),
        "n_pagas": int(r.get("n_pagas") or 0),
        "atualizado_em": _iso(r["updated_at"] or r["created_at"]),
        "criado_em": _iso(r["created_at"]),
        "documentos": _pi_documentos_cliente(r),
    }


def pi_do_cliente(cliente_id, id_pi) -> dict | None:
    """Um PI do cliente: valores de venda, notas fiscais e histórico da operação."""
    encontrados = listar_pis(cliente_id, id_pi=id_pi)
    if not encontrados:
        return None
    resumo = encontrados[0]
    demonstracao = demo.eh_pi_demo(id_pi)
    notas = demo.notas(id_pi) if demonstracao else _fetch(
        """
        SELECT nf.numero_nota, nf.data_emissao, nf.valor, nf.valor_liquido, nf.mes_ref_comp,
               nf.data_pag_prevista, nf.data_pag_realizado, nfs.descricao AS status
          FROM cadu_pi_nota_fiscal nf
          LEFT JOIN cadu_pi_nota_fiscal_status nfs ON nfs.id = nf.status
         WHERE nf.id_pi = %s
         ORDER BY COALESCE(nf.data_emissao, nf.created_at) DESC
        """,
        (int(id_pi),),
    )
    resumo["notas"] = [{
        "numero": n["numero_nota"] or "—",
        "emissao": _iso(n["data_emissao"]),
        "valor": _brl(n["valor"]),
        "liquido": _brl(n["valor_liquido"]),
        "competencia": n["mes_ref_comp"] or "",
        "prevista": _iso(n["data_pag_prevista"]),
        "pago_em": _iso(n["data_pag_realizado"]),
        "status": n["status"] or ("Pagamento realizado" if n["data_pag_realizado"] else "NF emitida"),
    } for n in notas]
    resumo["faturado"] = sum(n["valor"] or 0 for n in resumo["notas"]) or None
    resumo["pago"] = sum((n["valor"] or 0) for n in resumo["notas"] if n["pago_em"] or "pagamento" in n["status"].lower()) or None
    try:
        etapas = demo.etapas(id_pi) if demonstracao else _fetch(
            "SELECT etapa, concluida_em FROM cadu_pi_operacao_etapa WHERE id_pi = %s AND concluida_em IS NOT NULL ORDER BY concluida_em",
            (int(id_pi),),
        )
    except Exception:
        logger.warning("Etapas da operação indisponíveis.", exc_info=True)
        etapas = []
    concluidas = {e["etapa"]: _iso(e["concluida_em"]) for e in etapas}
    hoje = date.today().isoformat()
    inicio, fim = resumo["periodo"]["inicio"], resumo["periodo"]["fim"]
    finalizado = resumo["status_id"] == SUB_STATUS_FINALIZADO
    pagamentos = sorted(n["pago_em"] for n in resumo["notas"] if n["pago_em"])
    # Data de encerramento: último pagamento; sem ele, a última atualização do PI (quando virou Finalizado).
    finalizado_em = (pagamentos[-1] if pagamentos else resumo["atualizado_em"]) if finalizado else None

    historico = [{"titulo": ETAPAS_CLIENTE.get(e["etapa"], "Atualização da operação"), "em": _iso(e["concluida_em"])} for e in etapas]
    # A operação nem sempre registra o início da campanha: o período do PI completa a linha do tempo.
    if "campanha_iniciada" not in concluidas and inicio and inicio[:10] <= hoje and resumo["status_id"] in (3, 4, 5):
        historico.append({"titulo": "Início da veiculação", "em": inicio})
    if fim and fim[:10] < hoje and resumo["status_id"] in (3, 4, 5):
        historico.append({"titulo": "Fim da veiculação", "em": fim})
    historico += [{"titulo": f"Nota fiscal {n['numero']} emitida", "em": n["emissao"]} for n in resumo["notas"] if n["emissao"]]
    historico += [{"titulo": f"Pagamento da nota {n['numero']} realizado", "em": n["pago_em"]} for n in resumo["notas"] if n["pago_em"]]
    if finalizado and finalizado_em:
        historico.append({"titulo": "PI finalizado", "em": finalizado_em, "final": True})
    resumo["historico"] = sorted((h for h in historico if h["em"]), key=lambda h: (h["em"][:10], bool(h.get("final"))), reverse=True)

    # Trilho de etapas com data quando houver. Finalizado conta como concluído (antes ficava "em curso").
    datas = {
        "Em aprovação": resumo.get("criado_em"),
        "Em configuração": concluidas.get("dados_validados") or concluidas.get("campanhas_configuradas"),
        "Em andamento": concluidas.get("campanha_iniciada") or (inicio if inicio and inicio[:10] <= hoje else None),
        "Em faturamento": concluidas.get("enviado_financeiro"),
        "Finalizado": finalizado_em,
    }
    atual = resumo["status"]
    if atual in ETAPAS_PI:
        i_atual = ETAPAS_PI.index(atual)
        resumo["etapas"] = [{
            "titulo": t,
            "estado": "done" if (i < i_atual or finalizado) else ("current" if i == i_atual else "todo"),
            "em": datas.get(t) if (i <= i_atual) else None,
        } for i, t in enumerate(ETAPAS_PI)]
    else:
        resumo["etapas"] = []
    return resumo


# ---------- Campanhas por status ----------

GRUPOS_CAMPANHA = {
    "andamento": ("Em andamento", ("ativa", "ativo", "em andamento")),
    "aguardando": ("Aguardando criativos", ("aguardando",)),
    "parada": ("Paradas", ("parada",)),
    "finalizadas": ("Finalizadas", ("finalizada", "finalizado", "encerrada", "encerrado")),
}


def listar_campanhas(cliente_id, projetos=None) -> dict:
    """Todas as campanhas dos PIs do cliente, agrupadas por status (canceladas ficam de fora)."""
    projetos = listar_projetos(cliente_id) if projetos is None else projetos
    grupos = {chave: [] for chave in GRUPOS_CAMPANHA}
    for p in projetos:
        for c in p["campanhas"]:
            status = (c["status"] or "").strip().lower()
            chave = next((k for k, (_r, valores) in GRUPOS_CAMPANHA.items() if status in valores), None)
            if chave is None:
                continue
            grupos[chave].append({**c, "projeto": p["titulo"], "projeto_id": p["id"], "pi": p["pi"],
                                  "contraparte": p.get("contraparte") or {"rotulo": "Agência", "nome": "—"}})
    return grupos


def ritmo_campanhas(cliente_id) -> dict:
    """Painel de campanhas no espírito da "Central de ritmo" interna, sem gasto nem previsto."""
    projetos = listar_projetos(cliente_id)
    grupos = listar_campanhas(cliente_id, projetos)
    # No ar: as que pedem atenção primeiro; dentro de cada ritmo, a menor entrega antes.
    grupos["andamento"].sort(key=lambda c: (_ORDEM_RITMO.get(c["ritmo"] or "", 3), c["pct"] if c["pct"] is not None else -1))
    no_ar = grupos["andamento"]
    pcts = [c["pct"] for c in no_ar if c["pct"] is not None]
    return {
        "grupos": grupos,
        "historico": historico_plataformas(projetos),
        "kpis": {
            "no_ar": len(no_ar),
            "aguardando": len(grupos["aguardando"]),
            "encerram_7d": sum(1 for c in no_ar if c["dias_restantes"] is not None and 0 <= c["dias_restantes"] <= 7),
            "entrega_media": round(sum(pcts) / len(pcts)) if pcts else None,
            "tempo_medio": _media([c["tempo_pct"] for c in no_ar if c["tempo_pct"] is not None]),
            "finalizadas": len(grupos["finalizadas"]),
        },
    }


# ---------- Relatórios: só PIs e campanhas em andamento ----------

SUB_STATUS_ABERTOS = (1, 2, 3, 4)  # Em aprovação, configuração, andamento, faturamento


def relatorios(cliente_id) -> list[dict]:
    """Por PI (abertos e finalizados): link público de acompanhamento, prestação de contas, dashboards
    e as campanhas do relatório (no PI aberto, as que estão no ar; no finalizado, todas com meta)."""
    from datetime import datetime
    projetos = listar_projetos(cliente_id)
    if not projetos:
        return []
    rows = _fetch(
        """
        SELECT id_pi, link_publico_token, link_publico_ativo, link_publico_expires_at, googled_pi_financ
          FROM cadu_pi WHERE id_pi = ANY(%s)
        """,
        ([p["id"] for p in projetos],),
    )
    extras = {r["id_pi"]: r for r in rows}
    saida = []
    for p in projetos:
        e = extras.get(p["id"]) or {}
        expira = e.get("link_publico_expires_at")
        link = ""
        if e.get("link_publico_token") and e.get("link_publico_ativo") and not (expira and expira < datetime.now()):
            link = f"/campanha/p/{e['link_publico_token']}"
        from aicentralv2.services.pi_local_storage import url_arquivos_para_cliente

        pi_row = {"id_pi": p["id"], "codigo_pi_cc": p.get("pi")}
        financ = url_arquivos_para_cliente(pi_row, "financeiro", _limpo(e.get("googled_pi_financ")))
        aberto = p["status_id"] in SUB_STATUS_ABERTOS
        no_ar = [c for c in p["campanhas"] if c["no_ar"]] if aberto else []
        # Sem nada no ar (finalizado ou já em faturamento): as campanhas com meta, para ver como terminaram.
        ativas = no_ar or [c for c in p["campanhas"] if c["meta"]]
        # Ritmo só faz sentido no que está no ar: campanha encerrada não "precisa de atenção".
        ritmos = {r: sum(1 for c in no_ar if c["ritmo"] == r) for r in ("adiantado", "no_ritmo", "atencao")}
        saida.append({**p, "aberto": aberto, "no_ar": bool(no_ar), "link_publico": link,
                      "dashboards": n_dashboards(ativas),
                      "prestacao": financ if financ and financ.startswith(("http://", "https://")) else "",
                      "ativas": sorted(ativas, key=lambda c: (_ORDEM_RITMO.get(c["ritmo"] or "", 3), c["nome"])),
                      "kpis": {"ativas": len(ativas),
                               "entrega_media": _media([c["pct"] for c in ativas if c["pct"] is not None]),
                               "no_ritmo": ritmos["no_ritmo"] + ritmos["adiantado"],
                               "adiantadas": ritmos["adiantado"],
                               "atencao": ritmos["atencao"]}})
    # Abertos primeiro (os com mais campanhas no ar antes); finalizados pelo fim do período, mais recentes antes.
    abertos = sorted((p for p in saida if p["aberto"]), key=lambda p: (not p["ativo"], -p["kpis"]["ativas"]))
    fechados = sorted((p for p in saida if not p["aberto"]), key=lambda p: p["periodo"]["fim"] or "", reverse=True)
    saida = abertos + fechados
    return saida


_CACHE_CONTAGEM: dict = {}


def campanhas_em_andamento(cliente_id) -> int:
    """Contagem para o selo do menu (cache de 60 s por cliente)."""
    import time
    agora = time.time()
    em, n = _CACHE_CONTAGEM.get(cliente_id, (0.0, 0))
    if agora - em < 60:
        return n
    try:
        n = sum(1 for p in listar_projetos(cliente_id) for c in p["campanhas"] if c["no_ar"])
    except Exception:
        logger.warning("Contagem de campanhas indisponível.", exc_info=True)
        n = 0
    _CACHE_CONTAGEM[cliente_id] = (agora, n)
    return n


def comparativos(pis: list[dict]) -> dict:
    """Aba "Comparar" de Relatórios: entrega final por plataforma, evolução dos PIs encerrados
    e os dados para pôr dois PIs lado a lado. Usa só o que o cliente já tem (entrega x meta)."""
    from . import plataformas as plat
    hist = historico_plataformas(pis)
    por_plataforma = sorted(({"nome": k, "logo": plat.logo(k), "iniciais": plat.iniciais(k), **v} for k, v in hist.items()),
                            key=lambda x: (-x["n"], x["nome"]))
    encerrados = sorted((p for p in pis if p.get("status_id") == SUB_STATUS_FINALIZADO and p.get("pct") is not None),
                        key=lambda p: p["periodo"]["fim"] or "")
    evolucao = [{"id": p["id"], "pi": p["pi"], "titulo": p["titulo"], "fim": p["periodo"]["fim"], "pct": p["pct"]}
                for p in encerrados[-12:]]

    def dias(p):
        try:
            return (date.fromisoformat(p["periodo"]["fim"][:10]) - date.fromisoformat(p["periodo"]["inicio"][:10])).days + 1
        except (TypeError, ValueError):
            return None

    escolhas = []
    for p in pis:
        camps = [c for c in p.get("campanhas") or [] if c.get("meta")]
        if not camps:
            continue
        grupos: dict[str, list] = {}
        for c in camps:
            if c.get("pct") is not None:
                grupos.setdefault(c["plataforma"] or "Outras", []).append(c["pct"])
        escolhas.append({
            "id": p["id"], "pi": p["pi"], "titulo": p["titulo"], "status": p["status"], "pct": p.get("pct"),
            "n_campanhas": len(camps), "dias": dias(p),
            "periodo": f"{(p['periodo']['inicio'] or '')[8:10]}/{(p['periodo']['inicio'] or '')[5:7]}/{(p['periodo']['inicio'] or '')[:4]}"
                       f" a {(p['periodo']['fim'] or '')[8:10]}/{(p['periodo']['fim'] or '')[5:7]}/{(p['periodo']['fim'] or '')[:4]}",
            "plataformas": {k: round(sum(v) / len(v)) for k, v in grupos.items()},
            "aberto": p.get("status_id") in SUB_STATUS_ABERTOS,
        })
    return {"por_plataforma": por_plataforma, "evolucao": evolucao, "escolhas": escolhas,
            "media_pis": media_pis_encerrados(pis), "n_campanhas": sum(x["n"] for x in por_plataforma)}
