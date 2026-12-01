"""Exporta tabelão de campanhas PI (últimos 6 meses) para Excel."""
from __future__ import annotations

import os
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from openpyxl import Workbook
from openpyxl.styles import Font

from aicentralv2 import create_app
from aicentralv2.campanha_pi_metrics import (
    anexar_preco_metrica_campanha,
    parse_brl_float,
    parse_volume_float,
    sigla_metrica_preco,
)

QUERY = """
SELECT
    c.id_campanha,
    c.id_pi,
    c.nome_campanha,
    c.obj_contratados,
    c.mes_ref_comp,
    c.periodo_inicio,
    c.periodo_fim,
    c.valor_plataforma,
    c.valor_total_plataforma,
    c.custo_midia_orcado,
    c.preco_unitario_orcado,
    c.totalizador_gasto,
    c.totalizador_atingido,
    c.perc_margem_cc,
    c.perc_tech_fee,
    c.perc_com_vendas,
    c.perc_pl_incentivos,
    c.perc_impostos,
    c.val_margem_cc,
    c.val_tech_fee,
    c.val_com_vendas,
    c.val_pl_incentivos,
    c.val_impostos,
    cli.nome_fantasia AS cliente_nome,
    COALESCE(
        NULLIF(TRIM(obj.descricao), ''),
        linha_cot.kpi_nome,
        aud_cot.kpi_nome
    ) AS objetivo_nome,
    st.descricao AS status_campanha_nome,
    pi.codigo_pi_cc AS codigo_pi,
    pi.titulo_pi,
    pi.id_status_pi,
    pi_status.descricao AS status_pi_nome,
    pi_sub.display AS sub_status_pi_nome,
    cli_ag.nome_fantasia AS agencia_nome,
    plt.descricao AS plataforma_nome,
    COALESCE(linha_cot.formato, plt.descricao) AS formato,
    linha_cot.praca AS praca,
    COALESCE(
        NULLIF(TRIM(obj.descricao), ''),
        linha_cot.kpi_nome,
        aud_cot.kpi_nome
    ) AS kpi_nome,
    linha_cot.valor_unitario_tabela AS cot_valor_unitario_tabela,
    linha_cot.perc_margem_cc AS cot_perc_margem_cc,
    linha_cot.val_margem_cc AS cot_val_margem_cc,
    fech_c.gasto_previsto AS fech_gasto_previsto,
    fech_c.gasto_realizado AS fech_gasto_realizado,
    fech_c.preco_unitario_orcado AS fech_preco_unitario_orcado,
    fech_c.preco_unitario_realizado AS fech_preco_unitario_realizado,
    fech_c.pct_gasto AS fech_pct_gasto,
    fech_c.pct_objetivo AS fech_pct_objetivo
FROM cadu_pi_campanha c
LEFT JOIN tbl_cliente cli ON c.id_cliente = cli.id_cliente
LEFT JOIN cadu_pi_camp_objetivos obj ON c.id_objetivos_campanha = obj.id_objetivos_campanha
LEFT JOIN cadu_pi_camp_status st ON c.id_status = st.id
LEFT JOIN cadu_pi_camp_plataforma plt ON c.id_plataforma = plt.id_plataforma
LEFT JOIN cadu_pi pi ON c.id_pi = pi.id_pi
LEFT JOIN tbl_cliente cli_ag ON pi.id_agencia = cli_ag.id_cliente
LEFT JOIN cadu_pi_aux_status pi_status ON pi.id_status_pi = pi_status.id
LEFT JOIN cadu_pi_sub_status pi_sub ON pi.id_sub_status_pi = pi_sub.key
LEFT JOIN LATERAL (
    SELECT
        COALESCE(
            NULLIF(TRIM(l.formato_compra), ''),
            NULLIF(TRIM(l.formato), ''),
            NULLIF(TRIM(l.formatos::text), '')
        ) AS formato,
        NULLIF(TRIM(l.praca), '') AS praca,
        COALESCE(
            NULLIF(TRIM(obj_l.descricao), ''),
            NULLIF(TRIM(l.objetivo_kpi), '')
        ) AS kpi_nome,
        l.valor_unitario_tabela,
        l.perc_margem_cc,
        l.val_margem_cc
    FROM cadu_cotacao_linhas l
    LEFT JOIN cadu_pi_camp_objetivos obj_l
        ON l.id_objetivo_kpi = obj_l.id_objetivos_campanha
    WHERE l.cotacao_id = pi.cotacao_id
      AND COALESCE(l.is_deleted, false) = false
      AND COALESCE(l.is_subtotal, false) = false
      AND COALESCE(l.is_header, false) = false
      AND pi.cotacao_id IS NOT NULL
      AND (
        TRIM(COALESCE(l.segmentacao, '')) = TRIM(COALESCE(c.nome_campanha, ''))
        OR TRIM(COALESCE(l.detalhamento, '')) = TRIM(COALESCE(c.nome_campanha, ''))
        OR TRIM(COALESCE(l.pedido_sugestao, '')) = TRIM(COALESCE(c.nome_campanha, ''))
      )
    LIMIT 1
) linha_cot ON true
LEFT JOIN LATERAL (
    SELECT COALESCE(
        NULLIF(TRIM(obj_a.descricao), ''),
        NULLIF(TRIM(a.audiencia_calculo_kpi), '')
    ) AS kpi_nome
    FROM cadu_cotacao_audiencias a
    LEFT JOIN cadu_pi_camp_objetivos obj_a
        ON a.id_audiencia_calculo_kpi = obj_a.id_objetivos_campanha
    WHERE a.cotacao_id = pi.cotacao_id
      AND pi.cotacao_id IS NOT NULL
      AND TRIM(COALESCE(a.audiencia_nome, '')) = TRIM(COALESCE(c.nome_campanha, ''))
    LIMIT 1
) aud_cot ON true
LEFT JOIN LATERAL (
    SELECT
        rc.gasto_previsto,
        rc.gasto_realizado,
        rc.preco_unitario_orcado,
        rc.preco_unitario_realizado,
        rc.pct_gasto,
        rc.pct_objetivo
    FROM cadu_pi_resultado_campanha rc
    WHERE rc.id_campanha = c.id_campanha
    ORDER BY rc.versao DESC
    LIMIT 1
) fech_c ON true
WHERE COALESCE(pi.id_sub_status_pi, 0) <> 1
  AND COALESCE(
        c.periodo_fim,
        c.periodo_inicio,
        (DATE_TRUNC('month', c.mes_ref))::date,
        c.created_at::date
      ) >= (CURRENT_DATE - INTERVAL '6 months')
ORDER BY pi.codigo_pi_cc NULLS LAST, pi.id_pi, c.id_campanha
"""

