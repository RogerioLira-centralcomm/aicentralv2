"""Exporta os benchmarks de mídia do app para o brainstorm (modelo/benchmarks.js).

Fonte: aicentralv2/estrategias/estimativa.py (CPM ou CPC e CTR por canal, mínimo e máximo,
taxas de conversão, frequência) e estrategias/pracas_ibge2022.json (população por UF e capital).

Uso, na raiz do repositório:
    .venv/bin/python brainstorm-midia/ferramentas/exportar_benchmarks.py
    .venv/bin/python brainstorm-midia/ferramentas/exportar_benchmarks.py --com-admin

--com-admin lê também os valores editados no admin (tabela cadu_estrategias_parametros),
só leitura, no banco do .env. Sem a flag, valem os padrões do código.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

from aicentralv2.estrategias import estimativa as est  # noqa: E402
from aicentralv2.estrategias import pracas  # noqa: E402

# Soluções do brainstorm com outro nome no motor de estimativa.
ALIAS = {"instagram": "meta-ads"}


def benchmarks(com_admin: bool) -> tuple[dict, dict, str]:
    if not com_admin:
        p = est.padroes()
        return p["benchmarks"], p["conversao"], "padrões do código"
    from dotenv import load_dotenv
    load_dotenv(RAIZ / ".env")
    import psycopg
    from psycopg.rows import dict_row
    from aicentralv2.db import get_db_config
    p = est.padroes()
    with psycopg.connect(**{**get_db_config(), "row_factory": dict_row}) as conn, conn.cursor() as cur:
        conn.read_only = True
        cur.execute("SELECT to_regclass('public.cadu_estrategias_parametros') AS t")
        if cur.fetchone()["t"]:
            cur.execute("SELECT chave, valor FROM cadu_estrategias_parametros WHERE chave IN ('benchmarks', 'conversao')")
            for linha in cur.fetchall():
                alvo = p["benchmarks"] if linha["chave"] == "benchmarks" else p["conversao"]
                for k, v in (linha["valor"] or {}).items():
                    if isinstance(v, list) and len(v) == len(alvo.get(k, v)):
                        alvo[k] = v
    return p["benchmarks"], p["conversao"], "padrões do código com valores do admin"


def populacao() -> dict:
    dados = json.loads(pracas.ARQUIVO.read_text(encoding="utf-8"))
    capitais = {c["uf"]: c["pop"] for c in dados["cidades"] if c.get("capital")}
    ufs = {e["uf"]: {"pop": e["pop"], "capital": capitais.get(e["uf"], 0)} for e in dados["estados"]}
    return {"fonte": dados["fonte"], "brasil": dados["brasil"], "ufs": ufs}


def main() -> None:
    bench, conv, origem = benchmarks("--com-admin" in sys.argv)
    saida = {
        "geradoEm": date.today().isoformat(),
        "origem": f"aicentralv2/estrategias/estimativa.py ({origem})",
        "canais": {k: {"modelo": v[0], "custoMin": v[1], "custoMax": v[2], "ctrMin": v[3], "ctrMax": v[4]} for k, v in bench.items()},
        "alias": ALIAS,
        "conversao": {k: {"nome": v[0], "min": v[1], "max": v[2]} for k, v in conv.items()},
        "frequencia": list(est.FREQUENCIA),
        "alcancavel": est.ALCANCAVEL,
        "tetoCobertura": est.TETO_COBERTURA,
        "quantis": list(est.QUANTIS),
        "freqAlerta": est.FREQ_ALERTA,
        "fatorCusto": pracas.FATOR_CUSTO,
        "populacao": populacao(),
    }
    destino = Path(__file__).resolve().parents[1] / "modelo" / "benchmarks.js"
    destino.write_text(
        "// Gerado por ferramentas/exportar_benchmarks.py. Não edite à mão: rode o script de novo.\n"
        "window.BENCHMARKS = " + json.dumps(saida, ensure_ascii=False, indent=1) + ";\n",
        encoding="utf-8",
    )
    print(f"{destino} · {len(saida['canais'])} canais · {origem}")


if __name__ == "__main__":
    main()
