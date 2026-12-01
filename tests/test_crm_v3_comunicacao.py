from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from flask import Flask
from jinja2 import ChoiceLoader, DictLoader, FileSystemLoader

from aicentralv2 import crm_v3_comunicacao as com

ROOT = Path(__file__).resolve().parents[1]
BASE = "{% block content %}{% endblock %}{% block styles %}{% endblock %}"
JS = ROOT / "aicentralv2/static/js/crm_v3_comunicacao.js"

CONTAS = [
    {"id_cliente": 1, "nome_fantasia": "Agência Beta", "agencia_key": True, "classificacao_cliente": "Ativo"},
    {"id_cliente": 2, "nome_fantasia": "Marca Alfa", "agencia_display": "Não", "classificacao_cliente": "Prospecção"},
    {"id_cliente": 3, "nome_fantasia": "", "razao_social": "Agência Zeta LTDA", "agencia_display": "Sim"},
]
PESSOAS = [
    {"id_contato_cliente": 10, "id_cliente": 1, "nome_completo": "Ana", "email": " Ana@Beta.com ", "cargo": "Mídia"},
    {"id_contato_cliente": 11, "id_cliente": 1, "nome_completo": "Bia", "email": "", "cargo": None},
    {"id_contato_cliente": 12, "id_cliente": 1, "nome_completo": "Caio", "email": "caio@centralcomm.media"},
    {"id_contato_cliente": 13, "id_cliente": 1, "nome_completo": "Duda", "email": "sair@beta.com"},
    {"id_contato_cliente": 14, "id_cliente": 1, "nome_completo": "Edu", "email": "voltou@beta.com"},
    {"id_contato_cliente": 15, "id_cliente": 3, "nome_completo": "Fê", "email": "ana@beta.com"},
    {"id_contato_cliente": 16, "id_cliente": 2, "nome_completo": "Gil", "email": "gil@alfa"},
    {"id_contato_cliente": 99, "id_cliente": 42, "nome_completo": "Fora", "email": "fora@x.com"},
]
VINCULOS = [
    {"id_agencia_cliente": 1, "id_cliente": 2, "agencia_nome": "Agência Beta", "cliente_nome": "Marca Alfa"},
    {"id_agencia_cliente": 1, "id_cliente": 50, "agencia_nome": "Agência Beta", "cliente_nome": "Outra Marca"},
]


class MontarCarteiraTest(TestCase):
    def setUp(self):
        self.r = com.montar_carteira(CONTAS, PESSOAS, VINCULOS, optout=["SAIR@beta.com"], invalidos=["voltou@beta.com"])
        self.por_id = {c["id"]: c for c in self.r["contas"]}

    def test_tipo_nome_e_ordem(self):
        self.assertEqual([c["nome"] for c in self.r["contas"]], ["Agência Beta", "Agência Zeta LTDA", "Marca Alfa"])
        self.assertEqual(self.por_id[1]["tipo"], "agencia")
        self.assertEqual(self.por_id[2]["tipo"], "cliente")
        self.assertEqual(self.por_id[3]["tipo"], "agencia")
        self.assertEqual(self.por_id[3]["classificacao"], "Prospecção")

    def test_vinculos_por_lado(self):
        self.assertEqual(self.por_id[1]["vinculados"], ["Marca Alfa", "Outra Marca"])
        self.assertEqual(self.por_id[2]["vinculados"], ["Agência Beta"])

    def test_motivos_de_exclusao(self):
        motivos = {p["id"]: p["motivo"] for c in self.r["contas"] for p in c["pessoas"]}
        self.assertEqual(motivos[10], None)
        self.assertEqual(motivos[11], "sem_email")
        self.assertEqual(motivos[12], "interno")
        self.assertEqual(motivos[13], "descadastrado")
        self.assertEqual(motivos[14], "bounce")
        self.assertEqual(motivos[15], "repetido")
        self.assertEqual(motivos[16], "email_invalido")
        self.assertNotIn(99, motivos)

    def test_repetido_aponta_a_primeira_conta_e_email_normalizado(self):
        fe = next(p for p in self.por_id[3]["pessoas"] if p["id"] == 15)
        self.assertEqual(fe["repetido_em"], "Agência Beta")
        ana = next(p for p in self.por_id[1]["pessoas"] if p["id"] == 10)
        self.assertEqual(ana["email"], "ana@beta.com")
        self.assertTrue(ana["elegivel"])

    def test_elegiveis_primeiro_e_resumo(self):
        self.assertEqual(self.por_id[1]["pessoas"][0]["id"], 10)
        self.assertEqual(self.por_id[1]["elegiveis"], 1)
        self.assertEqual(self.r["resumo"]["agencia"], {"contas": 2, "contas_com_email": 1, "pessoas_elegiveis": 1})
        self.assertEqual(self.r["resumo"]["cliente"], {"contas": 1, "contas_com_email": 0, "pessoas_elegiveis": 0})


