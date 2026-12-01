import json
from unittest import TestCase
from unittest.mock import patch

from aicentralv2 import crm_v3_comunicacao as com
from aicentralv2 import crm_v3_comunicacao_ia as ia
from tests.test_crm_v3_comunicacao import ADMIN, EXECS, _app

OFERTA = {"nome": "PDOOH MAX", "resumo": "Mídia programática em telas", "provas": "1.200 telas em 40 cidades", "link": ""}
AGENCIA = {"id": 1, "nome": "Agência Beta", "tipo": "agencia", "classificacao": "Ativo",
           "vinculados": ["Marca Alfa", "Marca Gama"], "historico": [{"titulo": "Sicoob Novembro", "periodo": "nov/2026"}]}
CLIENTE = {"id": 2, "nome": "Marca Alfa", "tipo": "cliente", "classificacao": "Prospecção", "vinculados": [], "historico": []}

BOM = ("{primeiro_nome}, a Marca Alfa e a Marca Gama podem aparecer em **1.200 telas**.\n\n"
       "O PDOOH MAX cobre **40 cidades** com compra programática.\n\n"
       "Funciona para campanhas de varejo e serviço.\n\n"
       "Faz sentido marcarmos uma conversa esta semana?")


def _resposta(assunto, corpo):
    return json.dumps({"assunto": assunto, "corpo": corpo}, ensure_ascii=False)


