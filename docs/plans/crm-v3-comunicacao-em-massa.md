# CRM v3 — Comunicação em massa por carteira (plano)

Data: 2026-12-01 · Estado: fases 1 e 2 implementadas (2026-12-01); migração `create_crm_v3_comunicacao.sql` ainda não rodou em produção.

Objetivo: escolher um executivo, abrir as contas da carteira dele (agências e clientes finais), gerar com IA uma
mensagem por conta sobre uma oferta (ex.: PDOOH MAX) e enviar tudo pela Brevo, saindo do e-mail do executivo,
com a assinatura HTML dele e as respostas caindo na caixa dele.

## 1. Carteira hoje (consulta de leitura no banco, 2026-12-01)

Critério: `tbl_cliente.vendas_central_comm` = executivo; marca ativa; contato ativo com e-mail preenchido.
"Agência" segue a mesma regra do CRM v3 (`tbl_agencia.key` / display "Sim").

| Executivo | Tipo | Marcas ativas | Marcas com e-mail | Contatos com e-mail |
|---|---|---:|---:|---:|
| Demetrius Decottignies | Agências | 21 | 20 | 65 |
| Demetrius Decottignies | Clientes finais | 11 | 7 | 9 |
| João Figueiredo | Agências | 41 | 27 | 129 |
| João Figueiredo | Clientes finais | 132 | 10 | 15 |
| **Total** | | **205** | **64** | **218** |

Observações:

- Todos os e-mails são distintos e têm formato válido. Nenhum está na lista de descadastro (`cadu_lead_optout` está vazia).
- 5 e-mails são @centralcomm (internos). A página exclui esses por padrão.
- Clientes finais do Demetrius incluem fichas que não parecem marcas reais: "Centralcomm Financeiro", "Staff Ghost",
  "Staff Mass", "Simone Soares", "agenciarua.com.br". Vale limpar no CRM antes do primeiro envio.
- João tem 132 clientes finais e só 10 com e-mail: o caminho até eles é a agência. As agências do João têm
  76 clientes finais vinculados (`tbl_cliente_agencia`), o que permite citar no e-mail da agência as marcas que ela atende.
- 14 agências do João não têm nenhum contato com e-mail.
- Classificação: João 58 Ativo, 99 Prospecção, 17 Geladeira; Demetrius 14 Ativo, 19 Prospecção.

### Marcas por executivo
<!-- gerado da consulta; números = contatos ativos com e-mail -->
#### Demetrius — Agências (20 marcas com e-mail, 65 contatos)

| Marca | Contatos com e-mail | Classificação |
|---|---:|---|
| 3A | 5 | Ativo |
| AGENCIA 3 COMUNICACAO INTEGRADA LTDA. | 6 | Ativo |
| AGÊNCIA INDIE | 2 | Ativo |
| BETC HAVAS AGENCIA DE PUBLICIDADE LTDA. | 1 | Ativo |
| BINDER COMUNICACAO LTDA | 2 | Ativo |
| CADASTRA MARKETING DIGITAL LTDA. | 13 | Prospecção |
| CAMISA 10 PROPAGANDA LTDA | 4 | Prospecção |
| Campo | 1 | Prospecção |
| DENTSU LATIN AMERICA PROPAGANDA LTDA | 2 | Prospecção |
| GREENZ PUBLICIDADE CRIATIVA | 2 | Ativo |
| JOR PUBLICIDADE | 2 | Prospecção |
| JOTA | 2 | Prospecção |
| Jotacom Comunicação e Publicidade Ltda | 2 | Ativo |
| LEIAUTE COMUNICACAO E PROPAGANDA LTDA | 1 | Prospecção |
| McCann Erickson Publicidade Ltda | 1 | Ativo |
| NACIONAL COMUNICACAO FILIAL RJ | 7 | Ativo |
| NOVA S.A. | 2 | Ativo |
| PROPEG COMUNICACAO S/A | 7 | Prospecção |
| PUXE COMUNICACAO LTDA | 1 | Prospecção |
| QUINTAL | 2 | Prospecção |

Sem contato com e-mail (1): Agência Rua

#### Demetrius — Clientes finais (7 marcas com e-mail, 9 contatos)

| Marca | Contatos com e-mail | Classificação |
|---|---:|---|
| agenciarua.com.br | 1 | Prospecção |
| ATRELA | 2 | Ativo |
| Centralcomm Financeiro | 1 | Prospecção |
| Simone Soares | 1 | Prospecção |
| Staff Ghost | 1 | Prospecção |
| Staff Mass | 1 | Prospecção |
| TIM CELULAR S.A. | 2 | Ativo |

