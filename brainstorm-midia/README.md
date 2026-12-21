# Media Brainstorm

Quadro de trabalho para reuniões de brainstorm de mídia com o time do cliente.
Mostra o ano anterior em cima, as campanhas do próximo ano embaixo, as soluções
de mídia da Centralcomm nas laterais (ligadas às campanhas por setas) e, na base,
o público principal e os objetivos de negócio. Cada campanha abre um **palco**
com perguntas guiadas, sugestão de soluções, fluxo e simulador de verba.

## Estrutura

```
src/               código em TypeScript (Vite + Motion para as animações)
  main.ts          entrada e eventos (clique, arrastar, teclado, esticar meses)
  quadro.ts        quadro: capa, linha do tempo, laterais, setas, base
  construcao.ts    modo construção da campanha (núcleo, órbitas, catálogo, plumbob)
  estado.ts        estado salvo no navegador e regras (peças, prontidão, praças, planos)
  editor.ts        modais: editar campanha, nova campanha, novo público, novo objetivo
  planos.ts        planos de mídia · material.ts material para o cliente e resumo
  estilo.css       visual
modelo/            igual para todos os clientes
  dist/            gerado por `npm run build` (quadro.js + quadro.css): é o que as páginas carregam
  solucoes.js      catálogo de soluções de mídia (dados, sem build)
  marca/           logo Centralcomm
clientes/
  _novo-cliente/   esqueleto comentado para copiar
  sicoob/          primeiro cliente (dados.js + img/)
```

Um cliente novo muda só `clientes/<id>/dados.js` e as imagens em `img/`.

## Como abrir e alterar

```bash
cd brainstorm-midia && npm install && npm run build
```

```bash
python3 -m http.server 8811 --bind 127.0.0.1 --directory brainstorm-midia
```

Abra `http://127.0.0.1:8811/clientes/sicoob/` (use sempre o mesmo endereço: o quadro fica salvo
por endereço no navegador). Depois de mudar algo em `src/`, rode `npm run build` (ou `npm run watch`).

## Criar um cliente

1. Copie `clientes/_novo-cliente/` para `clientes/<id>/`.
2. Preparo antes da reunião (pesquisa): peça ao Claude para pesquisar o cliente em fontes
   públicas (notícias, comunicados, YouTube, regulamentos de promoção) e preencher
   `archive` (campanhas do ano anterior com mês de início e fim), `segments` (públicos),
   `temasAnunciados` e `objetivosNegocio`. Cada item cita uma chave de `sources`.
   Não inventar números: só o que foi divulgado.
3. Logo do cliente em `img/logo-cliente.svg` (ou mude `cliente.logo`). Sem o arquivo,
   o quadro mostra o nome do cliente no bloco colorido.
4. Opcional: `sugestoes` com ideias prontas (o grupo coloca no quadro pelo botão "Ideias prontas").

## Na reunião

- Capa com Centralcomm e cliente → **Começar o brainstorm**.
- **+ Nova campanha** (ou `N`) abre um modal rápido: nome opcional, meses, objetivo e públicos.
  `+` no mês também cria. Arrastar um card do ano anterior para um mês repete a campanha.
- Esticar a campanha: passe o mouse no card e puxe a alça da borda esquerda ou direita.
  O lápis no card abre a edição (nome, período, produto, ideia, KPI, observações).
- As mídias usadas aparecem nas laterais com seta para cada campanha (mesmo sem estarem fixadas).
- Na base: **+ público** e **+ objetivo** criam itens na hora. Dados próprios (1P) e remarketing
  aparecem como selos nos cards.
- Clique num card para o **modo construção**: a campanha é o núcleo; públicos (incluindo dados
  próprios e remarketing), mídias, praça e métricas entram em órbita. O catálogo embaixo tem uma
  aba por etapa: Objetivo, Público, Praça (Nacional, estados e capital/interior), Mídia, Formatos
  (por mídia), Métricas, Verba e Inspiração do ano anterior.
