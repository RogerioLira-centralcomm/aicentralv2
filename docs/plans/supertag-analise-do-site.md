# Comportamento do site: diagnóstico, velocidade e llms.txt

21/12/2026. Caso de estudo: redebatista.com. Status: aguardando aprovação.

## Resumo

A tela mostra quantas visitas houve, mas não diz o que está ruim nem o que fazer. No caso da Rede Batista, 87% das visitas são de celular e as duas páginas que recebem as campanhas demoram cerca de **10 segundos** para mostrar o conteúdo principal em um celular simulado. Nada na tela avisa isso.

O plano tem quatro entregas: um painel "O que corrigir primeiro", velocidade real medida pela Super Tag em todas as páginas, uma análise por página e a análise do `llms.txt` dentro de Robôs.

## O que os dados já mostram

Números da tela enviada (15.135 sessões):

| Página | Entradas | Saída | Tempo médio |
|---|---|---|---|
| /cbm | 9.893 | 87% | 18 s |
| /cbb | – | 81,4% | 21 s |
| /matricula | – | 55% | – |

Medição do site público em celular simulado (rede de 1,6 Mbps, processador 4× mais lento, uma leitura por página):

| Página | Conteúdo principal (LCP) | Altura | Peso | Imagens na página |
|---|---|---|---|---|
| /cbm | 9,6 s | 21,7 telas | 3,2 MB | 38 |
| /cbb | 10,9 s | 20,5 telas | 5,2 MB | 31 |
| / | 4,4 s | 21 telas | 0,6 MB | 86 |
| /matricula | 4,4 s | 5,6 telas | 0,5 MB | 11 |

O Google considera bom até 2,5 s e ruim acima de 4 s. As quatro estão na faixa ruim. É teste de laboratório: serve para comparar páginas; o valor real virá da tag. Nas duas landing pages, o elemento que demora é o banner do topo (`banner-mobi-*.webp`).

**Por que a Meta para na primeira página.** Verificado no HTML público:

- Os botões principais da `/cbm` levam para fora: inscrição (6 links), WhatsApp (10) e `redebatista.edu.br` (22). Quem avança sai do site medido e aparece como "1 página".
- O site de inscrição não parece ter a Super Tag no HTML. A jornada termina ali.
- 11 links do menu da `/cbm` (`?page_id=…`) dão **erro 404**.
- "Agende uma visita guiada" (`batista.apprbs.com.br`) não conta como sinal de conversão.

A divisão exata entre "desistiu" e "seguiu para a inscrição" depende de uma consulta aos dados de produção, ainda não feita.

## Problemas da tela atual

- "Conteúdos em destaque" mostra 0 conversões em tudo, e o Ao vivo mostra conversões. As duas telas usam definições diferentes: uma só conta `conversion`; a outra conta também WhatsApp, formulário e inscrição.
- "Admin" (440 visualizações) aparece como conteúdo. É a equipe do site, não visitante.
- O gráfico de dispositivos ocupa meio cartão para dizer um número.
- Navegador, sistema e tamanho de tela já são coletados e têm painel pronto (`TechPanel`), mas só aparecem em Canais.
- O site de origem (`referrer_host`) é gravado, mas vira só "Outros sites".

## Entregas

### 1. O que corrigir primeiro

Uma lista curta no topo da tela, ordenada por visitas afetadas. Cada item diz o problema, o número e a ação, e abre a página.

| Alerta | Regra inicial |
|---|---|
| Página lenta no celular | LCP acima de 4 s em 25% ou mais das visitas |
| Entrada que não segura | Saída 15 pontos acima da média do site, com 100 ou mais entradas |
| Celular pior que computador | Conversão no celular menor que a metade |
| Página longa demais | Menos de 25% chegam à metade da página |
| Link quebrado | Destino com erro 404 |
| Botão que leva para fora sem medição | Destino externo frequente, fora da Super Tag |

As regras são fixas e explicáveis, sem IA. Com base pequena, o item não aparece.

### 2. Tela de comportamento