class ValidarTest(TestCase):
    fontes = ia.fontes_numericas(AGENCIA, OFERTA)

    def test_texto_bom_passa(self):
        self.assertEqual(ia.validar("Telas para seus clientes", BOM, fontes_numericas=self.fontes), [])

    def test_conta_palavras_e_paragrafos(self):
        longo = "\n\n".join(["palavra " * 40] * 4)
        problemas = ia.validar("A", longo, fontes_numericas=self.fontes, max_palavras=ia.MAX_PALAVRAS)
        self.assertTrue(any("160 palavras" in p for p in problemas), problemas)
        problemas = ia.validar("A", "um\n\ndois", fontes_numericas=self.fontes)
        self.assertTrue(any("2 parágrafos" in p for p in problemas), problemas)

    def test_barra_apresentacao_e_numero_inventado(self):
        corpo = BOM.replace("O PDOOH MAX", "Meu nome é Demetrius e o PDOOH MAX").replace("40 cidades", "55 cidades")
        problemas = ia.validar("A", corpo, fontes_numericas=self.fontes)
        self.assertTrue(any("apresenta" in p for p in problemas), problemas)
        self.assertTrue(any("55" in p for p in problemas), problemas)

    def test_barra_saudacao_extra(self):
        corpo = "{primeiro_nome},\n\nAssociação dos Lojistas do Portal Auto Shopping,\n\n" + BOM.split("\n\n", 1)[1]
        problemas = ia.validar("A", corpo, fontes_numericas=self.fontes)
        self.assertTrue(any("saudação extra" in p for p in problemas), problemas)
        cta_curta = BOM.replace("Faz sentido marcarmos uma conversa esta semana?", "Conversamos amanhã?")
        self.assertEqual(ia.validar("A", cta_curta, fontes_numericas=self.fontes), [])

    def test_abertura_generica_do_apolo_e_barrada(self):
        generico = ("{primeiro_nome},\n\nAumente o alcance das campanhas dos seus clientes com o PDOOH MAX. Com um CPM "
                    "médio 30% menor, você otimiza o orçamento.\n\nCom 1.200 telas em 40 cidades, a campanha fica ativa.\n\n"
                    "Imagine a Marca Alfa com segmentação precisa.\n\nPodemos marcar 15 minutos esta semana?")
        problemas = ia.validar("A", generico, fontes_numericas=self.fontes + " 30 15",
                               ancoras=ia.ancoras_da_conta(AGENCIA))
        self.assertTrue(any("abertura é genérica" in p for p in problemas), problemas)

    def test_primeiro_paragrafo_precisa_citar_a_conta(self):
        sem_conta = BOM.replace("a Marca Alfa e a Marca Gama podem aparecer", "suas campanhas podem aparecer")
        problemas = ia.validar("A", sem_conta, fontes_numericas=self.fontes, ancoras=ia.ancoras_da_conta(AGENCIA))
        self.assertTrue(any("não cita a conta" in p for p in problemas), problemas)
        # citar a própria conta, um cliente dela ou uma campanha recente vale
        for trecho in ("a Agência Beta pode aparecer", "a Marca Gama pode aparecer", "depois do Sicoob Novembro, vale aparecer"):
            ok = BOM.replace("a Marca Alfa e a Marca Gama podem aparecer", trecho)
            self.assertEqual(ia.validar("A", ok, fontes_numericas=self.fontes, ancoras=ia.ancoras_da_conta(AGENCIA)), [], trecho)

    def test_palavra_generica_do_nome_nao_conta_como_citacao(self):
        conta = dict(AGENCIA, nome="AGÊNCIA NACIONAL", vinculados=[], historico=[])
        corpo = BOM.replace("a Marca Alfa e a Marca Gama podem aparecer", "sua agência pode aparecer")
        problemas = ia.validar("A", corpo, fontes_numericas=self.fontes, ancoras=ia.ancoras_da_conta(conta))
        self.assertTrue(any("não cita a conta" in p for p in problemas), problemas)

    def test_conta_so_com_nome_generico_passa_citando_o_nome(self):
        conta = dict(AGENCIA, nome="AGÊNCIA NACIONAL", vinculados=[], historico=[])
        corpo = BOM.replace("a Marca Alfa e a Marca Gama podem aparecer", "a Agência Nacional pode aparecer")
        self.assertEqual(ia.validar("A", corpo, fontes_numericas=self.fontes, ancoras=ia.ancoras_da_conta(conta)), [])

    def test_vocabulario_generico_e_barrado(self):
        generico = BOM.replace("O PDOOH MAX cobre", "O PDOOH MAX ajuda a otimizar e maximizar")
        problemas = ia.validar("A", generico, fontes_numericas=self.fontes)
        self.assertTrue(any("Vocabulário genérico" in p for p in problemas), problemas)

    def test_ano_e_historico_negativo_sao_barrados(self):
        corpo = BOM.replace("O PDOOH MAX cobre", "Sem campanhas anteriores conosco, em 2027 o PDOOH MAX cobre")
        problemas = ia.validar("A", corpo, fontes_numericas=self.fontes + " 2027", ficha="Ficha sem ano")
        self.assertTrue(any("ano" in p for p in problemas), problemas)
        self.assertTrue(any("histórico" in p for p in problemas), problemas)

    def test_texto_o_que_e_nao_vale_como_fonte_de_numero(self):
        oferta = {"nome": "Bônus", "resumo": "Desde R$20.000,00 em 2026", "provas": "Investimento a partir de R$ 15 mil"}
        fontes = ia.fontes_numericas({"nome": "X", "vinculados": [], "historico": []}, oferta)
        self.assertNotIn("20.000", fontes)
        self.assertIn("15 mil", fontes)

    def test_so_aceita_primeiro_nome_como_variavel(self):
        problemas = ia.validar("Oi {empresa}", BOM, fontes_numericas=self.fontes)
        self.assertTrue(any("{empresa}" in p for p in problemas), problemas)

    def test_numero_igual_com_formato_diferente_vale(self):
        corpo = BOM.replace("1.200", "1200")
        self.assertEqual(ia.validar("A", corpo, fontes_numericas=self.fontes), [])