HEADER = [
    "ID campanha",
    "PI",
    "Título PI",
    "Status PI",
    "Substatus PI",
    "Competência",
    "Período início",
    "Período fim",
    "Campanha",
    "Cliente",
    "Agência",
    "Plataforma",
    "Praça",
    "Formato",
    "KPI",
    "Status campanha",
    "Volume meta (orcado)",
    "Volume atingido (realizado)",
    "% objetivo",
    "Valor plataforma (orcado)",
    "Custo mídia orcado",
    "Gasto mídia (realizado)",
    "% gasto vs orçado mídia",
    "Saving mídia (orcado − realizado)",
    "Preço unit. orçado",
    "Preço unit. realizado",
    "Valor KPI orçado (sigla)",
    "Valor KPI realizado (sigla)",
    "% margem CC (campanha)",
    "R$ margem CC (campanha)",
    "% tech fee",
    "R$ tech fee",
    "% com. vendas",
    "R$ com. vendas",
    "% PL incentivos",
    "R$ PL incentivos",
    "% impostos",
    "R$ impostos",
    "Cotação: valor unit. tabela",
    "Cotação: % margem CC",
    "Cotação: R$ margem CC",
    "Fechamento: gasto previsto",
    "Fechamento: gasto realizado",
    "Fechamento: preço unit. orçado",
    "Fechamento: preço unit. realizado",
    "Fechamento: % gasto",
    "Fechamento: % objetivo",
]


def _fmt_num(value, decimals=2):
    if value is None or value == "":
        return ""
    try:
        n = float(value)
    except (TypeError, ValueError):
        return value
    if decimals == 0:
        s = f"{n:,.0f}"
    else:
        s = f"{n:,.{decimals}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def _fmt_valor_kpi(preco, kpi_ref, modalidade):
    if preco is None:
        return ""
    sigla = sigla_metrica_preco(kpi_ref, modalidade)
    valor = _fmt_num(preco)
    if sigla and sigla != "—":
        return f"{sigla} R$ {valor}"
    return f"R$ {valor}"


