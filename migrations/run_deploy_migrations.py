"""Executa, na ordem de ``migrations/ORDER.txt``, as migrações e seeds do deploy.

Uso: python migrations/run_deploy_migrations.py [--check]

``--check`` só valida a lista (arquivos existem, sem duplicata acidental) e não executa nada.

Cada passo que termina bem fica anotado na tabela ``deploy_migration_steps`` com o hash do script (e do .sql que ele
recebe). No deploy seguinte, um passo já anotado com o mesmo hash é pulado sem abrir processo nem conexão: antes, os
~190 passos rodavam inteiros (um Python e uma conexão cada, seeds e backfills incluídos) sempre que qualquer arquivo de
migrations/ mudava. Um passo novo ou alterado roda; ``FORCE_MIGRATIONS=1`` roda tudo de novo. Sem acesso à tabela
(banco fora do ar, permissão), roda tudo, como antes.
"""

import hashlib
import os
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


def step_digest(step, root=ROOT):
    """Hash do que o passo executa: o script e, se houver, o arquivo de migrations/ passado como argumento."""
    digest = hashlib.sha256()
    for path in [root / step["script"], *[root / "migrations" / arg for arg in step["args"]]]:
        if path.is_file():
            digest.update(path.name.encode())
            digest.update(path.read_bytes())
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