def _app():
    app = Flask(__name__)
    app.secret_key = "t"
    app.jinja_loader = ChoiceLoader([
        DictLoader({"base_erp.html": BASE}),
        FileSystemLoader(str(ROOT / "aicentralv2" / "templates")),
    ])
    app.register_blueprint(com.bp)
    app.add_url_rule("/", "index", lambda: "home")
    return app


EXECS = [
    {"id": 52, "nome": "Exec Um", "email": "um@centralcomm.media"},
    {"id": 5, "nome": "Exec Dois", "email": "dois@centralcomm.media"},
]
ADMIN = {"user_id": 1, "is_centralcomm": True, "user_type": "admin"}


class RotasTest(TestCase):
    def _cliente(self, **sessao):
        client = _app().test_client()
        if sessao:
            with client.session_transaction() as s:
                s.update(sessao)
        return client

    def test_pagina_exige_login(self):
        self.assertEqual(self._cliente().get("/crm-v3/comunicacao").status_code, 302)

    def test_api_exige_equipe_centralcomm(self):
        resp = self._cliente(user_id=1, is_centralcomm=False).get("/crm-v3/api/comunicacao/carteira?executivo=52")
        self.assertEqual(resp.status_code, 403)

    @patch.object(com, "_executivos", return_value=EXECS)
    def test_pagina_renderiza_e_preseleciona_o_executivo_logado(self, _):
        html = self._cliente(user_id=52, is_centralcomm=True).get("/crm-v3/comunicacao").get_data(as_text=True)
        self.assertIn('id="crm-com-contas"', html)
        self.assertIn('data-executivo-inicial="52"', html)
        self.assertIn("js/crm_v3_comunicacao.js", html)

    @patch.object(com, "_executivos", return_value=EXECS)
    def test_api_valida_executivo(self, _):
        c = self._cliente(**ADMIN)
        self.assertEqual(c.get("/crm-v3/api/comunicacao/carteira").status_code, 400)
        self.assertEqual(c.get("/crm-v3/api/comunicacao/carteira?executivo=7").status_code, 404)

    @patch.object(com, "carregar_carteira", return_value={"contas": [], "resumo": {}})
    @patch.object(com, "_executivos", return_value=EXECS)
    def test_api_devolve_carteira(self, _execs, carregar):
        resp = self._cliente(**ADMIN).get("/crm-v3/api/comunicacao/carteira?executivo=52")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertEqual(body["data"]["executivo"]["email"], "um@centralcomm.media")
        carregar.assert_called_once_with(52)

    @patch.object(com, "_executivos", return_value=EXECS)
    def test_admin_ve_todos_os_executivos(self, _):
        html = self._cliente(**ADMIN).get("/crm-v3/comunicacao").get_data(as_text=True)
        self.assertIn("Exec Um", html)
        self.assertIn("Exec Dois", html)

    @patch.object(com, "carregar_carteira", return_value={"contas": [], "resumo": {}})
    @patch.object(com, "_executivos", return_value=EXECS)
    def test_executivo_ve_so_a_propria_carteira(self, _execs, carregar):
        c = self._cliente(user_id=52, is_centralcomm=True, user_type="usuario")
        html = c.get("/crm-v3/comunicacao").get_data(as_text=True)
        self.assertIn("Exec Um", html)
        self.assertNotIn("Exec Dois", html)
        self.assertEqual(c.get("/crm-v3/api/comunicacao/carteira?executivo=52").status_code, 200)
        self.assertEqual(c.get("/crm-v3/api/comunicacao/carteira?executivo=5").status_code, 403)
        carregar.assert_called_once_with(52)

    def test_js_escapa_dados_antes_de_inserir_html(self):
        js = JS.read_text()
        self.assertIn("function esc(valor)", js)
        self.assertIn("esc(p.email)", js)
        self.assertIn("esc(c.nome)", js)
