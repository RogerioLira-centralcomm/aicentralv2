# Apresentações interativas com link público rastreado — CTV na Prática e pDOOH Max

Plano de 2026-12-21. Nada implementado ainda.

## Objetivo

Trocar PDF e Google Slides por apresentações navegáveis, com movimento, abertas por link público no Reports
(`reports.centralcomm.media`). Cada link enviado a um cliente é medido: abrir, chegar a 15%, 40%, ao fim, ver o vídeo.
Para nós, isso já é conversão. A medição é da Super Tag, e o que for criado para ela vale para todos os sites.
Cada visita também passa pelo GTM, para pixel de remarketing de quem abriu.

Primeira apresentação: **CTV na Prática** (PDF de 20 páginas, 7 cases). Segunda: **pDOOH Max**, com base no site
`centralcomm.media/pdooh-max`.

## Pasta nova

Tudo fica numa pasta própria, sem misturar com o código de Fluxos, Super Tag ou Ao vivo:

```
aicentralv2/apresentacoes/
  __init__.py            blueprint com a rota pública de cada deck
  templates/apresentacoes/
    deck.html            casca comum: navegação, barra de progresso, Super Tag, GTM
  decks/
    ctv-na-pratica/      deck.json (conteúdo), imagens/, video/
    pdooh-max/           deck.json, imagens/, video/
frontend/apresentacoes/  motor de navegação (Vite + TS + Motion), um build para todos os decks
```

O motor é um só; cada deck é conteúdo (`deck.json` + mídia). Uma terceira apresentação vira só uma pasta nova em
`decks/`.

## Navegação e design (revisão de 2026-12-21, referência: Amplified Wrapped 2026)

A primeira versão do plano previa capítulos trocados por setas na horizontal e telas na vertical. A revisão troca
isso por um modelo mais natural e mais forte, inspirado em `amplified.co/wrapped-2026`:

- **Eixo principal vertical.** A pessoa só rola: mouse, trackpad e celular fazem o mesmo gesto. Rolar também é o que
  mede o progresso, sem botão a aprender.
- **Trechos que viram horizontais.** Em dois momentos a seção fica presa na tela e a rolagem vertical passa a mover
  o conteúdo para o lado: as **quatro plataformas** e os **sete cases**. É onde a navegação "brinca". Setas do
  teclado e arrastar de lado também andam nesses trechos. No celular viram um carrossel com arraste.
- **Ritmo de cor.** Capítulos alternam faixa escura (verde-escuro da marca) e faixa clara, como na referência. Cada
  troca marca uma mudança de assunto sem precisar de título de seção.
- **Cada tela tem uma ideia.** Selo pequeno em cima (ex.: "O consumo"), título grande de 4 a 10 palavras, no máximo
  uma ou duas frases curtas, e um número ou uma imagem. Nada de parágrafo.
- **Grade de números** (como "A decade of human attention"): número grande com unidade menor, rótulo de 2 a 4
  palavras e uma linha de contexto com a fonte.

### Movimento

| Elemento | Movimento | Limite |
|---|---|---|
| Títulos | entram palavra por palavra ao aparecer | 600 ms no total, uma vez |
| Números | contam do zero até o valor | só na primeira vez que aparecem |
| Barras (ranking) | crescem da esquerda | junto com o número |
| Caminho do anúncio (6 etapas) | cada etapa acende conforme a rolagem | ligado à rolagem, volta se a pessoa voltar |
| Plataformas e cases | deslizam para o lado com a rolagem | só nesses dois trechos |
| Imagens | leve aproximação (zoom de 1,00 a 1,05) | sem filtro animado (trava celular) |

Regras: nada some ou depende de animação para ser lido (o conteúdo está na página desde o início, a animação só
revela); com "reduzir movimento" ligado no sistema, tudo aparece parado; nenhuma rolagem presa fora dos dois trechos
horizontais.

## Construção das páginas com skills

Cada apresentação é uma construção própria, de estúdio, não um modelo preenchido. Para manter esse nível em todas,
o trabalho passa por skills:

| Etapa | Skill | Para quê |
|---|---|---|
| Padrão da casa | **`apresentacao-interativa`** (skill nova do projeto, criada com `skill-creator`) | Reúne tudo que toda apresentação precisa: identidade Centralcomm, regras de design (uma imagem forte por tela, cor em campos que vão até a borda, títulos grandes, pouco texto, nada de "01/02/03", cards com barra de destaque, ícones emoji ou degradê roxo), navegação horizontal/vertical, regras de movimento (sem animar elemento com filtro, desligar em `prefers-reduced-motion`), espaço de vídeo, ligação com a Super Tag e GTM, e uma lista de verificação final. Toda apresentação nova começa chamando essa skill. |
| Identidade visual | `firecrawl-website-design-clone` | Extrai do site da Centralcomm e do pDOOH Max cores, fontes, espaçamentos e componentes para um `DESIGN.md`, que a skill da casa usa. |
| Material de origem | `pdf` | Tira as imagens do PDF do CTV na resolução original (capa, ilustração 3D, imagens dos cases) e o texto por página. |
| Material de origem | `firecrawl-scrape` | Lê as páginas do pDOOH Max que faltam (`?pagina=plataforma`, `?pagina=planejar`), quando formos fazer esse deck. |
| Gráficos | `dataviz` | Todos os gráficos: 76/14/10 do consumo, ranking JustWatch, curva Cenp-Meios 2017–2025, números dos cases. Mesma paleta e regras de leitura nos dois temas. |
| Conferência | `run` + navegador do app | Abrir cada apresentação em 400px, ~700px e desktop, navegar do começo ao fim, conferir que os marcos chegam à Super Tag e que `?interno=true` não conta. |
| Revisão | `code-review` | Depois de cada commit, como já é regra do projeto. |

A skill `apresentacao-interativa` também guarda as **regras de densidade** desta revisão: no máximo 30 palavras
por tela, uma ideia por tela, um número ou uma imagem por tela, ressalva de até 12 palavras ao lado do número, e
texto longo só no PDF. Ela inclui uma conferência automática que conta as palavras de cada tela e aponta as que
passarem do limite.

A skill `apresentacao-interativa` é a primeira entrega da parte visual: ela é escrita junto com o deck do CTV e
ajustada com o que aprendermos nele, para o pDOOH Max já sair no mesmo nível.

## Conteúdo do CTV na Prática (roteiro enxuto)

**O problema:** o PDF tem 7.620 palavras, de 400 a 650 por página. Lido numa tela, isso é um documento, não uma
apresentação. **A regra nova:** no máximo 30 palavras por tela, uma ideia por tela.

**Ajuste de 2026-12-21:** o roteiro passou de 14 para **9 telas**, só com os **4 cases que têm resultado
publicado**, e com **abertura e fecho novos**. Fica com cerca de 350 palavras (menos de 5% do PDF). O estudo
completo continua no botão "Baixar o estudo completo (PDF)", no fim, com o download medido pela Super Tag.

