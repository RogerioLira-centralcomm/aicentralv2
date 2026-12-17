# Reports: reorganização, fluxos automáticos e conversão em outros domínios

Revisão 2 — 2026-12-17. Nada implementado ainda: este documento é a proposta para aprovação.
A revisão 2 parte do fluxo real "Rede Batista de Educação — Matrículas 2027 abertas"
(`0d6716e9-…`, rascunho rev. 25, publicado v16) comparado com 30 dias de eventos da Super Tag
do site `redebatista.com` (consultas só de leitura no banco de produção).

## 1. Diagnóstico: o fluxo desenhado não é a jornada real

### 1.1 O que está desenhado

Origens (Busca orgânica, Acesso direto e dois nós "Origem de tráfego" sem nome) → `/` (entrada)
→ `/unidades` e `/uniforme` (exploração) → `/p/fale-conosco` (formulário) → "Conversão" (sem endereço nem evento).

### 1.2 O que a tag viu (30 dias, ~15 mil sessões)

| Ponto | Desenho | Realidade |
|---|---|---|
| Entrada | `/` | `/cbm/` 9.770 sessões (65%), `/cbb/` 3.175 (21%), `/` só 611 (4%) |
| Origem principal | Busca orgânica, Direto | Meta (facebook + ig) ≈ 8.500 sessões, Google ≈ 4.600; campanhas "#CBM \| PROCESSO SELETIVO \| AON — Betim/MG" etc. |
| Exploração | `/unidades` (59 visitas), `/uniforme` (53) | `/cbm/` → níveis de ensino (`/cbm/ensino-infantil/`…) e unidades (`/cbm/betim/`, `/cbb/manaus/`…) |
| Intenção | `/p/fale-conosco` | caminho não existe; o formulário real é `/contato/fale-conosco` (7 envios em 30 dias) e não é matrícula |
| Conversão | nó genérico sem regra | clique para `processoseletivo.colegio.redebatista.edu.br`: 612 sessões saindo de `/cbm/`, 202 de `/cbb/`, 17 de `/` |

Consequências:
- O fluxo mede 4% do tráfego e a conversão nunca pode ser contada (nó sem endereço, em domínio não medido).
- 89% das sessões veem uma página só: não é rejeição, é a ida para o domínio do processo seletivo.
- O monitor do v16 mostra "727 saíram na Página inicial" porque só existe a `/` medida no desenho.

### 1.3 Problemas de dados que contaminam qualquer fluxo

- **Macros da Meta sem substituir**: 1.926 sessões com `utm_campaign={campaign.name}` e `utm_source={site_source_name}`. Os anúncios usam chave simples; a Meta exige `{{campaign.name}}`. Correção é no gerenciador de anúncios do cliente, mas o Reports deve detectar e avisar.
- **Tráfego interno medido**: 2.608 eventos em `/admin…` e `/login` (inclui 23 "envios de formulário" do login do admin).
- **Nós de origem incoerentes**: dois nós têm `kind: traffic.direct` com `source: google`, um deles com UTM da campanha; aparecem como "Origem de tráfego" sem nome. O inspetor deixa tipo e fonte divergirem.

### 1.4 Limitações do produto que causaram isso

- **Gerador começa da `/`** e de páginas do sitemap, não de onde o tráfego entra; para em 6 páginas e não procura a conversão.
- **Não existe passo "saída para outro domínio"** no registro de blocos (`flowBlockRegistry.js`: há `event.button`, `event.custom`, `event.whatsapp`, `event.download`…, mas não `outbound`), embora a tag já grave `outbound_click` com o host de destino.
- **Evento sem host da página**: `cadu_reports_supertag_events` só tem `page_path`; `/` de dois domínios viram a mesma página.
- **Um domínio por site**: `_host_allowed` aceita o domínio e subdomínios dele; `redebatista.edu.br` é recusado. Cookie sem `Domain=` e sessão em `sessionStorage` quebram até entre subdomínios.
- **Tag não escuta o `dataLayer`**: `custom_step_change` e `step4_sucesso` (já no GTM do cliente) não chegam.
- **Menu**: Fluxos é a 2ª de 8 abas em "Site & Jornada"; Canais, Navegação e Conversões repetem o que o fluxo mostra; Super Tag fica em Fontes de dados; Relatórios fica em "Análise".

## 2. Princípio do fluxo automático

O fluxo nasce **do tráfego que chega e da conversão que importa**, não da página inicial:

1. Começa pelas **origens com volume** (campanha quando houver UTM, senão canal).
2. Segue para as **páginas onde essas origens entram**.
3. Segue os **caminhos que levam à conversão**, inclusive quando a conversão é em outro domínio.
4. Termina numa **conversão contável** (evento, página de obrigado ou saída para domínio). Sem ela, o fluxo não se diz completo e explica o que falta.

## 3. Fases (ordem revista)

### Fase 0 — Consertar o Matrículas com o que já existe (sem código)

