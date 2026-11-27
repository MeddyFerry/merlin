"""Cible du jour. Module pur, sans entrée-sortie (consigne de Meddy du 26/11/2026).

- Métabolisme de base (MB), équation de Mifflin-St Jeor (1990) :
  homme 10 × kg + 6,25 × cm − 5 × âge + 5 ; femme : idem − 161.
- Dépense énergétique journalière (DEJ) = MB × coefficient d'activité. Les coefficients
  1,2 à 1,9 sont une convention d'usage courant (pas une source unique).
- Cible = DEJ − déficit (perte) ou + surplus (prise). Déficit borné à 1 % du poids
  par semaine, à 7 700 kcal par kg (approximation).
- Aucune valeur n'est arrondie ici : l'arrondi se fait seulement à l'affichage.
- Pas de dépense adaptative tant que Meddy ne l'a pas demandée.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Optional

COEFFICIENTS = {"sedentaire": 1.2, "leger": 1.375, "modere": 1.55, "tres": 1.725, "extreme": 1.9}
LIBELLES_ACTIVITE = {
    "sedentaire": "Sédentaire",
    "leger": "Légèrement actif",
    "modere": "Modérément actif",
    "tres": "Très actif",
    "extreme": "Extrêmement actif",
}
OBJECTIFS = ("perdre", "garder", "muscle")
SEXES = ("homme", "femme")

KCAL_PAR_KG = 7700.0           # 1 kg de masse grasse ≈ 7 700 kcal (approximation, Hall 2008)
RYTHME_MAX_PCT = 1.0           # borne de la consigne : 1 % du poids par semaine
RYTHME_PERTE_DEFAUT_PCT = 0.75  # « sans forcer » (maquette) ; à confirmer par Meddy
RYTHME_PRISE_PCT = 0.25        # prise de muscle, surplus modéré ; à confirmer par Meddy
PLANCHER_KCAL = {"homme": 1500.0, "femme": 1200.0}  # jamais en dessous ; à confirmer par Meddy
PROTEINES_G_PAR_KG = 1.8       # à confirmer par Meddy
# Lipides : 35 % de la cible, bas de l'intervalle de référence de l'Anses pour l'adulte (35 à 40 % de l'apport
# énergétique ; Anses, « Actualisation des repères du PNNS : élaboration des références nutritionnelles », rapport
# d'expertise collective, décembre 2016) ; glucides : le reste. À confirmer par Meddy (lot web v4, 27/11).
LIPIDES_PART = 0.35
KCAL_PAR_G = {"proteines": 4.0, "lipides": 9.0, "glucides": 4.0}  # coefficients d'Atwater
SEMAINES_MAX = 520               # au-delà de 10 ans, pas de date visée (relecture M3)
IMC_MIN = 18.5                 # poids visé refusé en dessous (maigreur, seuil OMS)

BORNES = {"poids_kg": (30.0, 300.0), "taille_cm": (120.0, 230.0), "age": (18.0, 100.0)}


class ReglageInvalide(ValueError):
    """Réglage refusé ; le message dit pourquoi, en clair."""


@dataclass(frozen=True)
class Reglage:
    poids_kg: float
    taille_cm: float
    age: float
    sexe: str
    activite: str
    objectif: str
    poids_vise_kg: float
    rythme_pct: Optional[float] = None

    def vers_dict(self) -> dict:
        return asdict(self)


def _nombre(d: dict, cle: str) -> float:
    v = d.get(cle)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        if isinstance(v, str):
            try:
                v = float(v.replace(",", "."))
            except ValueError:
                raise ReglageInvalide(f"{cle} : nombre attendu") from None
        else:
            raise ReglageInvalide(f"{cle} : nombre attendu")
    try:
        v = float(v)
    except OverflowError:  # entier géant (400 chiffres) : hors bornes, jamais une erreur interne (relecture v4, m3)
        raise ReglageInvalide(f"{cle} : nombre attendu") from None
    if not math.isfinite(v):
        raise ReglageInvalide(f"{cle} : nombre attendu")
    if cle in BORNES:
        lo, hi = BORNES[cle]
        if not lo <= v <= hi:
            raise ReglageInvalide(f"{cle} : entre {lo:g} et {hi:g}")
    return v


def valider_reglage(d: dict) -> Reglage:
    if not isinstance(d, dict):
        raise ReglageInvalide("réglage attendu")
    poids = _nombre(d, "poids_kg")
    taille = _nombre(d, "taille_cm")
    age = _nombre(d, "age")
    sexe, activite, objectif = d.get("sexe"), d.get("activite"), d.get("objectif")
    if sexe not in SEXES:
        raise ReglageInvalide("sexe : homme ou femme")
    if activite not in COEFFICIENTS:
        raise ReglageInvalide("activite : " + ", ".join(COEFFICIENTS))
    if objectif not in OBJECTIFS:
        raise ReglageInvalide("objectif : " + ", ".join(OBJECTIFS))
    if objectif == "garder" or d.get("poids_vise_kg") is None:
        if objectif != "garder":
            raise ReglageInvalide("poids_vise_kg : nombre attendu")
        vise = poids
    else:
        vise = _nombre(d, "poids_vise_kg")
        poids_min = IMC_MIN * (taille / 100) ** 2
        if objectif == "perdre" and not (poids_min <= vise < poids):
            raise ReglageInvalide(f"poids visé : sous ton poids actuel et au moins {math.ceil(poids_min)} kg "
                                  f"(IMC {IMC_MIN:g})")
        if objectif == "muscle" and not (poids < vise <= poids * 1.3):
            raise ReglageInvalide("poids visé : au-dessus de ton poids actuel (+30 % au plus)")
    rythme = d.get("rythme_pct")
    if rythme is not None:
        rythme = _nombre(d, "rythme_pct")
        if rythme <= 0:
            raise ReglageInvalide("rythme_pct : positif")
    return Reglage(poids, taille, age, sexe, activite, objectif, vise, rythme)


ETAPES_REGLAGE = ("poids", "taille", "activite", "objectif", "cible")
_BROUILLON_NOMBRES = {"poids_kg": BORNES["poids_kg"], "taille_cm": BORNES["taille_cm"], "age": BORNES["age"],
                      "poids_vise_kg": BORNES["poids_kg"]}
_BROUILLON_CHOIX = {"sexe": SEXES, "activite": tuple(COEFFICIENTS), "objectif": OBJECTIFS}


def valider_brouillon(d: dict) -> tuple[dict, Optional[str]]:
    """Réglage en cours (réponses partielles) : chaque valeur présente est contrôlée, les clés
    inconnues sont ignorées. Rend (réglage partiel, étape atteinte)."""
    if not isinstance(d, dict) or not isinstance(d.get("reglage"), dict):
        raise ReglageInvalide("brouillon : objet « reglage » attendu")
    etape = d.get("etape")
    if etape is not None and etape not in ETAPES_REGLAGE:
        raise ReglageInvalide("etape : " + ", ".join(ETAPES_REGLAGE))
    src, out = d["reglage"], {}
    for cle in _BROUILLON_NOMBRES:
        if src.get(cle) is not None:
            out[cle] = _nombre(src, cle) if cle in BORNES else _nombre_borne(src, cle, *_BROUILLON_NOMBRES[cle])
    for cle, permis in _BROUILLON_CHOIX.items():
        v = src.get(cle)
        if v is not None:
            if v not in permis:
                raise ReglageInvalide(f"{cle} : " + ", ".join(permis))
            out[cle] = v
    return out, etape


def _nombre_borne(d: dict, cle: str, lo: float, hi: float) -> float:
    v = _nombre(d, cle)
    if not lo <= v <= hi:
        raise ReglageInvalide(f"{cle} : entre {lo:g} et {hi:g}")
    return v


def valider_poids(v) -> float:
    return _nombre_borne({"poids_kg": v}, "poids_kg", *BORNES["poids_kg"])


def metabolisme_base(poids_kg: float, taille_cm: float, age: float, sexe: str) -> float:
    """Mifflin-St Jeor : énergie dépensée au repos, en kcal par jour."""
    return 10 * poids_kg + 6.25 * taille_cm - 5 * age + (5 if sexe == "homme" else -161)


def depense_journaliere(mb: float, activite: str) -> float:
    return mb * COEFFICIENTS[activite]


def macros_cibles(cible_kcal: float, proteines_g: float) -> dict:
    """Cibles de lipides et de glucides du jour (hub du lot web v4) : lipides à 35 % de la cible, glucides pour le
    reste après protéines et lipides, jamais négatif."""
    lipides = cible_kcal * LIPIDES_PART / KCAL_PAR_G["lipides"]
    reste = cible_kcal - proteines_g * KCAL_PAR_G["proteines"] - lipides * KCAL_PAR_G["lipides"]
    return {"lipides_g": lipides, "glucides_g": max(0.0, reste / KCAL_PAR_G["glucides"])}


def calculer(r: Reglage, aujourd_hui: date) -> dict:
    """Rend toutes les étapes du calcul (affichées dans « Voir le calcul »), sans arrondi."""
    mb = metabolisme_base(r.poids_kg, r.taille_cm, r.age, r.sexe)
    coef = COEFFICIENTS[r.activite]
    dej = mb * coef
    plancher = PLANCHER_KCAL[r.sexe]
    plancher_applique = False
    # dépense déjà sous le plancher : aucun déficit, la cible reste la dépense (relecture M5)
    sous_plancher = r.objectif == "perdre" and dej <= plancher
    rythme = 0.0
    ajustement = 0.0
    if r.objectif == "perdre":
        rythme = min(r.rythme_pct if r.rythme_pct is not None else RYTHME_PERTE_DEFAUT_PCT, RYTHME_MAX_PCT)
        deficit = r.poids_kg * rythme / 100 * KCAL_PAR_KG / 7
        if dej - deficit < plancher:
            plancher_applique = True
            deficit = max(0.0, dej - plancher)
        ajustement = -deficit
    elif r.objectif == "muscle":
        rythme = RYTHME_PRISE_PCT
        ajustement = r.poids_kg * rythme / 100 * KCAL_PAR_KG / 7
    cible = dej + ajustement
    variation = ajustement * 7 / KCAL_PAR_KG
    ecart = r.poids_vise_kg - r.poids_kg
    date_visee = semaines = None
    if ecart and variation and (ecart > 0) == (variation > 0):
        semaines = ecart / variation
        if semaines <= SEMAINES_MAX:  # rythme minuscule : date hors calendrier, pas de date (relecture M3)
            date_visee = (aujourd_hui + timedelta(days=math.ceil(semaines * 7))).isoformat()
    poids_ref = min(r.poids_kg, r.poids_vise_kg) if r.objectif == "perdre" else r.poids_kg
    macros = macros_cibles(cible, PROTEINES_G_PAR_KG * poids_ref)
    return {
        "mb": mb,
        "activite": r.activite,
        "activite_libelle": LIBELLES_ACTIVITE[r.activite],
        "coefficient": coef,
        "dej": dej,
        "objectif": r.objectif,
        "rythme_pct": rythme,
        "ajustement": ajustement,
        "variation_kg_semaine": variation,
        "plancher_kcal": plancher,
        "plancher_applique": plancher_applique and not sous_plancher,
        "sous_plancher": sous_plancher,
        "cible_kcal": cible,
        "proteines_g": PROTEINES_G_PAR_KG * poids_ref,
        "lipides_g": macros["lipides_g"],
        "glucides_g": macros["glucides_g"],
        "lipides_part": LIPIDES_PART,
        "poids_kg": r.poids_kg,
        "poids_vise_kg": r.poids_vise_kg,
        "semaines": semaines,
        "date_visee": date_visee,
        "calcule_le": aujourd_hui.isoformat(),
    }