Sem contato com e-mail (4): ANIMALE, Caixa, CLIENTE FINAL AGÊNCIA INDIE, Fini Brasil

#### João — Agências (27 marcas com e-mail, 129 contatos)

| Marca | Contatos com e-mail | Classificação |
|---|---:|---|
| 2: PONTOS COMUNICACAO LTDA | 2 | Geladeira |
| AGÊNCIA NACIONAL | 3 | Ativo |
| AZ3 Comunicação | 3 | Prospecção |
| CASABLANCA | 3 | Prospecção |
| CASASANTO | 2 | Geladeira |
| CLX | 2 | Ativo |
| Desafio Comunicação | 4 | Ativo |
| DEZOITO COMUNICAÇÃO LTDA | 4 | Ativo |
| DPBR | 10 | Geladeira |
| FAZCOM | 3 | Ativo |
| FILADELFIA | 8 | Ativo |
| KIND BRANDING COMUNICACAO | 2 | Ativo |
| KOMUH AGÊNCIA DIGITAL LTDA | 19 | Prospecção |
| LAPIS RARO | 11 | Ativo |
| LOGGIA | 4 | Ativo |
| LUME COMUNICACAO LTDA | 4 | Ativo |
| LZ MARKETING | 4 | Prospecção |
| ORO COMUNICAÇÃO | 3 | Ativo |
| PERFIL 252 | 3 | Ativo |
| POP COMUNICACAO INTELIGENTE LTDA | 1 | Ativo |
| POPCORN COMUNICACAO | 3 | Prospecção |
| RECICLO | 1 | Prospecção |
| RELEVANTE ESTRATEGIA CRIATIVA | 4 | Ativo |
| ROCK DIGITAL LTDA | 4 | Prospecção |
| STALO COMUNICACAO LTDA | 5 | Ativo |
| TANQ COMUNICAÇÃO | 1 | Prospecção |
| UHURU | 16 | Ativo |

Sem contato com e-mail (14): AGENCIA DOM MARKETING DIGITAL, Agência Filadélfia (Sem incentivo), Agência Sala, Asia T-comm, Build Agência, I 4 COMUNICACAO, LINKS EXPERTS, LOGGIA DIGITAL, Moclick Digital, Movida Comunicação, NACIONAL COMUNICACAO (apagar), Nitro Lab, SOLUTION COMUNICACAO LTDA, TOM COMUNICACAO LTDA

#### João — Clientes finais (10 marcas com e-mail, 15 contatos)

| Marca | Contatos com e-mail | Classificação |
|---|---:|---|
| ASSOCIACAO DOS LOJISTAS DO PORTAL AUTO SHOPPING | 1 | Ativo |
| CANOPUS | 2 | Prospecção |
| CZ+G | 3 | Ativo |
| FIEMG | 1 | Ativo |
| MÁRCIA CHAGAS | 1 | Geladeira |
| Matheus Picoli | 1 | Prospecção |
| PAPO DE MIDIA | 2 | Geladeira |
| SECRETARIA DE ESTADO DE COMUNICACAO | 1 | Ativo |
| SESC MG | 2 | Prospecção |
| SPE OBRA 043 CONSTRUTORA SUDOESTE LTDA | 1 | Prospecção |

Sem contato com e-mail (122): Aldeias Infantis, APERAM SOUTH AMERICA, ARCELORMITTAL BRASIL S.A., ASSEMBLEIA LEGISLATIVA, Banco do Brasil, BANCO INTER S.A., BANCO MERCANTIL, BANCO SICOOB, BASE MINAS CONSTRUCOES LTDA, BDMG, BELO HORIZONTE GABINETE DO PREFEITO, BETH SILVA REPRESENTACAO, Boticario Produtos de Beleza Ltda, BRASILDENTAL OPERADORA DE PLANOS ODONTOLOGICOS S.A., BRASILPREV, BYD DO BRASIL LTDA., Camara municipal de BH, CASAN, CEMIG D, CEMIG SIM, CENTRO FASHION EMPREENDIMENTOS LTDA, CINEART, CLAMED FARMACIAS, CLEVER ADVERTISING, CNH INDUSTRIAL BRASIL LTDA, COCO BAMBU, CODEMIG, COLCHOES ORTHOCRIN, CONARTES, CONCESSIONARIA DO AEROPORTO INTERNACIONAL DE CONFINS S/A, CONSELHO FEDERAL DE CONTABILIDADE, CONSORCIO NACIONAL MASSEY FERGUSON, CONSTRUTORA COLMEIA S/A, CONSTRUTORA MARQUISE S A, CONTAGEM, CONTINENTAL COMERCIO DE PNEUS LTDA, COPASA MG, CREA SAO PAULO, CROASONHO FRANCHISING, CRP 04 …

