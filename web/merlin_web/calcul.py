"""Cible du jour. Module pur, sans entrée-sortie (consigne de Meddy du 26/11/2026).

- Métabolisme de base (MB), équation de Mifflin-St Jeor (1990) :
  homme 10 × kg + 6,25 × cm − 5 × âge + 5 ; femme : idem − 161.
- Dépense énergétique journalière (DEJ) = MB × coefficient d'activité. Les coefficients
  1,2 à 1,9 sont une convention d'usage courant (pas une source unique).
- Cible = DEJ − déficit (perte) ou + surplus (prise). Déficit borné à 1 % du poids
  par semaine, à 7 700 kcal par kg (approximation).
- Aucune valeur n'est arrondie ici : l'arrondi se fait seulement à l'affichage.
- Pas de dépense adaptative tant que Meddy ne l'a pas demandée.
- Rattraper un excès (lot web v6, Meddy, 01/12/2026) : `plan_rattrapage` répartit l'excès d'un jour passé sur 2 à 4
  jours, au plus 300 kcal de moins par jour, jamais sous le métabolisme de base, et le déficit de chaque semaine (du
  lundi au dimanche) reste sous 1 % du poids (7 700 kcal par kg) ; ce qui ne tient pas dans ces bornes est abandonné.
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
# Lipides et glucides (lot web v5, Q2 de la relecture v4 : Meddy laisse « la meilleure expérience utilisateur ») :
# la protéine d'abord (1,8 g/kg), puis les lipides à 1 g par kg de poids visé, puis les glucides pour le reste ; les
# deux se règlent dans Moi → Objectif, en grammes ou en % de la cible du jour, et ne prennent jamais la place des
# protéines (plafonnés au reste). Avant (lot v4) : lipides à 35 % de la cible (bas de l'intervalle de l'Anses, 35 à
# 40 % de l'apport énergétique, « Actualisation des repères du PNNS », décembre 2016), gardé quand le poids visé
# manque.
LIPIDES_G_PAR_KG = 1.0
LIPIDES_PART = 0.35  # repli sans poids visé
MACROS_REGLABLES = ("lipides", "glucides")
MACROS_MODES = ("auto", "g", "pct")
MACROS_BORNES = {"g": (1.0, 1000.0), "pct": (1.0, 100.0)}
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


def valider_macros(d) -> dict:
    """Préférences des cibles de lipides et de glucides (lot web v5) : {lipides|glucides: {mode, valeur}} ; mode
    « auto » (le calcul de Merlin), « g » (grammes par jour, 1 à 1 000) ou « pct » (% de la cible du jour, 1 à 100).
    Une macro absente revient à « auto ». Rend la forme normalisée."""
    if not isinstance(d, dict) or set(d) - set(MACROS_REGLABLES):
        raise ReglageInvalide("cibles : {lipides, glucides} attendus")
    out = {}
    for m in MACROS_REGLABLES:
        v = d.get(m) or {"mode": "auto"}
        if not isinstance(v, dict) or v.get("mode") not in MACROS_MODES:
            raise ReglageInvalide(f"{m} : mode auto, g ou pct")
        if v["mode"] == "auto":
            out[m] = {"mode": "auto"}
            continue
        x = v.get("valeur")
        lo, hi = MACROS_BORNES[v["mode"]]
        # la borne avant math.isfinite : un entier géant le ferait lever (relecture v4, m3)
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not lo <= x <= hi or not math.isfinite(x):
            unite = "g" if v["mode"] == "g" else "%"
            raise ReglageInvalide(f"{m} : de {lo:g} à {hi:g} {unite}")
        out[m] = {"mode": v["mode"], "valeur": float(x) if isinstance(x, float) and not x.is_integer() else int(x)}
    return out


def macros_cibles(cible_kcal: float, proteines_g: float, *, poids_vise_kg: Optional[float] = None,
                  preferences: Optional[dict] = None) -> dict:
    """Cibles de lipides et de glucides du jour (lot web v5) : la protéine d'abord ; lipides 1 g/kg de poids visé
    (35 % de la cible sans poids visé), ou la valeur réglée (g, ou % de la cible) ; glucides pour le reste, ou la
    valeur réglée. Ni l'un ni l'autre ne dépasse ce qui reste après les protéines (``*_plafonne``) ; jamais négatif."""
    prefs = preferences or {}
    reste = max(0.0, cible_kcal - proteines_g * KCAL_PAR_G["proteines"])

    def voulu(m: str, auto: Optional[float]) -> tuple[Optional[float], str]:
        p = prefs.get(m) or {"mode": "auto"}
        if p["mode"] == "g":
            return float(p["valeur"]), "g"
        if p["mode"] == "pct":
            return cible_kcal * p["valeur"] / 100 / KCAL_PAR_G[m], "pct"
        return auto, "auto"

    auto_lip = poids_vise_kg * LIPIDES_G_PAR_KG if poids_vise_kg else cible_kcal * LIPIDES_PART / KCAL_PAR_G["lipides"]
    lipides, mode_l = voulu("lipides", auto_lip)
    lip_max = reste / KCAL_PAR_G["lipides"]
    lip_plafonne = lipides > lip_max + 1e-9
    lipides = min(lipides, lip_max)
    reste_g = max(0.0, (reste - lipides * KCAL_PAR_G["lipides"]) / KCAL_PAR_G["glucides"])
    glucides, mode_g = voulu("glucides", reste_g)
    glu_plafonne = glucides > reste_g + 1e-9
    glucides = min(glucides, reste_g)
    return {"lipides_g": lipides, "glucides_g": glucides, "lipides_mode": mode_l, "glucides_mode": mode_g,
            "lipides_plafonne": lip_plafonne, "glucides_plafonne": glu_plafonne}


def poids_vise_de(reglage: Optional[dict]) -> Optional[float]:
    """Poids visé d'un réglage enregistré (le poids lui-même pour « garder »), ou None."""
    if not reglage:
        return None
    return reglage.get("poids_vise_kg") or reglage.get("poids_kg")


