# Conferência e merge de canais: site × área do cliente

Data: 2026-11-25 · Piloto: **Netflix**

## 1. O que existe hoje

| Origem | Onde | Canais | Papel |
|---|---|---|---|
| Base da área do cliente | Postgres `cadu_canais` (+ `cadu_*` de segmentações, notícias, formatos por plataforma) — código em `aicentralv2/cadu_planner/channels.py` e `cadu_family/repository.py` | 41 (inclui inativos) | Ficha do canal, planner, compra |
| Site público | `www/data/canais.php` (base) → `site-inc/canais/client-catalog.php` (cópia embutida da área do cliente) → `site-inc/seo/public-content.php` (projeção) → `data/canais-guias.php` + `public-guides.php` (camada editorial) | 34 | Página `/canal/<slug>` |
| Snapshot de importação | `www/data/canais-clientes.json` (10/11) | — | Fonte de build; o runtime lê o `client-catalog.php`, não o JSON |

Exportações de 2026-11-25 (somente leitura, chave `slug`):
`revisao-canais-2026-11-25/01-canais-site-publico.json` e `02-canais-base-area-cliente.json`.

### Diagnóstico geral
- 34 canais em comum; **7 só na base**: experian-dmp, experian-portal, google-ads, interativos, telegram, the-trade-desk, waze (retirado).
- Divergência em todos os 34 para `descricao`, `perfil_audiencia`, `melhor_uso` e `investimento_minimo`. Boa parte é **intencional** (o site aplica texto editorial de `canais-guias.php` e troca o valor por "Sob consulta"), então isso não é erro de dado e precisa ser separado das divergências de fato.
- `formatos_detalhados` diverge em 33: a ficha da base guarda nomes em texto livre, o site usa slugs da biblioteca de formatos (142 formatos, 13 plataformas).
- `metricas_atualizadas_em` diverge em 24: o snapshot do site é anterior às datas gravadas na base.
- Divergência de valor real em poucos canais (`taxa_engajamento` em 7, `segmentacoes_detalhadas` em 8, `produtos` em 6).
- Os dois lados copiam o mesmo dado de origem e **nenhum dos dois foi conferido com o veículo** na maioria das métricas. Por isso o merge sozinho não resolve: falta a conferência.

## 2. Decisão de arquitetura (recomendada)

- **Fatos ficam na base** (`cadu_canais` e tabelas filhas). Ela passa a ser a fonte única de métricas, formatos, especificações, segmentações, integração, medição e brand safety.
- **O site fica com a camada editorial e a projeção pública**: texto de vitrine em `canais-guias.php`, "Sob consulta" no lugar do investimento e filtros de exibição. O site não guarda fato próprio, só reimporta da base.
- **Cada fato tem evidência**: `fontes_metricas` (já existe na base) ganha uma entrada por campo com `fontes[]` (URL), `tipo` (oficial | terceiro | estimado | interno), `pais`, `ano_do_dado` e `pesquisado_em`.
- Campo sem fonte possível (ex.: viewability 99 %) é removido da exibição ou marcado `interno`. Nunca é exibido como fato.

## 3. Setup

```
revisao-canais/
  _schema/matriz.schema.json      # colunas da matriz
  _scripts/diff.py                # site × base × biblioteca → matriz preliminar
  _scripts/build_sql.py           # matriz aprovada → migração idempotente
  netflix/
    matriz.csv                    # 1 linha por campo
    evidencias.json               # 1 entrada por afirmação: url, trecho curto, data, país, tipo
    fontes/                       # PDF/print das páginas consultadas (prova se a página mudar)
    proposta-base.sql             # gerado, revisado
    proposta-site.md              # o que muda em canais-guias / reimportação
```

Colunas da matriz: `campo | classe | valor_site | valor_base | valor_verificado | fonte | tipo_fonte | data_dado | status | acao | aprovado_por`.

- **classe**: identidade · fato verificável · comercial interno · editorial · relação (segmentação/notícia/formato).
- **status**: confirmado · desatualizado · contradito · sem fonte · interno (comercial confirma).
- **acao**: manter · atualizar base · remover · marcar interno · só editorial no site.

Regras de evidência:
1. Fonte primária primeiro (site do veículo, central de anunciantes, help center de specs, release oficial). Terceiros só complementam.
2. Dado do Brasil antes do global. Dado global usado no Brasil é marcado como global.
3. Dado com mais de 12 meses entra como `desatualizado`, salvo se não houver substituto (e então fica com o ano exposto).
4. Separar o que o veículo oferece no Brasil, o que foi anunciado só nos EUA e o que é simulação ou caso.
5. Trecho citado curto. Arquivar a página em `fontes/`.

Ambiente: o `.env` local aponta para o **banco de produção**. Todo teste de migração vai para um Postgres local restaurado do esquema, e nada roda contra o `DB_HOST` padrão durante a revisão.

