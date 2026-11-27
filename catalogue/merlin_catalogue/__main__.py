"""Ligne de commande du catalogue.

  python -m merlin_catalogue charger ciqual <dossier> --base catalogue.db
  python -m merlin_catalogue charger usda <fichier.json> --base catalogue.db
  python -m merlin_catalogue charger off <fichier.csv[.gz]> --base catalogue.db
  python -m merlin_catalogue chercher "saumon cuit" --base catalogue.db
  python -m merlin_catalogue stats --base catalogue.db
  python -m merlin_catalogue portions --sortie portions.db --off <fichier.csv.gz> --usda <fichier.json>...
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import portions, stockage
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
    pp = sp.add_parser("portions", help="construit portions.db (portions usuelles OFF / USDA)")
    pp.add_argument("--sortie", type=Path, required=True)
    pp.add_argument("--off", type=Path, default=None)
    pp.add_argument("--version-off", default="")
    pp.add_argument("--usda", type=Path, action="append", default=[])
    a = p.parse_args(argv)

    if a.cmd == "portions":  # avant stockage.ouvrir : ni création ni écriture de catalogue.db
        try:
            res = portions.construire(a.sortie, off=a.off, usda=a.usda, version_off=a.version_off,
                                      journal=lambda m: print(m, file=sys.stderr, flush=True))
        except (OSError, ValueError) as e:
            print(f"portions : {e}", file=sys.stderr)
            return 1
        print(json.dumps(res, ensure_ascii=False))
        return 0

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
