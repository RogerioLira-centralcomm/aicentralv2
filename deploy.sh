#!/bin/bash

# Auto-fix: remove \r (Windows line endings) e re-executa se necessario
if grep -qP '\r' "$0" 2>/dev/null; then
    sed -i 's/\r$//' "$0"
    exec bash "$0" "$@"
fi

# Script de Deploy - AIcentral v2
set -e
set -o pipefail
SERVICE_STOPPED=0
mkdir -p logs
DEPLOY_LOG="logs/deploy-$(date +%Y%m%d-%H%M%S).log"
: > "$DEPLOY_LOG"
# O servidor de produção atende a aplicação em :8001 pelo gunicorn.service.
# Não iniciar aicentralv2.service em paralelo: ele disputa a mesma porta.
APP_SERVICE="gunicorn.service"

# Tempo de cada etapa: vai para a tela, para o log e para logs/deploy-timings.log (histórico).
# Mostra onde um deploy lento gastou o tempo, sem precisar adivinhar.
DEPLOY_STARTED=$SECONDS
STEP_STARTED=$SECONDS
TIMINGS=""
step_done() {
    local elapsed=$((SECONDS - STEP_STARTED))
    STEP_STARTED=$SECONDS
    TIMINGS="${TIMINGS}$(printf '%5ss  %s' "$elapsed" "$1")"$'\n'
    echo "  > [tempo] $1: ${elapsed}s"
    return 0
}
print_timings() {
    local total=$((SECONDS - DEPLOY_STARTED))
    [ -n "$TIMINGS" ] || return 0
    {
        echo ""
        echo "Tempo por etapa (maiores primeiro), total ${total}s:"
        printf '%s' "$TIMINGS" | sort -rn
    } | tee -a "$DEPLOY_LOG" || true
    {
        printf '=== %s  %s  total %ss\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$(git rev-parse --short HEAD 2>/dev/null || echo ?)" "$total"
        printf '%s' "$TIMINGS"
    } >> logs/deploy-timings.log 2>/dev/null || true
    return 0
}

restore_service_on_error() {
    local exit_code=$?
    trap - ERR
    if [ "$SERVICE_STOPPED" = "1" ]; then
        echo ""
        echo "  > Falha no deploy; tentando restaurar o serviço..."
        sudo systemctl start "$APP_SERVICE" 2>/dev/null || true
    fi
    echo "  > Detalhes: $DEPLOY_LOG"
    tail -n 40 "$DEPLOY_LOG" 2>/dev/null || true
    print_timings
    exit "$exit_code"
}
trap restore_service_on_error ERR

# Unidades antigas que sobem o mesmo app na mesma porta (:8001). Se uma delas for
# iniciada (à mão ou por engano), o Restart=always a recria a cada poucos segundos:
# cada tentativa importa o app inteiro, perde a porta para o gunicorn.service e cai,
# e a VPS fica em carga 60. O deploy sempre as para e desabilita.
COMPETING_SERVICES="aicentralv2.service gunicorn-aicentralv2.service"
stop_competing_services() {
    local unit
    for unit in $COMPETING_SERVICES; do
        [ "$unit" = "$APP_SERVICE" ] && continue
        if sudo systemctl is-active --quiet "$unit" 2>/dev/null \
           || [ "$(sudo systemctl show "$unit" --property=ActiveState --value 2>/dev/null)" = "activating" ] \
           || sudo systemctl is-enabled --quiet "$unit" 2>/dev/null; then
            echo "  > Parando $unit (disputa a porta 8001 com $APP_SERVICE)"
            sudo systemctl disable --now "$unit" >> "$DEPLOY_LOG" 2>&1 || true
        fi
        sudo systemctl reset-failed "$unit" >> "$DEPLOY_LOG" 2>&1 || true
    done
}
export SYSTEMD_PAGER=""
export PAGER="cat"
export SYSTEMD_LESS=""
export TERM="${TERM:-xterm}"

# Decide se um passo precisa rodar: sempre na primeira vez, com FORCE=1 ou quando
# algum caminho listado mudou desde a revisão gravada em STATE_FILE.
#   should_run STATE_FILE FORCE caminho...
should_run() {
    local state_file="$1" force="$2" last
    shift 2
    [ "$force" = "1" ] && return 0
    [ -s "$state_file" ] || return 0
    last="$(head -n 1 "$state_file")"
    git cat-file -e "${last}^{commit}" 2>/dev/null || return 0
    git diff --quiet "$last" "$(git rev-parse HEAD)" -- "$@" || return 0
    return 1
}

# Grava a revisão atual como a última em que o passo rodou com sucesso.
record_state() {
    mkdir -p "$(dirname "$1")"
    printf '%s\n' "$(git rev-parse HEAD)" > "${1}.tmp"
    mv "${1}.tmp" "$1"
}

echo ""
echo "========================================"
echo "  Deploy AIcentral v2"
echo "========================================"
echo "  Log detalhado: $DEPLOY_LOG"
echo ""

