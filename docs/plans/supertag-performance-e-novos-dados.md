# Super Tag: performance, perdas de coleta e novos dados

22/12/2026. Status: **fases 0 e 1 implementadas em 22/12/2026, sem deploy**. Fases 2 e 3 e a limpeza do histórico aguardam aprovação.

O que mudou em relação à proposta:

- A compressão sai do próprio aplicativo (`cadu_connect/tag_files.py`), sem depender do nginx. HTTP/2 continua pendente e exige acesso ao servidor.
- Só `page_view` e `page_leave` ignoram campos desconhecidos. Os outros eventos continuam recusando, porque o contrato de privacidade exige.
- O limite do lote passou de 32 para 64 KB, por causa dos códigos de clique maiores.
- O texto do clique continua sendo lido na hora: o custo medido foi de cerca de 1 ms, com processador 4 vezes mais lento.
- A tag nova pesa 8,3 KB comprimida. `npm run build:supertag` gera o arquivo e barra acima de 9 KB. Sobra cerca de 0,9 KB para a fase 2.
- Recusas por dia e motivo: tabela `cadu_reports_supertag_rejections`, ainda sem tela.
- Migração, antes do código: `upgrade_reports_supertag_collect_v2.sql` (já em `ORDER.txt`).

Escopo: `cadu-supertag-v1.js`, a tag instalada nos sites, e o caminho dela no servidor (`config.json`, `/collect`).
A tag em produção é idêntica à do repositório. Os números vêm de consultas de leitura no banco de produção.

## 1. Conclusão

O volume é baixo (31 mil eventos em 7 dias, pico de 51 por minuto), então não é preciso fila nem reescrever o servidor.
O maior ganho está em **parar de perder dados que a tag já deveria coletar**, sobretudo no iPhone e nos anúncios da Meta.
Os novos dados vêm depois, sobre uma base confiável.

Nenhum cliente precisa reinstalar: o arquivo tem cache de 1 hora e se atualiza sozinho.

## 2. O que foi encontrado

### Perdas de dados

| # | Problema | Evidência | Causa |
|---|---|---|---|
| 1 | Saída da página se perde no iPhone | Saídas por página vista, sem robôs marcados, 7 dias: iOS 35%, Android 70%, Windows 79%. Instagram no iOS: 26% (4 dias) | A tag só fecha a página no `pagehide`, que o iPhone muitas vezes não dispara. Quando a página fica oculta, ela pausa o relógio, mas não envia nada |
| 2 | Visita curta pode sumir inteira | Metade das páginas vistas chega mais de 5 s depois | O primeiro envio espera o ciclo de 5 s |
| 3 | Clique da Meta quase nunca é guardado | 826 de 8.238 sessões da Meta em 30 dias têm `click_id` (10%); os guardados têm de 125 a 151 caracteres | Provável: a tag descarta códigos acima de 160 caracteres. O descarte não deixa registro, então falta confirmar com um clique real |
| 4 | Voltar pelo botão do navegador não conta página | Pelo código: não há tratamento de `pageshow` | Página restaurada da memória fica sem `page_view` e sem tempo |
| 5 | Conversão enviada cedo é descartada | Pelo código: `event()` devolve `false` antes de a configuração chegar | Não há fila de espera |
| 6 | Mudança no painel demora a chegar | Pelo código: `cache: 'force-cache'` | O navegador usa a configuração vencida sem conferir |
| 7 | Tag não roda em navegadores antigos nem em sites `http` | Pelo código: exige `crypto.randomUUID` | Falta alternativa (Safari anterior ao 15.4) |
| 8 | Erro em um fluxo derruba o lote inteiro | `session_snapshot` responde 409 dentro do `/collect`; a tag descarta o lote em erros 4xx | O espelho para Fluxos roda na mesma transação |

### Dados que distorcem os relatórios

| # | Problema | Evidência |
|---|---|---|
| 9 | Aba esquecida aberta gera sinal sem fim | 11 sessões geraram 2.698 dos 6.490 sinais de presença em 7 dias (42%); uma sozinha gerou 741 |
| 10 | Googlebot antigo conta como pessoa | Até 3.597 de 29.634 páginas vistas "humanas" em 30 dias (12%) têm a tela típica dele (412×732). Resolvido para visitas novas desde 18/12; o histórico continua contaminado |
| 11 | Robô com relógio atrasado grava visitas no passado | Páginas vistas com exatos 30 dias de atraso, que é o limite do servidor |

### Peso e velocidade

| # | Problema | Medida |
|---|---|---|
| 12 | Tag sai sem compressão | 20,7 KB em produção; comprimida teria 7,7 KB (−63%). O gzip está em `deploy/nginx-aicentralv2.conf`, mas não aparece na resposta |
| 13 | Conexão em HTTP/1.1 | O servidor recusou HTTP/2 |
| 14 | Rolagem recalcula a página a cada movimento | `scrollHeight` lido em todo evento de rolagem |
| 15 | Clique lê o texto e as medidas na hora | `innerText` e o tamanho do documento, antes de o site responder. Efeito ainda não medido |
| 16 | Quase uma requisição por evento | 1,41 evento por envio |
| 17 | Fluxos repetem consultas | Cerca de 5 consultas por evento em cada fluxo publicado |

Sem problema: a tag é assíncrona, não bloqueia a página, evita a consulta prévia de CORS e recebe a configuração em cerca de 75 ms.

## 3. Fases

### Fase 0: servidor (vai ao ar antes da tag)

1. Ativar gzip e HTTP/2 no nginx de produção. Antes, comparar `nginx -T` com o arquivo do repositório.
2. Aceitar a mesma saída de página mais de uma vez, guardando o maior tempo. O `event_id` é o mesmo e nada é contado em dobro.
3. Aceitar `click_id` de até 512 caracteres. **Migração antes do código:** `cadu_reports_flow_events.click_id` é `VARCHAR(160)`
   e um código maior derrubaria o lote.