- O balão "Pergunte ao grupo" traz respostas de um clique e uma linha curta para escrever.
- A coluna da esquerda mostra **o que falta para o plano** (clique leva à aba) e o plumbob fica verde
  quando a campanha está pronta: objetivo, público, praça, mídias com formato, métricas, verba e
  ao menos uma resposta por etapa.
- Atalhos: `N` nova campanha, `P` planos, `F` tela cheia, `1` `2` `3` semestre/ano, `Esc` volta,
  `Alt+←/→` troca de campanha na construção.

## Estimativas (benchmarks)

Com mídias e verba escolhidas, a coluna "Como medir" mostra a faixa provável de impressões, alcance,
frequência, cliques, CPM, CTR e resultado do objetivo; cada mídia mostra seu CPM, CTR e impressões.
É a mesma conta do app (`aicentralv2/estrategias/estimativa.py`): benchmarks de mercado, praça pelo
IBGE 2022, capital mais cara e interior mais barato. Mídia sem benchmark aparece como "cotar com o veículo".
Para atualizar `modelo/benchmarks.js` (na raiz do repositório):

```bash
.venv/bin/python brainstorm-midia/ferramentas/exportar_benchmarks.py
```

Com `--com-admin` o script também lê os valores editados no admin do app (só leitura, banco do `.env`).

## Planos de mídia e material para o cliente

Um brainstorm gera vários planos. Cada plano é um conjunto de campanhas do quadro com um
cenário de verba (Essencial, Ampliado ou Integrado: valor por campanha e quantas soluções entram).

- **Planos de mídia** (topo do quadro ou `P`): arraste campanhas da bandeja para cada plano,
  ou use **Um plano por cenário** para criar os três de uma vez e depois tirar campanhas.
- Cada plano mostra verba ilustrativa, campanhas, objetivos cobertos, soluções e linha do tempo.
- **Apontamentos da reunião** (bandeja direita) vão para o material como próximos passos.
- **Baixar material para o cliente** gera um HTML único (logos embutidas): planos lado a lado,
  detalhe de cada plano, campanhas com objetivo, públicos, soluções, métricas e registros da
  reunião, objetivos de negócio, públicos, aprendizados do ano anterior e próximos passos.
  Para PDF: abra o arquivo e use Imprimir → Salvar como PDF. Os chips "No material" ligam ou
  desligam os registros das perguntas e os aprendizados do ano anterior.
- **Resumo** (topo) continua como versão interna para imprimir; **⋯ → Exportar JSON** guarda
  o quadro (o estado fica só no navegador usado na reunião).

## Catálogo de soluções

`modelo/solucoes.js`. Sem preços. `bomPara` orienta as sugestões: `objetivos` com os
mesmos rótulos de `dados.js`, `grupos` (B2C, B2B, Agro) e `praca` (serve recorte local).
Fontes: centralcomm.media (pdooh-max, lp-ctv, especiais/formatos-interativos, /canal/*)
e o plano pDOOH InDrive de dez. 2026 (Sync Mobile, especificações, condições).
A página /portais do site está fora do ar (410); a ficha de Portais usa os canais de portal do catálogo.

## Portais da área do cliente

O botão **+ portais** (lateral de portais e aba Mídia) abre a lista da área do cliente (Descobrir > Portais, ~970).
Por padrão mostra os Principais (Top 10 nacional e Top 10 de cada estado); a busca procura em todos.
A lista vem de `modelo/portais.js`, gerado só em leitura a partir do banco do `.env`:

    .venv/bin/python brainstorm-midia/ferramentas/exportar_portais.py

## pDOOH Max

pDOOH é planejado na plataforma pDOOH Max. No quadro ele só é sinalizado na campanha:
fica fora da verba, do mínimo, dos formatos e da estimativa.

## Duração na estimativa

A faixa de frequência do benchmark vale para 4 semanas. A estimativa usa as semanas da campanha:
frequência × √(semanas/4) (entre 0,5x e 2,5x), e o alcance sai de impressões ÷ frequência.
Benchmarks: `exportar_benchmarks.py --com-admin` lê os valores do admin (hoje a tabela está vazia, valem os padrões).