# Parada do serviço (chamada mais abaixo) (a parada acontece em stop_service_for_deploy)
# Parar o serviço só depois de código, build e dependências estarem prontos:
# o site continua no ar durante a parte lenta do deploy.
stop_service_for_deploy() {
    [ "$SERVICE_STOPPED" = "1" ] && return 0
    echo ""
    echo "[parada] Parando servico (codigo, build e dependencias prontos)..."
    sudo systemctl stop "$APP_SERVICE" 2>/dev/null || true
    stop_competing_services
    SERVICE_STOPPED=1
    SERVICE_STOPPED_AT=$SECONDS
    sleep 2

    # Garantir que nenhum worker órfão ficou vivo. O stop explícito acima evita que
    # o Restart=always do systemd recrie o processo durante esta limpeza.
    # O [g] impede que o padrão case com a própria linha de comando do sudo/pkill
    # (antes o sudo era morto junto e deixava o terminal desalinhado).
    sudo pkill -9 -f "[g]unicorn.*run:app" 2>/dev/null || true
    sleep 1

    # Verificar que a porta 8001 esta livre
    if sudo ss -tlnp 2>/dev/null | grep -q ':8001'; then
        echo "  > Porta 8001 ainda ocupada, matando processo..."
        sudo fuser -k 8001/tcp 2>/dev/null || true
        sleep 2
    fi

    # Compatibilidade com versões anteriores do service, que criavam esse pidfile.
    # A unidade atual não usa mais PID file: o systemd é a única fonte de estado.
    sudo rm -f /var/www/aicentralv2/gunicorn.pid
    echo "  > OK"
}

# Build do frontend. Não depende do Python, então roda antes da parada do serviço.
# Só compila o que mudou desde o último build que deu certo (logs/.last-frontend-build-revision):
#   - css: Tailwind (templates e JS em static/; segundos). Área do Cliente e e-mails não usam Tailwind.
#   - cada tela em Vite só quando a pasta dela em frontend/, o que ela importa ou o vite.*.config dela mudar.
#   - CSS e JS soltos em static/ (ex.: crm_v3_comunicacao.css) só recompilam o Tailwind, nunca as telas Vite.
# package.json, package-lock.json, postcss.config.js ou os scripts de build mudaram: compila tudo.
# Sem revisão anterior, com FORCE_FRONTEND_BUILD=1 ou com uma saída faltando: compila o que falta (ou tudo).
# Roda antes da parada quando o requirements.txt muda (ver passo 2); no passo 4 só repete se faltou.
FRONTEND_DS="frontend/cadu-design-system frontend/conversations-v2 aicentralv2/static/css/cadu-brand-lockup.css tailwind.conversations.config.js"
FRONTEND_STUDIO_UI="frontend/cadu-studio-ui $FRONTEND_DS"

# alvo|saída que precisa existir|caminhos que disparam o build (separados por espaço)
FRONTEND_ALVOS="
reports|aicentralv2/static/cadu_connect/react|frontend/reports-v1 $FRONTEND_DS vite.reports.config.mjs vite.reports-live.config.mjs vite.forecast.config.mjs
conversations|aicentralv2/static/cadu_workspace/conversations/react|$FRONTEND_DS vite.conversations.config.mjs
planner|aicentralv2/static/cadu_planner/react|frontend/planner $FRONTEND_DS vite.planner.config.mjs
auth|aicentralv2/static/cadu_auth|$FRONTEND_DS vite.auth.config.mjs
editor|aicentralv2/static/cadu_studio/editor/react|frontend/cadu-studio-editor $FRONTEND_STUDIO_UI vite.studio-editor.config.mjs
audio|aicentralv2/static/cadu_studio/audio/react|frontend/cadu-studio-audio $FRONTEND_STUDIO_UI vite.studio-audio.config.mjs
studio-ui|aicentralv2/static/cadu_studio/ui|$FRONTEND_STUDIO_UI vite.studio-ui.config.mjs
lab|aicentralv2/static/cadu_studio/lab/react|frontend/cadu-studio-lab $FRONTEND_STUDIO_UI vite.studio-lab.config.mjs
studio-home|aicentralv2/static/cadu_studio/home/react|frontend/cadu-studio-home $FRONTEND_STUDIO_UI vite.studio-home.config.mjs
video|aicentralv2/static/cadu_studio/video_editor|frontend/cadu-studio-video
ao-vivo|aicentralv2/static/cadu_connect/ao_vivo|frontend/supertag-ao-vivo
"

frontend_mudou() {
    # $1 = revisão do último build; demais = caminhos/pathspecs
    local ultima="$1"
    shift
    ! git diff --quiet "$ultima" "$(git rev-parse HEAD)" -- "$@"
}

