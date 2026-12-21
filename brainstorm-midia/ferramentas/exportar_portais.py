"""Exporta os portais da área do cliente (Descobrir > Portais) para o brainstorm (modelo/portais.js).

Fonte: tabela cadu_planner_portals, só leitura, no banco do .env (é o banco de produção).
Leva o mínimo para escolher na reunião: nome, domínio, foco (categoria), UF, se é nacional,
o Top 10 nacional e o Top 10 de cada estado (ranking do próprio domínio).

Uso, na raiz do repositório:
    .venv/bin/python brainstorm-midia/ferramentas/exportar_portais.py
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(RAIZ / ".env")

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from aicentralv2.cadu_planner.portals import TOP_UF_IDS_SQL, TOP_UF_SIZE  # noqa: E402
from aicentralv2.db import get_db_config  # noqa: E402

DESTINO = Path(__file__).resolve().parents[1] / "modelo" / "portais.js"


def curto(txt: str | None, n: int = 140) -> str:
    txt = " ".join((txt or "").split())
    return txt if len(txt) <= n else txt[: n - 1].rsplit(" ", 1)[0] + "…"


def main() -> None:
    cfg = {**get_db_config(), "row_factory": dict_row}
    with psycopg.connect(**cfg) as conn, conn.cursor() as cur:
        conn.read_only = True
        cur.execute(TOP_UF_IDS_SQL, (TOP_UF_SIZE,))
        top_uf = {r["id"] for r in cur.fetchall()}
        cur.execute("""SELECT id, name, domain, category, description, featured_rank,
                              to_jsonb(p)->>'scope' AS scope, to_jsonb(p)->>'uf' AS uf
                         FROM cadu_planner_portals p
                        WHERE active = TRUE
                        ORDER BY featured_rank ASC NULLS LAST, name ASC""")
        linhas = cur.fetchall()
    portais = []
    for r in linhas:
        nacional = r["scope"] == "nacional_premium"
        portais.append({
            "id": r["id"],
            "nome": (r["name"] or r["domain"]).strip(),
            "dominio": r["domain"],
            "foco": r["category"] or ("Notícias" if nacional else "Notícias regionais"),
            "uf": r["uf"],
            "nacional": nacional,
            "top": r["featured_rank"],
            "topUf": r["id"] in top_uf,
            "resumo": curto(r["description"]) if nacional else "",
        })
    saida = {"fonte": "Área do cliente · Descobrir > Portais", "geradoEm": date.today().isoformat(), "total": len(portais), "portais": portais}
    DESTINO.write_text(
        "// Gerado por ferramentas/exportar_portais.py. Não editar à mão.\n"
        f"window.PORTAIS = {json.dumps(saida, ensure_ascii=False, separators=(',', ':'))};\n",
        encoding="utf-8",
    )
    print(f"{len(portais)} portais ({sum(p['nacional'] for p in portais)} nacionais, {len(top_uf)} no Top 10 por UF) em {DESTINO}")


if __name__ == "__main__":
    main()