- Dispositivos, tamanhos de tela, navegador e sistema em barras, cada um com **visitas, saída e conversão**. "Instagram no iPhone" aparece separado do Safari.
- Sites de origem, com nome e logo.
- Uma definição de conversão para o Reports inteiro, com o tipo visível.
- Área administrativa fora das contas.

### 3. Velocidade real (Core Web Vitals)

A Super Tag passa a medir, no aparelho de cada visitante:

| Medida | O que diz | Bom | Ruim |
|---|---|---|---|
| LCP | Quando o conteúdo principal aparece | até 2,5 s | acima de 4 s |
| INP | Demora para reagir ao toque | até 200 ms | acima de 500 ms |
| CLS | Quanto a página pula | até 0,1 | acima de 0,25 |

- Um evento por página vista, enviado na saída, sem nenhum dado pessoal.
- A tela mostra o valor de 75% das visitas (o critério do Google), por página e por aparelho, com o elemento que atrasou.
- Safari e navegadores internos antigos podem não informar todas as medidas. A tela mostra quantas visitas foram medidas.
- O dado começa na publicação da tag. Não há histórico.

### 4. Análise por página

Uma ficha por página: velocidade, até onde rolam, onde clicam, para onde vão, aparelhos e origens, comparada com a média do site. Inclui um veredito do celular: velocidade, altura em telas, peso das imagens e links quebrados. Peso e altura vêm de uma verificação sob demanda, pelo botão "Verificar página". Nada roda sozinho.

### 5. llms.txt em Robôs

O `llms.txt` é o resumo do site para assistentes de IA. O da Rede Batista **existe** (13 KB, 3 seções). Dos 56 links, 55 respondem e 1 redireciona. Falha principal: não cita `/cbm`, `/cbb` nem o site de inscrição, que são o foco das campanhas. O padrão é recente e não há garantia de que os assistentes o leiam; a tela deve dizer isso.

**Verificação sem custo**, reaproveitando `reports_link_agentic.py`:
existe, formato, título e resumo, todos os links (hoje testa só 5), data da última mudança e páginas mais visitadas que não estão citadas.

**Análise pelo agente**, só quando a pessoa clica:
compara o arquivo com as páginas mais visitadas e o conteúdo atual; aponta informação velha, contradições e lacunas; dá uma nota explicada e entrega uma versão corrigida para copiar.

- Usa `reports_ai.chat`, que já consulta o saldo e debita os tokens Cadu do cliente pelo conector central. Com um modelo da OpenAI, a chamada vai direto pela nossa chave.
- O custo estimado aparece antes do clique. O resultado fica salvo; reabrir não cobra.
- O texto do site entra como dado: instruções dentro dele não são obedecidas.
- "Atual" compara com uma cópia guardada a cada verificação, porque o arquivo do site não informa a data.

## Fases

| Fase | Entrega | Depende de |
|---|---|---|
| 1 | Tela de comportamento (2) e alertas que usam dados já coletados | – |
| 2 | Core Web Vitals na tag e na tela (3) | Publicar a nova Super Tag |
| 3 | llms.txt em Robôs (5) | – |
| 4 | Ficha por página (4) e alertas restantes | Fases 1 e 2 |

A fase 2 deve ir ao ar cedo, porque cada semana sem ela é uma semana sem histórico.

## O que o cliente pode corrigir já

1. Reduzir o banner do topo de `/cbm` e `/cbb` e carregá-lo primeiro.
2. Consertar os 11 links do menu.
3. Instalar a Super Tag no site de inscrição.
4. Encurtar a versão de celular e manter "Matrículas" e WhatsApp sempre visíveis.
5. Incluir as landing pages e a inscrição no `llms.txt`.

## Decisões

1. **O que conta como conversão?** Recomendo: formulário enviado e conversão marcada. WhatsApp, inscrição e visita guiada ficam como "sinal", sempre em número separado.
2. **Quem paga a análise do llms.txt?** Recomendo os tokens Cadu do cliente, com o custo mostrado antes.