class PromptTest(TestCase):
    def test_agencia_lista_clientes_e_cliente_final_nao(self):
        p = ia.montar_prompt(AGENCIA, OFERTA, "15 minutos", executivo_nome="Demetrius")
        self.assertIn("Clientes da agência: Marca Alfa, Marca Gama", p["user"])
        self.assertIn("AGÊNCIA", p["system"])
        self.assertIn("Sicoob Novembro", p["user"])
        p = ia.montar_prompt(CLIENTE, OFERTA, "", executivo_nome="Demetrius")
        self.assertNotIn("Clientes da agência", p["user"])
        self.assertIn("CLIENTE FINAL", p["system"])

    def test_regras_do_apolo_no_prompt(self):
        system = ia.montar_prompt(AGENCIA, OFERTA, "", executivo_nome="X")["system"]
        for trecho in ("110 palavras", "exatamente 4 parágrafos", "Não se apresente", "NUNCA use número",
                       "A cena da conta", "Imagino que", "**dois asteriscos**", "Vocabulário proibido"):
            self.assertIn(trecho, system)


class GerarTest(TestCase):
    def test_primeira_resposta_boa_nao_repete(self):
        chamadas = []

        def chamar(system, user):
            chamadas.append(user)
            return "```json\n" + _resposta("Telas para seus clientes", BOM) + "\n```"

        r = ia.gerar(AGENCIA, OFERTA, "", executivo_nome="X", chamar=chamar)
        self.assertEqual(len(chamadas), 1)
        self.assertEqual(r["status_ia"], "ok")
        self.assertEqual(r["paragrafos"], 4)

    def test_resposta_ruim_tenta_de_novo_com_os_problemas(self):
        respostas = [_resposta("A", "curto demais"), _resposta("Telas", BOM)]
        chamadas = []

        def chamar(system, user):
            chamadas.append(user)
            return respostas.pop(0)

        r = ia.gerar(AGENCIA, OFERTA, "", executivo_nome="X", chamar=chamar)
        self.assertEqual(len(chamadas), 2)
        self.assertIn("1 parágrafos; precisam ser 4", chamadas[1])
        self.assertEqual(r["status_ia"], "ok")

    def test_duas_ruins_volta_para_revisar(self):
        r = ia.gerar(AGENCIA, OFERTA, "", executivo_nome="X", chamar=lambda s, u: _resposta("A", "curto"))
        self.assertEqual(r["status_ia"], "revisar")
        self.assertTrue(r["avisos"])

    def test_corrigir_exige_texto_e_aceita_numeros_do_executivo(self):
        with self.assertRaises(ValueError):
            ia.gerar(AGENCIA, OFERTA, "", executivo_nome="X", chamar=lambda s, u: "", acao="corrigir")
        corpo = BOM.replace("40 cidades", "45 cidades")
        r = ia.gerar(AGENCIA, OFERTA, "", executivo_nome="X", acao="corrigir", assunto="A", corpo=corpo,
                     chamar=lambda s, u: _resposta("A", corpo))
        self.assertEqual(r["status_ia"], "ok")

    def test_saudacao_em_linha_propria_nao_conta_como_paragrafo(self):
        separado = "{primeiro_nome},\n\n" + BOM.replace("{primeiro_nome}, ", "", 1)
        r = ia.gerar(AGENCIA, OFERTA, "", executivo_nome="X", chamar=lambda s, u: _resposta("Telas", separado))
        self.assertEqual(r["paragrafos"], 4)
        self.assertTrue(r["corpo"].startswith("{primeiro_nome},\n\na Marca Alfa"), r["corpo"])
        colada = ia.gerar(AGENCIA, OFERTA, "", executivo_nome="X", chamar=lambda s, u: _resposta("Telas", BOM))
        self.assertTrue(colada["corpo"].startswith("{primeiro_nome},\n\nA Marca Alfa"), colada["corpo"])

    def test_saudacao_nao_conta_e_e_garantida(self):
        self.assertEqual(ia.contar_palavras("{primeiro_nome},\n\num dois"), 2)
        self.assertEqual(len(ia.paragrafos("{primeiro_nome},\n\na\n\nb")), 2)
        self.assertEqual(ia.com_saudacao("Texto solto."), "{primeiro_nome},\n\nTexto solto.")

    def test_nome_legivel(self):
        self.assertEqual(ia.nome_legivel("ASSEMBLEIA LEGISLATIVA"), "Assembleia Legislativa")
        self.assertEqual(ia.nome_legivel("TIM CELULAR S.A."), "TIM Celular")
        self.assertEqual(ia.nome_legivel("KOMUH AGÊNCIA DIGITAL LTDA"), "Komuh Agência Digital")
        self.assertEqual(ia.nome_legivel("CEMIG"), "CEMIG")
        self.assertEqual(ia.nome_legivel("Griletto"), "Griletto")

    def test_prompt_usa_nome_legivel(self):
        conta = dict(AGENCIA, vinculados=["PREFEITURA DE LAGOA SANTA"])
        self.assertIn("Prefeitura de Lagoa Santa", ia.montar_prompt(conta, OFERTA, "", executivo_nome="X")["user"])

    def test_formato_invalido_vira_erro_ia(self):
        with self.assertRaises(ia.ErroIA):
            ia.gerar(AGENCIA, OFERTA, "", executivo_nome="X", chamar=lambda s, u: "não sei")


