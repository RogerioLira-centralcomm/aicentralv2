# Netflix: o que muda no site (para o Codex, repo `centralcomm`)

Status: aplicado no dataset local em 2026-11-25 por `www/data/migracoes-base/2026-11-25-netflix-site-dataset.py`. O SQL da base está em `www/data/migracoes-base/2026-11-25-netflix-conferencia.sql`.

1. Regenerar `www/data/canais-clientes.json` a partir da base e depois o catálogo embutido em `site-inc/canais/client-catalog.php`.
2. Conferir em `/canal/netflix`:
   - O alcance passa a ser **"+35M pessoas ativas/mês"** e não aparece mais "assinantes".
   - Viewability, completion e engajamento somem da página. O bloco não pode quebrar com `null`.
   - A integração aparece como Netflix Ads Suite + DSPs. Xandr sai.
   - A medição é Kantar Ibope, Amplified e Alter Agents. Nielsen e Comscore saem.
   - A demografia some, e o gráfico não pode ser renderizado vazio.
   - Formatos: Pre-roll, Mid-roll e Pause Ad. **Binge Ad sai.** Title Sponsorship vira "projeto especial sob consulta".
   - A lista `metadados_pagina.formats` do SEO acompanha os formatos.
3. `data/canais-guias.php` (editorial): o texto de "melhor uso" fala em pausa e em associação a título, e continua válido. A exceção é se o comercial disser que projeto com título não é vendido pela Centralcomm.
4. Segmentações detalhadas: exibir só Rotativo, Gênero de conteúdo, Amazon Audiences e LiveRamp/1st party. As outras ficam ocultas até a Netflix confirmar.
5. O investimento continua "Sob consulta".
