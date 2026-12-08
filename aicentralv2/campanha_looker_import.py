"""Importação do CSV diário do Looker Studio para os diários de uma campanha PI.

Cada linha do CSV vira um diário com o `atingido` acumulado até aquele dia, que é o formato
que a tela de diários e o totalizador da campanha já usam. O gasto não vem no CSV e fica vazio.
"""
from __future__ import annotations

METRICAS = {
    "impressoes": ("Impressões", "impressoes"),
    "cliques": ("Cliques", "cliques"),
}


def montar_diarios(linhas: list[dict], metrica: str, id_pi: int, id_campanha: int) -> tuple[list[dict], int]:
    """Converte as linhas diárias em diários. Retorna (diarios, total_acumulado).

    `metrica` é "impressoes" ou "cliques", escolhida pelo usuário (é o KPI da campanha).
    """
    if metrica not in METRICAS:
        raise ValueError(f"Métrica desconhecida: {metrica!r}")
    chave = METRICAS[metrica][1]
    acumulado = 0
    diarios = []
    for linha in sorted(linhas, key=lambda l: l["data"]):
        dia = linha[chave]
        acumulado += dia
        diarios.append({
            "id_pi": id_pi,
            "id_campanha": id_campanha,
            "data_evento": linha["data"],
            "atingido": str(acumulado),
            "gasto": None,
            "dif_atingido": str(dia),
            "dif_gasto": None,
        })
    return diarios, acumulado
