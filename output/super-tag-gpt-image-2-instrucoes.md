# Super Tag — instruções para gerar as telas no GPT Image 2

Elementos, fluxos e painel Ao vivo como estão sendo construídos no Super Tag (reports.centralcomm.media).
Cada bloco tem: **o que é**, **prompt pronto** (em inglês, que o modelo segue melhor; o texto que aparece na
tela fica em português) e **o que evitar**. Gere sempre com o **Bloco 0** colado antes, para tudo sair no mesmo estilo.

---

## 0. Sistema visual (colar antes de qualquer prompt)

```
STYLE SYSTEM — "Super Tag supervision room"
Product UI for marketing analytics, light theme, calm and premium, like a self-driving-car rider screen
mixed with a cozy isometric life-simulation game. Clean SaaS chrome around a playful 3D world.

Canvas/UI: white cards (#FFFFFF) on very light gray page (#F9FAFB), 1px borders #EAECF0, radius 12px,
soft shadow 0 1px 3px rgba(16,24,40,.08). Typography: Inter-like sans serif; titles #101828 semibold,
body #475467, muted #667085; numbers tabular. Primary blue #2554EB / #175CD3. Success green #12B76A
(light #ECFDF3, text #067647). Warning orange #F79009 (light #FFFAEB). 
3D world: low-poly, flat shading, soft hemisphere light, gentle shadows, pastel blue ground #EEF4FF,
orthographic isometric camera ~35° from top, slightly rotated (~20°) so rows read left to right.

Origin colours (used on people, bars, avatars): Meta Ads #6938EF (letter "M"), Google Ads #1570EF ("G"),
Organic search #0E9384 ("B"), Direct #667085 ("D"), Other sites/referral #E04F16 ("R"),
Social #DD2590 ("S"), Email #CA8504 ("@"), WhatsApp #15803D ("W"), AI assistants (ChatGPT etc.) #7F56D9 ("IA").
Use round letter badges in these colours instead of real brand logos.

All on-screen text in Brazilian Portuguese. No lorem ipsum. Crisp, legible UI text.
```

**Evitar sempre:** logos reais de marcas, rostos realistas/fotográficos, tons escuros/neon de "sala de guerra",
gradientes fortes, texto em inglês na interface, gráficos 3D de pizza.

---

## 1. Elementos (gerar um por imagem, fundo neutro, para virar biblioteca)

### 1.1 Mini bonequinho (pessoa visitante)
**O que é:** cada visita do site é um bonequinho low-poly de ~1,6 "unidade" de altura. Roupa = cor da origem.
Estados: andando, lendo no celular (parado na página), acenando (chegou a uma conversão).
Anel flutuante: verde = mostrou sinal de conversão; laranja = voltou ao site.

```
[STYLE SYSTEM]
Character sheet on plain #EEF4FF background, 3 rows x 3 columns, isometric low-poly mini people
(Sims-like, chunky, friendly, no facial details, simple skin tones varied, short hair caps).
Row 1 "andando": walking pose mid-stride, arms swinging — shirts in #6938EF, #1570EF, #0E9384.
Row 2 "lendo": standing, head tilted down, right hand holding a small dark phone in front of chest — shirts #E04F16, #667085, #7F56D9.
Row 3 "acenando": right arm raised waving, tiny hop — shirts #6938EF, #1570EF, #15803D.
Above two of the figures a floating thin ring: one green #12B76A (sinal de conversão), one orange #F79009 (voltou ao site).
Soft round contact shadow under each. Small labels under each figure in Portuguese.
```

