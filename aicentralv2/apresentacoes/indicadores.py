"""Painéis de indicadores das apresentações: um por canal (mídia kit) ou por formato (CTV).

Só serviços de mídia: nada de medição do site. Os indicadores seguem o catálogo de estratégias
(aicentralv2/estrategias/semente.py) e o planner; os números são exemplos e a tela diz isso.

Cada painel: id, nome, icone, pergunta, numeros (3 pares rótulo/valor), grafico e formatos (formato, o que olhar).
Gráfico: tipo "curva" | "colunas" | "linhas" (pares rótulo/valor; `sufixo` nas legendas) ou "calor" (dias, faixas, grade 0–4).
"""


def _painel(id, nome, icone, pergunta, numeros, grafico, formatos):
    return {"id": id, "nome": nome, "icone": icone, "pergunta": pergunta, "numeros": numeros, "grafico": grafico, "formatos": formatos}


def _grafico(tipo, titulo, dados, sufixo="%", **extra):
    return {"tipo": tipo, "titulo": titulo, "dados": dados, "sufixo": sufixo, "maximo": max(v for _, v in dados) if dados else 0, **extra}


_CONCLUSAO = _grafico("curva", "Quem segue assistindo", [("Início", 100), ("25%", 98), ("50%", 97), ("75%", 96), ("Fim", 95)])

