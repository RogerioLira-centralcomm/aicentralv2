# Super Tag: cada site se configura sozinho

22/12/2026. Status: aguardando aprovação. Nada deste plano foi implementado.

## Resumo

Hoje a Super Tag coleta igual em todos os sites, mas **interpreta** todos com a mesma lista de palavras, ajustada no uso com a
Rede Batista. O que falta é um **perfil por site**: o que é conversão, o que é intenção, para onde cada saída leva e qual é o
fluxo principal. Agentes montam o perfil nas primeiras 24 horas, com provas, e as telas passam a ler dele.

Os seis sites atuais passam pelo mesmo processo, inclusive a Rede Batista. Nenhum evento é alterado ou apagado.

**Há um prazo:** cada evento deixa de ser lido 90 dias depois de coletado. Os primeiros da Centralcomm (01/10) vencem em 30/12,
os do Energy Future (03/10) em 01/01 e os da Rede Batista (14/10) em 12/01. O reprocessamento só alcança o que ainda não venceu.

## O que está fixo no código

| Regra | Onde | Efeito em outro tipo de site |
|---|---|---|
| Saída que é conversão: `inscri`, `matricul`, `processoseletivo`, `vestibular`, `checkout`, `compra`, `agend`… no domínio | `GOAL_HOST` em `reports_flow_generator.py` | Só reconhece quem usa essas palavras no endereço |
| Outro domínio da mesma marca nunca é conversão | `exit_role`, no mesmo arquivo | Um aplicativo com cadastro ou teste grátis é ignorado |
| Todo formulário é conversão, menos login e vagas | `action_type` em `reports_conversion_panel.py` | Busca, comentário e entrada na conta podem contar |
| Páginas de intenção | `INTENT`, com uma lista em `reports_flow_generator.py` e outra em `liveFunnel.js` | As duas listas são diferentes; `/planos`, `/preços` e `/demo` ficam de fora das duas |
| Página de obrigado | `reports_flow_generator.py`, `reports_site_setup.py` e `reports_supertag_leads.py` | Três listas diferentes |
| Palavra "Inscrição" para toda conversão em outro domínio | Conversões, Ao vivo, Páginas, Robôs | Errada em loja, transportadora ou software |

A regra de conversão tem um ponto central (`action_type`), usado por oito telas e leituras. Isso ajuda: ao ligá-la ao perfil,
quase tudo muda junto. A exceção é uma consulta que repete a lista no banco (`_CLIENT_ACTIONS_SQL`).

## O que já existe e o que falta

| Etapa | Já existe | Falta |
|---|---|---|
| Cadastro | Leitura automática da página inicial, sem IA | Ler as páginas que importam, não só a primeira |
| Objetivo | Sugestão por palavras, entre cinco opções | Entender o negócio; os sites cadastrados antes do formulário não têm objetivo |
| 24 horas | Contagem de sinais e e-mail de painel aberto | Usar essas horas para aprender o site |
| Fluxo | Gerador pelo tráfego real | Alguém precisa clicar, revisar e publicar |
| Papel das páginas | IA que classifica uma página por vez | Só roda dentro de um fluxo já criado |
| Regras por site | Campo de regras na configuração | Não cobre saídas, intenção nem exclusões |

## Situação dos seis sites

Consulta só de leitura em 22/12/2026, sobre os eventos ainda guardados.

| Site | Visitas | O que a regra atual faz | Provável problema |
|---|---|---|---|
| redebatista.com | 41.582 | 2.589 inscrições, 2.017 WhatsApp, 232 ligações | Funciona: a lista foi feita com ela. 193 saídas para dois outros sites de colégios são ignoradas |
| energyfuture.com.br | 15.484 | 32 formulários como lead | Portal de conteúdo: 7 vêm de `/conta/` e outros de matérias. Podem ser entrada na conta, busca ou newsletter |
| centralcomm.media | 6.904 | 79 formulários, 2 WhatsApp | 24 saídas para a área do cliente ficam fora, corretamente |
| bomfimcargas.com.br | 63 | 3 WhatsApp, 1 ligação | 29 saídas para `cliente.` ficam fora. Pode ser rastreio ou cotação |
| datalife.global | 49 | Nenhuma conversão | **29 visitas foram para `appv3.datalife.global` e são ignoradas.** Pode ser o cadastro, que seria a conversão principal |
| parquedoavestruz.com.br | 1 | Nada | Tag sem sinal desde 07/11 |

"Pode ser" é proposital: a regra atual não sabe responder, e é isso que os agentes vão verificar.

Visitas incluem robôs. A contagem de conversões soma visitas por endereço, então uma visita com duas ações conta duas vezes.

## Proposta

### O perfil do site

Um registro por site, com versões:

- **Negócio**: segmento, público e o que o site quer que a pessoa faça.
- **Conversões**: principal e secundárias, cada uma com o nome certo ("Pedido de cotação", "Teste grátis", "Inscrição").
- **Saídas**: cada domínio como conversão, área do cliente, vagas, outro site da marca ou externo.
- **Formulários**: lead, cadastro, entrada na conta, busca, newsletter ou vaga.
- **Intenção**: páginas que mostram interesse real.
- **Fluxo principal**: origens, entradas, caminho e conversão.

Cada item guarda a prova (texto do botão, título da página, número de visitas), a confiança e quem decidiu: regra, agente ou pessoa.
**O que uma pessoa definiu nunca é trocado por um agente.**

### Os agentes

| Agente | Quando | O que faz | Limite |
|---|---|---|---|
| 1. Leitor | No cadastro | Lê até 12 páginas: início, menu e destinos dos botões | Só páginas públicas, sem capturas novas |
| 2. Analista do negócio | Depois do leitor | Define segmento, objetivo e conversões prováveis | Só afirma com trecho da página |
| 3. Classificador | Com 6 h e 24 h de sinais | Dá um papel a cada saída, formulário e página com visitas | Só o que a regra não resolve |
| 4. Montador do fluxo | Com 24 h | Escolhe o fluxo principal a partir do tráfego real | Usa o gerador existente; não inventa páginas |
| 5. Revisor | Antes de ativar | Confere cada item com a prova e os números | Reprova o que não tem prova |

O código conta; os agentes só classificam e dão nomes. Nenhum número vem de IA.

### Linha do tempo de um site novo

1. **Cadastro**: leitor e analista preparam um perfil provisório.
2. **Primeiro sinal**: a contagem de 24 horas começa e o perfil provisório já vale.
3. **6 horas**: primeira classificação do que apareceu.
4. **24 horas**: perfil e fluxo principal prontos, e o painel abre com eles.
5. **Depois**: revisão semanal, ou antes se surgir uma saída ou um formulário novo com volume.

Site com poucas visitas abre com o que a leitura mostrou e a indicação "ainda aprendendo". O volume nunca segura a abertura.

### Quando perguntar

Confiança alta ativa sozinha. Confiança baixa em algo que muda o número de conversões vira **uma** pergunta na tela, por exemplo:
"29 visitas foram para appv3.datalife.global. É cadastro ou entrada de clientes?". Até a resposta, o item aparece separado e não entra no total.

## Reprocessar os seis sites sem perder dados

1. **Guardar o antes**: conversões por dia, tipo e página de cada site com a regra atual.
2. **Rodar em paralelo**: montar o perfil sem mudar nenhuma tela.
3. **Comparar**: relatório por site com antes, depois e o motivo de cada diferença.
4. **Ativar um site por vez**, com volta imediata para a versão anterior.

O que garante os dados:

- Os eventos da tag não são editados. A classificação é feita na leitura, então vale para trás e pode ser desfeita.
- Os fluxos feitos à mão continuam como estão. O automático é criado ao lado, inclusive o da Rede Batista (publicado na revisão 26).
- O resumo diário guarda a versão do perfil usada. Dias com eventos já vencidos mantêm o número antigo, com essa indicação.
- Conversões gravadas na coleta (página de obrigado) são mantidas e ganham um papel na leitura.

**Teste da Rede Batista:** o processo automático roda sem ver o fluxo manual. Se encontrar a inscrição, o WhatsApp e as entradas
`/cbm` e `/cbb` sozinho, o método está validado. Toda diferença nas conversões precisa de explicação antes de ativar.

## Fases

| Fase | Entrega | Muda número na tela? |
|---|---|---|
| 0 | Guardar o "antes" dos seis sites | Não |
| 1 | Tabela do perfil; regra única lendo o perfil; sem perfil, vale a regra de hoje | Não |
| 2 | Agentes 1, 2, 3 e 5, em paralelo, com o relatório de comparação | Não |
| 3 | Ativação site a site e nomes corretos nas telas | Sim, com aprovação |
| 4 | Montador do fluxo e automação das 24 horas para sites novos | Só em sites novos |
| 5 | Revisão semanal e perguntas na tela | Conforme a resposta |

A fase 0 deve sair antes de 30/12, por causa do vencimento dos eventos.

## Decisões

1. **Quem paga os tokens dos agentes?** Hoje toda IA dos relatórios debita créditos do cliente e exige uma pessoa logada; um
   processo automático não tem nenhuma. Recomendo que a configuração inicial seja custo da casa, com teto por site.
2. **Ativar sozinho?** Recomendo que sim em sites novos, quando a confiança for alta. Nos seis atuais, só depois da comparação.
3. **Retenção:** manter 90 dias ou aumentar para os sites atuais até o fim do reprocessamento? Recomendo guardar o "antes" e manter 90.

## Como saber se funcionou

- Site novo abre em 24 horas com a conversão principal definida, sem ninguém configurar.
- Nenhuma palavra de escola aparece em site que não é escola.
- As telas mostram o mesmo número de conversões para o mesmo período.
- Rede Batista reproduzida pelo processo automático, com as diferenças explicadas.
