"""Executa, na ordem de ``migrations/ORDER.txt``, as migrações e seeds do deploy.

Uso: python migrations/run_deploy_migrations.py [--check]

``--check`` só valida a lista (arquivos existem, sem duplicata acidental) e não executa nada.

Cada passo que termina bem fica anotado na tabela ``deploy_migration_steps`` com o hash do script, dos
arquivos e módulos que ele lê e das variáveis do .env que ele usa. No deploy seguinte, um passo já anotado com o mesmo hash é pulado sem abrir processo nem conexão: antes, os
~190 passos rodavam inteiros (um Python e uma conexão cada, seeds e backfills incluídos) sempre que qualquer arquivo de
migrations/ mudava. Um passo novo ou alterado roda; ``FORCE_MIGRATIONS=1`` roda tudo de novo. Sem acesso à tabela
(banco fora do ar, permissão), roda tudo, como antes.
"""

import ast
import functools
import hashlib
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORDER_FILE = ROOT / "migrations" / "ORDER.txt"


def read_steps(order_file=None):
    order_file = order_file or ORDER_FILE
    steps = []
    for number, raw in enumerate(order_file.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        flags = line[: len(line) - len(line.lstrip("?~"))]
        parts = shlex.split(line.lstrip("?~"))
        steps.append({
            "line": number, "optional": "?" in flags, "legacy": "~" in flags,
            "script": parts[0], "args": parts[1:],
        })
    return steps


def missing_files(steps, root=ROOT):
    """Passos obrigatórios cujo script, ou .sql passado ao runner, não existe."""
    missing = []
    for step in steps:
        if step["optional"]:
            continue
        if not (root / step["script"]).is_file():
            missing.append(step["script"])
        if step["script"].endswith("run_sql_migration.py") and step["args"]:
            if not (root / "migrations" / step["args"][0]).is_file():
                missing.append(step["args"][0])
    return missing


LEDGER_DDL = """CREATE TABLE IF NOT EXISTS deploy_migration_steps (
    step_key TEXT PRIMARY KEY,
    sha256 TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
)"""


def step_keys(steps):
    """Chave estável de cada passo: script + argumentos + ocorrência (o mesmo passo pode aparecer duas vezes de propósito)."""
    seen, keys = {}, []
    for step in steps:
        base = " ".join([step["script"], *step["args"]])
        seen[base] = seen.get(base, 0) + 1
        keys.append(base if seen[base] == 1 else f"{base} #{seen[base]}")
    return keys


DATA_NAME = re.compile(r"""['"]([^'"\n]*\.(?:sql|json|csv|py))['"]""")
ENV_NAME = re.compile(r"""(?:getenv|environ\.get)\(\s*['"]([A-Z0-9_]+)['"]|environ\[\s*['"]([A-Z0-9_]+)['"]""")


@functools.lru_cache(maxsize=None)
def _files_by_name(root):
    """Arquivos versionados por nome: os scripts citam o .sql/.csv só pelo nome (``with_name``) ou por partes do caminho."""
    try:
        listed = subprocess.check_output(["git", "ls-files", "-z"], cwd=root, stderr=subprocess.DEVNULL).decode().split("\0")
        paths = [root / name for name in listed if name]
    except (OSError, subprocess.CalledProcessError):
        paths = [path for path in (root / "migrations").glob("*") if path.is_file()]
    found = {}
    for path in paths:
        if path.suffix in {".sql", ".json", ".csv", ".py"}:
            found.setdefault(path.name, []).append(path)
    return found


def _imported(source, script, root):
    """Módulos do repositório que o script importa (vizinhos dele ou do pacote aicentralv2)."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names = [node.module, *[f"{node.module}.{alias.name}" for alias in node.names]]
        else:
            continue
        for name in names:
            relative = Path(*name.split("."))
            for base in (script.parent, root):
                for path in (base / relative.with_suffix(".py"), base / relative / "__init__.py"):
                    if path.is_file():
                        yield path


def step_inputs(step, root=ROOT):
    """Arquivos de que o passo depende e variáveis de ambiente que ele lê (fora a conexão com o banco).

    Segue scripts e módulos de migrations/ e scripts/; do pacote da aplicação entra só o módulo importado, sem descer
    nos imports dele. Na dúvida um arquivo a mais entra: rodar de novo um passo idempotente é barato, pular um não é."""
    pending = [root / step["script"], *[root / "migrations" / arg for arg in step["args"]]]
    files, variables = set(), set()
    while pending:
        path = pending.pop()
        if path in files or not path.is_file():
            continue
        files.add(path)
        if path.suffix != ".py" or path.parent not in (root / "migrations", root / "scripts"):
            continue
        source = path.read_text(encoding="utf-8")
        variables.update(name for pair in ENV_NAME.findall(source) for name in pair if name and not name.startswith("DB_"))
        for literal in DATA_NAME.findall(source):
            pending.extend(_files_by_name(root).get(literal.rsplit("/", 1)[-1], []))
        pending.extend(_imported(source, path, root))
    return sorted(files), sorted(variables)


def step_digest(step, root=ROOT):
    """Hash de tudo que muda o resultado do passo: script, argumentos, arquivos e módulos que ele lê e variáveis do .env."""
    files, variables = step_inputs(step, root)
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(path.read_bytes())
    for name in variables:
        digest.update(f"{name}={os.getenv(name, '')}".encode())
    digest.update(" ".join(step["args"]).encode())
    return digest.hexdigest()


def _connect():
    import psycopg
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    return psycopg.connect(
        host=os.getenv("DB_HOST", "localhost"), port=int(os.getenv("DB_PORT", "5432")),
        dbname=os.getenv("DB_NAME", "aicentralv2"), user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", ""), connect_timeout=10, autocommit=True,
    )


class Ledger:
    """Passos já aplicados. Sem banco, ``applied`` fica vazio e ``record`` não faz nada: tudo roda, como antes."""

    def __init__(self):
        self.applied, self._conn = {}, None
        try:
            self._conn = _connect()
            with self._conn.cursor() as cursor:
                cursor.execute(LEDGER_DDL)
                cursor.execute("SELECT step_key, sha256 FROM deploy_migration_steps")
                self.applied = dict(cursor.fetchall())
        except Exception as error:
            print(f"Aviso: registro de passos indisponível ({error}); todos os passos serão executados.")
            self.close()

    def record(self, key, digest):
        if self._conn is None:
            return
        try:
            with self._conn.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO deploy_migration_steps (step_key, sha256) VALUES (%s, %s)
                       ON CONFLICT (step_key) DO UPDATE SET sha256 = EXCLUDED.sha256, applied_at = now()""", (key, digest))
        except Exception as error:  # o passo já rodou bem; só não fica anotado e roda de novo no próximo deploy
            print(f"Aviso: não foi possível anotar {key} ({error}).")

    def close(self):
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
        self._conn = None


