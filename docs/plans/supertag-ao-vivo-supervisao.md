# Super Tag Ao vivo → Supervisão de acessos

Análise de 2026-12-19.

## Decisão e o que foi feito (2026-12-19)

O Ao vivo passou a ser uma **página própria em Vue**, feita para monitoramento. O restante do Reports, a navbar
incluída, continua em React. É uma variação do caminho B abaixo: o Vue não está montado dentro do React, é uma
página separada.

- **Página**: `/connect/ao-vivo/<site>`, com o template `cadu_connect/ao_vivo.html`. A rota fica em
  `reports_site_live.py`.
- **Código**: `frontend/supertag-ao-vivo/`.
  - As telas do protótipo vieram para cá.
  - `src/model.js` adapta o `/live` real para o modelo do protótipo, com teste em `tests/model.test.js`.
  - `src/sites.js` lê o `/live` a cada 10 s e o `/live/day` a cada 1 min.
  - A tela mostra o site com 15 s de atraso, para que os passos lidos com atraso ainda apareçam andando.
- **Back-end**: `GET /api/v2/reports/supertag/sites/<id>/live/day` devolve os totais do dia, no fuso de São Paulo.
  Conversão segue a regra da Visão geral (`action_type`): formulário, WhatsApp, ida à inscrição, ligação e e-mail (decidido em 2026-12-22; "Sinal" deixou de existir).
- **Build**:
  - alvo `ao-vivo` em `build_frontend_fast.sh` e em `deploy.sh`;
  - a saída fica em `static/cadu_connect/ao_vivo/` e está no `.gitignore`;
  - a versão do bundle é a data de modificação do `app.js`.
- **React**: `journey/live` redireciona para a página Vue. A tela antiga, que tem robôs e link público, continua em
  `journey/live?classico=1`.
- **Pendências**:
  - levar os robôs e o link público para a tela Vue;
  - funil a partir das etapas do Fluxo (hoje vem das rotas mais comuns da última hora);
  - prints das páginas no mapa;
  - janelas maiores que 1 hora no replay.

## O que é a pasta `supertag-supervisao`

- **Não tem back-end.** É um app Vue 3 + Vite + Three.js, só de tela.
- **Todos os dados são inventados** em `sites.js`: `snapshot()` gera sessões falsas por hash
  (198 para a "Rede Batista", 88 para a "Loja Demo"). Os totais do dia (14.038 acessos, 612 sinais,
  328 formulários) estão escritos no código. O relógio começa fixo em 18/12/2026 14:28.
- Funil, mapa e posição dos nós (`x`/`y`) também estão escritos à mão por site.
- O que dá para aproveitar é **o desenho e a interação**:
  - indicadores do dia (online agora, acessos, sinais, confirmados, taxa)
  - funil com bonequinhos por etapa e saídas por etapa (`FunnelPeople.vue`)
  - mapa da jornada com nós, ligações e quem passou por cada uma (`JourneyMap.vue`)
  - sessão isolada: percurso, cliques e rolagem (`SessionPath.vue`, `SessionTrace.vue`)
  - alertas de conversão (`Alerts.vue`)
  - histórico "Conversões e sinais" com replay e velocidade
  - `world.js`: bonequinhos 3D em Three.js puro, sem Vue. Dá para levar quase sem mudança.

## O que já existe no Ao vivo (aicentralv2)

- Back-end real em `aicentralv2/cadu_connect/reports_site_live.py`
  (`GET /api/v2/reports/supertag/sites/<id>/live`):
  - sessões com passos, sinais, origem, campanha, aparelho, rolagem, tempo e cliques
  - quem voltou (30 dias), robôs à parte
  - janelas de 15 min até 1 mês, páginas de 300 sessões, cache de 1 min
  - prints das páginas
- Front em React: `frontend/reports-v1/hubs/journey/Live.jsx` e `LiveWorld.jsx` (3D com salas
  e prints).
- Link público: `reports_live_share.py`, `public_live.html` e `frontend/reports-v1/PublicLive.jsx`. Desde 22/12/2026 abre o
  Ao vivo clássico (React), só leitura e só do site do link, com leituras próprias em `/connect/public/live/<token>/…`.
  Esta tela Vue saiu do menu no mesmo dia; o endereço `/connect/ao-vivo/<site>` continua abrindo.

