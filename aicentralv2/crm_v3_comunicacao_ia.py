"""CRM v3 — agente que escreve a mensagem de cada conta (comunicação em massa, fase 2).

Regras do Apolo: até 150 palavras, 4 parágrafos, sem se apresentar, foco em resultado com dados; e-mail de
agência lista os clientes da agência. Números só da ficha da oferta ou do histórico da conta.

O texto é validado depois da IA (não por corte de tokens): se falhar, uma nova tentativa com o motivo; se falhar
de novo, a mensagem volta marcada "revisar" para o executivo ajustar.
"""
from __future__ import annotations

import json
import os
import logging
import re
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

MAX_PALAVRAS = 110  # o que a IA escreve (prompt e novas tentativas)
MAX_PALAVRAS_EDICAO = 250  # o que pode sair: o executivo edita à vontade até aqui
TENTATIVAS_EXTRAS = 2  # novas tentativas quando a mensagem não passa na revisão
# Modelo só da comunicação em massa (as outras IAs do CRM seguem no CRM_V3_ACTIVITY_MODEL). No teste lado a lado
# de 01/12/2026, o GPT-4o repetia vocabulário proibido e errava a estrutura; o GPT-5.4 passou na 1ª tentativa.
MODELO = os.getenv("CRM_V3_COMUNICACAO_MODEL", "openai/gpt-5.4")
PARAGRAFOS = 4
MAX_CLIENTES_NO_PROMPT = 8
MIN_DESTAQUES, MAX_DESTAQUES = 2, 3  # trechos em **negrito** que a IA marca (valor, bônus, prazo)
VARIAVEL = "{primeiro_nome}"
ACOES = ("escrever", "melhorar", "corrigir")

_APRESENTACAO_RE = re.compile(
    r"\b(meu nome [ée]|me chamo|eu sou o|eu sou a|sou o [A-ZÁ-Ú]|sou a [A-ZÁ-Ú]|sou executiv|"
    r"trabalho na centralcomm|aqui (é|e) (o|a) |a centralcomm [ée] uma|somos a centralcomm|"
    r"espero que (esteja|estejam|você esteja))",
    re.IGNORECASE,
)
_NUMERO_RE = re.compile(r"\d+(?:[.,]\d+)*")
_VARIAVEL_RE = re.compile(r"\{[^{}\s]{1,40}\}")


class ErroIA(RuntimeError):
    """Falha ao falar com o modelo (sem chave, HTTP, resposta fora do formato)."""


# ------------------------------------------------------------ validação

SAUDACAO = VARIAVEL + ","


