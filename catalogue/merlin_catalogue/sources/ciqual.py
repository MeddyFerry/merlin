"""Connecteur Ciqual (Anses), format XML de la table 2025.

Fichiers attendus dans un dossier : alim.xml, alim_grp.xml, compo.xml.
Licence : Licence Ouverte Etalab 2.0 (citer « Anses, Table Ciqual »).
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Iterator

from ..modele import Aliment
from ..valeurs import nombre

LICENCE = "Licence Ouverte Etalab 2.0 — Anses, Table de composition nutritionnelle Ciqual"

# code constituant Ciqual -> champ canonique
CONSTITUANTS = {
    "328": "energie_kcal",   # Energie, Règlement UE 1169/2011 (kcal/100 g)
    "25000": "proteines_g",  # Protéines, N x facteur de Jones
    "31000": "glucides_g",
    "40000": "lipides_g",
    "32000": "sucres_g",
    "34100": "fibres_g",
    "40302": "ags_g",
    "10004": "sel_g",
}
# Constituants secondaires gardés dans ``autres`` (code -> clé)
SECONDAIRES = {
    "400": "eau_g",
    "10110": "sodium_mg",
    "10200": "calcium_mg",
    "10260": "fer_mg",
    "10190": "potassium_mg",
    "10120": "magnesium_mg",
    "55100": "vitamine_c_mg",
    "52100": "vitamine_d_ug",
    "56600": "vitamine_b12_ug",
    "60000": "alcool_g",
    "75100": "cholesterol_mg",
}


def _texte(el: ET.Element, tag: str) -> str | None:
    t = el.find(tag)
    if t is None or t.text is None:
        return None
    s = t.text.strip()
    return s or None


def _iter(path: Path, tag: str) -> Iterator[ET.Element]:
    for _, el in ET.iterparse(path, events=("end",)):
        if el.tag == tag:
            yield el
            el.clear()


def lire(dossier: Path, version: str = "2025") -> Iterator[Aliment]:
    dossier = Path(dossier)
    groupes: dict[str, str] = {}
    for el in _iter(dossier / "alim_grp.xml", "ALIM_GRP"):
        code = _texte(el, "alim_grp_code")
        nom = _texte(el, "alim_grp_nom_fr")
        if code and nom:
            groupes[code] = nom

    compo: dict[str, dict[str, float | None]] = {}
    wanted = set(CONSTITUANTS) | set(SECONDAIRES)
    for el in _iter(dossier / "compo.xml", "COMPO"):
        c = _texte(el, "const_code")
        if c not in wanted:
            continue
        a = _texte(el, "alim_code")
        if a is None:
            continue
        compo.setdefault(a, {})[c] = nombre(_texte(el, "teneur"))

    for el in _iter(dossier / "alim.xml", "ALIM"):
        code = _texte(el, "alim_code")
        if not code:
            continue
        valeurs = compo.get(code, {})
        a = Aliment(
            source="ciqual",
            source_id=code,
            nom_fr=_texte(el, "alim_nom_fr"),
            nom_en=_texte(el, "alim_nom_eng"),
            groupe=groupes.get(_texte(el, "alim_grp_code") or ""),
            licence=LICENCE,
            version_source=version,
        )
        for c, champ in CONSTITUANTS.items():
            setattr(a, champ, valeurs.get(c))
        a.autres = {k: valeurs[c] for c, k in SECONDAIRES.items() if valeurs.get(c) is not None}
        yield a