### 1.2 Sala de página
**O que é:** cada página do site é uma sala quadrada (piso branco com borda azul-clara #B2CCFF, duas paredes baixas
atrás e à esquerda #DFE7F7) com um "celular gigante" em pé mostrando o print real da página. Etiqueta embaixo:
nome da página + "N pessoas".

```
[STYLE SYSTEM]
Single isometric low-poly room tile on #EEF4FF: square white floor slab with light-blue edges (#B2CCFF),
two low walls (back and left, #DFE7F7). Near the back wall stands a giant smartphone-shaped screen on a small
foot (dark bezel #1D2939) showing the top of a Brazilian school website: hero photo of smiling students,
headline "Matrículas Abertas 2027", a green button "Quero me inscrever". Four mini people inside (Meta purple),
two reading on phones, one walking in. Floating white pill label in front edge: bold "Matrículas Abertas"
and blue small text "4 pessoas".
```

### 1.3 Sala de conversão (portal)
```
[STYLE SYSTEM]
Isometric low-poly tile, mint floor #ECFDF3 with green edges #32D583, a glowing green half-arch portal
(#12B76A, soft emissive) at the back. One mini person in Google-blue shirt waving with a green ring above head.
Pill label: "Foi se inscrever". Variants side by side: "No WhatsApp", "Contato".
```

### 1.4 Entrada
```
[STYLE SYSTEM]
Isometric low-poly entrance tile, cream floor #FFFAEB with orange edges #FDB022, simple orange door frame
(two posts and a lintel, #F79009). Three mini people in different origin colours stepping in through the frame.
Pill label "Entrada" in orange text.
```

### 1.5 Pílulas da camada de status (estilo carro autônomo)
```
[STYLE SYSTEM]
UI component sheet on white: stacked rounded pills (white, soft shadow) with short live sentences:
"18/12, 14:28" (dark pill, white text, clock),
"8 pessoas em Matrículas Abertas · /cbm · maioria do Meta Ads",
"3 pessoas em Matrículas Abertas · /cbb · todas do Meta Ads",
"1 pessoa · foi se inscrever · Google Ads" (green pill).
Bold numbers, muted secondary text after the dot.
```

### 1.6 Cards "Precisa de você"
```
[STYLE SYSTEM]
Row of three white cards with a coloured left border (4px), small uppercase heading "PRECISA DE VOCÊ" above:
1) orange border, light cream background — title "Saída na primeira página", text "176 de 203 pessoas que
   entraram por Matrículas Abertas saíram sem ver outra página (87%).", blue link "Abrir a análise da página →".
2) green border, mint background — "Sinais de conversão", "25 pessoas mostraram sinal de conversão
   (9% das 290 visitas carregadas).", link "Ver só essas pessoas".
3) blue border — "Origem que mais converte", "Google Ads: 18 de 102 visitas com sinal (18%).",
   link "Filtrar a lista por Google Ads".
```

### 1.7 Badges de origem e avatar de sessão
```
[STYLE SYSTEM]
Icon set: round 28px avatars with a white letter on origin colour (M purple, G blue, B teal, D gray, R orange,
S pink, @ amber, W green, IA violet). Variants: with a small green online dot; with a green ring (conversion);
with an orange chip "Voltou · 3ª visita". Also small inline chips: "Foi se inscrever" (green, external-link icon),
"Chamou no WhatsApp" (green, chat icon), "Clicou para contato" (blue, phone icon).
```

---

## 2. Fluxos

### 2.1 Fluxo base (automático, um por site)
**O que é:** mapa em colunas, da esquerda para a direita: **Origens → 1ª página → 2ª página → 3ª página → Conversões**.
Cards de origem com ícone e cor; cards de página com o print do celular no topo (ou card compacto sem print),
número de visitas, % do total e barra laranja "saem aqui"; cards de conversão verdes com ranking por origem.
Linhas curvas de espessura proporcional ao tráfego, na cor da origem. Card de página é clicável → análise da página.

```
[STYLE SYSTEM]
Wide 16:9 dashboard screenshot. Header: "Fluxo base · redebatista.com", segmented control "7 dias | 30 dias | 90 dias",
buttons "Mostrar prints" and "Compartilhar". Below, a left-to-right flow map on light gray canvas with column titles
"ORIGENS", "1ª PÁGINA", "2ª PÁGINA", "3ª PÁGINA", "CONVERSÕES".
Origins column: white cards with coloured left accent and letter badge: "Meta Ads 6.893 visitas · 47%",
"Google Ads 4.526 · 31%", "Outras campanhas 1.451 · 10%", "Busca orgânica 765 · 5%", each with small green line
"423 converteram · 6,1%" and orange "578 recorrentes".
Page columns: cards with a small phone screenshot thumbnail on top (school website), title "Colégio Batista Mineiro",
path "/cbm/", "9.633 sessões", thin orange bar "6.258 saem aqui · 65%"; one card in "capturando print" state with a
purple pill; hover state shows a badge "Análise da página →".
Conversions column: green-bordered cards "Foi se inscrever · 904 visitas · 6% do total" with a mini ranking table
(origin badge, bar, "565 · 12,5%") and "Chamou no WhatsApp · 718 visitas".
Smooth bezier connectors, thickness by traffic, tinted by origin colour.
```

### 2.2 Fluxo criado pelo usuário — modo Monitorar
**O que é:** o mapa desenhado pelo usuário (páginas e etapas) com uma **coluna fixa de Origens à esquerda**
(ícone + nome + visitas + barra na cor da origem + "→ página de chegada"), barra de status no topo do mapa e
gráficos de monitoramento.

```
[STYLE SYSTEM]
16:9 app screenshot. Top bar: back link "← Fluxos", flow name "Rede Batista · Processo seletivo", pill "Publicado v26",
tabs "Editar | Revisão | Páginas | Monitorar" (Monitorar active), buttons "Compartilhar", "Publicar alterações".
Left fixed rail "Origens · 13.677 visitas chegaram": stacked cards with origin badge, name, number, thin bar in the
origin colour and links "→ Colégio Batista Mineiro 5.300", "→ Colégio Batista Brasil 1.540"; a dashed card
"Observada, não desenhada".
Center: node map on dotted canvas — page nodes with small screenshot thumbnails, numbers "9.633 sessões",
blue measured edges, a "Formulário · Processo seletivo" step and a green "Inscrição no processo seletivo" end node.
Floating summary pill on top: "13.677 chegaram · 1,1 páginas por visita · 13.677 saíram · Maior saída: Colégio Batista Mineiro".
Right panel "Jornada observada" with tabs "Resumo | Conversões | Páginas fora" and rows "Adicionar ao rascunho".
Legend bottom-left: "Caminho medido", "Sem passagens no período", "Nova passagem".
```

### 2.3 Fluxo como mundo 3D (próxima fase, para estudo)
```
[STYLE SYSTEM]
Isometric low-poly board version of a marketing funnel: on the left an orange "Entrada" gate, then rooms for each
step of the flow (page rooms with giant phone screens), and green portal rooms at the end ("Inscrição",
"WhatsApp"). Mini people flow along soft blue paths; a visible queue of people piles up in front of one room
labelled "Gargalo · 65% saem aqui" with an orange warning pill. Floating pills with counts on each room.
Managerial, readable, playful.
```

---

## 3. Painel Ao vivo

### 3.1 Tela completa — Vista 3D (janela 60 min)
```
[STYLE SYSTEM]
Full 16:9 desktop screenshot of a web app. Left sidebar (white): logo "Super Tag", client selector "Rede Batista",
site "redebatista.com", menu items "Visão geral, Fluxos, Ao vivo (active), Páginas, Comportamento do site, Mídia,
Relatórios, Alertas".
Page title "Ao vivo" + subtitle "Quem está no site agora e por onde cada pessoa está passando.", tabs "Pessoas | Robôs",
button "Compartilhar".
Summary bar: "3 online agora", "18 pessoas em 60 min", green pill "1 com sinal de conversão", "1 voltaram",
"0 robôs agrupados", select "Janela 60 min", "Atualiza a cada 10 s".
Left column list: origin filter "Todas as origens · 18", section "ONLINE AGORA 3" with green pulse, then "JÁ SAÍRAM 15";
compact rows with avatar badge, "Meta Ads · #CBM | PROCESSO SELETIVO…", "Matrículas Abertas · 1 página",
"Instagram · iOS · há 9 min"; one row highlighted with green chip "Foi se inscrever".
Main area: "PRECISA DE VOCÊ" three cards (as element 1.6). Below, card "Agora no site" with segmented control
"Telas | Vista 3D" (Vista 3D active) and an origin legend; inside, the isometric low-poly world (rooms with giant phone
screens, green portals, orange entrance) with mini people, status pills top-left, button "Tela cheia" top-right.
Below the stage: "Conversões ao vivo" grid of small cards "chamou no WhatsApp · Meta Ads · há 6 h".
```

### 3.2 Replay de janela longa (1 dia / Ontem / 1 semana / Mês)
```
[STYLE SYSTEM]
Same app, window select "1 dia". Summary: "579 visitas de pessoas · último dia", "25 com sinal de conversão",
"51 voltaram", small line under it "sinais e retornos entre as 290 visitas carregadas (1–295)".
List grouped by day headers "Hoje 60", "Ontem", rows denser; at the bottom "Mostrar mais 120 de 230" and a pager
"Sessões 1–295 de 612 · ← Mais recentes | Mais antigas →".
Stage title "Replay · Último dia": busy isometric world at midday, ~25 mini people walking between rooms,
a dark clock pill "18/12, 14:28" and status pills; under the canvas a player bar: button "Pausar", long blue
scrubber at 45%, time "18/12, 14:28", speed select "1×".
```

### 3.3 Tela cheia de supervisão (TV da operação)
```
[STYLE SYSTEM]
Fullscreen 16:9, no app chrome: the isometric world fills the screen on #EEF4FF. Top-left stack of status pills
(clock + 3 sentences). Top-right button "Sair da tela cheia". Bottom-right translucent panel "Precisa de você"
with two compact alert cards (orange "Saída na primeira página 87%", green "25 sinais de conversão").
Mini people clearly visible, one selected figure 35% larger with a highlighted outline and a tooltip
"Google Ads · 3 páginas · foi se inscrever".
```

### 3.4 Detalhe de uma pessoa (ao clicar no bonequinho)
```
[STYLE SYSTEM]
Card "SEGUINDO AO VIVO · 2 DE 5" with avatar badge "M", title "Meta Ads", subtitle
"#CBM | PROCESSO SELETIVO | AON — Valadares/MG · Instagram · iOS · tela 440px · chegou às 21:42:20",
chips "Abriu dentro do Instagram", "Veio de Instagram", "No celular", button "Pausar".
Timeline rows: "21:42:20 · 1 · Matrículas Abertas · 9 s · leu 25% · Clicou em Matrículas Abertas",
"21:42:44 · Saiu para processoseletivo.colegio.redebatista.edu.br" (green row).
Footer "Última atividade há 4 min · sessão 98370519".
```

---

## 4. Dicas para manter consistência no GPT Image 2

1. **Sempre o Bloco 0 primeiro.** Mude só o bloco do elemento.
2. **Uma imagem de referência:** gere o 1.1 (bonequinhos) e o 1.2 (sala) primeiro, aprove, e anexe como referência
   nos prompts das telas completas ("match the characters and room style of the attached image").
3. **Proporção:** telas completas 16:9 (1536×864 ou 1920×1080); elementos 1:1; tela cheia 16:9.
4. **Texto legível:** peça "crisp legible UI text, Portuguese" e mantenha frases curtas; se uma frase sair errada,
   regenere só aquela área (edição/inpainting) em vez da imagem toda.
5. **Dados de exemplo:** use números do mesmo conjunto (579 visitas, 25 sinais, 290 carregadas, Meta 155,
   Google 102) para as telas conversarem entre si.
6. **Sem marcas reais:** origens como badges de letra colorida; o print do site pode ser genérico de escola.
7. **Para o estilo "Sims" sem copiar jogo:** peça "original cozy isometric low-poly style", nunca o nome de um jogo.
