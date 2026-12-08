from datetime import date

import pytest

from aicentralv2.area_cliente.looker_csv import data_em_portugues, ler_tabela_diaria, totais

CSV_REAL = """Day,Impr.,Clicks
25 de nov. de 2026,11184,12
26 de nov. de 2026,907042,980
27 de nov. de 2026,1079890,1320
28 de nov. de 2026,1589492,1923
29 de nov. de 2026,2184745,2954
30 de nov. de 2026,2129168,2437
1 de dez. de 2026,1075334,1272
2 de dez. de 2026,557070,518
3 de dez. de 2026,381420,431
4 de dez. de 2026,387548,367
5 de dez. de 2026,355475,413
6 de dez. de 2026,352274,460
7 de dez. de 2026,527388,651
"""


def test_data_em_portugues():
    assert data_em_portugues("25 de nov. de 2026") == date(2026, 11, 25)
    assert data_em_portugues("1 de dez. de 2026") == date(2026, 12, 1)
    with pytest.raises(ValueError):
        data_em_portugues("2026-11-25")


def test_ler_csv_real_bate_com_o_total_do_dashboard():
    linhas = ler_tabela_diaria(CSV_REAL)
    assert len(linhas) == 13
    assert linhas[0] == {"data": "2026-11-25", "impressoes": 11184, "cliques": 12}
    t = totais(linhas)
    assert t == {"impressoes": 11538030, "cliques": 13738, "dias": 13}


def test_ignora_linha_de_total_e_rejeita_cabecalho_errado():
    assert len(ler_tabela_diaria(CSV_REAL + "Total geral,11538030,13738\n")) == 13
    with pytest.raises(ValueError):
        ler_tabela_diaria("Dia,Impressoes\n25 de nov. de 2026,1\n")
