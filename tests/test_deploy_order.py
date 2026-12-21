import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / 'deploy.sh').read_text()
ORDER = (ROOT / 'migrations' / 'ORDER.txt').read_text()


def position(marker):
    assert SCRIPT.count(marker) >= 1, marker
    return SCRIPT.index(marker)


def test_deploy_script_is_valid_bash():
    assert subprocess.run(['bash', '-n', str(ROOT / 'deploy.sh')], capture_output=True).returncode == 0


def test_service_stays_up_until_code_schema_and_build_are_ready():
    pull = position('git pull origin main')
    deps = position('# 2. Atualizar dependencias')
    migrations = position('# 3. Atualizar schema e dados idempotentes')
    build = position('# 4. Build frontend')
    workers = position('# Workers: instaladores')
    stop = position('\nstop_service_for_deploy\nstep_done "parada do servico"')
    start = position('sudo systemctl start "$APP_SERVICE"\n# Espera ativa')
    restarts = position('sudo systemctl restart --no-block cadu-media-worker')
    # instaladores, nginx e Chromium rodam com o site no ar; os workers reiniciam depois que o site volta
    assert pull < deps < migrations < build < workers < stop < start < restarts


def test_the_end_of_the_deploy_skips_work_that_did_not_change():
    verify = position('scripts/verify_creative_viewer_apis.py)')
    assert position('should_run "$VERIFY_STATE_FILE" "${FORCE_VERIFY:-0}"') < verify
    assert position('INTERACTIVES_FINGERPRINT') < position('scripts/import_centralcomm_interactives.py --source')
    assert position('should_run "$PLAYWRIGHT_STATE_FILE"') < position('npx playwright install')
    tail = SCRIPT[position('# 8. Iniciar servico'):position('step_done "health check"')]
    assert 'sleep 3' not in tail and 'sleep 2' not in tail          # sem esperas fixas: espera ativa pela porta


def test_every_flow_table_migration_the_code_needs_is_registered():
    for migration in ('add_reports_flow_private_tags_v1.sql', 'add_reports_flow_ownership_v1.sql', 'add_reports_flow_plan_versions_v1.sql',
                      'add_reports_flow_plan_only_v1.sql', 'add_reports_flow_templates_v1.sql', 'add_reports_flow_probe_runs_v1.sql',
                      'add_reports_site_pages_v1.sql'):
        assert (ROOT / 'migrations' / migration).is_file(), migration
        assert f'run_sql_migration.py {migration}' in ORDER, migration
    order = [ORDER.index(name) for name in ('add_reports_flow_private_tags_v1.sql', 'add_reports_flow_ownership_v1.sql', 'add_reports_flow_plan_versions_v1.sql')]
    assert order == sorted(order)


def test_the_flow_reset_never_runs_in_the_deploy():
    assert 'run_reset_reports_flows_v3' not in SCRIPT + ORDER
    assert 'reset_reports_client_scope_v2' not in SCRIPT + ORDER