# Imprime os alvos a compilar ("all", uma lista ou nada).
frontend_alvos() {
    local estado="$1" ultima alvos="" linha nome saida caminhos
    if [ "${FORCE_FRONTEND_BUILD:-0}" = "1" ] || [ ! -s "$estado" ]; then
        echo "all"; return
    fi
    ultima="$(head -n 1 "$estado")"
    if ! git cat-file -e "${ultima}^{commit}" 2>/dev/null; then
        echo "all"; return
    fi
    if frontend_mudou "$ultima" package.json package-lock.json postcss.config.js build_frontend.sh build_frontend_fast.sh; then
        echo "all"; return
    fi
    if frontend_mudou "$ultima" aicentralv2/templates aicentralv2/static \
           tailwind.config.js tailwind.artifact.config.js tailwind.studio.config.js \
           ':(exclude)aicentralv2/templates/area_cliente' ':(exclude)aicentralv2/static/css/area_cliente*.css' \
           ':(exclude)aicentralv2/templates/emails' \
       || [ ! -f "aicentralv2/static/css/tailwind/output.css" ]; then
        alvos="css"
    fi
    while IFS='|' read -r nome saida caminhos; do
        [ -n "$nome" ] || continue
        # shellcheck disable=SC2086  # caminhos é uma lista separada por espaço de propósito
        if [ ! -d "$saida" ] || frontend_mudou "$ultima" $caminhos; then
            alvos="$alvos $nome"
        fi
    done <<< "$FRONTEND_ALVOS"
    echo "$alvos" | xargs
}

frontend_build_step() {
    FRONTEND_STATE_FILE="${FRONTEND_STATE_FILE:-logs/.last-frontend-build-revision}"
    if [ "${SKIP_FRONTEND_BUILD:-0}" = "1" ] && [ -f "aicentralv2/static/css/tailwind/output.css" ]; then
        # Saída de emergência: publica Python e templates sem recompilar Tailwind/Vite.
        # A revisão não é gravada, então o próximo deploy normal ainda compila.
        echo "  > SKIP_FRONTEND_BUILD=1: build do frontend pulado; os artefatos atuais continuam."
        return 0
    fi
    FRONTEND_TARGETS="$(frontend_alvos "$FRONTEND_STATE_FILE")"
    if [ -z "$FRONTEND_TARGETS" ]; then
        echo "  > Frontend sem alteracoes (ou ja compilado nesta revisao); pulando build."
        record_state "$FRONTEND_STATE_FILE"
        return 0
    fi
    if [ -x "./build_frontend_fast.sh" ]; then
        FRONTEND_BUILD_SCRIPT="./build_frontend_fast.sh"
    elif [ -x "./build_frontend.sh" ]; then
        FRONTEND_BUILD_SCRIPT="./build_frontend.sh"
        FRONTEND_TARGETS="all"  # o script completo não sabe compilar só uma parte
    else
        echo "  > ERRO: build frontend indisponivel — output.css nao sera gerado"
        exit 1
    fi
    # A saída completa (Tailwind, Vite, npm) vai só para o log; na tela fica um
    # ponto a cada 2 s, para o deploy não parecer travado.
    echo "  > Compilando com $FRONTEND_BUILD_SCRIPT: $FRONTEND_TARGETS"
    FRONTEND_STARTED=$SECONDS
    FRONTEND_TARGETS="$FRONTEND_TARGETS" bash "$FRONTEND_BUILD_SCRIPT" >> "$DEPLOY_LOG" 2>&1 &
    FRONTEND_PID=$!
    while kill -0 "$FRONTEND_PID" 2>/dev/null; do
        printf '.'
        sleep 2
    done
    echo ""
    if ! wait "$FRONTEND_PID"; then
        echo "  > ERRO no build do frontend — últimas linhas do log:"
        tail -n 40 "$DEPLOY_LOG" 2>/dev/null || true
        # O site segue no ar com o que está em static/: sem isto ficaria com os compilados antigos do Git.
        devolver_compilados_do_servidor
        exit 1
    fi
    echo "  > Build concluído em $((SECONDS - FRONTEND_STARTED))s"
    record_state "$FRONTEND_STATE_FILE"
    echo "  > OK (frontend compilado para $(git rev-parse HEAD))"
}

# 1. Atualizar codigo
echo ""
echo "[1/9] Atualizando codigo..."
# Compatibilidade de transição: a primeira atualização após o commit que
# remove node_modules do Git precisa descartar alterações antigas para que a
# remoção dos arquivos rastreados não bloqueie o pull. Depois do primeiro
# pull bem-sucedido, git ls-files não encontra mais esse diretório.
if git ls-files --error-unmatch node_modules >/dev/null 2>&1; then
    if git status --porcelain -- node_modules 2>/dev/null | grep -q .; then
        echo "  > Limpando node_modules ainda rastreado no checkout antigo..."
        git checkout -- node_modules 2>/dev/null || \
            git restore -- node_modules 2>/dev/null || true
    fi
fi

# Artefatos gerados no servidor podem ficar diferentes do commit e bloquear o
# pull. Guardamos uma cópia para auditoria e restauramos a versão do Git; os
# builds abaixo recriam os artefatos a partir do código atualizado.
restore_generated_file() {
    local generated_file="$1"
    local backup_dir="logs/deploy-backups"
    local backup_name
    local backup_file

    if git diff --quiet -- "$generated_file"; then
        return 0
    fi

    mkdir -p "$backup_dir"
    backup_name="${generated_file//\//__}"
    backup_file="$backup_dir/${backup_name}.$(date +%Y%m%d-%H%M%S)"
    if [ -f "$generated_file" ]; then
        cp "$generated_file" "$backup_file"
    else
        git diff -- "$generated_file" > "$backup_file.patch"
        backup_file="$backup_file.patch"
    fi
    echo "  > Artefato gerado salvo em $backup_file; restaurando versao do Git..."
    git restore --source=HEAD --worktree -- "$generated_file" 2>/dev/null || \
        git checkout -- "$generated_file"
    # Guardado para devolver depois do build se nada o recompilar (ver devolver_compilados_do_servidor).
    case "$backup_file" in *.patch) ;; *) COMPILADOS_DO_SERVIDOR+=("$generated_file|$backup_file") ;; esac
}