## 4. Fluxo por canal

1. **Congelar**: usar os JSONs de 25/11 com os sha256 já registrados.
2. **Diff automático** (`diff.py`): gera a matriz preliminar e já classifica as divergências editoriais esperadas, para que não poluam a revisão.
3. **Pesquisa real**: preencher `valor_verificado` e `evidencias.json` campo a campo.
4. **Diagnóstico**: status e ação por linha, com valor proposto.
5. **Aprovação humana**: você e o comercial validam a matriz. O comercial responde pelos campos `interno` (investimento mínimo, prazo, CPM).
6. **Aplicar na base**: migração SQL idempotente em `aicentralv2/migrations/`, registrada no `ORDER.txt`, testada no Postgres local e aplicada no deploy.
7. **Reimportar no site** (Codex, repo `centralcomm`): regenerar `canais-clientes.json` → `client-catalog.php`, ajustar `canais-guias.php` onde o texto editorial contradiz o fato novo.
8. **Verificar em tela**: `/canal/<slug>` no site e a ficha na área do cliente. Conferir a página publicada, não só o local.
9. **Registrar**: `metricas_atualizadas_em`, `pesquisado_em` e a matriz arquivada no repositório.

Divisão sugerida: pesquisa, matriz e SQL aqui (aicentralv2); reimportação e editorial no site com o Codex, que recebe a `matriz.csv` e a `proposta-site.md` como entrada.

## 5. Piloto Netflix: o que conferir

Estado atual (base id 4, ativo; site publicado em `/canal/netflix`):

| Campo | Site | Base | Ponto a conferir |
|---|---|---|---|
| alcance | +20M assinantes BR | igual | O perfil na base fala em **29,2M de pessoas ativas/mês (2023)**, e o número não bate com o alcance. Definir a métrica (assinantes × MAU do plano com anúncios) e buscar o número oficial BR mais recente |
| viewability / completion / engajamento | 99 / 97 / **92** | 99 / 97 / **95** | Nenhuma fonte registrada. Achar a fonte ou remover/marcar interno |
| integracao | Microsoft Advertising (Xandr) | igual | Provavelmente desatualizado: a própria fonte na base cita a ad tech interna da Netflix em 2025. Conferir o Ads Suite e as DSPs (DV360, TTD, Amazon DSP, Yahoo) no BR |
| formatos | 5 slugs: binge-ad, mid-roll, pause-ad, pre-roll, title-sponsorship | ficha com 3 textos livres; biblioteca da plataforma com os mesmos 5 slugs | Confirmar quais existem **no Brasil** (Binge Ad e Title Sponsorship em especial), os formatos novos (interativos/IA) e as specs no help center |
| especificacoes | Video Ad 100MB, Pre-roll 50MB | igual | Conferir com as specs oficiais |
| segmentações detalhadas | 8, mesmos nomes | 8, conteúdo diferente | Verificar no BR: +100 interesses, 17 categorias, Amazon Audiences, primeira impressão do dia, binge |
| segmentações (tabela) | — | 29 (27 oficial, 2 estimado) | Revisar as 2 estimadas e a fonte das 27 |
| medicao | Nielsen Streaming, Comscore | igual | Parceiros de medição no Brasil (Kantar IBOPE?) |
| brand_safety | Netflix Guidelines, DoubleVerify | igual | Incluir IAS se confirmado |
| demografia | 48/52, faixas, classes | igual | Sem fonte. Buscar ou remover |
| investimento_minimo | Sob consulta | R$ 50.000 | Esperado. O comercial confirma o valor interno |
| descricao / perfil / melhor_uso | editorial do site | texto da base | Editorial: alinhar só onde o site contradiz o fato |
| metricas_atualizadas_em | null | 2026-10-07 | O snapshot do site está velho. Some na reimportação |
| notícias | — | 5, sem `data_publicacao` e sem `fonte_url` | Preencher URL e data ou expirar |

Pronto quando: matriz Netflix 100 % preenchida e aprovada, migração testada no Postgres local, site reimportado e as duas telas conferidas. Depois disso o processo é medido (tempo por canal, campos sem fonte) e ajustado antes de escalar.

## 6. Depois do piloto
- Ordem sugerida: streaming e áudio (Prime Video, Disney+, Globoplay, Spotify, Deezer, Amazon Music), depois redes sociais, portais e programática.
- Decidir os 7 canais que existem só na base: publicar, manter fora do site ou desativar.
- Transformar `diff.py` em checagem recorrente: o site acusa divergência quando o catálogo embutido fica atrás da base.

## 7. Decisões pendentes
1. Confirmar a direção: base = fatos, site = editorial e projeção.
2. Quem executa cada parte (aqui × Codex).
3. Quem do comercial aprova os campos `interno`.
4. Campo sem fonte: remover da tela ou exibir como "estimativa Centralcomm".
