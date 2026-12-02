from unittest import TestCase
from unittest.mock import MagicMock, patch

from flask import Flask

from aicentralv2 import crm_v3_envio as envio


def _app():
    app = Flask("t")
    app.config["SECRET_KEY"] = "segredo-de-teste"
    return app


class TokenDescadastroTest(TestCase):
    def test_ida_e_volta_e_adulteracao(self):
        with _app().app_context():
            tok = envio.token_descadastro("Ana@Beta.com")
            self.assertEqual(envio.email_do_token(tok), "ana@beta.com")
            self.assertIsNone(envio.email_do_token(tok[:-1] + ("0" if tok[-1] != "0" else "1")))
            self.assertIsNone(envio.email_do_token("lixo"))


class TextoTest(TestCase):
    def test_personaliza_so_o_primeiro_nome(self):
        self.assertEqual(envio.personalizar("{primeiro_nome}, oi", "Ana Paula Moreira"), "Ana, oi")
        self.assertEqual(envio.personalizar("{primeiro_nome}, oi", ""), ", oi")

    def test_email_interno_e_invalido_nao_entram(self):
        self.assertTrue(envio._email_valido("ana@beta.com"))
        self.assertFalse(envio._email_valido("ana@centralcomm.media"))
        self.assertFalse(envio._email_valido("ana-sem-arroba"))


class MontarHtmlTest(TestCase):
    def test_assinatura_sem_linha_de_saida_e_whatsapp_com_mensagem(self):
        with _app().app_context():
            prefs = {"modelo_assinatura": "essencial", "telefone": "(31) 99930-1638", "nome_assinatura": "João Figueiredo"}
            html, texto = envio.montar_html("Ana,\n\nOi.", prefs, "João", "joao@centralcomm.media", "ana@beta.com",
                                            nome_destino="Ana Souza", assunto="Bônus de mídia para dezembro")
            self.assertIn("João Figueiredo", html)
            self.assertNotIn("/crm-v3/descadastro/", html)
            self.assertNotIn("sair", html)
            self.assertNotIn("sair", texto)
            self.assertIn("https://wa.me/5531999301638?text=Oi%20Jo%C3%A3o%2C%20aqui%20%C3%A9%20Ana.", html)

    def test_texto_whatsapp(self):
        self.assertEqual(envio.texto_whatsapp("João Figueiredo", "ana souza", "[TESTE] Bônus de mídia para dezembro"),
                         "Oi João, aqui é Ana. Recebi seu e-mail e queria falar sobre bônus de mídia para dezembro.")
        self.assertEqual(envio.texto_whatsapp("João Figueiredo", "ana@x.com", "pDOOH Max na sua praça"),
                         "Oi João, recebi seu e-mail e queria falar sobre pDOOH Max na sua praça.")


class FilaTest(TestCase):
    """enfileirar: pula inválidos, opt-out, bounce e repetidos; só conta 'ok' e marcadas."""

    def _cur(self):
        cur = MagicMock()
        cur.fetchone.side_effect = [{"id": 1}]
        contas = [
            {"id_cliente": 10, "assunto": "A", "corpo": "{primeiro_nome}, oi", "selecionados": [1, 2, 3, 4], "status_ia": "ok"},
            {"id_cliente": 11, "assunto": "B", "corpo": "{primeiro_nome}, oi", "selecionados": [5], "status_ia": "revisar"},
        ]
        contatos = [
            {"id_contato_cliente": 1, "id_cliente": 10, "nome_completo": "Ana Paula", "email": "ana@beta.com"},
            {"id_contato_cliente": 2, "id_cliente": 10, "nome_completo": "Bia", "email": "bia@centralcomm.media"},
            {"id_contato_cliente": 3, "id_cliente": 10, "nome_completo": "Caio", "email": "caio@gama.com"},
            {"id_contato_cliente": 4, "id_cliente": 10, "nome_completo": "Dani", "email": "ana@beta.com"},
            {"id_contato_cliente": 5, "id_cliente": 11, "nome_completo": "Edu", "email": "edu@x.com"},
        ]
        optout = [{"email": "caio@gama.com"}]
        invalidos = []
        cur.fetchall.side_effect = [contas, contatos, optout, invalidos]
        return cur

    def test_fila_so_com_quem_pode_receber(self):
        cur = self._cur()
        with _app().app_context(), patch.object(envio, "montar_html", return_value=("<p>x</p>", "x")):
            c = envio.enfileirar(cur, 1, {"nome": "João", "email": "joao@centralcomm.media"}, {})
        self.assertEqual(c, {"preparando": 1, "pulado": 3})
        inserts = [call.args[1] for call in cur.execute.call_args_list if "INSERT INTO crm_v3_campanha_envios" in call.args[0]]
        self.assertEqual(len(inserts), 4)
        self.assertEqual(sorted(i[9] for i in inserts), ["preparando", "pulado", "pulado", "pulado"])
        self.assertEqual(next(i for i in inserts if i[9] == "preparando")[3], "ana@beta.com")

    def test_evento_brevo_marca_campo_certo(self):
        cur = MagicMock()
        cur.fetchone.return_value = {"email": "ana@beta.com"}
        self.assertTrue(envio.aplicar_evento_brevo(cur, {"event": "opened", "message-id": "<m1>"}))
        self.assertIn("aberto_em", cur.execute.call_args.args[0])
        self.assertFalse(envio.aplicar_evento_brevo(cur, {"event": "delivered", "message-id": "<m1>"}))
        self.assertFalse(envio.aplicar_evento_brevo(cur, {"event": "opened", "message-id": ""}))