## 2. O que já existe e será reaproveitado

| Peça | Onde | Uso aqui |
|---|---|---|
| Envio Brevo em nome do executivo | `services/brevo_service.py` `BrevoService.enviar_email(sender=, reply_to=, tags=)` | envio de cada e-mail |
| Remetente só @centralcomm.media | `leads_v3_email.validar_remetente` | mesma regra |
| Assinatura HTML por modelo | `leads_v3_email.MODELOS_ASSINATURA` + `cadu_lead_preferencias` | mesma assinatura do Leads v3 |
| Corpo texto → HTML com links medidos | `leads_v3_email.montar_email` / `_paragrafos_html` | mesma montagem |
| Descadastro | `cadu_lead_optout` (canal email) | filtro na seleção e no envio |
| Webhook Brevo (abertura, clique, bounce, opt-out) | `brevo_webhook_routes.py` | status por destinatário |
| IA via OpenRouter | `crm_v3_routes._call_openrouter`, `/api/ia/gerar-comunicacao` | agente de redação |
| Executivos | `db.obter_vendedores_centralcomm` | filtro de carteira |

Lacunas encontradas:

- Demetrius (id 52) e João (id 5) ainda não têm linha em `cadu_lead_preferencias`: a assinatura sai só com o nome.
  Precisam preencher cargo, telefone e LinkedIn (tela de assinatura na própria página nova).
- O limite diário do Leads v3 é 60 e-mails por executivo (`LEADS_V3_EMAIL_DAILY_LIMIT`). João tem 144 contatos.
  A comunicação em massa precisa de limite próprio (proposta: 200/dia por executivo, configurável) e de ritmo de envio.
- PDOOH MAX não aparece no código nem nos canais do CRM v3. O agente precisa de uma ficha da solução (ver §7).

## 3. Definições do Apolo (2026-12-01)

- E-mail **transacional pela Brevo**, saindo do e-mail de cada executivo (remetente e responder-para = executivo).
  **As respostas caem direto na caixa do executivo que enviou.**
- **Uma mensagem por conta (marca), escrita pela IA**: até 150 palavras, 4 parágrafos, sem apresentação
  ("sou o…", "trabalho na…"), foco em resultado, com dados. **E-mail de agência lista os clientes da agência.**
- Tela de seleção mostra **nome, e-mail e cargo** de cada pessoa de cada conta, em 3–4 colunas; a **última coluna
  é o envio em massa**: progresso e resultados (abertura, clique, resposta).
- **Um executivo por vez**: escolhe o executivo → abre as contas dele → gera → envia tudo.
- **Quem dispara**: o admin vê todos os executivos e dispara em nome de qualquer um (remetente = e-mail do
  executivo). Executivo sem papel de admin vê e dispara só a própria carteira. Já aplicado na fase 1.

## 4. Página `/crm-v3/comunicacao`

Mesma casca do CRM v3 (Jinja + JS sem framework, como `crm_v3.html`/`crm_v3.js`), item novo no menu.
Sem `confirm/alert/prompt` nativos: modais próprios.

**Barra do topo:** executivo (um por vez) · oferta (ex.: PDOOH MAX) · objetivo/CTA · botões
**Gerar mensagens** e **Enviar tudo**. Indicador "Remetente: demetrius@centralcomm.media · respostas vão para ele".

**Colunas:**

| 1. Contas | 2. Pessoas | 3. Mensagem da conta | 4. Envio em massa |
|---|---|---|---|
| Abas Agências / Clientes finais. Marca, classificação, nº de pessoas, nº de clientes vinculados (agência). Checkbox por conta e "todas". | Da conta selecionada: **nome, e-mail, cargo**, checkbox por pessoa. Excluídos aparecem riscados com o motivo (@centralcomm, descadastro, bounce anterior). | Assunto + corpo gerados pela IA para a conta, com `{primeiro_nome}` no cumprimento. Editar, **Regerar**, **Corrigir**. Contador de palavras (máx. 150) e de parágrafos (4). Prévia com assinatura HTML. | Por conta e por pessoa: na fila → enviando → enviado → aberto → clicou → respondeu (ou bounce/falhou). Totais no topo: enviados, abertura %, clique %, respostas. |

