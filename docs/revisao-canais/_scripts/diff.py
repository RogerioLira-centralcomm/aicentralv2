#!/usr/bin/env python3
"""Matriz preliminar site × base para um canal (chave: slug).

Uso:
  python diff.py <01-site.json> <02-base.json> <slug> <saida.csv>

Lê o objeto `comparavel` de cada export, classifica cada campo e marca
as divergências editoriais esperadas (o site aplica canais-guias.php e
troca o investimento por "Sob consulta").
"""
import csv
import json
import sys

CLASSE = {
    "descricao": "editorial", "perfil_audiencia": "editorial", "melhor_uso": "editorial",
    "investimento_minimo": "comercial interno", "prazo_entrega": "comercial interno",
    "modelo_compra": "comercial interno",
    "segmentacao": "relacao", "segmentacoes_detalhadas": "relacao",
    "formatos_detalhados": "relacao", "produtos": "relacao",
    "metricas_atualizadas_em": "controle",
}
ESPERADO_NO_SITE = {"descricao", "perfil_audiencia", "melhor_uso", "investimento_minimo",
                    "metricas_atualizadas_em"}


def norm(v):
    return json.dumps(v, ensure_ascii=False, sort_keys=True)


def canal(path, slug):
    data = json.load(open(path, encoding="utf-8"))
    for c in data["canais"]:
        if c["slug"] == slug:
            return c
    return None


def main(site_path, base_path, slug, out):
    s, b = canal(site_path, slug), canal(base_path, slug)
    sc = (s or {}).get("comparavel", {})
    bc = (b or {}).get("comparavel", {})
    rows = []
    for campo in sorted(set(sc) | set(bc)):
        vs, vb = sc.get(campo), bc.get(campo)
        if campo not in sc:
            diff = "so_base"
        elif campo not in bc:
            diff = "so_site"
        else:
            diff = "igual" if norm(vs) == norm(vb) else "diverge"
        esperado = diff == "diverge" and campo in ESPERADO_NO_SITE
        rows.append({
            "campo": campo,
            "classe": CLASSE.get(campo, "fato verificavel"),
            "comparacao": diff + (" (esperado: projecao do site)" if esperado else ""),
            "valor_site": norm(vs) if campo in sc else "",
            "valor_base": norm(vb) if campo in bc else "",
            "valor_verificado": "", "fonte": "", "tipo_fonte": "", "data_dado": "",
            "status": "", "acao": "", "aprovado_por": "",
        })
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{slug}: {len(rows)} campos; "
          + ", ".join(f"{k}={sum(r['comparacao'].startswith(k) for r in rows)}"
                      for k in ("igual", "diverge", "so_site", "so_base")))


if __name__ == "__main__":
    main(*sys.argv[1:5])