# O build só recompila o que mudou. Um compilado restaurado para a versão do Git que o pull não trocou e que o
# build não reescreveu voltaria ao ar mais velho que o da véspera (o Git pode guardar um bundle antigo). Nesse caso
# devolvemos a cópia que o próprio servidor tinha compilado.
devolver_compilados_do_servidor() {
    local item arquivo copia
    for item in ${COMPILADOS_DO_SERVIDOR[@]+"${COMPILADOS_DO_SERVIDOR[@]}"}; do
        arquivo="${item%%|*}"
        copia="${item#*|}"
        [ -f "$copia" ] || continue
        # O pull trouxe uma versão nova do arquivo: vale a do commit.
        git diff --quiet "$HEAD_ANTES_PULL" HEAD -- "$arquivo" || continue
        # O build deste deploy reescreveu o arquivo: vale o novo.
        if [ -f "$arquivo" ] && [ "$arquivo" -nt "$MARCA_BUILD" ]; then
            continue
        fi
        mkdir -p "$(dirname "$arquivo")"
        cp "$copia" "$arquivo"
        echo "  > Mantido o compilado do servidor (nada o recompilou): $arquivo"
    done
}

# Gerados por build. Os versionados que o .gitignore também cobre vêm do Git (um bundle novo ignorado não exige editar este
# script). Os versionados e NÃO ignorados (compilados que o repositório guarda) ficam nestes caminhos: tudo que os builds do
# deploy escrevem (outDir dos vite.*.config.mjs e saídas -o do Tailwind). Se o servidor compilou uma versão diferente da
# que o commit novo traz, o pull aborta com "local changes would be overwritten"; por isso qualquer arquivo versionado e
# alterado nestes caminhos é guardado em logs/deploy-backups e restaurado antes do pull. O build abaixo o recria.
COMPILADOS_DO_SERVIDOR=()
HEAD_ANTES_PULL="$(git rev-parse HEAD)"
BUILD_OUTPUT_PATHS=(
    "aicentralv2/static/cadu_auth"
    "aicentralv2/static/cadu_connect/react"
    "aicentralv2/static/cadu_connect/forecast"
    "aicentralv2/static/cadu_planner/react"
    "aicentralv2/static/cadu_workspace/conversations/react"
    "aicentralv2/static/cadu_workspace/untitled"
    "aicentralv2/static/cadu_studio/ui"
    "aicentralv2/static/cadu_studio/lab/react"
    "aicentralv2/static/cadu_studio/audio/react"
    "aicentralv2/static/cadu_studio/home/react"
    "aicentralv2/static/cadu_studio/editor/react"
    "aicentralv2/static/cadu_studio/mesa/react"
    "aicentralv2/static/leads_v3"
    "aicentralv2/static/css/tailwind"
    "aicentralv2/static/css/video-studio.css"
)
while IFS= read -r generated_file; do
    restore_generated_file "$generated_file"
done < <({ git ls-files -ci --exclude-standard -- aicentralv2/static; git ls-files -m -- "${BUILD_OUTPUT_PATHS[@]}"; } | sort -u)
git pull origin main >> "$DEPLOY_LOG" 2>&1
# Renormalizar line endings apos pull
git checkout -- . 2>/dev/null || true
# Arquivos escritos pelo build a partir daqui ficam mais novos que esta marca.
MARCA_BUILD="logs/.marca-inicio-build"
mkdir -p logs
sleep 1
touch "$MARCA_BUILD"
echo "  > OK"
step_done "git pull e artefatos gerados"

# Ordem: código → dependências → schema → build → instaladores (site no ar) → parada curta → início → restart dos workers.
# O schema vem antes do build: um worker do gunicorn reciclado durante o build já
# carrega o código novo e encontra as colunas novas, e o serviço só cai no fim.
# 2. Atualizar dependencias
echo ""
echo "[2/9] Atualizando dependencias..."
# gunicorn e os instaladores usam venv/; o ambiente real pode ser venv, venv_new ou .venv.
# O repositório deixou de versionar o symlink venv -> .venv; recriamos quando só .venv existir.
resolve_venv_pip() {
    local candidate
    for candidate in venv venv_new .venv; do
        if [ -x "$candidate/bin/python" ]; then
            if [ "$candidate" != "venv" ] && [ ! -x venv/bin/python ]; then
                echo "  > Recriando symlink venv -> $candidate..."
                ln -snf "$candidate" venv
            fi
            VENV_PIP="venv/bin/pip"
            return 0
        fi
    done
    echo "  > Nenhum ambiente virtual encontrado; criando venv/..."
    python3 -m venv venv
    VENV_PIP="venv/bin/pip"
}
resolve_venv_pip
VENV_PYTHON="$(dirname "$VENV_PIP")/python"
[ ! -x "$VENV_PYTHON" ] && {
    echo "  > ERRO: Python do ambiente virtual não encontrado em $VENV_PYTHON"
    exit 1
}

