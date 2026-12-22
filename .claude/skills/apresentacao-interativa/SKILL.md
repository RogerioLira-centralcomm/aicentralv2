---
name: apresentacao-interativa
description: Padrão da Centralcomm para apresentações interativas com link público (CTV na Prática, pDOOH Max e as próximas) que substituem PDF e Google Slides. Use ao criar, revisar ou mudar qualquer apresentação em aicentralv2/apresentacoes/, ao transformar um PDF ou site em apresentação navegável, ou quando alguém pedir uma apresentação com rolagem, movimento, vídeo e medição por link.
---

# Apresentação interativa Centralcomm

Uma apresentação é uma página pública em `reports.centralcomm.media/connect/a/<slug>`, servida pelo blueprint de
`aicentralv2/apresentacoes/`. O motor (`static/motor.js`, `static/motor.css`) é um só; cada apresentação é um
template em `templates/apresentacoes/<slug>.html` e uma pasta de mídia em `static/<slug>/`. O plano de origem está
em `docs/plans/apresentacoes-interativas-ctv-pdooh.md`.

Referência de linguagem: `amplified.co/wrapped-2026` (uma ideia por tela, números grandes, faixas que alternam,
trechos que andam de lado).

## Antes de escrever

1. Leia o material de origem inteiro (PDF com `pymupdf`, site com o navegador ou `firecrawl-scrape`). Anote cada
   número com fonte, data e a ressalva que muda a leitura.
2. Monte o roteiro numa tabela antes do HTML: faixa (escura/clara), título, conteúdo, mídia, marco de leitura.
3. Gráficos: siga a skill `dataviz` (forma antes da cor, rótulo direto, uma série = sem legenda, validar a cor).

## Regras de densidade (obrigatórias)

- **No máximo 30 palavras por tela** visível (título + frases + rótulos), sem contar fontes e notas de rodapé.
  Abertura, grade de números e diagrama podem ir a 40, marcados com `data-limite="40"` na `<section>`.
- **Uma ideia por tela.** Se precisa de "e também", são duas telas ou uma vai para o PDF.
- **Título de 4 a 10 palavras**, afirmando o achado ("Mais apps não é mais público"), nunca o tema ("Sobreposição").
- **Um número ou uma imagem por tela.** Grade de números: até 4, com rótulo de 2 a 4 palavras.
- **Ressalva de até 12 palavras ao lado do número** que ela qualifica, nunca num rodapé distante.
- **Texto longo, método e contrato ficam no PDF completo**, oferecido no fecho como download.
- Rode `python .claude/skills/apresentacao-interativa/scripts/contar_palavras.py <template.html>` e corrija toda tela
  marcada como acima do limite.

## Estrutura de uma tela

```html
<section class="tela escura" data-tela="numeros">
  <p class="selo">O consumo</p>
  <h2 class="titulo" data-palavras>Título que afirma o achado</h2>
  <p class="apoio">Uma ou duas frases curtas.</p>
  <p class="fonte">Fonte, data.</p>
</section>
```

- `escura` / `clara` alternam a cada mudança de assunto.
- Trecho que anda de lado: `<section class="tela horizontal" data-horizontal>` com `.trilho > .cartao` dentro. Use
  no máximo dois por apresentação. No celular e no tablet o dedo arrasta o trilho para os lados (o motor já faz).
- Números que contam: `<span data-conta="88" data-decimais="0">88</span>` (o valor final já está no HTML).
- Painéis de indicadores por canal ou formato: dados em `indicadores.py` + `{% include "apresentacoes/_indicadores.html" %}`. Só serviços de mídia,
  com indicadores do catálogo de estratégias e o aviso "Números de exemplo".
- Etapas que acendem com a rolagem: `<ol data-etapas>` com um `<li>` por etapa.

## Movimento

- Títulos palavra por palavra (`data-palavras`), números contando, barras crescendo, etapas acendendo: no máximo
  600 ms e uma vez só (as etapas acompanham a rolagem).
- O conteúdo está no HTML desde o início; a animação só revela. Sem JavaScript, tudo aparece.
- Cada bloco se revela quando ele mesmo entra na vista, nunca a tela inteira de uma vez: no celular a tela é mais alta que o aparelho.
- No toque há movimento preso à rolagem (`--foco`, `--desvio`, `--entra`, `--sai`), só com `translate`, `scale` e `opacity`.
- `prefers-reduced-motion`: nada se move, o vídeo não toca sozinho.
- Nunca animar elemento com `filter` ou `backdrop-filter` (trava celular). Imagens: só `transform` e `opacity`.
- Rolagem presa só nos trechos horizontais.

## Mídia

- Pelo menos **um vídeo** por apresentação, `muted playsinline loop`, com `poster` (primeiro quadro), botão de som.
- **Vídeo de apresentação** (até 1 min, 16:9, com som, toca no toque): `video` em `DECKS` + `{% include "apresentacoes/_video.html" %}`. O MP4 vai em
  `static/<deck>/apresentacao.mp4`, com `.jpg` (capa) e `.vtt` (legendas) opcionais de mesmo nome. Sem o MP4, só `?interno=true` vê o espaço.
- Imagens em `.jpg`/`.webp` com largura máxima de 1600 px e `width`/`height` no HTML.
- Imagem feita com IA leva o selo visível "Ilustração do formato". Imagem com marca real de terceiro só com esse
  selo, e a decisão de usá-la fica registrada no plano.

## Medição (Super Tag, nunca código próprio)

- A página carrega a Super Tag do site `www.centralcomm.media` (o Reports é subdomínio dele), antes de qualquer GTM.
- O motor chama `CaduSuperTag.progress(pct)` com o progresso da rolagem (incluindo os trechos horizontais). Os marcos
  do site (15/40/75/100) devem cair em telas com sentido; registre no roteiro onde cada um cai.
- Chamada final: `CaduSuperTag.event('falar_executivo', {conversion: true})`. Download do PDF é medido sozinho.
- `?interno=true` (equipe) e `?cl=<código>` (link por contato) já são tratados pela tag; a página não faz nada.

## Conferência antes de entregar

- [ ] Contador de palavras sem telas acima do limite.
- [ ] Cada número confere com a fonte original e tem fonte e data na tela.
- [ ] Desktop (1440), tela média (~1024) e celular (390): nada corta, nada rola de lado fora dos trilhos.
- [ ] Rolar até o fim manda 15, 40, 75 e 100 para a Super Tag (ver no painel ou em `read_network_requests`).
- [ ] `?interno=true` não manda nada.
- [ ] Com "reduzir movimento", tudo legível e parado.
- [ ] `pytest tests/test_apresentacoes.py` passa.
