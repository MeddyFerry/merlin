"""Connecteur Open Food Facts (export CSV officiel, séparateur tabulation).

Licence : base sous ODbL 1.0, contenus sous DbCL 1.0 ; obligation de citer
Open Food Facts et de partager à l'identique toute base dérivée diffusée.
"""
from __future__ import annotations

import csv
import gzip
import sys
from pathlib import Path
from typing import Iterator

from ..modele import Aliment
from ..valeurs import code_barres, nombre

LICENCE = "ODbL 1.0 (base) / DbCL 1.0 (contenus) — Open Food Facts contributors"

COLONNES = {
    "energy-kcal_100g": "energie_kcal",
    "proteins_100g": "proteines_g",
    "carbohydrates_100g": "glucides_g",
    "fat_100g": "lipides_g",
    "sugars_100g": "sucres_g",
    "fiber_100g": "fibres_g",
    "saturated-fat_100g": "ags_g",
    "salt_100g": "sel_g",
}


def _ouvrir(fichier: Path):
    if str(fichier).endswith(".gz"):
        return gzip.open(fichier, "rt", encoding="utf-8", newline="")
    return open(fichier, encoding="utf-8", newline="")


def convertir(ligne: dict, version: str = "") -> Aliment | None:
    code = code_barres(ligne.get("code"))
    if code is None:
        return None
    nom = (ligne.get("product_name_fr") or "").strip() or None
    nom_autre = (ligne.get("product_name") or "").strip() or None
    a = Aliment(
        source="off",
        source_id=code,
        nom_fr=nom or (nom_autre if (ligne.get("lang") or "") == "fr" else None),
        nom_en=nom_autre if nom is None or nom_autre != nom else None,
        marque=((ligne.get("brands") or "").split(",")[0].strip() or None),
        code_barres=code,
        groupe=(ligne.get("main_category_fr") or ligne.get("main_category") or None),
        licence=LICENCE,
        version_source=version,
    )
    if not (a.nom_fr or a.nom_en):
        return None
    for col, champ in COLONNES.items():
        setattr(a, champ, nombre(ligne.get(col), inferieur_a="zero"))
    if a.energie_kcal is None:
        kj = nombre(ligne.get("energy_100g") or ligne.get("energy-kj_100g"))
        if kj is not None:
            a.energie_kcal = kj / 4.184
    pays = ligne.get("countries_tags") or ""
    if pays:
        a.autres["pays"] = [p for p in pays.split(",") if p]
    nutri = (ligne.get("nutriscore_grade") or "").strip()
    if nutri:
        a.autres["nutriscore"] = nutri
    return a


def lire(fichier: Path, version: str = "") -> Iterator[Aliment]:
    csv.field_size_limit(sys.maxsize)
    with _ouvrir(fichier) as f:
        for ligne in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            a = convertir(ligne, version)
            if a is not None:
                yield a