def _blocos(corpo: str) -> List[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", corpo or "") if p.strip()]


def _e_saudacao(bloco: str) -> bool:
    return len(re.findall(r"[\wÀ-ÿ{}]+", bloco)) <= 3 and VARIAVEL in bloco


def paragrafos(corpo: str) -> List[str]:
    """Parágrafos do texto, sem a linha de saudação ('{primeiro_nome},'), que não conta."""
    blocos = _blocos(corpo)
    return blocos[1:] if blocos and _e_saudacao(blocos[0]) else blocos


def contar_palavras(corpo: str) -> int:
    """Palavras dos parágrafos (a saudação não entra na conta das 150)."""
    return len(re.findall(r"[\wÀ-ÿ{}@./%-]+", "\n".join(paragrafos(corpo)).replace("**", "")))


def com_saudacao(corpo: str) -> str:
    """Garante a linha '{primeiro_nome},' antes dos parágrafos, como o e-mail sai."""
    blocos = _blocos(corpo)
    if not blocos:
        return ""
    if _e_saudacao(blocos[0]):
        return "\n\n".join([SAUDACAO] + blocos[1:])
    primeiro = blocos[0]
    if primeiro.startswith(SAUDACAO):  # '{primeiro_nome}, Texto…' → saudação + 'Texto…'
        resto = primeiro[len(SAUDACAO):].strip()
        primeiro = resto[:1].upper() + resto[1:]
    return "\n\n".join([SAUDACAO, primeiro] + blocos[1:])


_SUFIXOS_EMPRESA_RE = re.compile(r"[\s,.-]+(LTDA\.?|S\.?\s?/?A\.?|EIRELI|ME|EPP)\s*$", re.IGNORECASE)
_MINUSCULAS = {"de", "da", "do", "das", "dos", "e", "em", "para", "com"}


def nome_legivel(nome: str) -> str:
    """'COMPANHIA DE GÁS DE MINAS LTDA' → 'Companhia de Gás de Minas'. Ficam em maiúsculas palavras de até 3 letras
    (MG, TIM) e nomes de uma palavra só com até 5 (CEMIG). Nomes já em caixa mista não mudam."""
    nome = (nome or "").strip()
    while True:
        novo = _SUFIXOS_EMPRESA_RE.sub("", nome).strip()
        if novo == nome:
            break
        nome = novo
    letras = [c for c in nome if c.isalpha()]
    if not letras or not all(c.isupper() for c in letras):
        return nome
    partes = nome.split()
    palavras = []
    for i, palavra in enumerate(partes):
        so_letras = re.sub(r"[^A-Za-zÀ-ÿ]", "", palavra)
        if i and palavra.lower() in _MINUSCULAS:
            palavras.append(palavra.lower())
        elif len(so_letras) <= 3 or (len(partes) == 1 and len(so_letras) <= 5):
            palavras.append(palavra)  # sigla: MG, TIM, CEMIG
        else:
            palavras.append(palavra[:1] + palavra[1:].lower())
    return " ".join(palavras)


def _numeros(texto: str) -> set:
    return {n.replace(".", "").replace(",", "") for n in _NUMERO_RE.findall(texto or "")}


_VOCAB_PROIBIDO_RE = re.compile(
    r"\b(otimiz\w*|maximiz\w*|garant\w*|potencializ\w*|impulsion\w*|alavanc\w*|de forma eficaz|diferencial|"
    r"sinergia|ecossistema|jornada|robust\w*|inovador\w*|chave de ouro|forca total|nao perca|imperdivel|"
    r"com certeza|sem duvida|poderos\w*|a boa noticia|exatamente o que (voce|vocês|voces) precisa\w*|ao maximo|"
    r"impactant\w*|oportunidade especial|agregar valor|excelente|diferenciad\w*|ampliar o impacto|"
    r"expandir o impacto|o publico certo no momento certo|estrategi\w* (mais )?precis\w*)\b"
)
_HISTORICO_NEGATIVO_RE = re.compile(
    r"\b(sem (campanhas?|historico|trabalhos?) (anteriores?|conosco|com a centralcomm)|nunca (trabalhamos|fizemos)|"
    r"ainda nao (trabalhamos|fizemos)|primeira parceria|sem historico)\b"
)
_ANO_RE = re.compile(r"\b20[2-3]\d\b")
_ABERTURA_GENERICA_RE = re.compile(
    r"^\W*(aumente|amplie|imagine|maximize|potencialize|descubra|alavanque|impulsione|transforme|otimize|"
    r"conheça|garanta|já pensou|você sabia|que tal|em um mercado|no cenário|hoje em dia)\b",
    re.IGNORECASE,
)
# Palavras que aparecem em nome de muita empresa e não identificam a conta.
_GENERICAS = {
    "agencia", "comunicacao", "comunicacoes", "publicidade", "propaganda", "marketing", "digital", "grupo", "brasil",
    "servicos", "solucoes", "midia", "midias", "ltda", "estrategia", "criativa", "integrada", "branding", "consultoria",
    "campanha", "prefeitura", "secretaria", "estado", "governo", "municipal", "associacao", "companhia", "nacional",
}


def _normal(texto: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", (texto or "").lower()) if unicodedata.category(c) != "Mn")


def ancoras_da_conta(conta: Dict[str, Any]) -> List[str]:
    """Do que a abertura pode falar para não ser genérica: a conta, seus clientes/agências, campanhas recentes."""
    nomes = [nome_legivel(conta.get("nome") or "")]
    nomes += [nome_legivel(n) for n in conta.get("vinculados") or []]
    nomes += [h.get("titulo") or "" for h in conta.get("historico") or []]
    return [n for n in nomes if n.strip()]


def _cita_ancora(paragrafo: str, ancoras: List[str]) -> bool:
    texto = _normal(paragrafo)
    palavras = set(re.findall(r"[a-z0-9]+", texto))
    corrido = " " + " ".join(re.findall(r"[a-z0-9]+", texto)) + " "
    for ancora in ancoras:
        tokens = [w for w in re.findall(r"[a-z0-9]+", _normal(ancora)) if w not in _GENERICAS and len(w) >= 3]
        if tokens:
            if any(w in palavras for w in tokens):
                return True
        else:
            # Nome só com palavras comuns ou curtas ("Agência Nacional", "LZ Marketing"): vale citá-lo por inteiro,
            # mesmo quando outras âncoras da conta (campanhas do histórico) têm palavras próprias.
            inteiro = " ".join(re.findall(r"[a-z0-9]+", _normal(ancora)))
            if inteiro and f" {inteiro} " in corrido:
                return True
    return False


def texto_ficha(oferta: Dict[str, Any], cta: str = "") -> str:
    """Só o que é argumento do produto: nome, resumo e provas da ficha, e o CTA. Sem nomes de contas nem texto do executivo."""
    return "\n".join([oferta.get("nome") or "", oferta.get("resumo") or "", oferta.get("provas") or "", cta or ""])


def validar(assunto: str, corpo: str, *, fontes_numericas: str, ancoras: Optional[List[str]] = None,
            ficha: str = "", exigir_destaques: bool = False, max_palavras: int = MAX_PALAVRAS_EDICAO) -> List[str]:
    """Problemas que impedem a mensagem de sair como está. Lista vazia = ok.
    `exigir_destaques`: só para o texto da IA; o executivo pode tirar o negrito à mão.
    `ancoras`: nomes que tornam a abertura específica (ver ancoras_da_conta); None pula essa checagem."""
    problemas = []
    if not (assunto or "").strip():
        problemas.append("Falta o assunto.")
    n = contar_palavras(corpo)
    if n > max_palavras:
        problemas.append(f"Tem {n} palavras; o máximo é {max_palavras}.")
    p = len(paragrafos(corpo))
    if p != PARAGRAFOS:
        problemas.append(f"Tem {p} parágrafos; precisam ser {PARAGRAFOS}.")
    extras = [b for b in paragrafos(corpo)
              if contar_palavras(b) < 2 or (b.rstrip().endswith((",", ":")) and not re.search(r"[.?!]", b))]
    if extras:
        problemas.append("Há uma saudação extra no lugar de um parágrafo: \"" + extras[0][:60] + "\".")
    if _APRESENTACAO_RE.search(corpo or ""):
        problemas.append("O texto se apresenta ou apresenta a Centralcomm; corte essa parte.")
    # Palavra que está na ficha ou no CTA é argumento do próprio produto (ex.: "otimização de pontos"), não vício de IA.
    da_ficha = {m.group(0)[:5] for m in _VOCAB_PROIBIDO_RE.finditer(_normal(ficha or ""))}
    achados = sorted({m.group(0).lower() for m in _VOCAB_PROIBIDO_RE.finditer(_normal(f"{assunto}\n{corpo}"))
                      if m.group(0)[:5] not in da_ficha})
    if achados:
        problemas.append("Vocabulário genérico: " + ", ".join(achados) + ". Troque por fatos da conta.")
    if _HISTORICO_NEGATIVO_RE.search(_normal(corpo)):
        problemas.append("Não comente a falta de histórico com a Centralcomm; fale da oportunidade.")
    # Ano que faz parte do nome de uma campanha do histórico ("Credencial SESC 2026") não é citar o ano.
    anos = sorted(set(_ANO_RE.findall(f"{assunto}\n{corpo}"))
                  - set(_ANO_RE.findall((ficha or "") + " " + " ".join(ancoras or []))))
    if anos:
        problemas.append("Não cite o ano (" + ", ".join(anos) + "); fale do mês ou do período.")
    primeiro = (paragrafos(corpo) or [""])[0]
    if primeiro and _ABERTURA_GENERICA_RE.search(primeiro):
        problemas.append("A abertura é genérica (\"" + primeiro.split()[0].strip(",.") + "…\"); comece pela conta.")
    elif primeiro and ancoras and not _cita_ancora(primeiro, ancoras):
        problemas.append("O 1º parágrafo não cita a conta, um cliente dela nem uma campanha recente.")
    marcados = destaques(corpo)
    if exigir_destaques and len(marcados) < MIN_DESTAQUES:
        problemas.append(f"Marque em negrito (**assim**) de {MIN_DESTAQUES} a {MAX_DESTAQUES} pontos fortes: "
                         "o valor, o bônus, o prazo ou o ganho.")
    elif len(marcados) > MAX_DESTAQUES:
        problemas.append(f"Tem {len(marcados)} trechos em negrito; o máximo é {MAX_DESTAQUES}.")
    longos = [d for d in marcados if len(d.split()) > 8]
    if longos:
        problemas.append("Negrito longo demais (marque só o ponto forte): \"" + longos[0][:50] + "\".")
    sobras = [v for v in _VARIAVEL_RE.findall(f"{assunto}\n{corpo}") if v != VARIAVEL]
    if sobras:
        problemas.append("Variável desconhecida: " + ", ".join(sorted(set(sobras))) + f". Só vale {VARIAVEL}.")
    inventados = sorted(_numeros(f"{assunto}\n{corpo}") - _numeros(fontes_numericas))
    if inventados:
        problemas.append("Números que não estão na ficha nem no histórico: " + ", ".join(inventados) + ".")
    return problemas


# ------------------------------------------------------------ prompt

def _bloco_historico(historico: List[Dict[str, Any]]) -> str:
    if not historico:
        return "Sem campanhas anteriores registradas com a Centralcomm."
    linhas = []
    for h in historico:
        partes = [h.get("titulo") or "Campanha"]
        if h.get("plataforma"):
            partes.append(str(h["plataforma"]))
        if h.get("periodo"):
            partes.append(str(h["periodo"]))
        if h.get("pct_objetivo") is not None:
            partes.append(f"entregou {h['pct_objetivo']}% do objetivo contratado")
        linhas.append("- " + " · ".join(partes))
    return "\n".join(linhas)


# Ângulos de abordagem: cada pessoa recebe um, para as mensagens não ficarem iguais.
ANGULOS = [
    "custo por mil impressões e eficiência do orçamento",
    "alcance e frequência na praça e no horário certos",
    "agilidade para ativar a campanha em poucos dias",
    "relatório e acompanhamento de cada tela",
    "o que a agência ganha ao atender os próprios clientes",
    "o momento do negócio da conta e o que vem no fim do ano",
]


def abertura(texto: str, palavras: int = 6) -> str:
    """Primeiras palavras do 1º parágrafo, sem a saudação: para não repetir aberturas na mesma campanha."""
    blocos = paragrafos(texto)
    return " ".join((blocos[0] if blocos else "").split()[:palavras]) if blocos else ""


def montar_prompt(conta: Dict[str, Any], oferta: Dict[str, Any], cta: str, *, executivo_nome: str,
                  pessoa: Optional[Dict[str, Any]] = None, angulo: Optional[str] = None,
                  evitar: Optional[List[str]] = None) -> Dict[str, str]:
    agencia = conta.get("tipo") == "agencia"
    clientes = [nome_legivel(n) for n in (conta.get("vinculados") or [])[:MAX_CLIENTES_NO_PROMPT]]
    if agencia:
        regra_tipo = (
            "Destinatário é uma AGÊNCIA de publicidade. O 3º parágrafo cita, por nome, até 3 clientes da agência "
            "(da lista abaixo) e diz em uma frase o que eles ganham."
            if clientes else
            "Destinatário é uma AGÊNCIA de publicidade sem clientes cadastrados aqui: fale dos clientes da agência "
            "de forma geral, sem inventar nomes."
        )
    else:
        regra_tipo = "Destinatário é um CLIENTE FINAL (anunciante): fale do negócio dele e do resultado para a marca."

    parceira = bool(conta.get("parceira_no_ano"))
    recente = parceira and bool(conta.get("parceira_recente"))
    if parceira:
        clientes_p3 = ", citando pelo nome até 3 clientes da agência" if agencia and clientes else ""
        if recente:
            tom = ("- Esta conta comprou com a Centralcomm nos últimos meses: é cliente atual. A mensagem é antes de tudo "
                   "um agradecimento; a oferta entra como um lembrete gentil, nunca como venda. Nada de dor, tensão, "
                   "\"Imagino que\", urgência ou argumento para convencer.\n")
            p1 = ("  1) O agradecimento (o parágrafo mais caloroso): agradeça pelo ano juntos e pela confiança, citando "
                  "pelo nome uma campanha recente do histórico e o que ela representou. Sincero, humano e específico, "
                  "sem exagero nem clichê.\n")
            p3 = "  3) Uma frase curta sobre a liberdade de uso" + clientes_p3 + ", sem argumentar nem enumerar canais.\n"
        else:
            tom = ("- Esta conta fez campanhas com a Centralcomm este ano: é parceira. Equilíbrio: agradeça de verdade e "
                   "apresente a oportunidade com clareza, sem tom de venda. Nada de dor, tensão, \"Imagino que\" ou "
                   "argumento para convencer.\n")
            p1 = ("  1) O agradecimento: agradeça pelo ano juntos citando pelo nome uma campanha do histórico (ou a conta). "
                  "Sincero e específico, sem exagero nem clichê.\n")
            p3 = ("  3) O que ela abre para a conta" + clientes_p3
                  + ": o ganho concreto e a liberdade de uso, sem enumerar canais, formatos ou plataformas.\n")
        metodo = (
            tom
            + "- Agradeça com \"Agradeço\" ou \"Queria agradecer\", nunca \"obrigado\"/\"obrigada\" nem \"juntos\"/"
            "\"juntas\": quem envia não tem o gênero informado.\n"
            "- Cite a campanha como uma pessoa falaria: o tema em letras normais (ex.: \"a campanha da Credencial SESC\"), "
            "sem copiar o título do PI com barras, maiúsculas, plataforma, datas ou abreviações como \"dez/2026\".\n"
            + "- É a última oportunidade comercial deste ano: diga isso com naturalidade, como um presente de fim de ano "
            "para quem esteve com a gente, não como pressão.\n"
            "- Os 4 parágrafos, nesta ordem:\n"
            + p1
            + "  2) A oportunidade: a última do ano, como celebração da parceria, com no máximo dois fatos da ficha.\n"
            + p3
            + "  4) Um convite leve, sem pressão: oferecer uma proposta (ex.: \"Se fizer sentido, te mando uma proposta.\" "
            "ou \"Posso te mandar uma proposta?\"). Nada de dia e horário marcados nem \"vamos planejar juntos\".\n"
        )
        regra_ano = ("- Pode falar do fim do ano e do começo do próximo (\"este ano\", \"o próximo ano\"), sem escrever "
                     "o número do ano (2026, 2027...), a não ser que esteja nos dados e provas.\n")
        estrutura = ("[agradecimento pelo ano]\n\n[a última oportunidade do ano, com os destaques]\n\n"
                     + ("[a liberdade de uso, curto]" if recente else "[o que ela abre]") + "\n\n[o convite]")
    else:
        metodo = (
        "- Escreva para uma pessoa, não para uma empresa: frases curtas, verbos concretos e uma imagem do resultado "
        "que ela consiga ver (o cliente dela no ar, a meta batida, a reunião em que ela leva a solução). "
        "Emoção vem do ganho concreto e de uma tensão real, nunca de adjetivos ou exclamações.\n"
        "- Os 4 parágrafos, nesta ordem:\n"
        "  1) A cena da conta: um fato específico dela (um cliente seu, uma campanha recente do histórico ou o "
        "período de um contrato) e o que ela pode ganhar agora. Nada que serviria para qualquer empresa.\n"
        "  2) A tensão: comece com \"Imagino que\" e nomeie uma dificuldade que essa pessoa sente no dia a dia, "
        "coerente com o cargo. Sem oferta e sem recursos neste parágrafo.\n"
        "  3) A virada: a oferta resolvendo essa tensão, com no máximo dois fatos da ficha"
        + (" e os clientes da agência citados pelo nome" if agencia and clientes else "") + ". "
        "Nada de menu de serviços: não enumere canais, formatos ou plataformas.\n"
        "  4) O pedido: um dia e um horário (ex.: terça ou quinta, de manhã, 30 minutos) ou uma pergunta que só "
        "essa pessoa pode responder. Nada de \"vamos planejar juntos?\".\n"
        )
        regra_ano = "- Não cite o ano (2026, 2027...) nem fale de virada de ano, a não ser que esteja nos dados e provas.\n"
        estrutura = "[cena da conta]\n\n[Imagino que… a tensão]\n\n[a virada, com os destaques]\n\n[o pedido]"

    system = (
        "Você escreve e-mails comerciais curtos da Centralcomm (mídia programática e DOOH) em português do Brasil.\n"
        "Regras obrigatórias:\n"
        f"- No máximo {MAX_PALAVRAS} palavras nos parágrafos (mire em 70 a 100), exatamente {PARAGRAFOS} parágrafos "
        "separados por linha em branco, cada um com 1 ou 2 frases curtas.\n"
        "- Não repita o nome da empresa como saudação nem abra com \"Prezados\".\n"
        f"- Comece com a linha \"{SAUDACAO}\" sozinha (a variável fica literal, é trocada no envio) e depois "
        f"exatamente {PARAGRAFOS} parágrafos. Sem despedida nem assinatura (a assinatura é colocada no envio).\n"
        "- Não se apresente nem apresente a Centralcomm (nada de \"sou o\", \"meu nome é\", \"a Centralcomm é\"). "
        "Nada de \"espero que esteja bem\".\n"
        + metodo
        +
        "- Vocabulário proibido (soa genérico): otimizar, maximizar, garantir, potencializar, impulsionar, alavancar, "
        "de forma eficaz, diferencial, sinergia, ecossistema, jornada, robusto, inovador. Não use essas palavras.\n"
        "- Use dados: cite pelo menos um número da ficha da oferta ou do histórico. "
        "NUNCA use número que não esteja na ficha ou no histórico.\n"
        "- Tom direto, sem jargão, sem emojis, sem listas com marcadores. Releia: toda frase precisa ter verbo e "
        "fazer sentido sozinha.\n"
        + regra_ano +
        "- Se a conta não tiver histórico com a Centralcomm, não comente isso (nada de \"sem campanhas anteriores\").\n"
        "- Escreva os nomes de empresas exatamente como vierem abaixo.\n"
        f"- Negrito: marque com **dois asteriscos** de {MIN_DESTAQUES} a {MAX_DESTAQUES} trechos curtos (até 6 palavras "
        "cada) com os pontos fortes: o valor, o bônus, o prazo ou o ganho principal. Não marque nomes de empresa "
        "(eles ganham negrito no envio) nem frases inteiras. Fora isso, sem markdown.\n"
        f"- {regra_tipo}\n"
        "Estrutura do corpo (linha em branco entre os blocos):\n"
        f"{SAUDACAO}\n\n" + estrutura + "\n"
        "Responda só com JSON: {\"assunto\": \"até 60 caracteres, sem a variável\", \"corpo\": \"...\"}"
    )
    oferta_txt = (
        f"Nome: {oferta.get('nome') or ''}\n"
        f"Contexto da oferta (só para entender; não copie frases, tom nem números daqui):\n{oferta.get('resumo') or ''}\n"
        f"Dados e provas (a fonte oficial; os únicos números permitidos, além do histórico):\n{oferta.get('provas') or '(nenhum)'}\n"
        f"Link: {oferta.get('link') or '(sem link)'}"
    )
    user = (
        f"Conta: {nome_legivel(conta.get('nome') or '')}\n"
        f"Tipo: {'Agência' if agencia else 'Cliente final'} · Classificação: {conta.get('classificacao') or '—'}\n"
        + (f"Clientes da agência: {', '.join(clientes)}\n" if agencia and clientes else "")
        + (f"Agências que atendem a marca: {', '.join(clientes)}\n" if not agencia and clientes else "")
        + f"Histórico com a Centralcomm:\n{_bloco_historico(conta.get('historico') or [])}\n\n"
        f"Oferta:\n{oferta_txt}\n\n"
        f"Chamada para ação desejada: {cta or 'responder o e-mail para conversar'}\n"
        f"Quem envia (não se apresenta, só para o tom): {executivo_nome}"
    )
    if pessoa:
        cargo = (pessoa.get("cargo") or "").strip()
        user += (
            f"\n\nDestinatário desta mensagem: {pessoa.get('nome') or 'contato'}"
            + (f" ({cargo})" if cargo else " (cargo não informado)")
            + ". Escreva pensando no papel dela na conta: decisão e diretoria pedem retorno e alcance; "
            "planejamento e mídia pedem execução e dados; financeiro e administrativo pedem custo e eficiência. "
            "Se o cargo não ajudar, fale da conta. Uma mensagem só para esta pessoa, nada genérico."
        )
        if angulo and not parceira:  # parceira: o agradecimento é o fio, sem ângulo de venda
            user += (f"\nÂngulo desta mensagem: {angulo}. Puxe o texto para esse ângulo, sem listar tudo da oferta.")
        user += ("\nNão copie frases da ficha: use os mesmos fatos com outras palavras e outra ordem. "
                 "Não escreva igual a um modelo de campanha.")
        if evitar:
            user += ("\nNão comece o 1º parágrafo como estas mensagens já começaram: "
                     + " | ".join(f'"{e}"' for e in evitar[:8]) + ".")
    return {"system": system, "user": user}


def fontes_numericas(conta: Dict[str, Any], oferta: Dict[str, Any], cta: str = "") -> str:
    """De onde a IA pode tirar números: dados e provas da ficha, CTA, histórico e nomes que contêm números.
    O texto livre "O que é" fica de fora: é contexto, e lá costumam estar anos e valores que não são o dado oficial."""
    return "\n".join([cta or "",
        oferta.get("nome") or "", oferta.get("provas") or "", oferta.get("link") or "",
        conta.get("nome") or "", " ".join(conta.get("vinculados") or []), _bloco_historico(conta.get("historico") or []),
        " ".join(nome_legivel(n) for n in conta.get("vinculados") or []),
    ])


# ------------------------------------------------------------ chamada

def _parse(texto: str) -> Dict[str, str]:
    bruto = (texto or "").strip()
    bruto = re.sub(r"^```(?:json)?\s*|\s*```$", "", bruto)
    inicio, fim = bruto.find("{"), bruto.rfind("}")
    if inicio == -1 or fim == -1:
        raise ErroIA("A IA respondeu fora do formato.")
    try:
        data = json.loads(bruto[inicio:fim + 1])
    except ValueError as exc:
        raise ErroIA("A IA respondeu fora do formato.") from exc
    corpo = str(data.get("corpo") or "").replace("\r\n", "\n").strip()
    corpo = com_saudacao(re.sub(r"\n{3,}", "\n\n", limpar_negrito(corpo)))
    return {"assunto": str(data.get("assunto") or "").replace("**", "").strip().strip('"'), "corpo": corpo}


_NEGRITO_RE = re.compile(r"\*\*([^*\n]{1,120})\*\*")


def destaques(corpo: str) -> List[str]:
    """Trechos marcados com **negrito** no corpo."""
    return [m.group(1).strip() for m in _NEGRITO_RE.finditer(corpo or "")]


def limpar_negrito(corpo: str) -> str:
    """Mantém só **trecho** bem formado: tira asteriscos soltos, negrito vazio e negrito na variável."""
    corpo = _NEGRITO_RE.sub(lambda m: m.group(0) if m.group(1).strip() and VARIAVEL not in m.group(1)
                            else m.group(1), corpo or "")
    partes = _NEGRITO_RE.split(corpo)  # pares = fora do negrito, ímpares = dentro
    return "".join(f"**{p}**" if i % 2 else p.replace("*", "") for i, p in enumerate(partes))


def _pedido_acao(acao: str, assunto: str, corpo: str) -> str:
    if acao == "corrigir":
        return ("\n\nTarefa: corrija apenas ortografia, gramática e pontuação do e-mail abaixo. Não mude o sentido, "
                f"a ordem nem os números. Mantenha {VARIAVEL} e os trechos em **negrito**.\n"
                f"Assunto: {assunto}\nCorpo:\n{corpo}")
    if acao == "melhorar":
        return ("\n\nTarefa: reescreva o e-mail abaixo para ficar mais claro e persuasivo, seguindo todas as regras. "
                f"Mantenha os fatos e {VARIAVEL}.\nAssunto: {assunto}\nCorpo:\n{corpo}")
    return "\n\nTarefa: escreva o e-mail desta conta."


def gerar(
    conta: Dict[str, Any],
    oferta: Dict[str, Any],
    cta: str,
    *,
    executivo_nome: str,
    chamar: Callable[[str, str], str],
    acao: str = "escrever",
    assunto: str = "",
    corpo: str = "",
    pessoa: Optional[Dict[str, Any]] = None,
    angulo: Optional[str] = None,
    evitar: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Escreve (ou melhora/corrige) a mensagem de uma conta ou de uma pessoa. `chamar(system, user) -> texto` é o modelo."""
    if acao not in ACOES:
        raise ValueError("Ação inválida.")
    if acao != "escrever" and not (corpo or "").strip():
        raise ValueError("Não há texto para ajustar.")
    prompt = montar_prompt(conta, oferta, cta, executivo_nome=executivo_nome, pessoa=pessoa, angulo=angulo, evitar=evitar)
    fontes = fontes_numericas(conta, oferta, cta)
    if acao != "escrever":
        # O texto do executivo pode ter números que ele mesmo pôs; eles valem como fonte.
        fontes += "\n" + assunto + "\n" + corpo
    user = prompt["user"] + _pedido_acao(acao, assunto, corpo)

    # A IA mira 110 (escrever e melhorar); corrigir só acerta a grafia do texto do executivo, que vai até 250.
    limite = MAX_PALAVRAS_EDICAO if acao == "corrigir" else MAX_PALAVRAS
    resultado = _parse(chamar(prompt["system"], user))
    ancoras = ancoras_da_conta(conta)
    ficha = texto_ficha(oferta, cta)
    problemas = validar(resultado["assunto"], resultado["corpo"], fontes_numericas=fontes, ancoras=ancoras, ficha=ficha,
                         exigir_destaques=acao != "corrigir", max_palavras=limite)
    for _tentativa in range(TENTATIVAS_EXTRAS):
        if not problemas:
            break
        dica = ""
        if any("não cita a conta" in p or "abertura é genérica" in p for p in problemas):
            dica = ("\nO 1º parágrafo deve começar citando um destes nomes: "
                    + ", ".join(ancoras[:6]) + ".")
        retry = (user + "\n\nSua versão anterior:\n" + json.dumps(resultado, ensure_ascii=False)
                 + "\nCorrija estes problemas e devolva o JSON completo, com a saudação e exatamente "
                 + f"{PARAGRAFOS} parágrafos (o 4º é só a pergunta final), até {MAX_PALAVRAS} palavras:\n- "
                 + "\n- ".join(problemas) + dica)
        try:
            nova = _parse(chamar(prompt["system"], retry))
            problemas_n = validar(nova["assunto"], nova["corpo"], fontes_numericas=fontes, ancoras=ancoras, ficha=ficha,
                         exigir_destaques=acao != "corrigir", max_palavras=limite)
            if len(problemas_n) <= len(problemas):
                resultado, problemas = nova, problemas_n
        except ErroIA:
            logger.info("crm_v3_comunicacao_ia: nova tentativa fora do formato; mantendo a anterior")
    if problemas and limite < MAX_PALAVRAS_EDICAO:
        # Passar um pouco das 110 depois das novas tentativas não trava a mensagem: o limite para sair é o da edição.
        problemas = validar(resultado["assunto"], resultado["corpo"], fontes_numericas=fontes, ancoras=ancoras, ficha=ficha,
                            exigir_destaques=acao != "corrigir", max_palavras=MAX_PALAVRAS_EDICAO)
    return {
        "assunto": resultado["assunto"],
        "corpo": resultado["corpo"],
        "status_ia": "revisar" if problemas else "ok",
        "avisos": problemas,
        "palavras": contar_palavras(resultado["corpo"]),
        "paragrafos": len(paragrafos(resultado["corpo"])),
    }


def _chave_openrouter() -> str:
    """Chave da tela de integrações (banco) e, se não houver, a do ambiente (OPENROUTER_API_KEY)."""
    import os

    try:
        from .services.integration_credentials import get_configuration
        chave = (get_configuration("openrouter", include_secrets=True) or {}).get("api_key") or ""
    except Exception:  # noqa: BLE001
        logger.warning("crm_v3_comunicacao_ia: credencial OpenRouter ilegível", exc_info=True)
        chave = ""
    return (chave or os.environ.get("OPENROUTER_API_KEY") or "").strip()


def chamar_openrouter(system: str, user: str) -> str:
    """Modelo da comunicação (CRM_V3_COMUNICACAO_MODEL). O teto de tokens fica muito acima de 110 palavras:
    a regra de tamanho é do texto, validada acima, não um corte na resposta."""
    import requests

    chave = _chave_openrouter()
    if not chave:
        raise ErroIA("A chave do OpenRouter não está configurada (integrações ou OPENROUTER_API_KEY).")
    try:
        resp = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={"Authorization": f"Bearer {chave}", "HTTP-Referer": "https://centralcomm.media",
                     "X-Title": "CentralComm AI - CRM comunicação"},
            json={"model": MODELO, "temperature": 0.4, "max_tokens": 4000,
                  "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
            timeout=90,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"] or ""
    except Exception as exc:  # noqa: BLE001 — HTTP/timeout viram mensagem para a tela
        logger.warning("crm_v3_comunicacao_ia: OpenRouter falhou: %s", type(exc).__name__)
        raise ErroIA("A IA não respondeu agora. Tente de novo.") from exc