# Pastas ~pacote em site-packages = uninstall do pip interrompido (ex.: ~vidia-cusparselt-cu13)
cleanup_pip_orphans() {
    local venv_pip="$1"
    local venv_dir sp orphan removed=0
    venv_dir="$(dirname "$(dirname "$venv_pip")")"

    for sp in "$venv_dir"/lib/python*/site-packages; do
        [ -d "$sp" ] || continue
        for orphan in "$sp"/~*; do
            [ -e "$orphan" ] || continue
            echo "  > Removendo distribuicao pip invalida: $(basename "$orphan")"
            rm -rf "$orphan"
            removed=$((removed + 1))
        done
    done

    if [ "$removed" -gt 0 ]; then
        echo "  > $removed pasta(s) orfa(s) do pip removida(s)"
    fi
}

# Sem --upgrade o pip só instala o que falta ou está na versão errada. O --upgrade antigo reavaliava todo pacote sem
# versão fixa (torch, numpy...) a cada mudança no arquivo e baixava gigabytes com o site parado. Use PIP_UPGRADE=1 para
# atualizar de propósito.
PIP_UPGRADE_FLAG=""
if [ "${PIP_UPGRADE:-0}" = "1" ]; then
    PIP_UPGRADE_FLAG="--upgrade"
fi

# Simula a instalação sem alterar nada: o serviço só precisa parar se algum pacote vai mesmo ser trocado. Se a simulação
# falhar (pip antigo, conflito, rede), assume que há o que instalar e segue o caminho completo.
pip_has_pending_changes() {
    local plan
    if ! plan="$("$VENV_PIP" install -r requirements.txt --dry-run --disable-pip-version-check $PIP_UPGRADE_FLAG 2>&1)"; then
        printf '%s\n' "$plan" >> "$DEPLOY_LOG"
        echo "  > A simulacao do pip falhou; seguindo o caminho completo."
        return 0
    fi
    printf '%s\n' "$plan" >> "$DEPLOY_LOG"
    grep -q '^Would install' <<< "$plan"
}

cleanup_pip_orphans "$VENV_PIP"
VENV_NAME="$(basename "$(dirname "$VENV_PIP")")"
REQUIREMENTS_STATE_FILE="${REQUIREMENTS_STATE_FILE:-logs/.requirements-${VENV_NAME}.sha256}"
if command -v sha256sum >/dev/null 2>&1; then
    REQUIREMENTS_HASH="$(sha256sum requirements.txt | awk '{print $1}')"
else
    REQUIREMENTS_HASH="$(shasum -a 256 requirements.txt | awk '{print $1}')"
fi
REQUIREMENTS_CHANGED=0
if [ ! -f "$REQUIREMENTS_STATE_FILE" ] || [ "$(cat "$REQUIREMENTS_STATE_FILE")" != "$REQUIREMENTS_HASH" ]; then
    REQUIREMENTS_CHANGED=1
fi
if [ "$REQUIREMENTS_CHANGED" = "1" ] && pip_has_pending_changes; then
    echo "  > requirements.txt mudou e ha pacotes a instalar; atualizando ambiente Python..."
    # Compila o frontend com o site ainda no ar: a parada só cobre pip e migrações.
    echo "  > Compilando o frontend antes de parar o servico..."
    frontend_build_step
    # Bibliotecas não podem ser trocadas sob workers em execução.
    stop_service_for_deploy
    "$VENV_PIP" install --upgrade pip --quiet 2>&1
    cleanup_pip_orphans "$VENV_PIP"
    "$VENV_PIP" install -r requirements.txt $PIP_UPGRADE_FLAG --quiet 2>&1
    cleanup_pip_orphans "$VENV_PIP"
    printf '%s\n' "$REQUIREMENTS_HASH" > "$REQUIREMENTS_STATE_FILE"
elif [ "$REQUIREMENTS_CHANGED" = "1" ]; then
    echo "  > requirements.txt mudou, mas nenhum pacote precisa ser instalado; o servico nao para."
    printf '%s\n' "$REQUIREMENTS_HASH" > "$REQUIREMENTS_STATE_FILE"
else
    echo "  > requirements.txt sem alteracoes; pulando instalacao Python."
fi
echo "  > OK"
step_done "dependencias Python (inclui o build antecipado do frontend, se houve)"

# 3. Atualizar schema e dados idempotentes
echo ""
echo "[3/9] Atualizando schemas e dados..."
MIGRATION_STATE_FILE="${MIGRATION_STATE_FILE:-logs/.last-migrations-revision}"
if should_run "$MIGRATION_STATE_FILE" "${FORCE_MIGRATIONS:-0}" \
       migrations deploy.sh scripts/seed_creative_formats.py \
       scripts/seed_creative_viewer_profiles.py scripts/import_centralcomm_interactives.py; then
    echo "  > Migrações em andamento (detalhes em $DEPLOY_LOG)..."
    # A lista e a ordem dos passos ficam em migrations/ORDER.txt.
    if ! "$VENV_PYTHON" migrations/run_deploy_migrations.py >> "$DEPLOY_LOG" 2>&1; then
        echo ""
        echo "  > ERRO no bloco de migrações — últimas linhas do log:"
        tail -n 40 "$DEPLOY_LOG" 2>/dev/null || true
        if [ "$SERVICE_STOPPED" = "1" ]; then
            echo "  > Tentando subir $APP_SERVICE após falha..."
            sudo systemctl start "$APP_SERVICE" 2>/dev/null || true
            SERVICE_STOPPED=0
        fi
        exit 1
    fi
    record_state "$MIGRATION_STATE_FILE"
    echo "  > OK (migrações executadas para $(git rev-parse HEAD))"