4. Ignorar campo desconhecido em vez de recusar o evento. Isso evita perda quando a tag e o servidor estão em versões diferentes.
5. Isolar o espelho de Fluxos: se um fluxo falhar, o evento da Super Tag continua gravado. Consultar versão e passos uma vez por lote.
6. Registrar por dia quantos eventos foram recusados e por quê. Hoje esse número se perde.
7. Não aceitar data muito antiga: acima de 24 h de atraso, usar a hora do recebimento e marcar o evento.

### Fase 1: correções da tag

1. Ao ocultar a página, enviar tudo e a saída parcial; se a pessoa voltar, a mesma saída é atualizada.
2. Enviar a primeira página vista em até 1 s.
3. Tratar a volta pelo botão do navegador como nova página vista.
4. Guardar eventos chamados antes da configuração e enviá-los depois.
5. Trocar `force-cache` pelo cache normal, que respeita os 5 minutos.
6. Parar o sinal de presença após 5 minutos sem interação e retomar no próximo gesto. **Conferir o Ao vivo**, que usa esse sinal,
   e não parar durante um vídeo.
7. Calcular a rolagem no máximo uma vez por quadro e ler o texto do clique depois de o site responder.
8. Aumentar a espera entre tentativas quando o servidor falhar.
9. Alternativa para navegadores sem `randomUUID`.
10. Criar `npm run build:supertag`, com teste de que o arquivo final corresponde à fonte e limite de **9 KB comprimidos**.

### Fase 2: novos dados

| Dado | O que responde | Esforço |
|---|---|---|
| `utm_content`, `utm_term` e tipo do clique (Google, Meta, TikTok, Microsoft, LinkedIn) | Qual criativo e qual público trouxeram a conversão | Baixo |
| `gad_campaignid` | Campanha do Google Ads mesmo sem UTM | Baixo |
| Início e abandono de formulário, com o último campo tocado (só o nome, nunca o valor) | Onde as pessoas desistem | Médio |
| Cliques repetidos e cliques sem efeito | O que parece botão e não funciona | Médio |
| Tempo do servidor, primeira pintura e elemento mais lento | Por que a página está lenta, e não só que está | Baixo |
| Erros de JavaScript (tipo, arquivo e linha) e página não encontrada | Página quebrada perdendo conversão | Baixo |
| Rolagem máxima e tempo realmente ativo na saída | Leitura real, com menos eventos | Baixo |
| Tipo de conexão, idioma e fuso | Contexto de público e de lentidão | Baixo |

Contexto da velocidade: nas primeiras horas de coleta, 75% das visitas viram o conteúdo principal em até 4,7 s. O recomendado
pelo Google é 2,5 s. A amostra é pequena (331 saídas).

### Fase 3: conversões que hoje não aparecem

A Rede Batista concentra 82% dos eventos e não teve nenhuma conversão registrada em 30 dias. A inscrição acontece em outro domínio.

1. **Ponte com o GTM:** ler do `dataLayer` só os eventos que o cliente escolher no painel, com valor e moeda.
2. **Formulários incorporados** (HubSpot, RD Station, Typeform) e formulários que enviam sem trocar de página.
3. **Vários domínios por site:** gravar o domínio da página e manter o visitante entre eles.

Os itens 1 e 3 já estão nas fases 3 e 4 de `reports-reorganizacao-fluxos-automaticos.md`. Devem ser feitos uma vez só, por aquele plano.

### Limpeza do histórico (separada)

Marcar como robô as visitas antigas com a assinatura do Googlebot (tela 412×732 e atraso acima de 10 minutos). Altera dados de
produção: exige backup, contagem prévia e autorização própria. Os números de visitas anteriores a 18/12 vão cair.

## 4. O que fica de fora

- Gravação de sessão, impressão digital do aparelho e conteúdo digitado.
- Termo de busca interna: pode conter dado pessoal. Só com ativação por site.
- Fila de eventos e particionamento: sem necessidade no volume atual.
- Cookie de longa duração no Safari, que limita a 7 dias os cookies criados por script. Exige um subdomínio do cliente; tratar como opcional.

## 5. Publicação e como medir

Como a tag se atualiza sozinha, um erro chega a todos os sites em cerca de 1 hora. Por isso:

1. Servidor primeiro, compatível com a tag atual.
2. Tag nova por 48 h só em `centralcomm.media`, em um endereço de teste.
3. Demais sites. Para voltar atrás, republicar o arquivo anterior.

| Indicador | Hoje | Meta |
|---|---|---|
| Saídas por página vista no iOS | 35% | 70% ou mais |
| Sessões da Meta com código do clique | 10% | 80% ou mais, se a causa for o limite de tamanho |
| Peso transferido da tag | 20,7 KB | até 9 KB, já com os novos dados |
| Sinais de presença por semana | 6.490 | cerca de 40% menos |
| Eventos recusados | desconhecido | medido, abaixo de 1% |

As metas de iOS e Meta são estimativas. Páginas vistas, tempo médio e taxa de saída vão mudar com a correção: marcar a data nos
gráficos para ninguém ler a mudança como resultado de campanha.

Testes: os atuais da tag (`tests/frontend/supertag-*.test.cjs`, `tests/test_reports_supertag*.py`), casos novos para cada item da
Fase 1 e conferência em iPhone real, no Safari e dentro do Instagram. O simulador não reproduz o navegador do Instagram.

Privacidade: a Fase 2 inclui dados novos (erros, idioma, conexão, campo abandonado). Revisar o texto de privacidade antes de publicar.