INDICADORES = {
    "centralcomm": {
        "selo": "Indicadores",
        "titulo": "Cada canal tem o seu",
        "destaque": "painel.",
        "rotulo": "Escolha o canal",
        "paineis": [
            _painel("ctv", "CTV", "tv", "Viram até o fim?",
                    [("Domicílios", "420 mil"), ("Frequência", "3,2"), ("Conclusão", "95%")], _CONCLUSAO,
                    [("Vídeo", "conclusão"), ("Pausa", "acessos por QR"), ("Tela inicial", "alcance e cliques")]),
            _painel("audio", "Áudio", "fone", "Ouviram inteiro?",
                    [("Ouvintes", "310 mil"), ("Frequência", "4,0"), ("Escuta completa", "95%")],
                    _grafico("colunas", "Escutas por horário", [("6h", 14), ("9h", 21), ("12h", 15), ("15h", 13), ("18h", 24), ("21h", 13)]),
                    [("Spot", "escuta completa"), ("Banner", "cliques"), ("Podcast", "ouvintes por episódio")]),
            _painel("portais", "Portais", "jornal", "O anúncio foi visto?",
                    [("Visibilidade", "78%"), ("CTR", "0,32%"), ("Leitura", "1min40")],
                    _grafico("linhas", "Visibilidade por formato", [("Billboard", 82), ("Native", 76), ("Retângulo", 71)]),
                    [("Display", "visibilidade"), ("Native", "tempo de leitura"), ("Vídeo", "conclusão")]),
            _painel("performance", "Performance", "grafico", "Quanto custou cada venda?",
                    [("Conversões", "1.240"), ("CPA", "R$ 38"), ("ROAS", "4,1")],
                    _grafico("colunas", "CPA por semana, em reais", [("S1", 62), ("S2", 54), ("S3", 47), ("S4", 41), ("S5", 38)], sufixo=""),
                    [("Busca", "CPC e conversões"), ("Social", "CTR e CPL"), ("Catálogo", "vendas e ROAS")]),
            _painel("geofencing", "Geofencing", "pino", "Quem viu foi à loja?",
                    [("Na área", "86 mil"), ("Cliques em rotas", "1,9 mil"), ("Visitas", "640")],
                    _grafico("linhas", "Visitas por distância", [("Até 1 km", 52), ("1 a 3 km", 33), ("3 a 5 km", 15)]),
                    [("Banner", "cliques"), ("Rota", "toques no mapa"), ("Remarketing", "custo por visita")]),
            _painel("pdooh", "pDOOH", "placa", "Onde e quando apareceu?",
                    [("Impactos", "2,4 mi"), ("Inserções", "48 mil"), ("Telas", "120")],
                    _grafico("calor", "Inserções por dia e horário", [], sufixo="", faixas=["Manhã", "Tarde", "Noite"],
                             dias=["S", "T", "Q", "Q", "S", "S", "D"],
                             grade=[[3, 3, 3, 3, 4, 1, 0], [2, 2, 2, 3, 3, 3, 1], [3, 4, 3, 4, 4, 3, 2]]),
                    [("Rua", "impactos estimados"), ("Elevador", "frequência"), ("Shopping", "inserções")]),
            _painel("mobilidade", "Mobilidade", "carro", "Em que ponto da corrida?",
                    [("Alcance", "190 mil"), ("Frequência", "2,8"), ("CTR", "1,1%")],
                    _grafico("linhas", "Exibição por momento", [("Espera", 38), ("Trajeto", 47), ("Recibo", 15)]),
                    [("App", "alcance e cliques"), ("Recibo", "cliques"), ("Teto do carro", "impactos na rua")]),
            _painel("interativos", "Interativos", "toque", "Brincaram com a marca?",
                    [("Interação", "12%"), ("Tempo", "14 s"), ("CTR", "2,3%")],
                    _grafico("linhas", "Interação por formato", [("Mini-game", 18), ("Roleta", 15), ("Quiz", 11)]),
                    [("Mini-game", "tempo de jogo"), ("Quiz", "respostas"), ("360°", "exploração")]),
        ],
    },
    "ctv-na-pratica": {
        "selo": "Indicadores",
        "titulo": "Cada formato, uma",
        "destaque": "pergunta.",
        "rotulo": "Escolha o formato",
        "paineis": [
            _painel("video", "Vídeo", "play", "Viram até o fim?",
                    [("Domicílios", "420 mil"), ("Frequência", "3,2"), ("Conclusão", "95%")], _CONCLUSAO,
                    [("15 segundos", "conclusão"), ("30 segundos", "perda por trecho"), ("Sequência", "frequência por filme")]),
            _painel("pausa", "Pausa", "relogio", "A pausa virou atenção?",
                    [("Exibições", "260 mil"), ("Tempo na tela", "21 s"), ("QR Code", "1,4 mil")],
                    _grafico("colunas", "Pausas por horário", [("12h", 10), ("15h", 12), ("18h", 19), ("20h", 27), ("22h", 32)]),
                    [("Imagem", "tempo na tela"), ("Com QR", "acessos"), ("Interativa", "ações")]),
            _painel("inicio", "Tela inicial", "apps", "Quantos viram ao ligar a TV?",
                    [("Impressões", "1,8 mi"), ("Alcance", "640 mil"), ("CTR", "0,4%")],
                    _grafico("curva", "Alcance somado por semana, em mil", [("S1", 280), ("S2", 430), ("S3", 550), ("S4", 640)], sufixo=""),
                    [("Banner", "alcance"), ("Vídeo", "visualizações"), ("Página da marca", "visitas")]),
            _painel("interativo", "Interativo", "toque", "Quem passou da TV ao celular?",
                    [("Interação", "2,1%"), ("QR Code", "3,2 mil"), ("Cadastros", "410")],
                    _grafico("linhas", "Por onde responderam", [("QR Code", 61), ("Controle", 27), ("Mensagem", 12)]),
                    [("QR Code", "acessos"), ("Controle", "cliques"), ("Mensagem", "pedidos recebidos")]),
            _painel("plano", "Plano inteiro", "camadas", "Quanto público novo entrou?",
                    [("Alcance único", "1,1 mi"), ("Incremental", "+18%"), ("Repetidos", "27%")],
                    _grafico("linhas", "Público novo por serviço", [("Serviço A", 46), ("Serviço B", 34), ("Serviço C", 20)]),
                    [("Alcance", "domicílios novos"), ("Frequência", "entre serviços"), ("Marca", "pesquisa de lembrança")]),
        ],
    },
}