O que sai da tela e fica só no PDF: método, ressalvas longas, compra e contrato, CSAI/SSAI/SGAI, a tela de
reengajamento (o case XPPen mostra isso na prática), os cases sem resultado (Netflix × McDonald's, Disney+ ×
L'Oréal, HBO Max × Burger King) e a lista longa de fontes (fica numa gaveta no fim).

| # | Faixa | Tela | Conteúdo na tela | Marco (aprox.) |
|---|---|---|---|---|
| 1 | escura | **Abertura com vídeo** | O vídeo em loop, sem som, atrás do título: "**76% do tempo na TV conectada já é streaming.**" Linha abaixo: "Base de Smart TVs Samsung, outubro de 2026." Botão "Ver com som" | |
| 2 | escura | Os números | Grade: **88 mi** espectadores de CTV no Brasil (67% da pop. digital, 2025) · **26,4 mi** TVs conectadas ativas · **2,3 bi** horas por mês · **5** apps por TV (só Brasil; o dado global de assinaturas fica no PDF) | 15% |
| 3 | clara | **Quatro plataformas** (horizontal) | Um cartão por plataforma, já com o ranking: Prime Video 21% · Disney+ 19% · Netflix 18% · HBO Max 11% (interesse na JustWatch, 2T26), o diferencial em uma frase e como comprar. Rodapé: "Mede interesse, não minutos assistidos." | |
| 4 | clara | Mais apps ≠ mais público | Dois círculos que se sobrepõem com a rolagem: "Um novo parceiro pode só repetir as mesmas TVs. Compre o público que soma." | 40% |
| 5 | escura | Antes de comprar | Ficha mínima em 6 itens curtos (unidade e período · inventário · público · frequência · mensuração · custo total) e, embaixo, a pergunta: "Qual evento gera a impressão, e quem confirma?" | |
| 6 | escura | Como o anúncio chega à tela | As 6 etapas acendendo com a rolagem: app → ad server → DSP → decisão → player → medição | |
| 7 | clara | **Quatro cases** (horizontal) | Um cartão por case (abaixo). Rodapé: "Resultados das fontes; não isolam o efeito da CTV." | 75% |
| 8 | clara | Três conclusões | "A escala já é real." · "O valor está no público que soma." · "O formato acompanha o momento." | |
| 9 | escura | **Fecho** | "**Sua marca na tela que a casa mais assiste.**" + "Montamos o plano de CTV com você." Botões: falar com o executivo (medido como conversão) · baixar o estudo completo · gaveta de fontes | Fim |

**Os quatro cases, na ordem do funil:**

| Case | Número na tela | Lição em uma linha |
|---|---|---|
| Roku × Toyota (EUA, 2T26) | **+150%** de alcance sobre o resto da compra de CTV | Vale o público que o parceiro soma |
| Roku × Angi (EUA, 1T26) | **+80%** em conversão sobre a média de CTV da marca | Da TV para o celular |
| Prime Video × Sofidel (Itália, 2024) | **+2,5%** em vendas no varejo · 97% de conclusão | Vídeo medido até a gôndola |
| Prime Video × XPPen (EUA) | **+207%** em vendas a novos clientes | Exposição seguida de reengajamento |

Cada cartão mostra um número principal só; o segundo número, quando houver, fica menor. A ressalva de base (ex.: "+150%
sobre o restante da compra de CTV, não sobre a população") fica na mesma linha do número.

**Qualidade da informação:**

- Cada número leva fonte e data na mesma linha, e a ressalva que muda a leitura fica ao lado (ex.: Toyota "89% e
  +150% usam bases diferentes").
- Antes de publicar: conferir cada número com a fonte original (o PDF cita as fontes, mas a apresentação vai a
  clientes e precisa estar certa) e a data "edição 2026".

**Imagens:**

- Inventário do PDF: capa em pé (1240×1754, não serve para tela deitada), ilustração 3D do caminho do anúncio
  (2172×724) e 7 imagens de case (1600×900, boa resolução). O resto é logotipo pequeno.
- A ilustração 3D vira um **desenho animado em HTML/SVG** (as 6 etapas), mais nítido e animável.
- As imagens dos cases são **ilustrações feitas com IA usando marcas reais** (McDonald's, Toyota, Netflix, Roku...),
  com o selo "Ilustração do formato". Numa página pública enviada a clientes, o selo fica sempre visível. Fica como
  decisão se mantemos essas imagens ou trocamos por cenas sem logotipo das marcas.
- A abertura não usa a capa do PDF: o fundo é o vídeo da apresentação, em loop e sem som, com um véu escuro para o
  título ficar legível. Sem vídeo carregado (rede lenta ou "reduzir movimento"), fica o primeiro quadro como imagem.
- Com só 4 cases, entram 4 das 7 imagens do PDF: Toyota, Angi, Sofidel e XPPen.

**Vídeo:** o PDF não tem. Como agora ele abre a apresentação, precisa funcionar sem som e em loop: 8 a 12 segundos
de uma sala com TV conectada trocando de app e o anúncio entrando, gerado com Seedance 2.5 pelo OpenRouter.
Alternativa: um vídeo que vocês já tenham.

## Conteúdo do pDOOH Max (segunda etapa)

Do site: 7 redes parceiras (NEOOH, helloo, JCDecaux, RZK Digital, Kallas, b.drops, WE OOH), 27 capitais, 4 tipos de
ambiente (edifícios, ruas, transporte, consumo) com 7 fotos, 10 simulações de marca, Sync Mobile (raio 200 m / 500 m /
1 km), e o painel Cenp-Meios: OOH de R$ 1,26 bi (2017) a R$ 3,51 bi (2025), 12,1% do total; 71% dos profissionais
pretendem investir mais em DOOH (IAB/Galaxies). O site não publica audiência, número de telas próprio nem preço; a
apresentação também não inventa esses números.

Capítulos: Abertura · O mercado (curva 2017–2025 animada) · Onde aparece (galeria de ambientes) · Redes e cidades
(mapa com as 27 capitais acendendo) · Sync Mobile (simulação do raio em volta da tela) · Como funciona a campanha ·
Simulações de marca · Chamada. **Vídeo:** sequência de telas da cidade gerada a partir das fotos do site, ou captura
do simulador Sync Mobile. Faltam ler as páginas `?pagina=plataforma` e `?pagina=planejar` do site.

## Medição: tudo pela Super Tag (vale para todos os sites)

Decisão de 2026-12-21: a medição não é feita só para as apresentações nem fica no CentralX. Cada apresentação é um
site comum com a Super Tag instalada, e o que falta entra na Super Tag para todos os sites. O painel é o da Super Tag
no Reports.

### O que a Super Tag já faz hoje

- Visita e página (inclusive em páginas de uma tela só, pela troca de endereço `#capitulo/tela`).
- Rolagem em 25/50/75/100%.
- Vídeo: início, progresso e fim.
- Evento próprio com marca de conversão: `CaduSuperTag.event('nome', {conversion: true})`.
- Identificar visitante (`identify`), consentimento (`setConsent`), separação de robôs, instalação pelo GTM.

### O que entra na Super Tag (para todos os sites)

1. **Marcos de rolagem configuráveis por site.** Hoje são fixos em 25/50/75/100; passa a aceitar a lista do site
   (ex.: 15/40/75/100). Os marcos podem ser marcados como conversão.
2. **Progresso informado pela página.** `CaduSuperTag.progress(40)`: para páginas que não rolam, como a apresentação
   na horizontal, a própria página diz quanto foi visto, e conta como os mesmos marcos da rolagem.
3. **`?interno=true` em qualquer site.** Com o parâmetro, a Super Tag para de medir naquele navegador (fica guardado,
   para não depender de o parâmetro continuar no endereço; `?interno=false` desfaz). Também publica
   `cadu_interno: true` no `dataLayer`, para o GTM do site bloquear pixels nessas visitas. Sem o parâmetro, a visita
   é de quem recebeu o link: conta e recebe pixel.
4. **Links de envio por destinatário.** No painel da Super Tag, "Novo link de envio": escolhe uma página do site,
   a empresa e o contato. Sai um endereço com um código curto (`?cl=k7f2ab`). Quem abre fica ligado ao contato, como se
   tivesse sido identificado, sem formulário. Serve para apresentação, proposta, landing page, qualquer site com a
   tag.
5. **Tabela "Links enviados"** no painel da Super Tag: página, empresa, contato, quem enviou, data, acessos, maior
   progresso, viu o vídeo, conversões, último acesso; e funil por página: abriu → 15% → 40% → fim → chamada.

Tabela nova: `cadu_reports_supertag_links` (código, site, caminho, cliente, contato, criado_por, criado_em,
revogado_em). Os eventos continuam nas tabelas da Super Tag; a visita guarda o código do link. Migração pela
ORDER.txt, testada em Postgres local.

### Na apresentação

- A apresentação chama `CaduSuperTag.progress()` a cada tela, `CaduSuperTag.event('chamada', {conversion: true})` no
  botão final, e o vídeo é medido sozinho.
- Os mesmos marcos vão para o `dataLayer`, para o GTM usar como conversão nos pixels (Meta, Google Ads, LinkedIn).
- A Super Tag entra direto no `<head>`, **antes** do GTM, para o `cadu_interno` já estar no `dataLayer` quando os
  pixels disparam (instalada pelo próprio GTM, ela roda depois deles).
- Política de segurança da página liberando Super Tag, GTM e os domínios dos pixels.
- **LGPD:** aviso de cookies com opção de recusar; sem aceite, o pixel não carrega (a Super Tag já respeita
  `setConsent`).

## Fases

0. **Decisões abaixo** e contêiner GTM criado.
1. ✅ Super Tag: marcos configuráveis, `progress()`, `?interno=true` (com testes, valendo para todos os sites).
2. ✅ Super Tag: links de envio e tabela "Links enviados" no painel.
3. Skill `apresentacao-interativa` + `DESIGN.md` da marca; depois motor de navegação e deck CTV com conteúdo e
   imagens do PDF, publicado no Reports com a Super Tag.
4. GTM, aviso de cookies e pixels na apresentação.
5. Vídeo do CTV e revisão visual no celular e no desktop.
6. Deck pDOOH Max (conteúdo do site, vídeo), começando pela skill `apresentacao-interativa`.

## Decisões em aberto

0. **Imagens dos cases:** manter as ilustrações feitas com IA com marcas reais (sempre com o selo) ou trocar por cenas
   sem logotipo?

1. **Links de envio na Super Tag:** um por contato (recomendado), mais um link genérico por apresentação para post e assinatura de e-mail?
2. **GTM:** contêiner novo para as apresentações ou o já usado no site da Centralcomm? Quais pixels (Meta, Google Ads,
   LinkedIn)?
3. **Aviso de cookies** antes do pixel: de acordo?
4. **Vídeo do CTV:** gerar com IA ou usar um vídeo que vocês já têm?
5. **Endereço:** `reports.centralcomm.media/connect/a/...` ou um caminho mais curto/apresentável, como
   `centralcomm.media/a/...`?

## Construção (2026-12-21)

Feito em `aicentralv2/apresentacoes/` (rota pública `/connect/a/ctv-na-pratica`), com motor próprio em JS puro
(`static/motor.js`, `static/motor.css`), sem etapa de build. Pedidos do usuário durante a construção, todos aplicados:

- **Layout da Amplified:** abertura com título enorme, linha fina e três colunas (a terceira em verde); grade de
  números com matriz de 100 pontos (76% streaming); fecho informativo claro com diagrama que desce
  (plataformas + público único + mensuração → plano de CTV → público que soma, com prova).
- **Rolar para baixo move o conteúdo para o lado** em três trechos: plataformas, linha do tempo do caminho do anúncio
  (pontos na linha central, passos alternando em cima e embaixo, acendendo ao passar) e cases. Vale também no
  celular e no tablet.
- **Fundos com imagem presa** em "Antes de comprar" e na chamada final: o conteúdo passa por cima.
- **Teclado:** ↓ ↑ espaço PageDown/Up andam de parada em parada (cada cartão é uma parada), ← → também, Home/End,
  1–9 vão à tela.
- **Ícones** de linha em toda a apresentação (`templates/apresentacoes/_icones.html`).
- Vídeo provisório da abertura: montado com as 7 cenas de TV do PDF (18,8 s, sem som). O vídeo com IA continua em aberto.
- Limite de palavras: 30 por tela; abertura, números e diagrama até 40 (`data-limite`). Total: cerca de 400 palavras.
- Super Tag com `data-cadu-scroll="manual"`: a página informa 15/40/75/100 pelas telas. **Os marcos 15 e 40 só
  contam depois de cadastrados como extras no site www.centralcomm.media** (painel Super Tag → Marcos de leitura).