class LoopTest(TestCase):
    def test_para_no_limite_diario_e_nao_envia(self):
        cur = MagicMock()
        conn = MagicMock()
        conn.cursor.return_value.__enter__.return_value = cur
        fake_envio = {"id": 9, "remetente": "joao@centralcomm.media", "email": "ana@beta.com", "nome": "Ana",
                      "assunto": "A", "html_final": "<p>x</p>", "texto_final": "x"}
        with patch.object(envio, "_proximo", return_value=fake_envio), \
                patch.object(envio, "_enviados_hoje", return_value=envio.LIMITE_DIA), \
                patch("aicentralv2.db.get_db", return_value=conn), \
                patch("aicentralv2.services.brevo_service.BrevoService") as brevo:
            envio._loop(_app(), 1)
        brevo.assert_not_called()


class SairTest(TestCase):
    def test_sair_tira_da_fila_e_grava_descadastro(self):
        cur = MagicMock()
        cur.fetchone.return_value = {"email": "ana@beta.com"}
        with _app().app_context():
            email = envio.sair(cur, 7)
        self.assertEqual(email, "ana@beta.com")
        sqls = [c.args[0] for c in cur.execute.call_args_list]
        self.assertTrue(any("cadu_lead_optout" in s for s in sqls))
        self.assertTrue(any("status = CASE WHEN status = 'pronta'" in s for s in sqls))


class PreparoTest(TestCase):
    def test_angulos_e_aberturas_sao_usados(self):
        from aicentralv2 import crm_v3_comunicacao_ia as ia
        prompt = ia.montar_prompt({"nome": "X", "tipo": "agencia", "vinculados": []}, {"nome": "O", "resumo": "r"}, "",
                                  executivo_nome="J", pessoa={"nome": "Ana", "cargo": "Diretora"},
                                  angulo=ia.ANGULOS[0], evitar=["Aumente o alcance"])
        self.assertIn(ia.ANGULOS[0], prompt["user"])
        self.assertIn("Aumente o alcance", prompt["user"])
        self.assertIn("Ana (Diretora)", prompt["user"])
        self.assertIn("Não copie frases da ficha", prompt["user"])

    def test_abertura_pega_so_o_primeiro_paragrafo(self):
        from aicentralv2 import crm_v3_comunicacao_ia as ia
        texto = "{primeiro_nome},\n\nUma abertura diferente para esta conta hoje.\n\nSegundo parágrafo."
        self.assertEqual(ia.abertura(texto, 4), "Uma abertura diferente para")


class NegritoAutomaticoTest(TestCase):
    def test_destaca_nomes_fora_das_tags(self):
        h = '<p>A Casablanca com pDOOH Max.</p><a href="https://casablanca.com">Casablanca</a>'
        out = envio.destacar_nomes(h, ["Casablanca", "pDOOH Max"])
        self.assertIn("A <strong>Casablanca</strong> com <strong>pDOOH Max</strong>.", out)
        self.assertIn('href="https://casablanca.com"', out)

    def test_nao_pega_nome_dentro_de_outra_palavra(self):
        out = envio.destacar_nomes("<p>Analista da Ana.</p>", ["Ana"])
        self.assertEqual(out, "<p>Analista da <strong>Ana</strong>.</p>")

    def test_sem_nomes_nao_muda(self):
        self.assertEqual(envio.destacar_nomes("<p>x</p>", []), "<p>x</p>")