def macros_du_profil(profil: Optional[dict]) -> dict:
    """Cibles de lipides et de glucides d'un profil enregistré, préférences comprises ; None sans cible."""
    if not profil or not profil.get("cible_kcal") or profil.get("cible_proteines_g") is None:
        return {"lipides_g": None, "glucides_g": None, "lipides_mode": "auto", "glucides_mode": "auto",
                "lipides_plafonne": False, "glucides_plafonne": False}
    return macros_cibles(profil["cible_kcal"], profil["cible_proteines_g"], poids_vise_kg=poids_vise_de(profil["reglage"]),
                         preferences=profil.get("macros"))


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
    macros = macros_cibles(cible, PROTEINES_G_PAR_KG * poids_ref, poids_vise_kg=r.poids_vise_kg)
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
        "lipides_g_par_kg": LIPIDES_G_PAR_KG,
        "poids_kg": r.poids_kg,
        "poids_vise_kg": r.poids_vise_kg,
        "semaines": semaines,
        "date_visee": date_visee,
        "calcule_le": aujourd_hui.isoformat(),
    }


# --- rattraper un excès (lot web v6, demande de Meddy du 01/12/2026)
RATTRAPAGE_JOURS = (2, 4)              # l'excès se répartit sur 2 à 4 jours qui suivent
RATTRAPAGE_JOUR_MAX_KCAL = 300.0       # au plus 300 kcal de moins par jour, tous rattrapages confondus
LIMITES_RATTRAPAGE = ("jour", "metabolisme", "semaine")  # ordre d'affichage des bornes atteintes
_EPS = 1e-9


def deficit_semaine_max(poids_kg: float) -> float:
    """Déficit d'une semaine au plus : 1 % du poids, à 7 700 kcal par kg (la borne de la consigne)."""
    return poids_kg * RYTHME_MAX_PCT / 100 * KCAL_PAR_KG


