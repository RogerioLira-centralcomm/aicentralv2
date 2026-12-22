# Cadu lança com a Super Tag: entrada, acesso e comunicação

22/12/2026. Status: etapa 1 e o primeiro acesso da etapa 5 implementados em 22/12/2026, sem deploy. O restante aguarda aprovação.

## O que foi decidido

- A Super Tag é o primeiro produto do Cadu.
- **Cadu** é a marca; **Super Tag** é um módulo dela.
- Clientes acessam só a Super Tag. Workspace, Planner, Studio e Skills ficam fechados para eles.

## O que o cliente encontra hoje

| Ponto | Hoje | Problema |
|---|---|---|
| Link interno sem login | Vai para a página inicial do Workspace | Apresenta outro produto e perde o endereço pedido |
| Login | "Cadu Workspace", "Continue seu trabalho no Cadu… projetos, fontes, decisões e entregas" | Não fala da Super Tag |
| Fotos do login | Reports, Studio, Planner, Workspace, Resultados | Anuncia módulos fechados |
| Botão Google | "Em breve" | Primeira ação da tela não funciona |
| Criar conta | "Crie a base do seu próximo projeto… marca, briefing" | Promessa de outro produto |
| Depois de criar a conta | Segue para o Workspace; nenhum código do cadastro libera a Super Tag | Conta nova entra e recebe "Nenhuma conta Reports autorizada" |
| E-mails de boas-vindas | "O Cadu reúne quatro soluções"; "Configure sua marca e seu primeiro projeto" | Convida para módulos fechados |
| Senha, convite e confirmação | Assinados "Cadu Workspace" | Nome errado |
| Instalação da Super Tag | Assinado "Cadu Reports" | Nome antigo |
| Troca de módulo no menu | Lista Workspace, Planner e Studio | Mostra o que não abre |
| Créditos | Link para o Workspace | Fica inacessível se o Workspace fechar |
| Telas internas | "Reports" e "Super Tag" misturados | Dois nomes para o mesmo produto |

Já existe uma trava para contas só de Reports (`reports_only`), por pessoa. Ela bloqueia os outros módulos, mas nenhuma tela ou
cadastro a liga, e ela também fecha plano, equipe e faturas, que hoje moram no Workspace.

## Proposta

### 1. Nomes

- Assinatura única: **Super Tag do Cadu**, com o ícone azul da barra de soluções
  (`static/images/cadu/products/connect-icon.png`, azul `#066DEF` e preto). O ícone verde é do Workspace e não entra aqui.
- "Reports" sai de tudo o que o cliente lê. "Relatórios" continua como nome da seção.
- "Workspace" não aparece para clientes.
- As imagens de compartilhamento trocam o logo da Centralcomm pelo ícone azul da Super Tag e a assinatura por "Super Tag do Cadu".

### 2. Login

- Título: **Entre na Super Tag**. Apoio: "Veja quem está no seu site, de onde veio e o que converteu."
- Sem foto: a marca azul ampliada é o visual, com cartões do Ao vivo por cima (números de exemplo).
- Botão Google some até funcionar.
- Quem recebeu um link volta para ele depois de entrar.
- Imagem de compartilhamento por área, sem nome de cliente (etapa que estava em andamento).
- O CentralX continua com o login dele.

Desenho: `docs/design/mockups/cadu-super-tag-login/direcao-4-azul.png`.

### 3. Acesso

- Uma regra só no servidor: cliente abre os módulos liberados no lançamento (Super Tag); equipe Centralcomm abre todos.
- Vale para páginas, menus e APIs. Endereço de módulo fechado leva à Super Tag, sem tela de erro.
- Links públicos já enviados (planos do Planner, relatórios, documentos) continuam abrindo.
- O hub de mídia (clientes.centralcomm.media) não muda.
- Os módulos liberados ficam em uma chave de configuração, para abrir o próximo sem refazer nada.

### 4. Conta dentro da Super Tag

Perfil, senha, equipe, plano, créditos e faturas precisam abrir na Super Tag. Reaproveitar as telas do Workspace, com o menu e o
nome da Super Tag, sem criar versões novas.

### 5. Conta nova

- Enquanto o cadastro não libera a Super Tag sozinho, o login mostra **Conhecer os planos** no lugar de "Criar conta".
- **Primeiro acesso (feito):** quem entra e não tem site cai na tela Novo site, a mesma de quem adiciona outro site.
  Ela começa só com o endereço e mostra o campo Cliente apenas quando a conta tem mais de um. A leitura do endereço
  preenche o nome (tirado do título), a descrição e o objetivo; a pessoa só confere. Acesso, cliente, site e projeto do Workspace nascem juntos, com o mesmo nome. A tela seguinte é a instalação da tag.
  - Quem cria o primeiro site de uma conta sem administrador vira administrador. Conta que já tem dados ou administrador pede acesso.
  - Sem vaga no plano, o site nasce sem projeto.
  - Site que não abre pode ser preenchido à mão; site que leva a outro domínio oferece o endereço final.
- **Cadastro novo (feito):** executivo Demetrius e um único e-mail interno para Demetrius, com Apolo e Alexandre em cópia.
- Depois: criar conta → cadastrar o site → instalar a tag → primeira visita no Ao vivo. O cadastro cria o acesso à Super Tag.

### 6. E-mails

| E-mail | Muda para |
|---|---|
| Boas-vindas | Sua conta na Super Tag está pronta: instale a tag no site |
| Configurar marca e projeto | Sai; entra o lembrete de instalação, que já existe |
| Senha, convite, senha alterada | Mesmo conteúdo, assinado Super Tag do Cadu |
| Instalação e alertas | Trocar "Cadu Reports" por "Super Tag do Cadu" |

### 7. Página inicial do Cadu

Passa a apresentar o Cadu pela Super Tag, com os planos que já existem em `/connect/a/planos`. As páginas dos outros módulos saem
do menu e do Google até o lançamento deles.

## Etapas

1. **Entrada (feita):** login, senha e retorno ao link, com imagens de compartilhamento. Sem banco. Login sem destino abre a
   Super Tag. A tela de criar conta continua a antiga, sem link no login novo, até a etapa 5.
2. **Acesso:** regra única de módulos, menus e APIs. Antes, levantar quais clientes usam os outros módulos hoje.
3. **Conta:** perfil, equipe, plano, créditos e faturas dentro da Super Tag.
4. **E-mails e nomes** dentro das telas.
5. **Conta nova** liberando a Super Tag, e página inicial.

As etapas 2 e 3 vão ao ar juntas: fechar o Workspace antes de mover a conta deixaria o cliente sem plano, equipe e faturas.

## Decisões abertas

1. **Clientes que já usam outros módulos.** Recomendo avisar antes, manter os links públicos e guardar os dados.
2. **Conta nova no lançamento.** Recomendo começar por planos e convite, e abrir o cadastro na etapa 5.
3. **Endereço.** Recomendo manter `reports.centralcomm.media`: as tags instaladas nos sites dependem dele. Um endereço com
   "supertag" pode entrar depois, apontando para o mesmo lugar.