Redesenhar à mão, como referência do que o gerador deve produzir:
Meta (campanhas CBM/CBB) e Google → `/cbm/` e `/cbb/` → grupo "páginas de unidade e nível" → `/matricula` → saída para o processo seletivo.
Remover `/uniforme`, `/unidades` e `/p/fale-conosco` do caminho principal; corrigir o caminho do formulário para `/contato/fale-conosco` se for mantido como rota secundária.
Avisar o cliente sobre as macros da Meta com chave simples.

### Fase 1 — Saída para domínio como passo e conversão (rápida, sem migração)

- Novo bloco `event.outbound` (e `conversion.outbound`) com o host de destino; o matching usa o `outbound_click` que a tag já grava.
- Resultado imediato: o Matrículas passa a contar ~830 sessões/mês que vão ao processo seletivo, por página de origem e por campanha. Vira conversão provisória até a Fase 3.

### Fase 2 — Descoberta automática do fluxo inteiro

Substitui o blueprint de 6 páginas. Job por site, 30–90 dias:
1. Origens: agrupa por `utm_campaign` (campanhas com volume) e por canal; ignora macros não substituídas e marca alerta.
2. Entradas: primeira página de cada sessão por origem.
3. Caminho: grafo de transições; mantém as que juntas cobrem ≥80% das sessões que chegam à conversão, até 20 páginas; páginas irmãs (`/cbm/betim/`, `/cbm/lagoa-santa/`…) viram grupo.
4. Conversão: na ordem, evento aprovado → página de obrigado → `form_submit` relevante → saída para domínio com mais sessões.
5. Exclui tráfego interno (`/admin`, `/login`, `/wp-admin` e lista editável).
6. Entrega como **rascunho sugerido** com evidência por nó ("65% das entradas", "612 sessões saem daqui para o processo seletivo") e um **comparador** com o fluxo atual ("seu desenho cobre 4% das entradas; a sugestão cobre 91%").
7. Revisão semanal: propõe diferenças, nunca altera sozinho.

### Fase 3 — Vários domínios por site

- Tabela `cadu_reports_supertag_site_domains`; CORS e coleta aceitam todos os domínios do site.
- Tag envia `host`; banco ganha `page_host`; matching, Página 360, fluxo e descoberta usam `host + path`. Eventos antigos: host nulo = domínio principal.
- Cookie com `Domain=` do domínio registrável e sessão também em cookie.
- Linker entre domínios diferentes: parâmetro `_cst=<visitante>.<sessão>.<timestamp>` (válido 2 min) nos links para domínios da lista; a tag de destino adota e remove da URL.
- Sugestão automática a partir dos cliques de saída ("processoseletivo.colegio.redebatista.edu.br recebe 926 sessões: é seu?"), com verificação de instalação.

### Fase 4 — Ponte com o GTM

- Tag escuta `dataLayer.push` e o que já estava no `dataLayer`; grava só o nome e parâmetros de uma lista segura (`step_name`, `form_id`, `value`, `currency`).
- "Eventos descobertos": nome, volume, páginas e domínios; propõe papel (passo ou conversão) por nome e por ordem; aprovado vira `conversion_rules`.
- Com a Fase 3, o Matrículas ganha os passos 1–4 do formulário e troca a conversão provisória por `step4_sucesso`.

### Fase 5 — Menu e qualidade de dados

| Grupo | Itens |
|---|---|
| — | Visão geral |
| Jornadas | **Fluxos** (1º nível, com conversões e origens dentro), Páginas (Página 360, Heatmap, Conteúdos), Comportamento do site (Canais, Navegação) |
| Mídia | Visão geral, Campanhas, Google Ads, Criativos |
| Entregas | Relatórios, Alertas |
| Medição | **Sites e domínios** (Super Tag, domínios, eventos descobertos, saúde e alertas de qualidade), Fontes de dados |
| Configurações | Clientes e contas, Acessos, Link Tester |

"Conhecer o Reports" vai para a ajuda; endereços antigos seguem por `LEGACY`.
Alertas de qualidade em Sites e domínios: macros de UTM sem substituir, tráfego interno, nó de origem com tipo e fonte divergentes, nó de conversão sem regra.

A reorganização do menu ficou por último porque não muda o resultado do fluxo; pode andar em paralelo a qualquer fase.

## 4. Dependências e cuidados

| Fase | Migração | Depende de |
|---|---|---|
| 0 | não | — |
| 1 | não | — |
| 2 | não (tabelas de descoberta já existem; revisar colunas) | 1 |
| 3 | sim | — |
| 4 | não (config da tag) | 3 para o Batista |
| 5 | não | — |

- Ambiente local usa o banco de produção: migrações só pelo `ORDER.txt` no deploy.
- Depois de mudar `cadu-supertag-v1.js`, regenerar o `.min.js` com esbuild.
- O fluxo completo do Batista depende de o cliente instalar a tag no `processoseletivo` (Fase 3–4) e de alguns dias de coleta; o histórico não tem host nem os passos do formulário.
- Posição na mesa nunca define estágio (regra já decidida); o gerador calcula estágio pelo caminho.