class VocabularioDaFichaTest(TestCase):
    def test_palavra_da_ficha_passa_e_cliche_nao(self):
        from aicentralv2 import crm_v3_comunicacao_ia as ia
        fontes = "Otimização de pontos e de orçamento"
        corpo = ("{primeiro_nome},\n\nA Casablanca pode ganhar com a otimização de pontos.\n\nImagino que seja difícil.\n\n"
                 "Um fato só da ficha aqui hoje.\n\nTerça ou quinta de manhã?")
        self.assertEqual(ia.validar("A", corpo, fontes_numericas=fontes, ficha=fontes), [])
        ruim = corpo.replace("otimização de pontos", "chave de ouro")
        self.assertTrue(any("chave de ouro" in p for p in ia.validar("A", ruim, fontes_numericas=fontes, ficha=fontes)))

    def test_nome_de_cliente_nao_libera_palavra(self):
        from aicentralv2 import crm_v3_comunicacao_ia as ia
        corpo = ("{primeiro_nome},\n\nA Casablanca tem uma jornada boa.\n\nImagino que seja difícil.\n\n"
                 "Um fato só da ficha aqui hoje.\n\nTerça ou quinta de manhã?")
        problemas = ia.validar("A", corpo, fontes_numericas="Jornada Digital", ficha="Ficha sem a palavra")
        self.assertTrue(any("jornada" in p for p in problemas), problemas)

    def test_melhorar_nao_aceita_cliche_do_texto_original(self):
        from aicentralv2 import crm_v3_comunicacao_ia as ia
        import json as _json
        conta = {"nome": "Casablanca", "tipo": "agencia", "vinculados": [], "historico": []}
        oferta = {"nome": "Oferta", "resumo": "Mídia em telas", "provas": "", "link": ""}
        original = ("{primeiro_nome},\n\nA Casablanca vai garantir o ano.\n\nImagino que seja difícil.\n\n"
                    "Um fato só da ficha aqui hoje.\n\nTerça ou quinta de manhã?")
        r = ia.gerar(conta, oferta, "", executivo_nome="X", acao="melhorar", assunto="A", corpo=original,
                     chamar=lambda s, u: _json.dumps({"assunto": "A", "corpo": original}))
        self.assertEqual(r["status_ia"], "revisar")
        self.assertTrue(any("garantir" in a for a in r["avisos"]), r["avisos"])

    def test_negrito_so_no_corpo_e_bem_formado(self):
        from aicentralv2 import crm_v3_comunicacao_ia as ia
        r = ia._parse('{"assunto": "**Oi**", "corpo": "{primeiro_nome},\\n\\nBônus de **50%** e *solto e **{primeiro_nome}**."}')
        self.assertEqual(r["assunto"], "Oi")
        self.assertEqual(r["corpo"], "{primeiro_nome},\n\nBônus de **50%** e solto e {primeiro_nome}.")
        self.assertEqual(ia.destaques(r["corpo"]), ["50%"])

    def test_ia_precisa_marcar_pontos_fortes_mas_o_executivo_nao(self):
        from aicentralv2 import crm_v3_comunicacao_ia as ia
        corpo = ("{primeiro_nome},\n\nA Casablanca entra em dezembro.\n\nImagino que seja difícil.\n\n"
                 "Investimento a partir de R$ 15 mil.\n\nTerça ou quinta de manhã?")
        fontes = "R$ 15 mil"
        self.assertTrue(any("negrito" in p for p in ia.validar("A", corpo, fontes_numericas=fontes, exigir_destaques=True)))
        self.assertEqual(ia.validar("A", corpo, fontes_numericas=fontes), [])
        marcado = corpo.replace("R$ 15 mil", "**R$ 15 mil**").replace("dezembro", "**dezembro**")
        self.assertEqual(ia.validar("A", marcado, fontes_numericas=fontes, exigir_destaques=True), [])
        self.assertEqual(ia.contar_palavras(marcado), ia.contar_palavras(corpo))