class NormalizarTest(TestCase):
    def test_oferta(self):
        with self.assertRaises(ValueError):
            com.normalizar_oferta({"nome": "X"})
        with self.assertRaises(ValueError):
            com.normalizar_oferta({"nome": "X", "resumo": "y", "link": "javascript:alert(1)"})
        self.assertEqual(com.normalizar_oferta({"nome": " X ", "provas": "1"})["link"], None)

    def test_conta(self):
        with self.assertRaises(ValueError):
            com.normalizar_conta({"segmento": "outro"})
        d = com.normalizar_conta({"segmento": "cliente", "selecionados": ["3", 1, 3]})
        self.assertEqual(d["selecionados"], [1, 3])
        self.assertEqual(d["status_ia"], "pendente")


class RotasFase2Test(TestCase):
    def _admin(self):
        client = _app().test_client()
        with client.session_transaction() as s:
            s.update(ADMIN)
        return client

    @patch.object(com, "contexto_conta", return_value=AGENCIA)
    @patch.object(com, "_executivos", return_value=EXECS)
    def test_ia_gera_para_conta_da_carteira(self, _execs, contexto):
        with patch.object(ia, "chamar_openrouter", return_value=_resposta("Telas", BOM)):
            resp = self._admin().post("/crm-v3/api/comunicacao/ia", json={
                "executivo": 52, "id_cliente": 1, "oferta": OFERTA, "cta": "conversar"})
        self.assertEqual(resp.status_code, 200, resp.get_json())
        body = resp.get_json()["data"]
        self.assertEqual(body["status_ia"], "ok")
        self.assertEqual(body["segmento"], "agencia")
        contexto.assert_called_once_with(1, 52)

    @patch.object(com, "contexto_conta", return_value=None)
    @patch.object(com, "_executivos", return_value=EXECS)
    def test_ia_recusa_conta_de_outra_carteira(self, *_):
        resp = self._admin().post("/crm-v3/api/comunicacao/ia", json={
            "executivo": 52, "id_cliente": 999, "oferta": OFERTA})
        self.assertEqual(resp.status_code, 404)

    @patch.object(com, "_executivos", return_value=EXECS)
    def test_ia_valida_oferta_e_conta(self, _):
        c = self._admin()
        self.assertEqual(c.post("/crm-v3/api/comunicacao/ia", json={"executivo": 52, "id_cliente": "x", "oferta": OFERTA}).status_code, 400)
        resp = c.post("/crm-v3/api/comunicacao/ia", json={"executivo": 52, "id_cliente": 1, "oferta": {"nome": ""}})
        self.assertEqual(resp.get_json()["error"], "Dê um nome à oferta.")

    @patch.object(com, "contexto_conta", return_value=AGENCIA)
    @patch.object(com, "_executivos", return_value=EXECS)
    def test_ia_fora_do_ar_vira_502(self, *_):
        with patch.object(ia, "chamar_openrouter", side_effect=ia.ErroIA("A IA não respondeu agora.")):
            resp = self._admin().post("/crm-v3/api/comunicacao/ia", json={
                "executivo": 52, "id_cliente": 1, "oferta": OFERTA})
        self.assertEqual(resp.status_code, 502)

    @patch.object(com, "_executivos", return_value=EXECS)
    def test_sem_migracao_leitura_segue_e_escrita_avisa(self, _):
        c = self._admin()
        with patch.object(com, "carregar_rascunho", side_effect=com.MigracaoPendente()), \
                patch.object(com, "listar_ofertas", side_effect=com.MigracaoPendente()), \
                patch.object(com, "salvar_rascunho", side_effect=com.MigracaoPendente()):
            r = c.get("/crm-v3/api/comunicacao/rascunho?executivo=52").get_json()
            self.assertTrue(r["success"] and r["migracao_pendente"])
            r = c.get("/crm-v3/api/comunicacao/ofertas").get_json()
            self.assertTrue(r["success"] and r["migracao_pendente"])
            resp = c.post("/crm-v3/api/comunicacao/rascunho", json={"executivo": 52, "oferta": OFERTA})
            self.assertEqual(resp.status_code, 503)
            self.assertTrue(resp.get_json()["migracao_pendente"])

    @patch.object(com, "executivo_do_rascunho", return_value=5)
    @patch.object(com, "_executivos", return_value=EXECS)
    def test_executivo_nao_salva_rascunho_de_outro(self, *_):
        client = _app().test_client()
        with client.session_transaction() as s:
            s.update(user_id=52, is_centralcomm=True, user_type="usuario")
        with patch.object(com, "salvar_conta_rascunho") as salvar:
            resp = client.put("/crm-v3/api/comunicacao/rascunho/7/contas/1", json={"segmento": "agencia"})
        self.assertEqual(resp.status_code, 403)
        salvar.assert_not_called()

    @patch.object(com, "conta_e_do_executivo", return_value=True)
    @patch.object(com, "executivo_do_rascunho", return_value=52)
    @patch.object(com, "_executivos", return_value=EXECS)
    def test_salva_conta_do_rascunho(self, *_):
        with patch.object(com, "salvar_conta_rascunho") as salvar:
            resp = self._admin().put("/crm-v3/api/comunicacao/rascunho/7/contas/1", json={
                "segmento": "agencia", "assunto": "A", "corpo": "B", "status_ia": "ok", "selecionados": [10]})
        self.assertEqual(resp.status_code, 200, resp.get_json())
        args = salvar.call_args[0]
        self.assertEqual(args[:2], (7, 1))
        self.assertEqual(args[2]["selecionados"], [10])

    @patch.object(com, "conta_e_do_executivo", side_effect=RuntimeError("banco caiu"))
    @patch.object(com, "executivo_do_rascunho", return_value=52)
    @patch.object(com, "_executivos", return_value=EXECS)
    def test_erro_ao_salvar_volta_json(self, *_):
        resp = self._admin().put("/crm-v3/api/comunicacao/rascunho/7/contas/1", json={"segmento": "agencia"})
        self.assertEqual(resp.status_code, 500)
        self.assertFalse(resp.get_json()["success"])

    @patch.object(com, "contexto_conta", return_value=AGENCIA)
    @patch.object(com, "_executivos", return_value=EXECS)
    def test_validar_texto_editado_pega_numero_inventado(self, *_):
        c = self._admin()
        r = c.post("/crm-v3/api/comunicacao/validar", json={
            "executivo": 52, "id_cliente": 1, "oferta": OFERTA, "assunto": "Telas", "corpo": BOM}).get_json()
        self.assertEqual(r["data"]["status_ia"], "ok")
        r = c.post("/crm-v3/api/comunicacao/validar", json={
            "executivo": 52, "id_cliente": 1, "oferta": OFERTA, "assunto": "Telas",
            "corpo": BOM.replace("40 cidades", "55 cidades")}).get_json()
        self.assertEqual(r["data"]["status_ia"], "revisar")
        self.assertTrue(any("55" in a for a in r["data"]["avisos"]))