else
    echo "  > Nenhuma migração alterada desde a última execução; pulando bloco de migrações."
fi
step_done "migracoes"

# 4. Build frontend (artefatos gerados somente quando a camada visual mudou)
echo ""
echo "[4/9] Build frontend (Tailwind)..."
frontend_build_step
devolver_compilados_do_servidor
step_done "build do frontend"

# Tudo daqui até a parada roda com o site no ar: diretórios, nginx, catálogo de
# interativos, instaladores de workers e Chromium do editor de vídeo não dependem do
# serviço parado. Antes, isso tudo acontecia com o site fora do ar.

# Diretorios e dependencias do sistema
mkdir -p aicentralv2/static/uploads/audiencias aicentralv2/static/uploads/cotacoes \
    aicentralv2/static/media/whatsapp/outbound logs
chmod 755 aicentralv2/static/uploads/audiencias aicentralv2/static/uploads/cotacoes \
    aicentralv2/static/media/whatsapp aicentralv2/static/media/whatsapp/outbound logs

if ! command -v ffmpeg >/dev/null 2>&1; then
    echo ""
    echo "  > ffmpeg nao encontrado — instalando (necessario para audio WhatsApp)..."
    sudo apt-get update -qq && sudo apt-get install -y ffmpeg >/dev/null 2>&1 || \
        echo "  > AVISO: instale ffmpeg manualmente (sudo apt install ffmpeg)"
fi

# 5. Limpar cache Python
echo ""
echo "[5/9] Limpando cache..."
if [ "${CLEAN_PYTHON_CACHE:-0}" = "1" ]; then
    find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
    find . -type f -name "*.pyc" -delete 2>/dev/null || true
else
    echo "  > Cache preservado (use CLEAN_PYTHON_CACHE=1 para limpar manualmente)."
fi
echo "  > OK"

# 6. Recarregar systemd (o unit principal e gerenciado no servidor)
echo ""
echo "[6/9] Recarregando systemd..."
sudo systemctl daemon-reload
echo "  > OK"

# 7. Nginx — limite de upload (413)
echo ""
echo "[7/9] Configurando nginx (client_max_body_size 256M)..."
bash deploy/configure_nginx_upload.sh >> "$DEPLOY_LOG" 2>&1
echo "  > OK"
step_done "nginx e systemd"

# O catálogo pode ser montado fora do Git em qualquer momento: a importação roda quando
# o conteúdo da pasta (nomes, tamanhos, datas) ou o importador mudam, e não a cada deploy.
INTERACTIVES_SOURCE="${CENTRALCOMM_INTERACTIVES_SOURCE:-/var/www/aicentralv2/data/html-slides-pt}"
INTERACTIVES_STATE_FILE="${INTERACTIVES_STATE_FILE:-logs/.last-interactives-fingerprint}"
if [ -f "$INTERACTIVES_SOURCE/creative-format-overview.html" ]; then
    # "|| true": falha ao calcular a impressão digital só força a importação, nunca derruba o deploy (set -e + pipefail).
    INTERACTIVES_FINGERPRINT="$( { find "$INTERACTIVES_SOURCE" -type f -printf '%P %s %T@\n' 2>/dev/null | sort || true; \
        git rev-parse HEAD:scripts/import_centralcomm_interactives.py 2>/dev/null || true; } | md5sum | cut -d' ' -f1)" || INTERACTIVES_FINGERPRINT=""
    [ -n "$INTERACTIVES_FINGERPRINT" ] || INTERACTIVES_FINGERPRINT="sem-impressao-$(date +%s)"
    if [ "${FORCE_INTERACTIVES:-0}" = "1" ] || [ "$(cat "$INTERACTIVES_STATE_FILE" 2>/dev/null)" != "$INTERACTIVES_FINGERPRINT" ]; then
        echo "  > Importando catálogo de interativos..."
        "$VENV_PYTHON" scripts/import_centralcomm_interactives.py --source "$INTERACTIVES_SOURCE" >> "$DEPLOY_LOG" 2>&1
        printf '%s\n' "$INTERACTIVES_FINGERPRINT" > "$INTERACTIVES_STATE_FILE"
    else
        echo "  > Catálogo de interativos sem alteracoes; importacao pulada."
    fi
else
    echo "Catálogo CentralComm ausente; importação de interativos ignorada: $INTERACTIVES_SOURCE" >> "$DEPLOY_LOG"
fi
step_done "catalogo de interativos"

