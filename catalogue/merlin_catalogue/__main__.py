"""Ligne de commande du catalogue.

  python -m merlin_catalogue charger ciqual <dossier> --base catalogue.db
  python -m merlin_catalogue charger usda <fichier.json> --base catalogue.db
  python -m merlin_catalogue charger off <fichier.csv[.gz]> --base catalogue.db
  python -m merlin_catalogue chercher "saumon cuit" --base catalogue.db
  python -m merlin_catalogue stats --base catalogue.db
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import stockage
from .sources import ciqual, off, usda

LECTEURS = {"ciqual": ciqual.lire, "usda": usda.lire, "off": off.lire}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="merlin_catalogue")
    p.add_argument("--base", default="catalogue.db")
    sp = p.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("charger")
    c.add_argument("source", choices=sorted(LECTEURS))
    c.add_argument("chemin", type=Path)
    c.add_argument("--version", default="")
    c.add_argument("--nom-lot", default=None, help="sous-source (ex. usda_branded) ; défaut = source")
    r = sp.add_parser("chercher")
    r.add_argument("requete")
    r.add_argument("--limite", type=int, default=10)
    sp.add_parser("stats")
    a = p.parse_args(argv)

    cx = stockage.ouvrir(a.base)
    if a.cmd == "charger":
        res = stockage.charger(cx, LECTEURS[a.source](a.chemin, a.version), source=a.source, version=a.version,
                               lot=a.nom_lot)
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res["ecrits"] > 0 else 1
    if a.cmd == "chercher":
        for r in stockage.chercher(cx, a.requete, a.limite):
            print(f"{r['cle']:<22} {r['energie_kcal'] if r['energie_kcal'] is not None else '—':>7} kcal  "
                  f"{r['nom_fr'] or r['nom_en']}" + (f" ({r['marque']})" if r["marque"] else ""))
        return 0
    rows = cx.execute("SELECT lot, COUNT(*) n FROM aliment GROUP BY lot").fetchall()
    print(json.dumps({r["lot"]: r["n"] for r in rows}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