class LimitePalavrasTest(TestCase):
    """A IA mira 110 palavras; o executivo pode editar até 250 sem a mensagem travar."""

    def _corpo(self, extra):
        return ("{primeiro_nome},\n\nA Casablanca entra em dezembro.\n\nImagino que seja difícil.\n\n"
                "Investimento a partir de **R$ 15 mil** e **bônus**. " + " ".join(["mais"] * extra) +
                "\n\nTerça ou quinta de manhã?")

    def test_edicao_vai_ate_250(self):
        from aicentralv2 import crm_v3_comunicacao_ia as ia
        self.assertEqual(ia.validar("A", self._corpo(120), fontes_numericas="R$ 15 mil"), [])
        self.assertTrue(any("o máximo é 250" in p for p in ia.validar("A", self._corpo(240), fontes_numericas="R$ 15 mil")))

    def test_ia_tenta_110_mas_nao_trava_um_pouco_acima(self):
        from aicentralv2 import crm_v3_comunicacao_ia as ia
        import json as _json
        conta = {"nome": "Casablanca", "tipo": "cliente", "vinculados": [], "historico": []}
        oferta = {"nome": "Bônus", "resumo": "", "provas": "Investimento a partir de R$ 15 mil", "link": ""}
        chamadas = []

        def chamar(s, u):
            chamadas.append(u)
            return _json.dumps({"assunto": "A", "corpo": self._corpo(100)})

        r = ia.gerar(conta, oferta, "", executivo_nome="X", chamar=chamar)
        self.assertGreater(r["palavras"], ia.MAX_PALAVRAS)
        self.assertEqual(len(chamadas), 1 + ia.TENTATIVAS_EXTRAS)  # pediu de novo para caber em 110
        self.assertIn("o máximo é 110", chamadas[-1])
        self.assertEqual(r["status_ia"], "ok", r["avisos"])



class ParceiraDoAnoTest(TestCase):
    def test_parceira_agradece_e_nao_vende(self):
        from aicentralv2 import crm_v3_comunicacao_ia as ia
        conta = {"nome": "TIM", "tipo": "cliente", "vinculados": [], "historico": [{"titulo": "TIM Black Friday"}]}
        oferta = {"nome": "Bônus", "provas": "R$ 15 mil"}
        venda = ia.montar_prompt(conta, oferta, "", executivo_nome="J", pessoa={"nome": "Ana"}, angulo=ia.ANGULOS[0])
        parceira = ia.montar_prompt(dict(conta, parceira_no_ano=True), oferta, "", executivo_nome="J",
                                    pessoa={"nome": "Ana"}, angulo=ia.ANGULOS[0])
        self.assertIn("Imagino que", venda["system"])
        self.assertIn("agradeça pelo ano", parceira["system"])
        self.assertIn("Nada de dor, tensão", parceira["system"])
        self.assertIn("última oportunidade comercial deste ano", parceira["system"])
        self.assertNotIn(ia.ANGULOS[0], parceira["user"])
        recente = ia.montar_prompt(dict(conta, parceira_no_ano=True, parceira_recente=True), oferta, "",
                                   executivo_nome="J", pessoa={"nome": "Ana"})
        self.assertIn("lembrete gentil", recente["system"])
        self.assertIn('nunca "obrigado"', recente["system"])
        self.assertNotIn("lembrete gentil", parceira["system"])

    def test_ano_no_nome_da_campanha_vale(self):
        from aicentralv2 import crm_v3_comunicacao_ia as ia
        corpo = ("{primeiro_nome},\n\nObrigado pela Credencial SESC 2026 com a AZ3.\n\nUm bônus de **50%**.\n\n"
                 "Vale para o começo do ano.\n\nPosso te mandar uma proposta?")
        conta = {"nome": "AZ3", "vinculados": [], "historico": [{"titulo": "SESC MG - Credencial SESC 2026"}]}
        problemas = ia.validar("A", corpo, fontes_numericas="50% 2026", ancoras=ia.ancoras_da_conta(conta))
        self.assertFalse(any("ano" in p for p in problemas), problemas)
        self.assertTrue(any("2027" in p for p in ia.validar("A", corpo.replace("começo do ano", "começo de 2027"),
                                                            fontes_numericas="50% 2026 2027",
                                                            ancoras=ia.ancoras_da_conta(conta))))


class AncoraTest(TestCase):
    def test_nome_so_com_palavras_comuns_vale_mesmo_com_historico(self):
        from aicentralv2 import crm_v3_comunicacao_ia as ia
        conta = {"nome": "LZ MARKETING", "vinculados": [], "historico": [{"titulo": "Campanha Verão Sicoob"}]}
        ancoras = ia.ancoras_da_conta(conta)
        self.assertTrue(ia._cita_ancora("LZ Marketing apareceu por aqui em agosto.", ancoras))
        self.assertTrue(ia._cita_ancora("Depois do Sicoob, vale aparecer.", ancoras))
        self.assertFalse(ia._cita_ancora("Sua agência de marketing pode aparecer.", ancoras))