# Workers: instaladores só rodam quando deploy/ ou as dependências de mídia
# mudaram. O worker de mídia executa código da aplicação, então é reiniciado
# em todo deploy para não ficar com a versão anterior (mais abaixo, com o serviço no ar).
WORKERS_STATE_FILE="${WORKERS_STATE_FILE:-logs/.last-workers-revision}"
if should_run "$WORKERS_STATE_FILE" "${FORCE_WORKERS:-0}" deploy requirements.txt requirements-media.txt; then
    MEDIA_PYTHON="$(pwd)/$VENV_PYTHON" bash deploy/install_media_worker.sh >> "$DEPLOY_LOG" 2>&1
    ONBOARDING_PYTHON="$(pwd)/$VENV_PYTHON" bash deploy/install_onboarding_followup_timer.sh >> "$DEPLOY_LOG" 2>&1
    LINK_ICON_PYTHON="$(pwd)/$VENV_PYTHON" bash deploy/install_link_icon_worker.sh >> "$DEPLOY_LOG" 2>&1
    # These consumers depend on the migrations above. Keep their installation in
    # the normal Git deploy so new queue entries cannot accumulate unnoticed.
    RESOURCE_REGISTRY_PYTHON="$(pwd)/$VENV_PYTHON" bash deploy/install_resource_registry_worker.sh >> "$DEPLOY_LOG" 2>&1
    CONVERSATION_MEMORY_PYTHON="$(pwd)/$VENV_PYTHON" bash deploy/install_conversation_memory_worker.sh >> "$DEPLOY_LOG" 2>&1
    # Verificação diária de ads.txt dos portais do Planner (depende da migração add_cadu_planner_portal_programmatic).
    PLANNER_MONITOR_PYTHON="$(pwd)/$VENV_PYTHON" bash deploy/install_planner_portal_ads_timer.sh >> "$DEPLOY_LOG" 2>&1
    # Radares ativos do Planner: o comando só age com CADU_RADAR_ENABLED e a migração add_cadu_radar_v2 aplicada.
    RADAR_WATCH_PYTHON="$(pwd)/$VENV_PYTHON" bash deploy/install_radar_watch_timer.sh >> "$DEPLOY_LOG" 2>&1
    BRAND_AUDIT_PYTHON="$(pwd)/$VENV_PYTHON" bash deploy/install_brand_audit_worker.sh >> "$DEPLOY_LOG" 2>&1
    record_state "$WORKERS_STATE_FILE"
else
    echo "  > Workers sem alteracoes; instaladores pulados."
fi
# Chromium do render do editor de vídeo: só quando o Playwright mudou (package.json /
# package-lock.json) ou o navegador ainda não existe. Antes rodava npx em todo deploy.
# Bibliotecas do sistema (--with-deps) só na primeira instalação. Falha não interrompe o deploy.
PLAYWRIGHT_STATE_FILE="${PLAYWRIGHT_STATE_FILE:-logs/.last-playwright-revision}"
if command -v node >/dev/null 2>&1 && [ -d node_modules/playwright ]; then
    VIDEO_BROWSERS="$(pwd)/instance/ms-playwright"
    mkdir -p "$VIDEO_BROWSERS"
    VIDEO_BROWSER_DEPS=""
    ls -d "$VIDEO_BROWSERS"/chromium_headless_shell-* >/dev/null 2>&1 || VIDEO_BROWSER_DEPS="--with-deps"
    if [ -z "$VIDEO_BROWSER_DEPS" ] && ! should_run "$PLAYWRIGHT_STATE_FILE" "${FORCE_PLAYWRIGHT:-0}" package.json package-lock.json; then
        echo "  > Chromium do editor de vídeo já instalado; Playwright sem alteracoes."
    elif PLAYWRIGHT_BROWSERS_PATH="$VIDEO_BROWSERS" npx playwright install $VIDEO_BROWSER_DEPS chromium >> "$DEPLOY_LOG" 2>&1; then
        VIDEO_SERVICE_USER="$(systemctl show aicentralv2 --property=User --value 2>/dev/null)"
        [ -n "$VIDEO_SERVICE_USER" ] && chown -R "$VIDEO_SERVICE_USER" "$VIDEO_BROWSERS" 2>/dev/null || true
        record_state "$PLAYWRIGHT_STATE_FILE"
        echo "  > Chromium do editor de vídeo pronto em instance/ms-playwright."
    else
        echo "  > Aviso: Chromium do editor de vídeo não instalado (detalhes em $DEPLOY_LOG)."
    fi
else
    echo "  > Aviso: node ou playwright ausentes; render do editor de vídeo indisponível."
fi
step_done "workers e Chromium (site no ar)"

stop_service_for_deploy
step_done "parada do servico"

