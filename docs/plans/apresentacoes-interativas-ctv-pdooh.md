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

## Navegação e design

- **Capítulos na horizontal, detalhes na vertical.** Setas ←/→ trocam de capítulo; ↑/↓ descem dentro dele. Rolagem do
  mouse e gesto de arrastar fazem o mesmo. No celular, tudo vira uma rolagem vertical com capítulos marcados.
- Movimento com Motion: entrada dos números contando, imagens com leve parallax, transição de capítulo deslizando de
  lado e de tópico subindo. Respeita `prefers-reduced-motion`.
- Mapa de capítulos sempre acessível (um botão abre a grade de todas as telas) e barra de progresso no rodapé.
- Espaço de imagem em cada capítulo: tela cheia, metade imagem/metade texto, ou galeria.
- **Pelo menos 1 vídeo por apresentação**, tocando sem som com botão para ativar; o vídeo é medido (início, 50%, fim).
- Última tela: chamada para falar com o executivo (WhatsApp ou e-mail), também medida.
- Visual da marca Centralcomm, escuro, tipografia grande, pouco texto por tela: o PDF tem parágrafos longos; aqui cada
  tela leva uma ideia, e o texto longo fica num "ler mais" que abre por cima.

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

A skill `apresentacao-interativa` é a primeira entrega da parte visual: ela é escrita junto com o deck do CTV e
ajustada com o que aprendermos nele, para o pDOOH Max já sair no mesmo nível.

## Conteúdo do CTV na Prática

| Capítulo (horizontal) | Telas (vertical) | Mídia |
|---|---|---|
| 1. Abertura | Capa · "A disputa agora envolve audiência, dados e contexto" | capa do PDF |
| 2. Como a tela é usada | 76% streaming / 14% linear · 26,4 mi TVs, 2,3 bi horas · 5 apps por TV · 88 mi espectadores (67% da pop. digital) | gráfico animado |
| 3. Streaming no Brasil | Ranking JustWatch 2T26 (Prime 21%, Disney+ 19%, Netflix 18%, HBO Max 11%) · US$ 157,1 bi, +14% · "interesse não é audiência" | barras animadas |
| 4. Quatro plataformas | Uma tela por plataforma, com o que se compra e os formatos | logos/telas |
| 5. Do público ao plano | Ficha mínima (6 itens) · cobertura depende de sobreposição | cards que viram |
| 6. Como a compra funciona | Caminho de uma oportunidade de anúncio · CSAI/SSAI/SGAI · o que medir | ilustração 3D do PDF, animada em etapas |
| 7. Exposição ao reengajamento | 3 passos Amazon Ads/Prime Video | fluxo animado |
| 8. Cases (7) | Uma tela por case: Netflix×McDonald's, Disney+×L'Oréal, HBO Max×Burger King, Toyota (89%, +150%), XPPen (+207%), Sofidel (97%, +2,5%), Angi (+39%, +80%) | imagens dos cases do PDF |
| 9. Conclusões | 3 temas · chamada para o executivo | **vídeo** |
| 10. Fontes | Lista de fontes, como no PDF | — |

Cuidados do PDF que ficam: os avisos de "reconstrução editorial ilustrativa" nas imagens dos cases e as ressalvas de
cada número (base, período, o que não mede). As imagens saem do próprio PDF (cada página tem 1 ou 2).

**Vídeo:** o PDF não tem. Proposta: um vídeo curto gerado (Seedance 2.5 pelo OpenRouter) de uma sala com TV conectada
trocando de app, com o anúncio entrando. Alternativa: vídeo institucional que vocês já tenham.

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

1. **Links de envio na Super Tag:** um por contato (recomendado), mais um link genérico por apresentação para post e assinatura de e-mail?
2. **GTM:** contêiner novo para as apresentações ou o já usado no site da Centralcomm? Quais pixels (Meta, Google Ads,
   LinkedIn)?
3. **Aviso de cookies** antes do pixel: de acordo?
4. **Vídeo do CTV:** gerar com IA ou usar um vídeo que vocês já têm?
5. **Endereço:** `reports.centralcomm.media/connect/a/...` ou um caminho mais curto/apresentável, como
   `centralcomm.media/a/...`?