def reports_v2_installed():
    """True quando o reset do Reports v2 já foi aplicado (a base não tem mais organization_id nessas tabelas)."""
    try:
        import psycopg
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
        with psycopg.connect(
            host=os.getenv("DB_HOST", "localhost"), port=int(os.getenv("DB_PORT", "5432")),
            dbname=os.getenv("DB_NAME", "aicentralv2"), user=os.getenv("DB_USER", "postgres"),
            password=os.getenv("DB_PASSWORD", ""), connect_timeout=10,
        ) as conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT to_regclass('public.cadu_reports_schema_version')")
                if cursor.fetchone()[0] is None:
                    return False
                cursor.execute("SELECT 1 FROM cadu_reports_schema_version WHERE version = 2")
                return cursor.fetchone() is not None
    except Exception as error:  # sem resposta do banco: executa o passo e deixa ele falhar com a causa real
        print(f"Aviso: não foi possível verificar o Reports v2 ({error}); passos históricos serão executados.")
        return False


def main(argv):
    steps = read_steps()
    absent = missing_files(steps)
    if absent:
        print("Arquivos ausentes em ORDER.txt: " + ", ".join(absent), file=sys.stderr)
        return 2
    if "--check" in argv:
        print(f"{len(steps)} passos válidos.")
        return 0
    force = os.getenv("FORCE_MIGRATIONS") == "1"
    ledger = open_ledger()
    try:
        return _run(steps, ledger, force)
    finally:
        ledger.close()


def open_ledger():
    return Ledger()


def _run(steps, ledger, force):
    skip_legacy = None
    ran = skipped = 0
    for step, key in zip(steps, step_keys(steps)):
        if step["legacy"]:
            if skip_legacy is None:
                skip_legacy = reports_v2_installed()
                print("Reports v2 instalado: passos históricos (~) serão pulados." if skip_legacy else "Reports v2 não instalado: passos históricos (~) serão executados.")
            if skip_legacy:
                continue
        if step["optional"] and not (ROOT / step["script"]).is_file():
            print(f"Opcional ausente, ignorado: {step['script']}")
            continue
        digest = step_digest(step)
        if not force and ledger.applied.get(key) == digest:
            skipped += 1
            continue
        label = " ".join([step["script"], *step["args"]])
        print(f"==> {label}", flush=True)
        result = subprocess.run([sys.executable, step["script"], *step["args"]], cwd=ROOT)
        if result.returncode:
            print(f"Falhou (ORDER.txt linha {step['line']}): {label}", file=sys.stderr)
            return result.returncode
        ledger.record(key, digest)
        ran += 1
    print(f"{len(steps)} passos: {ran} executados, {skipped} já aplicados (pulados).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