def _lundi(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _remplir(exces: float, jours: list[date], plafonds: dict, raisons: dict, places: dict) -> tuple[dict, set]:
    """Remplissage à niveau égal (« water-filling ») : chaque jour reçoit la même part tant qu'aucune borne ne
    l'arrête ; un jour arrêté par sa borne garde sa part, le reste continue. Rend (parts, bornes atteintes)."""
    parts = {d: 0.0 for d in jours}
    actifs = [d for d in jours if plafonds[d] > _EPS and places[_lundi(d)] > _EPS]
    bornes = {raisons[d] for d in jours if plafonds[d] <= _EPS}
    bornes |= {"semaine" for d in jours if plafonds[d] > _EPS and places[_lundi(d)] <= _EPS}
    reste, niveau = exces, 0.0
    while actifs and reste > _EPS:
        semaines = {}
        for d in actifs:
            semaines.setdefault(_lundi(d), []).append(d)
        utilise = {s: sum(parts[d] for d in jours if _lundi(d) == s) for s in semaines}
        candidats = [niveau + reste / len(actifs)] + [plafonds[d] for d in actifs]
        candidats += [niveau + (places[s] - utilise[s]) / len(ds) for s, ds in semaines.items()]
        nouveau = min(candidats)
        reste -= (nouveau - niveau) * len(actifs)
        niveau = nouveau
        for d in actifs:
            parts[d] = niveau
        suivants = []
        for d in actifs:
            s = _lundi(d)
            if plafonds[d] - parts[d] <= _EPS:
                bornes.add(raisons[d])
            elif places[s] - sum(parts[x] for x in jours if _lundi(x) == s) <= _EPS:
                bornes.add("semaine")
            else:
                suivants.append(d)
        actifs = suivants
    return parts, bornes


def plan_rattrapage(exces_kcal, debut: date, *, cible_kcal: float, mb_kcal: float, poids_kg: float,
                    deficit_jour_kcal: float = 0.0, autres=()) -> dict:
    """Plan pour rattraper ``exces_kcal`` à partir du jour ``debut`` (lot web v6). Fonction pure.

    - Le moins de jours possible entre 2 et 4 ; parts égales tant qu'aucune borne ne s'en mêle.
    - Par jour : au plus 300 kcal de moins (``autres`` rattrapages du même jour compris) et jamais sous le métabolisme
      de base : cible − retraits ≥ ``mb_kcal`` (Mifflin-St Jeor).
    - Par semaine (lundi à dimanche) : 7 × ``deficit_jour_kcal`` (le déficit du réglage) + les retraits de la semaine ≤
      1 % du poids × 7 700 kcal.
    - Ce qui ne tient pas sur 4 jours est abandonné (``abandonne_kcal``) ; ``limites`` dit quelles bornes ont joué.
    ``autres`` : (jour, kcal) des rattrapages déjà acceptés. Aucune dépense adaptative."""
    vide = {"jours": [], "total_kcal": 0.0, "abandonne_kcal": 0.0, "limites": [], "exces_kcal": 0.0}
    if exces_kcal is None or isinstance(exces_kcal, bool) or not math.isfinite(exces_kcal) or exces_kcal <= _EPS:
        return vide
    exces = float(exces_kcal)
    deja: dict[date, float] = {}
    for d, k in autres:
        deja[d] = deja.get(d, 0.0) + float(k)
    deficit = max(0.0, float(deficit_jour_kcal or 0.0))
    places_semaine: dict[date, float] = {}
    meilleur = None
    for n in range(RATTRAPAGE_JOURS[0], RATTRAPAGE_JOURS[1] + 1):
        jours = [debut + timedelta(days=i) for i in range(n)]
        plafonds, raisons = {}, {}
        for d in jours:
            par_jour = RATTRAPAGE_JOUR_MAX_KCAL - deja.get(d, 0.0)
            par_mb = cible_kcal - mb_kcal - deja.get(d, 0.0)
            plafonds[d] = max(0.0, min(par_jour, par_mb))
            raisons[d] = "metabolisme" if par_mb <= par_jour else "jour"
            s = _lundi(d)
            if s not in places_semaine:
                retires = sum(k for x, k in deja.items() if _lundi(x) == s)
                places_semaine[s] = max(0.0, deficit_semaine_max(poids_kg) - 7 * deficit - retires)
        parts, bornes = _remplir(exces, jours, plafonds, raisons, places_semaine)
        total = sum(parts.values())
        meilleur = (jours, parts, bornes, total)
        if exces - total <= 1e-6:
            break
    jours, parts, bornes, total = meilleur  # type: ignore[misc]
    return {"jours": [{"date": d.isoformat(), "kcal": parts[d]} for d in jours if parts[d] > _EPS],
            "total_kcal": total, "abandonne_kcal": max(0.0, exces - total),
            "limites": [x for x in LIMITES_RATTRAPAGE if x in bornes], "exces_kcal": exces}


def ajustements(plans) -> dict[str, float]:
    """Retrait total par jour (AAAA-MM-JJ) de plusieurs plans acceptés."""
    out: dict[str, float] = {}
    for p in plans:
        for j in p.get("jours", ()):
            out[j["date"]] = out.get(j["date"], 0.0) + j["kcal"]
    return out
