"""Modèle canonique d'un aliment du catalogue Merlin.

Toutes les valeurs nutritionnelles sont exprimées pour 100 g (ou 100 ml pour
les boissons quand la source ne donne que cela, signalé par ``base``).
Une valeur absente vaut ``None`` : jamais zéro par défaut, pour ne pas fausser
un calcul.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional

# Nutriments principaux, dans l'ordre d'affichage.
NUTRIMENTS_PRINCIPAUX = (
    "energie_kcal",
    "proteines_g",
    "glucides_g",
    "lipides_g",
    "sucres_g",
    "fibres_g",
    "ags_g",
    "sel_g",
)

SOURCES = ("ciqual", "usda", "off")

# Niveau de confiance d'une fiche selon sa source : sert au classement.
RANG_SOURCE = {"ciqual": 0, "usda": 1, "off": 2}


@dataclass
class Aliment:
    source: str
    source_id: str
    nom_fr: Optional[str]
    nom_en: Optional[str] = None
    marque: Optional[str] = None
    code_barres: Optional[str] = None
    groupe: Optional[str] = None
    base: str = "100g"
    energie_kcal: Optional[float] = None
    proteines_g: Optional[float] = None
    glucides_g: Optional[float] = None
    lipides_g: Optional[float] = None
    sucres_g: Optional[float] = None
    fibres_g: Optional[float] = None
    ags_g: Optional[float] = None
    sel_g: Optional[float] = None
    autres: dict = field(default_factory=dict)
    licence: str = ""
    version_source: str = ""

    @property
    def cle(self) -> str:
        return f"{self.source}:{self.source_id}"

    def vers_dict(self) -> dict:
        d = asdict(self)
        d["cle"] = self.cle
        return d


def valider(a: Aliment) -> list[str]:
    """Contrôles de cohérence ; rend la liste des anomalies (vide = valide)."""
    pb: list[str] = []
    if a.source not in SOURCES:
        pb.append(f"source inconnue : {a.source}")
    if not a.source_id:
        pb.append("identifiant de source vide")
    if not (a.nom_fr or a.nom_en):
        pb.append("aucun nom")
    for n in NUTRIMENTS_PRINCIPAUX:
        v = getattr(a, n)
        if v is None:
            continue
        if v < 0:
            pb.append(f"{n} négatif")
        if n != "energie_kcal" and v > 100:
            pb.append(f"{n} > 100 g pour 100 g")
    # 100 g de lipides purs = 900 kcal (902 avec les facteurs d'Atwater) : marge jusqu'à 910
    if a.energie_kcal is not None and a.energie_kcal > 910:
        pb.append("énergie > 910 kcal pour 100 g")
    somme = sum(v for v in (a.proteines_g, a.glucides_g, a.lipides_g) if v is not None)
    if somme > 105:
        pb.append("protéines + glucides + lipides > 105 g pour 100 g")
    return pb


def quantite(a: Aliment, grammes: float) -> dict:
    """Valeurs pour une quantité donnée. Arrondi seulement à l'affichage, pas ici."""
    if grammes < 0:
        raise ValueError("quantité négative")
    f = grammes / 100.0
    return {n: (None if getattr(a, n) is None else getattr(a, n) * f) for n in NUTRIMENTS_PRINCIPAUX}
