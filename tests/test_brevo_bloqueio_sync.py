import unittest
from unittest import mock
from urllib.parse import unquote

from aicentralv2.services import brevo_contatos_sync as sync
from aicentralv2.services.brevo_contatos_sync import Desejado, bloqueados_na_brevo, sincronizar


class _Resp:
    def __init__(self, status, corpo=None):
        self.status_code = status
        self._corpo = corpo or {}
        self.ok = 200 <= status < 300

    def json(self):
        return self._corpo


class _Service:
    _headers = {}
    _api_key = "chave-de-teste"


class BloqueadosNaBrevoTest(unittest.TestCase):
    def setUp(self):
        sync._bloqueio_cache.clear()

    def test_marca_quem_esta_bloqueado_e_cacheia(self):
        respostas = {
            "a@x.com": _Resp(200, {"emailBlacklisted": True, "statistics": {"hardBounces": [{"campaignId": 1}]}}),
            "b@x.com": _Resp(200, {"emailBlacklisted": False, "statistics": {}}),
            "c@x.com": _Resp(404),
            "d@x.com": _Resp(200, {"emailBlacklisted": True, "statistics": {}}),  # bloqueado sem motivo
        }
        with mock.patch.object(sync.requests, "get", side_effect=lambda url, **k: respostas[unquote(url.rsplit("/", 1)[-1])]) as get:
            emails = ["a@x.com", "b@x.com", "c@x.com", "d@x.com"]
            self.assertEqual(bloqueados_na_brevo(_Service(), emails), {"a@x.com"})  # d: sem motivo, segue apto
            self.assertEqual(get.call_count, 4)
            bloqueados_na_brevo(_Service(), emails)
            self.assertEqual(get.call_count, 4)  # tudo veio do cache

    def test_erro_na_consulta_levanta_em_vez_de_liberar(self):
        with mock.patch.object(sync.requests, "get", return_value=_Resp(500)):
            with self.assertRaises(RuntimeError):
                bloqueados_na_brevo(_Service(), ["a@x.com"])


class SincronizarBloqueadosTest(unittest.TestCase):
    def setUp(self):
        sync._bloqueio_cache.clear()

    def test_bloqueado_nao_entra_e_sai_da_lista_de_executivo(self):
        desejado = {
            "ok@x.com": Desejado("ok@x.com", "Ok", "leads", "João"),
            "bloq@x.com": Desejado("bloq@x.com", "Bloq", "leads", "João"),
        }
        membros = {lid: set() for lid in sync.LISTAS_EXECUTIVO | {21}}
        membros[34] = {"bloq@x.com"}
        with mock.patch.object(sync, "bloqueados_na_brevo", return_value={"bloq@x.com"}), \
                mock.patch.object(sync, "membros_da_lista", side_effect=lambda s, lid: membros.get(lid, set())):
            res = sincronizar(None, _Service(), aplicar=False, coletado=(desejado, 0))
        self.assertEqual(res["bloqueados_na_brevo"], 1)
        self.assertEqual(res["plano"]["entradas_por_lista"], {34: 1})
        self.assertEqual(res["plano"]["saidas_por_lista"], {34: 1})
        self.assertIn("bloq@x.com", desejado)  # o retrato de quem chamou não foi alterado


if __name__ == "__main__":
    unittest.main()
