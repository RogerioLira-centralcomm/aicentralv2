# Link público do PI — estudo e proposta v3

Caso analisado: PI 084706 · PUC Minas – Uber PMP | Pós Graduação 2027 (`id_pi` 184),
`/campanha/p/puc-puc-minas-uber-pmp-pos-graduacao-2027-entfrt`, visto no ar em 18/12/2026.

Código: `aicentralv2/campanha_acompanhamento_publico.py` (payload e contexto),
`templates/campanha_publica/*.html`, rota em `routes.py` (`campanha_acompanhamento_publica`).

---

## 1. O que está errado hoje

### 1.1 "Falar com o executivo" abre e-mail genérico

O que o cliente vê: "Escreva para operacao@centralcomm.media" (mailto).

Causa (dados + código):

| Fonte | Valor para este PI |
|---|---|
| `cadu_pi.id_resp_comercial` | **NULL** (é o único PI com link público ativo sem responsável; 126 de 127 PIs têm) |
| `cadu_campanhas.id_responsavel_operacao` | NULL |
| `tbl_cliente.vendas_central_comm` (PUC) | 10 = **"Usuário Comercial"** (cadastro genérico; 103 clientes apontam para ele) |
| João Figueiredo | `tbl_contato_cliente` id 5, ativo, tem telefone e foto |

O payload só procura o executivo em `pi.id_resp_comercial`; depois tenta a operação; sem os dois,
`contato.html` cai no mailto de operações. O executivo do cliente nem é consultado, e se fosse,
mostraria "Usuário Comercial".

Correção:
- **Dado:** `cadu_pi.id_resp_comercial = 5` no PI 184 (e corrigir `vendas_central_comm` da PUC).
- **Código:** cadeia PI → cotação (`responsavel_comercial`) → cliente (`vendas_central_comm`),
  ignorando o cadastro genérico "Usuário Comercial". Nunca cair em mailto.
- **Formato:** o botão do topo vira o próprio executivo (foto + nome, "Falar com João") e abre
  uma gaveta com WhatsApp como ação principal e telefone; a aba `/contato` deixa de existir.
- **Trava:** ao ativar o link público no admin, avisar se o PI não tem executivo.

### 1.2 Documentos com informações erradas

**"Acordos do PI" é texto fixo, não vem do PI.** Em `montar_payload_acompanhamento_campanha`:
"5 dias úteis antes do início", "Até 2 dias úteis após o envio", "Dashboard de entregas,
atualização diária", "Canal oficial: E-mail do grupo da campanha" são iguais para todo PI.
"Praças: Conforme PI" aparece porque a cotação não tem praça. O período mostra 15/01, mas o PI
termina em 16/01 (a campanha termina 15/01).

**Arquivos com rótulo e conteúdo trocados.** Conteúdo real das pastas:

| Link na página | Conteúdo |
|---|---|
| "PI assinado / pasta principal" | só `LEIA-ME.txt` |
| "Documentos assinados" | só `LEIA-ME.txt` |
| "Plano de mídia / peças" | **o PI em PDF**, a proposta e os 2 criativos 1200×627 |
| financeiro (prestação) | só `LEIA-ME.txt` |

O cliente clica em "PI assinado" e encontra um LEIA-ME; o PI está escondido em "peças".
Todas as datas usam `pi.updated_at`.

Correção: listar os **arquivos**, não pastas, agrupados por tipo detectado (PI/proposta em PDF,
criativos com miniatura, relatórios), esconder `LEIA-ME.txt` e pastas vazias, data = data do
arquivo. "Acordos" passa a ter só campos reais: período, meta contratada, formato/plataforma,
objetivo; o resto sai até existir no PI.

### 1.3 Relatórios: link "Abrir no Looker" malformado

`link_dash` foi salvo como `https://datastudio.google.com:/embed/...` (dois-pontos sem porta).
O normalizador compara `netloc` ("datastudio.google.com:") com a lista de hosts, não reconhece, e
devolve o texto cru: o botão abre a versão embed com host quebrado. Correção: usar
`parsed.hostname` em `normalizar_url_*_looker_studio`. O iframe funciona.

### 1.4 Visão geral sem gráfico e com números divergentes

