"""Cible du jour. Module pur, sans entrée-sortie (consigne de Meddy du 26/11/2026).

- Métabolisme de base (MB), équation de Mifflin-St Jeor (1990) :
  homme 10 × kg + 6,25 × cm − 5 × âge + 5 ; femme : idem − 161.
- Dépense énergétique journalière (DEJ) = MB × coefficient d'activité. Les coefficients
  1,2 à 1,9 sont une convention d'usage courant (pas une source unique).
- Cible = DEJ − déficit (perte) ou + surplus (prise). Déficit borné à 1 % du poids
  par semaine, à 7 700 kcal par kg (approximation).
- Aucune valeur n'est arrondie ici : l'arrondi se fait seulement à l'affichage.
- Dépense réelle (lot web v7, accord de Meddy du 03/12/2026) : un bonus d'activité du jour (`bonus_activite`, crédit
  seulement) s'ajoute à l'objectif de base, et un recalage hebdomadaire du coefficient (`proposition_recalage`) est
  proposé le lundi, appliqué seulement avec l'accord de Meddy ; l'objectif de base reste MB × coefficient − déficit.
- Rattraper un excès (lot web v6, Meddy, 01/12/2026 ; règle tranchée par Fable, carte t_09b2930e) : `plan_rattrapage`
  reprend une partie de l'excès d'un jour passé (au moins 300 kcal au-dessus de l'objectif de base) sur 2 à 4 jours,
  au plus 300 kcal de moins par jour, jamais sous max(1 500, dépense − 1 000), et le déficit des 7 jours qui
  commencent au premier jour du plan reste sous 1 % du poids (7 700 kcal par kg) ; le reste est abandonné.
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


# --- rattraper un excès (lot web v6, demande de Meddy du 01/12/2026). Règle tranchée par Fable (carte t_09b2930e,
# 01/12/2026, décision finale), reprise mot pour mot de sa fonction de référence `rattrapage_ref.py` (sha256
# 6da23f8a…29f7) ; ordre de Meddy du 01/12 soir (carte t_80e4c39d). Elle remplace la règle provisoire du lot
# (plancher au métabolisme de base, semaine civile, plans cumulés). Sources de Fable : Westenhoefer et al. 1999,
# Polivy et Herman 2020, AHA/ACC/TOS 2013, NHLBI 1998, NICE NG246 2025, HAS 2011, Urban et al. 2010 (README, ARCHITECTURE).
SEUIL_EXCES = 300        # kcal, sur l'objectif de base (hors rattrapage) du jour J : en dessous, rien n'est proposé
REDUC_MAX_JOUR = 300     # kcal de moins par jour, au plus
JOURS_MIN = 2
JOURS_MAX = 4
PLANCHER_ABS = 1500      # kcal/j (homme)
DEFICIT_JOUR_MAX = 1000  # kcal/j  -> plancher = max(1500, dépense - 1000)
PLAFOND_PCT = 0.01       # 1 % du poids, sur les 7 jours qui commencent au premier jour du plan
PLAN_MIN = 200           # kcal : un plan plus petit n'est pas proposé
VALIDITE_JOURS = 3       # proposé de J+1 à J+3 ; la proposition disparaît ensuite, sans rien changer
GARDE_CYCLE = (3, 14)    # 3 jours en excès (>= seuil) sur 14 jours glissants, J compris : pas de rattrapage


def plan_rattrapage(consomme_j, objectif_j, objectifs_suivants, depense, poids,
                    deja_rattrape=0, jours_max=JOURS_MAX):
    """Plan de rattrapage d'un jour J en excès (fonction de référence de Fable, t_09b2930e). Fonction pure.

    consomme_j, objectif_j : kcal du jour J (objectif de base, hors rattrapage).
    objectifs_suivants     : objectifs de base des jours à partir du premier jour disponible (au moins 1 valeur ;
                             complété à 7 par la dernière).
    depense                : MB x coefficient d'activité.
    poids                  : kg.
    deja_rattrape          : kcal déjà retirées sur des jours de plan passés (recalcul).
    jours_max              : jours encore disponibles dans la fenêtre (recalcul).
    """
    exces = consomme_j - objectif_j
    vide = {"exces": max(0, exces), "jours": [], "rattrape": 0,
            "abandonne": max(0, exces - deja_rattrape), "motif": None}
    if exces < SEUIL_EXCES:
        vide["motif"] = "sous_le_seuil"
        vide["abandonne"] = 0
        return vide
    reste = exces - deja_rattrape
    if reste <= 0 or jours_max <= 0:
        vide["motif"] = "deja_rattrape"
        vide["abandonne"] = max(0, reste)
        return vide

    obj = completer_a_7(objectifs_suivants)
    plancher = max(PLANCHER_ABS, depense - DEFICIT_JOUR_MAX)
    plafond_hebdo = PLAFOND_PCT * poids * KCAL_PAR_KG
    deficit_prevu = sum(depense - o for o in obj[:7])
    marge_hebdo = max(0, int(plafond_hebdo - deficit_prevu))

    jmax = min(JOURS_MAX, jours_max)
    caps = [max(0, min(REDUC_MAX_JOUR, int(o - plancher))) for o in obj[:jmax]]
    cible = min(reste, marge_hebdo)
    n = min(JOURS_MIN, jmax)
    while n < jmax and sum(caps[:n]) < cible:  # le moins de jours possible
        n += 1
    caps = caps[:n]
    a_repartir = min(cible, sum(caps))
    reduc = repartir_a_parts_egales(a_repartir, caps)

    total = sum(reduc)
    if total < PLAN_MIN:
        vide["motif"] = "pas_de_marge"
        return vide
    return {
        "exces": exces,
        "jours": [{"jour": k + 1, "objectif_base": obj[k], "reduction": reduc[k],
                   "objectif": obj[k] - reduc[k]} for k in range(n)],
        "rattrape": total,
        "abandonne": reste - total,
        "motif": None,
        "plancher": plancher,
        "marge_hebdo": marge_hebdo,
    }


# --- dépense réelle (lot web v7, Meddy, Telegram du 03/12/2026 : « un double mécanisme journalier et hebdo »).
# Deux mécanismes, tous deux sur l'énergie active reçue d'Apple Santé (`sante_jour`) :
# 1. journalier : un bonus d'activité, crédit seulement, s'ajoute à l'objectif de base du jour (budget du jour) ;
# 2. hebdomadaire : chaque lundi, si l'énergie active des jours d'avant est nettement plus haute ou plus basse que celle
#    que suppose le coefficient d'activité, Merlin propose le palier voisin (accord de Meddy, annulable).
# Paramètres PROVISOIRES (proposition de Jarvis) en attendant la règle de Fable (carte t_a6f5023b).
BONUS_PART = 0.5            # part de l'écart d'énergie active créditée (montres optimistes, activité habituelle déjà
                            # comptée dans le coefficient)
BONUS_PLAFOND = 300         # kcal de bonus par jour, au plus
REFERENCE_JOURS = 14        # la référence : moyenne de l'énergie active des 14 jours d'avant (le jour exclu)
REFERENCE_MIN_JOURS = 7     # jours avec une donnée dans la fenêtre, au moins ; sinon pas de bonus (historique court)
SANTE_PERIMEE_JOURS = 2     # plus de 2 jours sans donnée : données périmées, pas de bonus
EFFET_THERMIQUE = 0.10      # part de la dépense due à la digestion des repas
RECALAGE_JOURS = 14         # jours d'avant le lundi lus pour le recalage
RECALAGE_MIN_JOURS = 10     # jours avec une donnée, au moins
RECALAGE_DELAI_JOURS = 14   # un palier au plus toutes les deux semaines (réglage refait compris)
RECALAGE_MARGE = 0.25       # au-delà du milieu entre deux paliers, d'un quart de leur écart : écart net
RECALAGE_MARGE_RETOUR = 0.5  # vers le palier qu'on vient de quitter : jusqu'à son énergie active (pas d'aller-retour)
RECALAGE_MEMOIRE_JOURS = 56  # le palier quitté compte comme « précédent » pendant 8 semaines
PALIERS = tuple(COEFFICIENTS)  # du plus bas au plus haut

# libellés du lot v7, regroupés (provisoires jusqu'à la règle de Fable) ; {n}, {objectif}… remplis par `texte_bonus` et par l'appli
LIBELLES_V7 = {
    "puce": "+{n} activité",
    "puce_aria": "Bonus d'activité : {n} kcal de plus aujourd'hui, en plus de ton objectif de {objectif} kcal. "
                 "Touche pour voir le calcul.",
    "niveau_budget": "objectif + activité",
    "infobulle": "Aujourd'hui : {active} kcal d'énergie active, contre {reference} en moyenne sur tes {jours} derniers "
                 "jours. Merlin en crédite la moitié : +{n} kcal, au plus {plafond}. Ton objectif reste {objectif} kcal ; "
                 "ton budget du jour est {budget} kcal.",
    "plafonne": " Bonus plafonné à {plafond} kcal.",
    "sous_la_reference": "Aujourd'hui, ton énergie active ({active} kcal) ne dépasse pas ta moyenne ({reference} kcal) : "
                         "pas de bonus, et jamais de malus. Ton objectif reste {objectif} kcal.",
    "sans_sante": "Pas de bonus d'activité : Apple Santé n'envoie pas encore ton énergie active (Moi → Apple Santé). "
                  "Ton objectif reste {objectif} kcal.",
    "pas_de_donnees": "Pas encore d'énergie active reçue d'Apple Santé pour ce jour : pas de bonus pour l'instant. "
                      "Ton objectif reste {objectif} kcal.",
    "perimees": "Rien reçu d'Apple Santé depuis le {derniere} : pas de bonus tant que les données ne sont pas à jour. "
                "Ton objectif reste {objectif} kcal.",
    "historique_court": "Merlin apprend ton activité habituelle : encore {manque} jour{s} de données Apple Santé avant "
                        "le premier bonus. Ton objectif reste {objectif} kcal.",
    "futur": "Le bonus d'activité se calcule le jour venu, avec ton énergie active du jour.",
    "recalage_titre_plus": "Tu bouges plus que ton réglage",
    "recalage_titre_moins": "Tu bouges moins que ton réglage",
    "recalage_texte": "Sur tes {jours} derniers jours avec Apple Santé, ton énergie active est en moyenne de {moyenne} kcal : "
                      "plus proche de « {libelle_vers} » (≈ {implicite_vers}) que de « {libelle_de} » (≈ {implicite_de}).",
    "recalage_effet": "Ton objectif passerait de {objectif_de} à {objectif_vers} kcal à partir d'aujourd'hui ; les jours "
                      "passés gardent le leur.",
    "accepter": "Passer à « {libelle_vers} »",
    "refuser": "Garder « {libelle_de} »",
    "accepte": "Coefficient passé à « {libelle_vers} ». Ton objectif est de {objectif_vers} kcal.",
    "refuse": "C'est noté : réglage inchangé.",
    "annule": "Recalage annulé : réglage revenu à « {libelle_de} ».",
}


def _mesure(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0


def bonus_activite(active, historique, *, jour: date, aujourd_hui: date, derniere_donnee: Optional[date],
                   sante_reliee: bool = True) -> dict:
    """Bonus d'activité d'un jour (crédit seulement). Fonction pure.

    active          : énergie active du jour (kcal, Apple Santé), ou None.
    historique      : énergie active des jours d'avant, du plus ancien au plus récent (None : pas de donnée) ; seuls
                      les REFERENCE_JOURS derniers comptent, et seulement les jours avec une donnée.
    derniere_donnee : dernier jour, jusqu'à ce jour-là, où une énergie active est arrivée (None : jamais).
    Rend {kcal (entier, ≥ 0), cause, active_kcal, reference_kcal, jours_reference, ecart_kcal, plafonne}. Causes :
    « bonus », « plafonne », « sous_la_reference », « historique_court », « pas_de_donnees », « perimees »,
    « sans_sante », « futur ».
    """
    out = {"kcal": 0, "cause": None, "active_kcal": active if _mesure(active) else None, "reference_kcal": None,
           "jours_reference": 0, "ecart_kcal": None, "plafonne": False, "part": BONUS_PART, "plafond": BONUS_PLAFOND,
           "derniere_donnee": derniere_donnee.isoformat() if derniere_donnee else None, "sante_reliee": sante_reliee}
    if jour > aujourd_hui:
        return {**out, "cause": "futur"}
    if not _mesure(active):
        if derniere_donnee is None:
            return {**out, "cause": "sans_sante"}
        if (jour - derniere_donnee).days > SANTE_PERIMEE_JOURS:
            return {**out, "cause": "perimees"}
        return {**out, "cause": "pas_de_donnees"}
    valeurs = [float(v) for v in list(historique)[-REFERENCE_JOURS:] if _mesure(v)]
    out["jours_reference"] = len(valeurs)
    if len(valeurs) < REFERENCE_MIN_JOURS:
        return {**out, "cause": "historique_court"}
    reference = sum(valeurs) / len(valeurs)
    ecart = float(active) - reference
    out.update(reference_kcal=reference, ecart_kcal=ecart)
    brut = BONUS_PART * ecart
    kcal = min(BONUS_PLAFOND, round(brut)) if brut > 0 else 0
    if kcal <= 0:
        return {**out, "cause": "sous_la_reference"}
    plafonne = brut > BONUS_PLAFOND
    return {**out, "kcal": kcal, "plafonne": plafonne, "cause": "plafonne" if plafonne else "bonus"}


def budget_jour(objectif_base, retrait, bonus, depense, poids) -> dict:
    """Budget du jour = objectif de base − rattrapage (v6, pris sur l'objectif de base) + bonus d'activité. Fonction
    pure. ``depense`` (MB × coefficient du jour) et ``poids`` servent aux garde-fous de la règle de Fable."""
    objectif = objectif_base - (retrait or 0)
    return {"objectif_kcal": objectif, "bonus_kcal": bonus, "budget_kcal": objectif + bonus, "garde_fou": None}


def activite_implicite(mb: float, activite: str) -> float:
    """Énergie active par jour que suppose un coefficient : dépense (MB × coefficient) − MB − effet thermique des
    repas (10 % de la dépense) ; jamais négative."""
    dej = mb * COEFFICIENTS[activite]
    return max(0.0, dej * (1 - EFFET_THERMIQUE) - mb)


def seuil_recalage(mb: float, de: str, vers: str, *, retour: bool = False) -> float:
    """Moyenne d'énergie active à partir de laquelle (vers le haut) ou jusqu'à laquelle (vers le bas) le palier
    voisin ``vers`` est proposé : au-delà du milieu des deux paliers, d'une marge (plus grande pour un retour)."""
    a, b = activite_implicite(mb, de), activite_implicite(mb, vers)
    marge = RECALAGE_MARGE_RETOUR if retour else RECALAGE_MARGE
    return a + (b - a) * (0.5 + marge)


def proposition_recalage(actives, mb: float, activite: str, *, lundi: date, dernier_changement: Optional[date],
                         precedent: Optional[str] = None) -> Optional[dict]:
    """Recalage hebdomadaire du coefficient d'activité (le lundi). Fonction pure.

    actives            : énergie active des RECALAGE_JOURS jours d'avant le lundi (None : pas de donnée).
    dernier_changement : dernier jour où le coefficient a changé (recalage accepté ou réglage refait), ou None.
    precedent          : palier quitté à ce changement (s'il est récent) : y revenir demande un écart plus net.
    Rend None, ou {de, vers, sens, moyenne_kcal, implicite_de_kcal, implicite_vers_kcal, seuil_kcal, jours, …}.
    """
    if lundi.weekday() != 0:
        raise ValueError("recalage : le lundi seulement")
    if activite not in COEFFICIENTS:
        return None
    if dernier_changement is not None and (lundi - dernier_changement).days < RECALAGE_DELAI_JOURS:
        return None
    valeurs = [float(v) for v in list(actives)[-RECALAGE_JOURS:] if _mesure(v)]
    if len(valeurs) < RECALAGE_MIN_JOURS:
        return None
    moyenne = sum(valeurs) / len(valeurs)
    i = PALIERS.index(activite)
    choix = None
    if i + 1 < len(PALIERS):
        haut = PALIERS[i + 1]
        seuil = seuil_recalage(mb, activite, haut, retour=haut == precedent)
        if moyenne >= seuil:
            choix = (haut, "plus", seuil)
    if choix is None and i > 0:
        bas = PALIERS[i - 1]
        seuil = seuil_recalage(mb, activite, bas, retour=bas == precedent)
        if moyenne <= seuil:
            choix = (bas, "moins", seuil)
    if choix is None:
        return None
    vers, sens, seuil = choix
    return {"lundi": lundi.isoformat(), "de": activite, "vers": vers, "sens": sens, "moyenne_kcal": moyenne,
            "implicite_de_kcal": activite_implicite(mb, activite), "implicite_vers_kcal": activite_implicite(mb, vers),
            "seuil_kcal": seuil, "jours": len(valeurs), "libelle_de": LIBELLES_ACTIVITE[activite],
            "libelle_vers": LIBELLES_ACTIVITE[vers], "coefficient_de": COEFFICIENTS[activite],
            "coefficient_vers": COEFFICIENTS[vers]}


def _entier_fr(v) -> str:
    return f"{round(v):,}".replace(",", "\u202f")


def texte_bonus(b: dict, objectif_kcal: Optional[float], budget_kcal: Optional[float]) -> str:
    """La phrase de « Comment Merlin calcule » pour le bonus d'un jour (libellés regroupés dans LIBELLES_V7)."""
    if objectif_kcal is None:
        return ""
    cause = b.get("cause")
    v = {"n": b.get("kcal", 0), "objectif": _entier_fr(objectif_kcal), "budget": _entier_fr(budget_kcal or objectif_kcal),
         "plafond": BONUS_PLAFOND, "jours": b.get("jours_reference") or REFERENCE_JOURS,
         "active": _entier_fr(b["active_kcal"]) if b.get("active_kcal") is not None else "—",
         "reference": _entier_fr(b["reference_kcal"]) if b.get("reference_kcal") is not None else "—",
         "manque": max(1, REFERENCE_MIN_JOURS - (b.get("jours_reference") or 0)),
         "derniere": date.fromisoformat(b["derniere_donnee"]).strftime("%d/%m") if b.get("derniere_donnee") else "—"}
    v["s"] = "s" if v["manque"] > 1 else ""
    if cause in ("bonus", "plafonne"):
        t = LIBELLES_V7["infobulle"].format(**v)
        return t + (LIBELLES_V7["plafonne"].format(**v) if cause == "plafonne" else "")
    return LIBELLES_V7.get(cause or "", "").format(**v)


def completer_a_7(objectifs):
    """Les objectifs donnés, complétés à 7 jours par le dernier (annexe de Fable, commentaire 4)."""
    obj = list(objectifs)
    while len(obj) < 7:
        obj.append(obj[-1])
    return obj


def repartir_a_parts_egales(a_repartir, caps):
    """Parts égales, plafonnées jour par jour, le reste aux premiers jours (annexe de Fable, commentaire 4)."""
    n = len(caps)
    reduc = [0] * n
    restant = a_repartir
    while restant > 0:
        libres = [k for k in range(n) if reduc[k] < caps[k]]
        if not libres:
            break
        part = max(1, restant // len(libres))
        for k in libres:  # ordre chronologique
            d = min(part, caps[k] - reduc[k], restant)
            reduc[k] += d
            restant -= d
            if restant == 0:
                break
    return reduc