class RascunhoPorFichaTest(TestCase):
    @patch.object(com, "_executivos", return_value=EXECS)
    def test_parametro_oferta_escolhe_o_rascunho(self, _):
        client = _app().test_client()
        with client.session_transaction() as s:
            s.update(ADMIN)
        with patch.object(com, "carregar_rascunho", return_value=None) as carregar:
            client.get("/crm-v3/api/comunicacao/rascunho?executivo=52")
            client.get("/crm-v3/api/comunicacao/rascunho?executivo=52&oferta=7")
            client.get("/crm-v3/api/comunicacao/rascunho?executivo=52&oferta=sem")
            ruim = client.get("/crm-v3/api/comunicacao/rascunho?executivo=52&oferta=x")
        alvos = [c.args[1] for c in carregar.call_args_list]
        self.assertIs(alvos[0], com.QUALQUER)
        self.assertEqual(alvos[1:], [7, None])
        self.assertEqual(ruim.status_code, 400)


class AssinaturaExecutivoTest(TestCase):
    @patch.object(com, "_pref_assinatura", return_value={"modelo_assinatura": "essencial", "telefone": "(21) 96600-5088",
                                                        "nome_assinatura": "Demetrius Decottignies"})
    @patch.object(com, "_executivos", return_value=EXECS)
    def test_admin_le_assinatura_com_dados_e_html(self, *_):
        resp = _app().test_client()
        with resp.session_transaction() as s:
            s.update(ADMIN)
        j = resp.get(f"/crm-v3/api/comunicacao/assinatura?executivo=52").get_json()
        self.assertTrue(j["success"])
        self.assertEqual(j["data"]["modelo"], "essencial")
        self.assertIn("Falar no WhatsApp", j["data"]["html"])
        self.assertIn("wa.me/5521966005088", j["data"]["html"])
        self.assertIn("essencial", [m["id"] for m in j["data"]["modelos"]])

    @patch.object(com, "_executivos", return_value=EXECS)
    def test_executivo_nao_altera_assinatura_de_outro(self, _):
        c = _app().test_client()
        with c.session_transaction() as s:
            s.update(user_id=52, is_centralcomm=True, user_type="usuario")
        self.assertEqual(c.put("/crm-v3/api/comunicacao/assinatura?executivo=5", json={"modelo_assinatura": "simples"}).status_code, 403)

    @patch.object(com, "_pref_assinatura", return_value={"modelo_assinatura": "essencial"})
    @patch.object(com, "_executivos", return_value=EXECS)
    def test_modelo_invalido_e_recusado(self, *_):
        c = _app().test_client()
        with c.session_transaction() as s:
            s.update(ADMIN)
        resp = c.put("/crm-v3/api/comunicacao/assinatura?executivo=52", json={"modelo_assinatura": "inexistente"})
        self.assertEqual(resp.status_code, 400)


class ExecutivosComunicacaoTest(TestCase):
    def test_so_demetrius_e_joao_na_lista(self):
        from aicentralv2 import db as dbmod
        with patch.object(dbmod, "obter_vendedores_centralcomm", return_value=[
            {"id_contato_cliente": 5, "nome_completo": "João Figueiredo", "email": "joao@centralcomm.media"},
            {"id_contato_cliente": 52, "nome_completo": "Demetrius Decottignies", "email": "demetrius@centralcomm.media"},
            {"id_contato_cliente": 7, "nome_completo": "Luciana Dumont", "email": "luciana@centralcomm.media"},
        ]):
            ids = [e["id"] for e in com._executivos()]
        self.assertEqual(sorted(ids), [5, 52])