def _row_from_campanha(c: dict) -> list:
    meta = parse_volume_float(c.get("obj_contratados"))
    ating = parse_volume_float(c.get("totalizador_atingido"))
    custo_orc = parse_brl_float(c.get("custo_midia_orcado")) or parse_brl_float(
        c.get("custo_midia_previsto")
    )
    gasto = parse_brl_float(c.get("totalizador_gasto")) or 0
    saving = None
    if custo_orc and custo_orc > 0 and gasto >= 0:
        saving = round(custo_orc - gasto, 2)

    kpi_ref = c.get("objetivo_nome") or c.get("kpi_nome")

    return [
        c.get("id_campanha"),
        c.get("codigo_pi") or "",
        c.get("titulo_pi") or "",
        c.get("status_pi_nome") or "",
        c.get("sub_status_pi_nome") or "",
        (c.get("mes_ref_comp") or "").strip(),
        _cell(c.get("periodo_inicio")),
        _cell(c.get("periodo_fim")),
        c.get("nome_campanha") or "",
        c.get("cliente_nome") or "",
        c.get("agencia_nome") or "",
        c.get("plataforma_nome") or "",
        c.get("praca") or "",
        c.get("formato") or "",
        c.get("kpi_nome") or "",
        c.get("status_campanha_nome") or "",
        _fmt_num(meta, 0) if meta > 0 else "",
        _fmt_num(ating, 0) if ating > 0 else "",
        _fmt_num(c.get("pct_objetivo"), 1) if c.get("pct_objetivo") is not None else "",
        _fmt_num(parse_brl_float(c.get("valor_plataforma"))),
        _fmt_num(custo_orc),
        _fmt_num(gasto) if gasto > 0 else "",
        _fmt_num(c.get("pct_custo_midia"), 1) if c.get("pct_custo_midia") else "",
        _fmt_num(saving) if saving is not None else "",
        _fmt_num(c.get("preco_unitario_orcado_brl")),
        _fmt_num(c.get("preco_unitario_realizado_brl")),
        _fmt_valor_kpi(
            c.get("preco_unitario_orcado_brl"),
            kpi_ref,
            c.get("preco_metrica_modalidade"),
        ),
        _fmt_valor_kpi(
            c.get("preco_metrica_brl"),
            kpi_ref,
            c.get("preco_metrica_modalidade"),
        ),
        c.get("perc_margem_cc") if c.get("perc_margem_cc") is not None else "",
        c.get("val_margem_cc") or "",
        c.get("perc_tech_fee") if c.get("perc_tech_fee") is not None else "",
        c.get("val_tech_fee") or "",
        c.get("perc_com_vendas") if c.get("perc_com_vendas") is not None else "",
        c.get("val_com_vendas") or "",
        c.get("perc_pl_incentivos") if c.get("perc_pl_incentivos") is not None else "",
        c.get("val_pl_incentivos") or "",
        c.get("perc_impostos") if c.get("perc_impostos") is not None else "",
        c.get("val_impostos") or "",
        _fmt_num(c.get("cot_valor_unitario_tabela"), 4),
        c.get("cot_perc_margem_cc") if c.get("cot_perc_margem_cc") is not None else "",
        c.get("cot_val_margem_cc") if c.get("cot_val_margem_cc") is not None else "",
        _fmt_num(c.get("fech_gasto_previsto")),
        _fmt_num(c.get("fech_gasto_realizado")),
        _fmt_num(c.get("fech_preco_unitario_orcado"), 4),
        _fmt_num(c.get("fech_preco_unitario_realizado"), 4),
        _fmt_num(c.get("fech_pct_gasto"), 1),
        _fmt_num(c.get("fech_pct_objetivo"), 1),
    ]


def main() -> Path:
    app = create_app()
    out_dir = ROOT / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    out_path = out_dir / f"campanhas_performance_6m_{stamp}.xlsx"

    with app.app_context():
        from aicentralv2 import db as dbmod

        conn = dbmod.get_db()
        with conn.cursor() as cursor:
            cursor.execute(QUERY)
            raw = cursor.fetchall() or []

        rows = []
        for row in raw:
            enriched = anexar_preco_metrica_campanha(dict(row))
            rows.append(_row_from_campanha(enriched))

    wb = Workbook()
    ws = wb.active
    ws.title = "Campanhas 6m"
    ws.append(HEADER)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in rows:
        ws.append([_cell(v) for v in row])
    ws.append([])
    ws.append(["TOTAL", "", "", "", "", "", "", "", f"{len(rows)} campanha(s)"])

    wb.save(out_path)
    print(out_path)
    print(f"Linhas: {len(rows)}")
    return out_path


if __name__ == "__main__":
    main()