Clicar numa conta na coluna 1 abre as colunas 2 e 3 dela; a coluna 4 mostra a conta selecionada e o resumo geral.

**Fluxo:**
1. Escolher executivo → carrega as contas com e-mail, todas marcadas.
2. Preencher oferta e CTA → **Gerar mensagens**: a IA escreve uma por conta (em paralelo, poucos de cada vez), a
   coluna 3 vai sendo preenchida; contas com erro ficam marcadas para regerar.
3. Revisar o que quiser; **Enviar teste para mim** (uma conta qualquer).
4. **Enviar tudo** → modal com resumo (N pessoas, M contas, remetente) → fila no servidor, um e-mail por pessoa
   (nunca CC/BCC), ~1 a cada 3 s. A página pode ser fechada; o envio continua e o status volta ao reabrir.
5. Cada envio vira atividade "E-mail: <assunto>" na timeline da conta no CRM v3.

## 5. Agente de redação (por conta)

Entrada montada pelo servidor:
- **Oferta**: ficha cadastrada (nome, o que é, números/provas, link). Começa com PDOOH MAX — conteúdo a fornecer.
- **Conta**: nome, tipo (agência ou cliente final), classificação, segmento, histórico com a Centralcomm quando houver
  (cotações/PIs/campanhas já no banco), e **clientes vinculados** (`tbl_cliente_agencia`) para agências.
- Executivo (só para o tom; não se apresenta).

Regras do prompt:
- Máximo 150 palavras, exatamente 4 parágrafos curtos.
- Proibido se apresentar ou apresentar a Centralcomm; começar pelo resultado ou pela oportunidade para a conta.
- Pelo menos um dado concreto vindo da ficha da oferta. **Não inventar números**: só os que estão na ficha.
- Agência: um parágrafo cita os clientes da agência (até 5, por nome) e como a oferta serve a eles.
- Cliente final: fala do negócio/segmento da marca.
- Fechamento com uma pergunta simples de responder (CTA único). Sem "espero que esteja bem".
- Mantém `{primeiro_nome}`; o restante vem resolvido.
- Saída JSON `{assunto, corpo}`.

Validação no servidor: conta palavras e parágrafos e procura frases de apresentação; se falhar, tenta de novo uma vez
e, se falhar de novo, marca a conta como "revisar". Modelo via OpenRouter (já configurado). A trava de 150 palavras é
regra do texto validada depois, não corte de tokens na chamada.

### Notas da implementação (fase 2)

- Formato final: linha `{primeiro_nome},` + 4 parágrafos. A saudação não conta como parágrafo nem nas 150 palavras
  (o modelo sempre a separa; brigar com isso fazia a validação falhar).
- Nomes de empresas vão ao modelo já legíveis (`nome_legivel`: "ASSEMBLEIA LEGISLATIVA LTDA" → "Assembleia Legislativa";
  siglas curtas ficam).
- Histórico: `cadu_pi` não tem objetivo entregue preenchido (0 de 126 PIs), então a IA recebe só título e período
  das campanhas recentes. Os números vêm da ficha da oferta.
- Chave do OpenRouter: primeiro a da tela de integrações (banco), depois `OPENROUTER_API_KEY`.
- Validação barra: >150 palavras, ≠4 parágrafos, apresentação, saudação extra, variável diferente de `{primeiro_nome}`,
  número fora da ficha/histórico/CTA. Uma nova tentativa com os problemas; se persistir, "Revisar".
- Sem a migração, gerar e editar funcionam; fichas e rascunho não são salvos (a tela avisa).

## 6. Respostas

As respostas vão direto para a caixa do executivo (responder-para = e-mail dele), então a Brevo **não vê** respostas:
ela só informa entrega, abertura, clique, bounce e descadastro.

- **V1:** botão "Respondeu" por pessoa na coluna 4 (o executivo ou você marca) — como já funciona no Leads v3.
- **V2 (automático):** ler a caixa do executivo pela API do Gmail/Google Workspace e casar pelo `In-Reply-To`
  com o `message-id` do envio. Exige autorização do Workspace; fica para depois.

Abertura: o webhook da Brevo hoje assina só a **primeira** abertura (`uniqueOpened`) e clique — suficiente para os %.

