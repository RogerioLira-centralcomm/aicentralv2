import pytest

from aicentralv2.area_cliente.looker_csv import ler_tabela_diaria
from aicentralv2.campanha_looker_import import montar_diarios
from tests.test_looker_csv import CSV_REAL


def test_diarios_acumulam_impressoes_e_guardam_o_incremento():
    linhas = ler_tabela_diaria(CSV_REAL)
    diarios, total = montar_diarios(linhas, "impressoes", 183, 366)
    assert total == 11538030
    assert len(diarios) == 13
    assert diarios[0] == {"id_pi": 183, "id_campanha": 366, "data_evento": "2026-11-25",
                          "atingido": "11184", "gasto": None, "dif_atingido": "11184", "dif_gasto": None}
    assert diarios[1]["atingido"] == str(11184 + 907042)
    assert diarios[-1]["atingido"] == "11538030"


def test_cliques_usam_a_coluna_de_cliques():
    diarios, total = montar_diarios(ler_tabela_diaria(CSV_REAL), "cliques", 183, 366)
    assert total == 13738
    assert diarios[-1]["atingido"] == "13738"


def test_metrica_desconhecida_levanta_erro():
    with pytest.raises(ValueError):
        montar_diarios(ler_tabela_diaria(CSV_REAL), "gasto", 183, 366)
