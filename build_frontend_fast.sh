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

# Dependências raiz: instala quando faltam ou quando o package-lock.json mudou desde a última instalação.
# Antes só instalava com node_modules ausente: um pacote novo no lockfile (ex.: three) não chegava ao servidor e o build
# da tela que o importa quebrava.
root_lock_hash_file="logs/.cache-root.sha256"
if command -v sha256sum >/dev/null 2>&1; then
    root_lock_hash="$(sha256sum package-lock.json | awk '{print $1}')"
else
    root_lock_hash="$(shasum -a 256 package-lock.json | awk '{print $1}')"
fi
if [ ! -d "node_modules" ] || [ ! -f "$root_lock_hash_file" ] || [ "$(cat "$root_lock_hash_file")" != "$root_lock_hash" ]; then
    echo "[INFO] Instalando dependências raiz..."
    # Instala numa pasta à parte e troca no fim: o npm ci apaga node_modules antes de baixar, e o worker de vídeo usa o
    # playwright daqui com o site no ar. (npm install --no-save não serve: mantém a versão antiga mesmo com o lockfile novo.)
    preparo=".node_modules_preparo"
    rm -rf "$preparo" .node_modules_anterior
    mkdir -p "$preparo"
    cp package.json package-lock.json "$preparo/"
    if [ -f .npmrc ]; then cp .npmrc "$preparo/"; fi
    npm ci --prefix "$preparo" --no-audit --no-fund --prefer-offline --progress=false
    if [ -d "node_modules" ]; then mv node_modules .node_modules_anterior; fi
    mv "$preparo/node_modules" node_modules
    rm -rf "$preparo" .node_modules_anterior
    mkdir -p logs
    printf '%s\n' "$root_lock_hash" > "$root_lock_hash_file"
else
    echo "[INFO] Cache OK: dependências raiz"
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

# Build Vite das telas pedidas, no máximo FRONTEND_JOBS ao mesmo tempo (padrão: metade dos núcleos, entre 1 e 3).
# Antes as 10 telas subiam juntas: cada Vite usa 1–2 GB, a VPS trocava memória com o disco e o conjunto demorava mais
# do que em fila. E o `wait` sem argumentos devolvia sucesso mesmo com uma tela quebrada: o deploy seguia com o bundle
# velho. Agora cada build é esperado pelo PID e qualquer falha interrompe o deploy.
echo "[INFO] Gerando bundles Vite..."
nucleos="$(nproc 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 2)"
padrao=$(( nucleos / 2 )); [ "$padrao" -lt 1 ] && padrao=1; [ "$padrao" -gt 3 ] && padrao=3
JOBS="${FRONTEND_JOBS:-$padrao}"
FILA=()
if quer reports; then FILA+=("reports|npm run build:reports"); fi
if quer conversations; then FILA+=("conversations|npm run build:conversations"); fi
if quer planner; then FILA+=("planner|npm run build:planner"); fi
if quer auth; then FILA+=("auth|npm run build:auth"); fi
if quer editor; then FILA+=("editor|npm run build:editor"); fi
if quer audio; then FILA+=("audio|npm run build:audio"); fi
if quer studio-ui; then FILA+=("studio-ui|npm run build:studio-ui"); fi
if quer lab; then FILA+=("lab|npm run build:lab"); fi
if quer studio-home; then FILA+=("studio-home|npm run build:studio-home"); fi
if quer video; then FILA+=("video|npm run build --prefix frontend/cadu-studio-video"); fi
# Ao vivo (Supervisão): tela própria em Vue, com o próprio package.json.
if quer ao-vivo; then FILA+=("ao-vivo|npm run build --prefix frontend/supertag-ao-vivo"); fi

PIDS=()
NOMES=()
FALHAS=""
esperar_um() {
    # Espera o build mais antigo da leva atual e anota se falhou.
    local pid="${PIDS[0]}" nome="${NOMES[0]}"
    if ! wait "$pid"; then FALHAS="$FALHAS $nome"; fi
    PIDS=("${PIDS[@]:1}")
    NOMES=("${NOMES[@]:1}")
}
for item in "${FILA[@]}"; do
    nome="${item%%|*}"
    comando="${item#*|}"
    while [ "${#PIDS[@]}" -ge "$JOBS" ]; do esperar_um; done
    echo "[INFO] Vite: $nome"
    inicio=$SECONDS
    # shellcheck disable=SC2086  # o comando é uma lista de palavras de propósito
    ( $comando && echo "[INFO] Vite: $nome pronto em $((SECONDS - inicio))s" ) &
    PIDS+=("$!")
    NOMES+=("$nome")
done
while [ "${#PIDS[@]}" -gt 0 ]; do esperar_um; done

if [ -n "$FALHAS" ]; then
    echo "[ERRO] Build Vite falhou:$FALHAS"
    exit 1
fi
echo "[OK] Build concluído com sucesso!"
