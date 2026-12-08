"""Leitura do CSV da tabela diária exportada do Looker Studio (Exportar gráfico > Exportar dados).

Formato esperado (exportado pelo próprio Looker, em português):
    Day,Impr.,Clicks
    25 de nov. de 2026,11184,12
    ...
    Total geral (não vem no CSV; é a soma das linhas)
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date

_MESES = {"jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
          "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12}
_DATA_PT = re.compile(r"^\s*(\d{1,2}) de ([a-zçÇ]{3})\.? de (\d{4})\s*$")
_COLUNAS = ("Day", "Impr.", "Clicks")


def data_em_portugues(texto: str) -> date:
    """'25 de nov. de 2026' -> date(2026, 11, 25). Levanta ValueError se não reconhecer."""
    m = _DATA_PT.match(texto or "")
    if not m:
        raise ValueError(f"Data não reconhecida: {texto!r}")
    mes = _MESES.get(m.group(2).lower()[:3])
    if mes is None:
        raise ValueError(f"Mês não reconhecido: {texto!r}")
    return date(int(m.group(3)), mes, int(m.group(1)))


def ler_tabela_diaria(conteudo: str) -> list[dict]:
    """Linhas diárias do CSV: [{"data": "2026-11-25", "impressoes": 11184, "cliques": 12}, ...].

    Ignora a linha de total se ela existir. Levanta ValueError se o cabeçalho não bater.
    """
    leitor = csv.DictReader(io.StringIO(conteudo))
    if tuple(leitor.fieldnames or ()) != _COLUNAS:
        raise ValueError(f"Cabeçalho inesperado: {leitor.fieldnames}")
    linhas = []
    for linha in leitor:
        dia = (linha["Day"] or "").strip()
        if not dia or dia.lower().startswith("total"):
            continue
        linhas.append({
            "data": data_em_portugues(dia).isoformat(),
            "impressoes": int(linha["Impr."].replace(".", "")),
            "cliques": int(linha["Clicks"].replace(".", "")),
        })
    return linhas


def totais(linhas: list[dict]) -> dict:
    """Soma das linhas diárias (o total do Looker não vem no CSV)."""
    return {
        "impressoes": sum(l["impressoes"] for l in linhas),
        "cliques": sum(l["cliques"] for l in linhas),
        "dias": len(linhas),
    }