## Conclusão

A pasta não pode substituir o Ao vivo como está: ela não tem fonte de dados, e o Reports é
React, não Vue. Para fazer a troca, levamos as telas do protótipo para o Ao vivo e as ligamos ao
back-end que já existe. O back-end ganha o que o protótipo pressupõe e ainda não temos.

### O que falta no back-end

| Protótipo pede | Hoje | Proposta |
|---|---|---|
| Totais do dia (acessos, sinais, confirmados, taxa) | só contagem da janela | `day_totals` com o dia de São Paulo e cache de 1 min |
| Funis por site | não há | etapas do Fluxo do site; sem Fluxo, as 5 jornadas mais comuns |
| Mapa (nós, ligações, x/y) | não há | nós e posições do quadro do Fluxo; sem Fluxo, grade automática pelas páginas mais vistas |
| Conversão | `signals` com 5 tipos | Todos contam como Conversão, pela regra da Visão geral |
| Alvo do clique e rolagem por passo | existe (`clicks`, `scroll`) | só converter o formato |
| Linha do tempo em segundos | horários ISO | o adaptador converte para segundos desde o início da janela |

## Caminhos

**A — Recomendado: levar para React.** Reescrever os componentes Vue como React dentro de
`hubs/journey/`. `world.js` é copiado quase igual. Um adaptador puro, com teste, transforma a
resposta de `/live` no modelo do protótipo.
- Prós: uma só stack, login e cliente reaproveitados, CSS sob controle, sem segundo framework no
  bundle.
- Contras: mais trabalho, cerca de 1.700 linhas de Vue para portar.

**B — Ilha Vue dentro do React.** Adicionar `@vitejs/plugin-vue` ao build dos Reports e montar o
`App.vue` dentro da rota.
- Prós: rápido para ver funcionando.
- Contras:
  - dois frameworks no bundle
  - o `style.css` do protótipo é global e mexe em `html.dark`
  - as preferências ficam em um cookie próprio
  - conflita com o tema Untitled
  - vira dívida

## Fases (caminho A)

0. **Decisões** (abaixo).
1. **Back-end**: acrescentar ao `live_snapshot` os campos `day_totals`, `funnels`, `map` e
   `outcomes` de cada sessão, sem quebrar os campos atuais. O link público continua usando
   `public_view`. Testes em `tests/test_reports_site_live_*.py` com `.venv/bin/python`.
2. **Adaptador** `supervisionModel.js` (API → modelo do protótipo), com teste em
   `tests/frontend`.
3. **Telas**: cabeçalho e indicadores, funil, mapa, sessão isolada, alertas, histórico e replay.
   `world.js` entra como módulo, com Three.js carregado só quando abre, como hoje.
4. **Manter o que o protótipo não tem**:
   - painel de robôs
   - link público
   - janelas longas com "Mostrar mais"
   - "Voltou · Nª visita"
   - prints das páginas
5. **Trocar a rota** `journey/live` e apagar `LiveWorld.jsx` e `live-world.css` só quando tudo
   isso estiver funcionando.
6. **Verificar** em `localhost:5050/connect/app` com a Rede Batista real, depois rodar
   `build_frontend_fast.sh`.

## Decisões pendentes

1. Caminho A ou B.
2. Funil: usar as etapas do Fluxo do site (recomendado), ou definir o funil numa tela nova?
3. Mapa 3D: manter as salas com prints (atual) ou usar a grade de nós do protótipo? Ou as duas,
   com uma chave para alternar?
4. O que conta como conversão: resolvido em 2026-12-22, mesma regra da Visão geral.

## Cuidados

- O working tree tem alterações sem commit nos mesmos arquivos do Reports: `main.jsx`,
  `useApi.js`, `PagesList.jsx`, `reports_pages.py` e outros. Adicionar ao commit só por nome.
- O `.env` local aponta para o banco de produção. As consultas novas só leem, mas `day_totals`
  sobre o dia inteiro precisa de índice em `(site_id, occurred_at)`. Conferir antes.
- Captura automática desligada: o mapa usa só os prints que já existem.
