#!/usr/bin/env bash
# Rodar na máquina local. Copia a página para o servidor e valida o nginx.
# Uso: bash deploy/publicar_output_hostinger.sh
set -euo pipefail
SERVIDOR=root@72.60.141.141
SLUG="indrive-v1-4567b089"
ORIGEM="output/plano-midia-indrive"
ssh "$SERVIDOR" "mkdir -p /var/www/aicentralv2/output/$SLUG"
scp "$ORIGEM/index.html" "$ORIGEM/logo-centralcomm.png" "$SERVIDOR:/var/www/aicentralv2/output/$SLUG/"
ssh "$SERVIDOR" "nginx -t && systemctl reload nginx"
echo "Publicado: https://clientes.centralcomm.media/output/$SLUG/"