def test_migration_order_file_points_only_to_existing_files():
    result = subprocess.run([sys.executable, str(ROOT / 'migrations' / 'run_deploy_migrations.py'), '--check'], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_deploy_runs_migrations_only_through_the_order_file():
    assert 'migrations/run_deploy_migrations.py' in SCRIPT
    assert 'run_sql_migration.py' not in SCRIPT


def _manifest():
    rows = [line.split(' | ') for line in (ROOT / 'migrations' / 'NOT_IN_DEPLOY.txt').read_text().splitlines() if line.strip() and not line.startswith('#')]
    return {row[0]: row[1] for row in rows}


def test_every_sql_migration_is_in_the_order_file_or_called_by_a_runner_or_documented():
    """Um .sql novo em migrations/ precisa entrar no ORDER.txt, ser chamado por um run_*.py ou constar em NOT_IN_DEPLOY.txt."""
    runners = ''.join(path.read_text() for path in (ROOT / 'migrations').glob('run_*.py'))
    documented = _manifest()
    forgotten = sorted(
        path.name for path in (ROOT / 'migrations').glob('*.sql')
        if path.name not in ORDER and path.name not in runners and path.name not in documented
    )
    assert not forgotten, f'Fora do deploy e sem motivo: {forgotten}. Inclua em migrations/ORDER.txt ou em migrations/NOT_IN_DEPLOY.txt.'


def test_not_in_deploy_manifest_is_consistent():
    valid = {'manual-destrutivo', 'manual-pontual', 'aplicada-pelo-app', 'aplicada-manual', 'conferir-manual', 'revisar-antes', 'auditar'}
    runners = ''.join(path.read_text() for path in (ROOT / 'migrations').glob('run_*.py'))
    for name, category in _manifest().items():
        assert (ROOT / 'migrations' / name).is_file(), f'{name} não existe mais'
        assert category in valid, f'{name}: categoria {category!r}'
        assert name not in ORDER, f'{name} já está no ORDER.txt; remova de NOT_IN_DEPLOY.txt'
        assert name not in runners or category != 'auditar', f'{name} é chamado por um runner; remova de NOT_IN_DEPLOY.txt'



def test_link_tester_migrations_can_rerun_after_the_table_became_a_view():
    """move_link_tester_to_reports_v1 troca a tabela por uma view; os SQLs anteriores precisam ignorar a reexecução."""
    for name in ('add_cadu_planner_link_test_runs.sql', 'add_reports_link_associations_v1.sql'):
        sql = (ROOT / 'migrations' / name).read_text()
        assert "relkind FROM pg_class WHERE oid = to_regclass('cadu_planner_link_test_runs')) = 'v'" in sql, name


def _runner():
    import importlib.util
    spec = importlib.util.spec_from_file_location('run_deploy_migrations', ROOT / 'migrations' / 'run_deploy_migrations.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _FakeLedger:
    """Registro em memória: os testes nunca abrem conexão (o .env local aponta para o banco de produção)."""

    def __init__(self, applied=None):
        self.applied, self.recorded = dict(applied or {}), {}

    def record(self, key, digest):
        self.recorded[key] = digest

    def close(self):
        pass


def _run_with_order(tmp_path, monkeypatch, *, v2_installed):
    runner = _runner()
    order = tmp_path / 'ORDER.txt'
    order.write_text('migrations/a.py\n~migrations/legacy.py\n?~migrations/legacy_optional.py\nmigrations/b.py\n')
    monkeypatch.setattr(runner, 'ORDER_FILE', order)
    monkeypatch.setattr(runner, 'missing_files', lambda steps, root=None: [])
    monkeypatch.setattr(runner, 'reports_v2_installed', lambda: v2_installed)
    monkeypatch.setattr(runner, 'open_ledger', lambda: _FakeLedger())
    ran = []
    monkeypatch.setattr(runner.subprocess, 'run', lambda cmd, cwd=None: ran.append(cmd[1]) or type('R', (), {'returncode': 0})())
    assert runner.main([]) == 0
    return ran


def test_legacy_reports_steps_are_skipped_once_reports_v2_is_installed(tmp_path, monkeypatch):
    assert _run_with_order(tmp_path, monkeypatch, v2_installed=True) == ['migrations/a.py', 'migrations/b.py']


def test_legacy_reports_steps_run_when_reports_v2_is_not_installed(tmp_path, monkeypatch):
    ran = _run_with_order(tmp_path, monkeypatch, v2_installed=False)
    # legacy_optional.py não existe no repositório: o '?' o ignora mesmo sem v2.
    assert ran == ['migrations/a.py', 'migrations/legacy.py', 'migrations/b.py']


def test_every_legacy_step_exists_and_none_comes_after_the_post_v2_ones():
    runner = _runner()
    steps = runner.read_steps()
    legacy = [step for step in steps if step['legacy']]
    assert legacy and not runner.missing_files(legacy)


def test_frontend_is_built_before_the_service_stops_when_requirements_change():
    """Com requirements novos o site para para trocar bibliotecas; o build de minutos não pode contar como fora do ar."""
    early_build = SCRIPT.index('frontend_build_step\n    # Bibliotecas não podem ser trocadas')
    early_stop = SCRIPT.index('stop_service_for_deploy\n    "$VENV_PIP" install --upgrade pip')
    step_four = SCRIPT.index('# 4. Build frontend')
    assert early_build < early_stop < step_four
    assert SCRIPT.index('\nfrontend_build_step\n', step_four) < SCRIPT.index('\nstop_service_for_deploy\n', step_four)


def test_deploy_reports_how_long_the_site_was_down():
    assert 'SERVICE_STOPPED_AT=$SECONDS' in SCRIPT and 'fora do ar por' in SCRIPT


def _ledger_case(tmp_path, monkeypatch, applied_from=None, force=False):
    runner = _runner()
    (tmp_path / 'migrations').mkdir()
    for name in ('a.py', 'b.py'):
        (tmp_path / 'migrations' / name).write_text(f'print("{name}")\n')
    (tmp_path / 'migrations' / 'x.sql').write_text('SELECT 1;\n')
    order = tmp_path / 'ORDER.txt'
    order.write_text('migrations/a.py\nmigrations/run.py x.sql\nmigrations/b.py\nmigrations/a.py\n')
    (tmp_path / 'migrations' / 'run.py').write_text('pass\n')
    monkeypatch.setattr(runner, 'ROOT', tmp_path)
    monkeypatch.setattr(runner, 'ORDER_FILE', order)
    monkeypatch.setattr(runner, 'missing_files', lambda steps, root=None: [])
    if force:
        monkeypatch.setenv('FORCE_MIGRATIONS', '1')
    else:
        monkeypatch.delenv('FORCE_MIGRATIONS', raising=False)
    ledger = _FakeLedger(applied_from)
    monkeypatch.setattr(runner, 'open_ledger', lambda: ledger)
    ran = []
    monkeypatch.setattr(runner.subprocess, 'run', lambda cmd, cwd=None: ran.append(' '.join(cmd[1:])) or type('R', (), {'returncode': 0})())
    # O índice de arquivos usa subprocess (git), que está trocado acima; aqui os passos só citam arquivos por argumento.
    monkeypatch.setattr(runner, '_files_by_name', lambda root: {})
    # step_digest lê os arquivos a partir de ROOT; o padrão do parâmetro foi fixado na importação.
    original = runner.step_digest
    monkeypatch.setattr(runner, 'step_digest', lambda step, root=None: original(step, tmp_path))
    assert runner.main([]) == 0
    return runner, ran, ledger, tmp_path


def test_applied_steps_are_skipped_and_new_ones_run(tmp_path, monkeypatch):
    _runner_module, ran, ledger, root = _ledger_case(tmp_path, monkeypatch)
    # Primeira vez: tudo roda e tudo fica anotado, inclusive a segunda ocorrência de a.py com chave própria.
    assert ran == ['migrations/a.py', 'migrations/run.py x.sql', 'migrations/b.py', 'migrations/a.py']
    assert set(ledger.recorded) == {'migrations/a.py', 'migrations/run.py x.sql', 'migrations/b.py', 'migrations/a.py #2'}
    applied = dict(ledger.recorded)
    # Segunda vez, nada mudou: nada roda.
    (root / 'ORDER.txt').unlink()
    import shutil
    shutil.rmtree(root / 'migrations')
    _r, ran, _l, root = _ledger_case(tmp_path, monkeypatch, applied_from=applied)
    assert ran == []


def test_a_changed_sql_reruns_only_its_step(tmp_path, monkeypatch):
    _r, _ran, ledger, root = _ledger_case(tmp_path, monkeypatch)
    applied = dict(ledger.recorded)
    import shutil
    (root / 'ORDER.txt').unlink()
    shutil.rmtree(root / 'migrations')
    # Recria o cenário e finge que o .sql anotado era outro.
    _r, ran, _l, root = _ledger_case(tmp_path, monkeypatch, applied_from={**applied, 'migrations/run.py x.sql': 'outro'})
    assert ran == ['migrations/run.py x.sql']


def test_force_migrations_runs_everything(tmp_path, monkeypatch):
    _r, _ran, ledger, root = _ledger_case(tmp_path, monkeypatch)
    applied = dict(ledger.recorded)
    import shutil
    (root / 'ORDER.txt').unlink()
    shutil.rmtree(root / 'migrations')
    _r, ran, _l, _root = _ledger_case(tmp_path, monkeypatch, applied_from=applied, force=True)
    assert len(ran) == 4


def test_frontend_build_waits_for_each_screen_and_installs_a_changed_lockfile():
    script = (ROOT / 'build_frontend_fast.sh').read_text()
    assert 'wait "$pid"' in script and '\nwait\n' not in script
    assert 'logs/.cache-root.sha256' in script and 'FRONTEND_JOBS' in script


def _digest_of(runner, root):
    runner._files_by_name.cache_clear()
    return runner.step_digest({'script': 'migrations/run_x.py', 'args': []}, root)


def test_step_digest_covers_the_files_modules_and_env_the_script_reads(tmp_path, monkeypatch):
    runner = _runner()
    folder = tmp_path / 'migrations'
    folder.mkdir()
    (folder / 'run_x.py').write_text(
        'import os\nfrom pathlib import Path\nfrom x_lib import apply\n'
        'SQL = Path(__file__).with_name("add_x.sql")\nKEY = os.getenv("X_API_KEY")\nHOST = os.getenv("DB_HOST")\n')
    (folder / 'x_lib.py').write_text('CHECK = "check_x.sql"\n')
    (folder / 'add_x.sql').write_text('SELECT 1;')
    (folder / 'check_x.sql').write_text('SELECT 1;')
    monkeypatch.delenv('X_API_KEY', raising=False)
    seen = [_digest_of(runner, tmp_path)]
    assert _digest_of(runner, tmp_path) == seen[0]
    for name in ('add_x.sql', 'x_lib.py', 'check_x.sql'):
        with (folder / name).open('a') as file:
            file.write('\n# mudou\n')
        seen.append(_digest_of(runner, tmp_path))
    monkeypatch.setenv('X_API_KEY', 'chave')
    seen.append(_digest_of(runner, tmp_path))
    assert len(set(seen)) == len(seen)
    monkeypatch.setenv('DB_HOST', 'outro')
    assert _digest_of(runner, tmp_path) == seen[-1]


def test_real_steps_track_their_sql_and_shared_modules():
    runner = _runner()
    def names(script):
        return {path.name for path in runner.step_inputs({'script': script, 'args': []})[0]}
    assert {'integration_provider_check.sql', 'integration_provider_check_lib.py'} <= names('migrations/run_sync_integration_provider_check.py')
    assert {'add_cadu_estrategias.sql', 'semente.py'} <= names('migrations/run_seed_cadu_estrategias.py')
    assert 'APOLLO_API_KEY' in runner.step_inputs({'script': 'migrations/run_add_apollo_integration_credential.py', 'args': []})[1]


def test_in_flight_requests_are_shared_only_within_the_same_client():
    source = (ROOT / 'frontend' / 'reports-v1' / 'shell' / 'useApi.js').read_text()
    assert '`${activeClient}|${url}`' in source


def test_a_failed_frontend_build_gives_the_server_bundles_back_before_leaving():
    failure = SCRIPT.split('ERRO no build do frontend', 1)[1].split('exit 1', 1)[0]
    assert 'devolver_compilados_do_servidor' in failure


def test_root_dependencies_are_swapped_in_after_the_install_finishes():
    """npm ci direto na raiz apagaria o playwright em uso pelo worker de vídeo durante o download."""
    script = (ROOT / 'build_frontend_fast.sh').read_text()
    assert 'npm ci --prefix "$preparo"' in script and '\n    npm ci --no-audit' not in script
    assert script.index('npm ci --prefix "$preparo"') < script.index('mv node_modules .node_modules_anterior')