# 8. Iniciar servico
echo ""
echo "[8/9] Iniciando servico..."
sudo systemctl start "$APP_SERVICE"
# Espera ativa: segue assim que o gunicorn responde na porta (até START_WAIT segundos),
# em vez de esperas fixas. O health check abaixo reaproveita a resposta.
START_WAIT="${START_WAIT:-60}"
HTTP_CODE="000"
for _ in $(seq 1 "$START_WAIT"); do
    HTTP_CODE=$(curl -s -m 2 -o /dev/null -w "%{http_code}" http://127.0.0.1:8001/ 2>/dev/null) || HTTP_CODE="000"
    [ "$HTTP_CODE" != "000" ] && break
    sudo systemctl is-active --quiet "$APP_SERVICE" || [ "$(sudo systemctl show "$APP_SERVICE" --property=ActiveState --value 2>/dev/null)" = "activating" ] || break
    sleep 1
done

if sudo systemctl is-active --quiet "$APP_SERVICE"; then
    SERVICE_STOPPED=0
    trap - ERR
    echo "  > Servico ativo! (fora do ar por $((SECONDS - SERVICE_STOPPED_AT))s)"
else
    echo "  > ERRO ao iniciar servico"
    echo ""
    echo "=== Ultimas linhas de logs/error.log ==="
    tail -n 60 logs/error.log 2>/dev/null || echo "  (sem error.log)"
    echo ""
    echo "=== Teste manual de import ==="
    "$VENV_PYTHON" -c "from run import app; print('import OK')" 2>&1 || true
    echo ""
    sudo journalctl -u "$APP_SERVICE" -n 30 --no-pager 2>&1 | cat
    exit 1
fi

step_done "iniciar o servico"

# Workers de longa duração carregam o código da aplicação uma vez só: sem restart
# ficam na versão anterior (os instaladores usam enable --now, que não reinicia o que
# já roda). Os timers não entram aqui: cada disparo já sobe o código novo.
# Todos com --no-block: o deploy não espera job em andamento (a auditoria tem até
# 15 min de TimeoutStopSec, e o de mídia pode estar renderizando); o systemd sobe
# o código novo assim que o job atual acabar. O de mídia sempre reinicia; nos demais,
# try-restart só age em unidade ativa e ignora o que não está instalado.
sudo systemctl restart --no-block cadu-media-worker >> "$DEPLOY_LOG" 2>&1 || \
    echo "  > AVISO: nao foi possivel reiniciar cadu-media-worker (veja $DEPLOY_LOG)"
LONG_RUNNING_WORKERS=(
    cadu-brand-audit-worker
    cadu-conversation-memory-worker
    cadu-resource-registry-worker
    cadu-reports-flow-monitor
    cadu-link-icon-worker@1
    cadu-link-icon-worker@2
)
echo "  > Reiniciando workers de longa duracao..."
for worker in "${LONG_RUNNING_WORKERS[@]}"; do
    sudo systemctl try-restart --no-block "$worker" >> "$DEPLOY_LOG" 2>&1 || \
        echo "  > AVISO: nao foi possivel reiniciar $worker (veja $DEPLOY_LOG)"
done
step_done "reinicio dos workers"

# Validação das APIs da Modelagem de Criativos: sobe a aplicação inteira de novo e
# consulta o banco, então só roda quando algo que essas APIs usam mudou (rotas e
# módulos de criativos, migrações, dependências, o próprio script). FORCE_VERIFY=1 força.
VERIFY_STATE_FILE="${VERIFY_STATE_FILE:-logs/.last-verify-revision}"
if should_run "$VERIFY_STATE_FILE" "${FORCE_VERIFY:-0}" \
       'aicentralv2/creative_modeling*' \
       migrations requirements.txt run.py scripts/verify_creative_viewer_apis.py; then
echo "  > Validando APIs de formatos e visualizadores..."
# Esta validação sobe a aplicação inteira e consulta o banco: sem limite, uma espera por trava deixaria o deploy preso
# para sempre depois de o serviço já estar no ar. Com limite, o deploy falha com uma mensagem que aponta o passo.
VERIFY_TIMEOUT="${VERIFY_TIMEOUT:-180}"
VERIFY_COMMAND=("$VENV_PYTHON" scripts/verify_creative_viewer_apis.py)
if command -v timeout >/dev/null 2>&1; then
    VERIFY_COMMAND=(timeout "$VERIFY_TIMEOUT" "${VERIFY_COMMAND[@]}")
fi
VERIFY_STATUS=0
"${VERIFY_COMMAND[@]}" >> "$DEPLOY_LOG" 2>&1 || VERIFY_STATUS=$?
if [ "$VERIFY_STATUS" = "124" ]; then
    echo "  > ERRO: a validacao das APIs passou de ${VERIFY_TIMEOUT}s e foi interrompida (consulta presa?). Detalhes: $DEPLOY_LOG"
fi
if [ "$VERIFY_STATUS" != "0" ]; then
    print_timings
    exit "$VERIFY_STATUS"
fi
step_done "validacao das APIs"
record_state "$VERIFY_STATE_FILE"
else
    echo "  > APIs de criativos sem alteracoes; validacao pulada (FORCE_VERIFY=1 para rodar)."
    step_done "validacao das APIs (pulada)"
fi

# 9. Health check (a resposta veio da espera ativa do passo 8)
echo ""
echo "[9/9] Health check..."
if [ "$HTTP_CODE" = "000" ]; then
    echo "  > Servidor nao respondeu (pode precisar de login)"
elif [ "$HTTP_CODE" -lt "400" ] || [ "$HTTP_CODE" = "401" ] || [ "$HTTP_CODE" = "302" ]; then
    echo "  > OK (HTTP $HTTP_CODE)"
else
    echo "  > Retornou HTTP $HTTP_CODE"
fi

step_done "health check"
print_timings

echo ""
echo "========================================"
echo "  Deploy concluido com sucesso!"
echo "========================================"
echo ""

# Restaurar terminal
stty sane 2>/dev/null || true