## 7. Dados (migração aditiva `add_crm_v3_campanhas_email.sql`)

```sql
crm_v3_ofertas (id, nome, resumo, provas text, link, ativo, criado_em)
crm_v3_campanhas (
  id serial PK, id_executivo int, criado_por int, id_oferta int, cta text,
  status text,                  -- rascunho | gerando | enviando | enviada | pausada
  criado_em, atualizado_em, enviado_em
)
crm_v3_campanha_contas (        -- uma mensagem por conta
  id serial PK, id_campanha int, id_cliente int, segmento text,  -- agencia | cliente
  assunto text, corpo text, status_ia text, editado_manual bool,
  UNIQUE (id_campanha, id_cliente)
)
crm_v3_campanha_envios (        -- um e-mail por pessoa
  id serial PK, id_campanha int, id_cliente int, id_contato int, email text,
  status text,                  -- fila | enviado | erro | pulado
  brevo_message_id text, erro text,
  enviado_em, aberto_em, clicado_em, respondeu_em, bounce_em, optout_em,
  UNIQUE (id_campanha, id_contato)
)
```
Entra no `migrations/ORDER.txt`. Testar em Postgres local antes (o `.env` local aponta para o banco de produção).

## 8. Rotas (`crm_v3_comunicacao.py`, dentro de `/crm-v3`)

| Rota | Faz |
|---|---|
| `GET /crm-v3/comunicacao` | página |
| `GET /api/comunicacao/carteira?executivo=` | contas + pessoas (nome, e-mail, cargo) + excluídos com motivo |
| `GET/POST /api/comunicacao/ofertas` | fichas de oferta |
| `POST /api/comunicacao/campanhas` | cria rascunho (executivo, oferta, CTA, contas/pessoas marcadas) |
| `POST /api/comunicacao/campanhas/<id>/gerar` | IA para todas as contas (ou uma, com `id_cliente`) |
| `PATCH /api/comunicacao/campanhas/<id>/contas/<id_cliente>` | edição manual |
| `POST /api/comunicacao/campanhas/<id>/teste` | envio de teste para quem está logado |
| `POST /api/comunicacao/campanhas/<id>/enviar` | cria a fila e dispara |
| `GET /api/comunicacao/campanhas/<id>` | progresso + status por conta e pessoa (polling da coluna 4) |
| `POST /api/comunicacao/envios/<id>/respondeu` | marca resposta |
| `GET/PUT /api/comunicacao/assinatura?executivo=` | assinatura do executivo (`cadu_lead_preferencias`) |
| `GET /descadastro/<token>` | opt-out público, grava em `cadu_lead_optout` |

Webhook: `brevo_webhook_routes` atualiza `crm_v3_campanha_envios` pelo `message-id` (tag `crm-v3-campanha`).
Limite próprio por executivo (`CRM_V3_MASSA_LIMITE_DIA`, proposta 200) separado dos 60/dia do Leads v3.

## 9. Fases

| Fase | Entrega | Verificação |
|---|---|---|
| 1 | Página com colunas 1 e 2 (contas, pessoas com nome/e-mail/cargo) + seletor de executivo | contagens batem com a §1 |
| 2 | Ficha de oferta + agente por conta + coluna 3 (gerar, regerar, editar, validação 150/4) | 10 contas geradas, nenhuma com apresentação ou número inventado |
| 3 | Assinatura dos executivos + prévia + envio de teste | teste chega com assinatura e responder-para certo |
| 4 | Migração + fila + Enviar tudo + descadastro + coluna 4 com status de envio. Deduplicar e-mail na fila (pela seleção), não travando a 2ª conta na carteira | piloto com 2–3 contas reais |
| 5 | Webhook → abertura/clique na coluna 4 + "Respondeu" manual + atividade na timeline | eventos aparecendo |
| depois | Respostas automáticas via Gmail API | — |

## 10. Pendências

1. **Ficha do PDOOH MAX** (o que é, números reais, link). Sem ela o agente não tem dado para citar.
2. **Assinatura** de Demetrius e João: cargo, telefone, LinkedIn (hoje vazio).
3. **Cargo**: João tem cargo em 129 de 144 contatos; Demetrius só em 13 de 74. A coluna mostra "—" onde falta.
4. Limite de 200/dia e ritmo de 1 a cada 3 s; link de descadastro no rodapé (recomendado).
5. Limpar as fichas suspeitas da carteira do Demetrius (§1).
