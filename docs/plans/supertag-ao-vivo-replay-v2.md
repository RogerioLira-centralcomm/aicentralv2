# Ao vivo e Replay: plano de correção

21/12/2026. Tela `/connect/ao-vivo/<site>` (Vue, `frontend/supertag-ao-vivo`). Status: aguardando aprovação.

## Resumo

O modelo aprovado foi desenhado com 198 visitas simuladas. A tela real recebe, em muitos sites, 4 visitas por hora. O Replay quebra nesse caso porque mostra só quem agiu nos últimos 90 segundos: com 4 visitas em uma hora, ficou **cerca de 90% do tempo vazio** na medição com dados simulados. O plano troca a regra do Replay, corrige a presença no Ao vivo e adapta o desenho a poucos dados.

## O que está errado

| # | O que se vê | Causa | Situação |
|---|---|---|---|
| 1 | Replay quase sempre vazio | `at()` em `model.js` só mantém quem teve evento nos últimos 90 s | Medido: 89% e 91% |
| 2 | "Online agora 0" com alguém no site | `at()` ignora `last_seen_at`; quem lê parado por mais de 90 s some | Reproduzido |
| 3 | Ninguém aparece andando no Replay | A animação usa tempo do site: 2,8 s viram 47 ms a 60× | Calculado no código |
| 4 | Replay termina no futuro | "1 hora" tem 65 minutos: o servidor soma 5 min em `window_end` | Reproduzido |
| 5 | "Ao vivo · 15 s de atraso" durante o Replay | O cabeçalho não muda com o modo | Visto na tela |
| 6 | "Acessos hoje" no Replay de outro período | Os totais não seguem o período | Visto na tela |
| 7 | "Nenhuma sessão com os filtros atuais" sem filtro; "0 · —"; "1 sessões" | Um só texto para todos os vazios; sem plural | Visto na tela |
| 8 | Funil com 0 em tudo e "Saídas 100%" | Mistura pessoas de agora com saídas da última hora | Lido no código |
| 9 | Mapa de 650 px com colunas vazias | Altura fixa e colunas só com quem está presente | Visto na tela |
| 10 | Visita longa mostra só 2 páginas | O mapa corta depois da segunda | Lido no código |
| 11 | "Conversões e sinais" cobre "Voltar ao vivo" | Botão flutuante | Visto na tela |
| 12 | Lista filtrada sem explicação | O filtro fica salvo por 30 dias | Lido no código |

## Como deve funcionar

**Ao vivo: quem está no site agora.** Presença por `last_seen_at`, a mesma regra do servidor. O número do topo e a lista nunca discordam.

**Replay: o que aconteceu no período.** As visitas se acumulam conforme o relógio avança: quem já saiu continua na lista e no trajeto, esmaecido. O relógio salta os trechos sem evento e avisa ("38 min sem visitas"). Assim, uma hora com 4 visitas vira um filme de poucos segundos, sem tela vazia.

**O desenho segue a quantidade de dados.**

| Visitas no período | Desenho |
|---|---|
| 0 | Um aviso com a última visita e um atalho para o período em que houve visitas |
| 1 a 15 | Cada visita em uma linha, com todas as páginas e o resultado |
| 16 a 80 | Mapa por páginas, só com colunas que têm gente |
| Mais de 80 | Mapa com faixas de volume; pessoas só nas conversões e na visita escolhida |

## Fases

**1. Números certos.** Itens 2, 4, 5, 6, 7, 8 e 12. Mexe em `model.js`, `App.vue` e na janela de `reports_site_live.py`.
Pronto quando: topo, lista e funil batem com o servidor para o mesmo conjunto de visitas.

**2. Replay novo.** Itens 1 e 3: acumular visitas, saltar vazios, animar em tempo de tela (cerca de 0,6 s em qualquer velocidade) e marcar as visitas e conversões na linha do tempo.
Pronto quando: com 1, 4 e 300 visitas, nenhum trecho fica vazio por mais de 2 s.

**3. Desenho pela quantidade.** Itens 9, 10 e 11, aproximando a tela do modelo: sessões à esquerda, páginas com contagem no centro, trajetos principais e conversões à direita.
Pronto quando: aprovado em imagens com 0, 1, 4, 40 e 300 visitas, no computador e no celular.

**4. Uma tela só.** Trazer os ícones oficiais, a entrada das conversões e a leitura "pararam / seguiram para fora" da tela React (`?classico=1`). Migrar robôs e link público, que hoje só existem nela, e aposentá-la.

Cada fase leva testes automáticos com 0, 1, 4 e 300 visitas; hoje eles só cobrem volume alto.

## Fora do plano

- Novos dados na tag: tudo acima usa o que já é coletado.
- A Vista 3D. No celular, o Replay da tela antiga ainda abre em 3D e fica ilegível; a fase 4 resolve ao aposentá-la.

## Decisão

Recomendo aprovar as fases 1 e 2 juntas: a 1 sozinha acerta os números, mas o Replay continua vazio.