- O gráfico "Entrega × ritmo ideal" existe (`grafico_ritmo`) mas foi desligado em
  `contexto_pagina` (`"grafico": None`).
- **Não há dados diários no banco:** `cadu_pi_camp_diarios` não tem linha para este PI; o último
  registro da tabela inteira é de 24/09/2026. A importação do Looker (`importar_diarios_campanha_looker`)
  está parada por decisão anterior.
- O Looker mostra 31.816 impressões, 359 cliques, CTR por dia (18.953 em 16/12, 12.863 em 17/12);
  a página mostra 31.594 entregues (totalizador manual). O cliente vê dois números diferentes.
- "3% · −7 p.p. vs ritmo esperado" em laranja no 4º dia assusta sem contexto: a campanha começou
  a entregar em 16/12 e está entregando ~16 mil/dia contra ~38 mil/dia necessários. Isso precisa
  vir com projeção ("no ritmo atual, fecha em X"), não só o desvio.

### 1.5 Status do PI confunde

- Com a campanha no ar há 4 dias, o passo destacado é **"Encerramento"** e a linha diz
  "Agora: Fim do período de veiculação prev. 15/01" — parece que está acabando.
- 8 passos, metade operacional interna (Setup, Dashboard, Faturamento). "Dashboard" é marcado
  como feito pela data de `updated_at` da campanha sempre que existe qualquer link.
- As datas ficam só no `title` (hover), invisíveis no celular.

---

## 2. Proposta de remodelagem

### Navegação

Topo: cliente · PI · seletor de campanha · **botão do executivo (foto + nome)**.
Abas: **Resultados · Relatório completo · Arquivos**.

### Aba 1 — Resultados (abre aqui)

1. **Faixa de status curta**, 5 passos voltados ao cliente:
   Aprovado · Materiais · **No ar** · Encerrada · Prestação de contas.
   Texto do momento: "No ar · dia 4 de 32 · termina em 15/01". Datas visíveis embaixo de cada passo.
2. **Cards:** Entregue (com Δ do dia), % da meta + projeção de fechamento, Cliques/CTR quando o
   objetivo tiver, Dias restantes. Sem custos (regra mantida).
3. **Gráfico principal:** entrega acumulada × ritmo ideal (reaproveita `grafico_ritmo`), com a
   projeção tracejada até o fim.
4. **Gráfico diário:** barras de impressões/dia (+ linha de cliques quando houver).
5. **Tabela diária** recolhível (data, entregue, cliques, CTR).
6. Com várias campanhas: a tabela "Campanhas do PI" atual continua, com minigráfico por linha.

### Aba 2 — Relatório completo

O Looker incorporado, como hoje, com o link "Abrir no Looker" corrigido.

### Aba 3 — Arquivos

Arquivos reais agrupados (Contrato/PI · Proposta · Criativos com miniatura · Prestação de contas),
mais um bloco "Acordos" só com dados reais do PI.

---

## 3. A decisão que trava os gráficos: de onde vêm os números diários

| Opção | Prós | Contras |
|---|---|---|
| **A. Retomar a importação do Looker** (CSV/planilha da fonte do relatório → `cadu_pi_camp_diarios`, diária) | Código de importação já existe; mesmo número do relatório; acaba a divergência | Depende da fonte do Looker estar acessível; a decisão anterior era manter parado |
| B. Operação lança o diário no admin | Nada novo de integração | É o que parou em setembro; não se sustenta |
| C. Desenhar só com o total atual + ritmo | Sai já | Gráfico com 2 pontos; não mostra evolução de verdade |

Recomendação: **A**, e o totalizador passa a ser a soma dos diários (um número só na página).
Enquanto A não chega, C serve de ponte.

---

## 4. Ordem sugerida

1. **Hoje (dados):** PI 184 → responsável comercial João Figueiredo; PUC → executivo João.
2. **Correções rápidas (código):** cadeia de executivo sem mailto, Looker `hostname`, arquivos
   reais sem LEIA-ME, acordos sem texto fixo, status "No ar" em vez de "Encerramento".
3. **Remodelagem:** abas novas, gaveta do executivo, status de 5 passos.
4. **Gráficos:** depois da decisão da seção 3.
