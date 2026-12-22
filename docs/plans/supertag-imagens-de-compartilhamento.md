# Imagens de compartilhamento (og:image) da Super Tag

**Situação em 22/12/2026:** escolhida a opção B (foto azul ao fundo). Prontos: Ao vivo, Fluxo, Fluxo base, Link Tester, Relatório e Relatório com senha, com nome e telas de cada site montados automaticamente (`reports_public_og.py`). Faltam: link encerrado, Previsão e telas que pedem login.

Plano de 22/12/2026.

## Situação hoje

| Link | Imagem | O que falta |
|---|---|---|
| Ao vivo `/public/live/<token>` | Própria, com dados | Diz "30 min"; a tela abre em 60. Expõe números de tráfego. |
| Fluxo `/public/flow/<token>` | Própria, mapa em miniatura | Texto ilegível no tamanho do WhatsApp. |
| Fluxo base `/public/base/<token>` | Nenhuma (tem título e descrição) | Imagem. |
| Previsão `/public/forecast/<token>` | Nenhuma (em construção em outra sessão) | Imagem. |
| Link Tester `/public/link-tests/<token>` | Nenhuma tag de prévia | Título, descrição e imagem. |
| Relatório `/r/<token>` | Nenhuma tag de prévia | Título, descrição e imagem. |
| Relatório com senha | Nenhuma tag de prévia | Imagem que não revele o conteúdo. |
| Telas com login `/connect/app/…` | Prévia genérica "Cadu Media" | Ver abaixo. |
| Link expirado ou desligado | Erro 404 | Imagem neutra "Link encerrado". |

Medido em produção em 22/12: um robô de prévia que abre `/connect/app/journey/live` é redirecionado para a página inicial do
Workspace. Por isso todo link interno aparece igual. A pessoa sem login também perde o endereço que queria abrir.

## Proposta

### 1. Um modelo visual para todas

- 1200×630, com a área importante no quadrado central: o WhatsApp às vezes corta em miniatura quadrada.
- Hierarquia fixa: tipo do link, nome do site ou da campanha, uma frase curta e a marca Super Tag.
- Título com 60 px ou mais. No máximo dois números. Nada abaixo de 24 px.
- Até 300 KB, em JPEG quando houver foto.

### 2. Links públicos: imagem com o conteúdo do link

- **Ao vivo:** nome do site, telas reais das páginas e "Ao vivo". Passa a 60 min.
- **Fluxo e Fluxo base:** nome, origem → página → conversão em desenho simples, no lugar do mapa inteiro.
- **Previsão:** nome do site, período e a curva.
- **Link Tester:** domínio testado, resultado e print da página.
- **Relatório:** nome da campanha, período e marca do cliente, quando houver.

### 3. Links que pedem acesso: imagem de fundo

Usa a foto da tela de entrada, escurecida à esquerda para o texto, com um cadeado e "Acesso restrito".

- **Relatório com senha:** "Relatório protegido por senha". Hoje a tela de senha mostra o nome da campanha; a prévia não mostraria.
- **Telas com login:** uma imagem por área (Visão geral, Ao vivo, Fluxos, Páginas, Mídia, Relatórios, Alertas, Sites).
  Nunca traz nome de cliente ou site: quem gera a prévia não tem login.
- Para isso, o link interno deixa de redirecionar e abre a tela de entrada com a foto de fundo. Depois do login, a pessoa cai no
  endereço que recebeu.

### 4. Regras de segurança

- A imagem nunca mostra mais do que o próprio link mostra sem senha.
- Link desligado: a imagem para de ser gerada na hora. Cópias já guardadas pelo WhatsApp, Slack e outros não podem ser apagadas por nós.

## Etapas

1. Modelo visual, com duas ou três opções em imagem para aprovação.
2. Links públicos: Ao vivo, Fluxo, Fluxo base, Link Tester e Relatório. Previsão entra quando a outra sessão terminar.
3. Relatório com senha e link encerrado.
4. Telas com login: tela de entrada, retorno ao endereço certo e imagens por área.
5. Testes: tamanho, peso, textos longos, link desligado e ausência de nome de cliente nas imagens restritas.
   Conferência final no WhatsApp, Slack e LinkedIn depois do deploy.

Arquivos principais: `reports_public_og.py`, os templates `cadu_connect/public_*.html`, `report_public.py`,
`cadu_connect/routes.py` (redirecionamento de quem não tem login) e a tela `login_tailwind.html`.
Sem migração de banco. A etapa 4 é a mais delicada, porque mexe na entrada e envolve o domínio do Workspace e o do Reports.

## Decisões

1. **Números nas imagens públicas.** Recomendo não mostrar tráfego nem conversões: a prévia circula em grupos e fica guardada
   fora do nosso controle. O link do PI já segue essa regra.
2. **Entrada pelo Reports.** Recomendo trocar o redirecionamento ao Workspace pela tela de entrada com foto, só para links internos.
3. **Foto.** Recomendo a do painel azul (`auth-slides/reports.webp`), que tem espaço livre à esquerda para o texto.
