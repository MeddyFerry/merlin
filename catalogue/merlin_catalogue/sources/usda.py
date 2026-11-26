"""Connecteur USDA FoodData Central (exports JSON officiels).

Jeux pris en charge : Foundation Foods, SR Legacy, Branded Foods.
Licence : domaine public / CC0 1.0 (citer « USDA FoodData Central »).
Les exports Branded font plusieurs Go : lecture en flux, objet par objet.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import IO, Iterator

from ..modele import Aliment
from ..valeurs import code_barres

LICENCE = "CC0 1.0 — U.S. Department of Agriculture, FoodData Central"

CLES_LISTE = ("FoundationFoods", "SRLegacyFoods", "BrandedFoods", "SurveyFoods")

# numéro de nutriment FDC -> champ canonique, par ordre de préférence
ENERGIE = ("208", "958", "957")  # kcal ; Atwater spécifique, puis général
NUTRIMENTS = {
    "203": "proteines_g",
    "205": "glucides_g",
    "204": "lipides_g",
    "269": "sucres_g",
    "291": "fibres_g",
    "606": "ags_g",
}
SODIUM = "307"  # mg ; sel = sodium x 2,5


def _amount(fn: dict) -> tuple[str | None, float | None, str | None]:
    n = fn.get("nutrient") or {}
    num = n.get("number")
    amt = fn.get("amount")
    unit = (n.get("unitName") or "").lower()
    return (str(num) if num is not None else None), (float(amt) if amt is not None else None), unit


def convertir(obj: dict, version: str = "") -> Aliment | None:
    fdc = obj.get("fdcId")
    if fdc is None:
        return None
    valeurs: dict[str, tuple[float, str]] = {}
    for fn in obj.get("foodNutrients") or []:
        num, amt, unit = _amount(fn)
        if num and amt is not None:
            valeurs[num] = (amt, unit)
    a = Aliment(
        source="usda",
        source_id=str(fdc),
        nom_fr=None,
        nom_en=(obj.get("description") or "").strip() or None,
        marque=(obj.get("brandName") or obj.get("brandOwner") or None),
        code_barres=code_barres(obj.get("gtinUpc")),
        groupe=((obj.get("foodCategory") or {}).get("description") if isinstance(obj.get("foodCategory"), dict)
                else obj.get("brandedFoodCategory")),
        licence=LICENCE,
        version_source=version or str(obj.get("publicationDate") or ""),
    )
    for num in ENERGIE:
        if num in valeurs and valeurs[num][1] == "kcal":
            a.energie_kcal = valeurs[num][0]
            break
    for num, champ in NUTRIMENTS.items():
        if num in valeurs:
            v = valeurs[num][0]
            # glucides « par différence » : un léger négatif (arrondis de mesure) vaut 0
            if num == "205" and -1.0 <= v < 0:
                v = 0.0
            setattr(a, champ, v)
    if SODIUM in valeurs:
        a.autres["sodium_mg"] = valeurs[SODIUM][0]
        a.sel_g = valeurs[SODIUM][0] * 2.5 / 1000
    return a


def _objets(flux: IO[str], taille_bloc: int = 1 << 20) -> Iterator[dict]:
    """Rend un à un les objets de la première liste JSON connue, sans tout charger."""
    dec = json.JSONDecoder()
    tampon = ""
    dans_liste = False
    while True:
        bloc = flux.read(taille_bloc)
        tampon += bloc
        if not dans_liste:
            for cle in CLES_LISTE:
                i = tampon.find(f'"{cle}"')
                if i >= 0:
                    j = tampon.find("[", i)
                    if j >= 0:
                        tampon = tampon[j + 1:]
                        dans_liste = True
                    break
            if not dans_liste:
                if not bloc:
                    return
                tampon = tampon[-200:]
                continue
        while True:
            tampon = tampon.lstrip(" \r\n\t,")
            if tampon.startswith("]"):
                return
            if not tampon:
                break
            try:
                obj, fin = dec.raw_decode(tampon)
            except json.JSONDecodeError:
                break
            yield obj
            tampon = tampon[fin:]
        if not bloc:
            return


def lire(fichier: Path, version: str = "") -> Iterator[Aliment]:
    with open(fichier, encoding="utf-8") as f:
        for obj in _objets(f):
            a = convertir(obj, version)
            if a is not None:
                yield a
