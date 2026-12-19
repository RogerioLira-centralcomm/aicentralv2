#!/bin/bash
# build_frontend_fast.sh - Versão otimizada com cache agressivo
#
# FRONTEND_TARGETS escolhe o que compilar (o deploy.sh calcula pelo que mudou):
#   all (padrão) | css reports conversations planner auth editor audio studio-ui lab studio-home video ao-vivo
# css = Tailwind (vanilla, artifact, studio). Os demais são as telas em Vite.

set -e
cd "$(dirname "$0")"

TARGETS="${FRONTEND_TARGETS:-all}"
quer() {
    [ "$TARGETS" = "all" ] && return 0
    case " $TARGETS " in *" $1 "*) return 0 ;; esac
    return 1
}

# Cachear node_modules dos subprojetos
cache_prefix() {
    local prefix="$1"
    local lock_hash_file="logs/.cache-${prefix//\//-}.sha256"
    local lock_file="$prefix/package-lock.json"

    if [ ! -f "$lock_file" ]; then return 0; fi

    mkdir -p "$(dirname "$lock_hash_file")"

    if command -v sha256sum >/dev/null 2>&1; then
        lock_hash="$(sha256sum "$lock_file" | awk '{print $1}')"
    else
        lock_hash="$(shasum -a 256 "$lock_file" | awk '{print $1}')"
    fi

    if [ ! -f "$lock_hash_file" ] || [ "$(cat "$lock_hash_file")" != "$lock_hash" ]; then
        echo "[INFO] Atualizando $prefix..."
        npm ci --prefix "$prefix" --no-audit --no-fund --prefer-offline --progress=false
        printf '%s\n' "$lock_hash" > "$lock_hash_file"
    else
        echo "[INFO] Cache OK: $prefix"
    fi
}

echo "[INFO] Alvos: $TARGETS"

# Instalar dependências raiz
if [ ! -d "node_modules" ]; then
    echo "[INFO] Instalando dependências raiz..."
    npm ci --no-audit --no-fund --prefer-offline --progress=false
fi

# Cachear só os subprojetos dos alvos pedidos
if quer reports; then cache_prefix "frontend/reports-v1/untitled-kit"; fi
if quer conversations || quer auth || quer reports || quer planner || quer editor || quer audio \
   || quer studio-ui || quer lab || quer studio-home; then
    cache_prefix "frontend/cadu-design-system/untitled-kit"
fi
if quer planner; then cache_prefix "frontend/planner/untitled-kit"; fi
if quer video; then cache_prefix "frontend/cadu-studio-video"; fi
if quer ao-vivo; then cache_prefix "frontend/supertag-ao-vivo"; fi

# Build Tailwind (rápido)
if quer css; then
    echo "[INFO] Gerando CSS..."
    npm run build:vanilla
    npm run build:artifact
    npm run build:studio
fi

# Build Vite em paralelo, só das telas pedidas
echo "[INFO] Gerando bundles Vite..."
if quer reports; then npm run build:reports & fi
if quer conversations; then npm run build:conversations & fi
if quer planner; then npm run build:planner & fi
if quer auth; then npm run build:auth & fi
if quer editor; then npm run build:editor & fi
if quer audio; then npm run build:audio & fi
if quer studio-ui; then npm run build:studio-ui & fi
if quer lab; then npm run build:lab & fi
if quer studio-home; then npm run build:studio-home & fi
if quer video; then npm run build --prefix frontend/cadu-studio-video & fi
# Ao vivo (Supervisão): tela própria em Vue, com o próprio package.json.
if quer ao-vivo; then npm run build --prefix frontend/supertag-ao-vivo & fi
wait

echo "[OK] Build concluído com sucesso!"
