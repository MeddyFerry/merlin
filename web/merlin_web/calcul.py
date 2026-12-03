"""Cible du jour. Module pur, sans entrée-sortie (consigne de Meddy du 26/11/2026).

- Métabolisme de base (MB), équation de Mifflin-St Jeor (1990) :
  homme 10 × kg + 6,25 × cm − 5 × âge + 5 ; femme : idem − 161.
- Dépense énergétique journalière (DEJ) = MB × coefficient d'activité. Les coefficients
  1,2 à 1,9 sont une convention d'usage courant (pas une source unique).
- Cible = DEJ − déficit (perte) ou + surplus (prise). Déficit borné à 1 % du poids
  par semaine, à 7 700 kcal par kg (approximation).
- Aucune valeur n'est arrondie ici : l'arrondi se fait seulement à l'affichage.
- Dépense réelle (lot web v7, accord de Meddy du 03/12/2026 ; règle de Fable, carte t_a6f5023b) : un bonus d'activité
  du jour (`bonus_du_jour`, crédit seulement) s'ajoute à l'objectif du jour (`budget_jour`) ; l'excès d'un jour se
  mesure bonus compris (`exces_du_jour`) ; chaque lundi, le bilan observé de 28 jours (`bilan_observe`, repas + pente
  du poids) juge le niveau d'activité et le palier voisin est proposé (`proposition_hebdo`), appliqué seulement avec
  l'accord de Meddy ; l'objectif de base reste MB × coefficient − déficit.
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


# --- dépense réelle (lot web v7, Meddy, Telegram du 03/12/2026 : « un double mécanisme journalier et hebdo »). Règle
# tranchée par Fable (carte t_a6f5023b, 03/12/2026), reprise de sa fonction de référence `depense_ref.py` (sha256
# b7d124d9…8328bd), mot pour mot pour les quatre fonctions et leurs paramètres. Sources de Fable : Choe et Kang 2025,
# Shcherbina et al. 2017, O'Driscoll et al. 2020, Fuller et al. 2020, Careau et al. 2021, Westerterp 2004, Hall et Chow
# 2011, Hall 2008, Heymsfield et al. 2011, Frankenfield et al. 2005 (liens : README, ARCHITECTURE, infobulle).
# 1. Chaque jour, un bonus d'activité (crédit seulement) : la moitié de l'énergie active au-dessus de la référence (moyenne
#    rognée des 28 jours d'avant, jamais sous l'activité que le coefficient paie déjà), de 50 à 300 kcal.
# 2. L'excès d'un jour, pour le rattrapage (v6), se mesure bonus compris ; le plan reste sur les objectifs de base.
# 3. Chaque lundi, le palier se juge sur le bilan observé de 28 jours (repas saisis + pente du poids), pas sur la montre ;
#    le palier voisin est proposé, rien ne change sans accord.
COEFS = list(COEFFICIENTS.values())  # [1.2, 1.375, 1.55, 1.725, 1.9]
PAS_COEF = 0.175            # écart entre deux paliers

# journalier
FENETRE_REF = 28            # jours avant aujourd'hui (aujourd'hui exclu)
JOURS_VALIDES_MIN = 14      # en dessous : pas de bonus
ROGNAGE = 0.10              # part des jours écartés en haut ET en bas de la référence
PART_TEF = 0.10             # effet thermique des aliments, part de la dépense
TAUX_CREDIT = 0.50
BONUS_MIN = 50              # kcal ; en dessous, pas de bonus
BONUS_MAX = 300             # kcal
ARRONDI = 10                # kcal, vers le bas
ACTIF_MAX_PLAUSIBLE = 6000  # kcal/j ; au-delà : valeur écartée
PERIME_H = 48               # heures sans réception : « pas de données Santé »

# hebdomadaire
FENETRE_BILAN = 28          # jours, du lundi au dimanche
JOURS_AMORCE = 14           # jours de suivi exclus avant la fenêtre
JOURS_REPAS_MIN = 24        # jours complets sur 28
PART_JOUR_COMPLET = 0.5     # jour complet si kcal saisies >= 0.5 x MB
PESEES_MIN = 8
ETENDUE_PESEES_MIN = 21     # jours entre la première et la dernière pesée
PART_SEUIL_PALIER = 2 / 3   # écart >= 2/3 du pas entre paliers
NB_ERREURS_TYPES = 2        # et écart >= 2 erreurs types
GEL_JOURS = 28              # après acceptation, annulation ou refus


def activite_implicite(mb, coef):
    """Énergie active que le coefficient paie déjà : dépense - MB - effet thermique."""
    return (1 - PART_TEF) * mb * coef - mb


def reference_activite(actifs_28j, mb, coef):
    """actifs_28j : énergie active des 28 jours précédents (None = pas de donnée).
    Rend (référence, nb_jours_valides) ; référence None si l'historique est trop court."""
    valides = sorted(a for a in actifs_28j[-FENETRE_REF:]
                     if a is not None and 0 < a <= ACTIF_MAX_PLAUSIBLE)
    n = len(valides)
    if n < JOURS_VALIDES_MIN:
        return None, n
    k = int(n * ROGNAGE)
    coeur = valides[k:n - k]
    moyenne = sum(coeur) / len(coeur)
    return max(moyenne, activite_implicite(mb, coef)), n


def bonus_du_jour(actif_jour, actifs_28j, mb, coef, heures_depuis_reception=0.0, actif=True):
    """Rend {"bonus", "cause", "reference", "excedent", "credit_plein", ...}. Fonction de référence de Fable."""
    r = {"bonus": 0, "cause": None, "reference": None, "excedent": 0, "credit_plein": 0.0}
    if not actif:
        r["cause"] = "desactive"; return r  # noqa: E702
    if heures_depuis_reception is None or heures_depuis_reception > PERIME_H:
        r["cause"] = "donnees_perimees"; return r  # noqa: E702
    if actif_jour is None:
        r["cause"] = "pas_de_donnee_du_jour"; return r  # noqa: E702
    if not (0 <= actif_jour <= ACTIF_MAX_PLAUSIBLE):
        r["cause"] = "valeur_aberrante"; return r  # noqa: E702
    ref, n = reference_activite(actifs_28j, mb, coef)
    if ref is None:
        r["cause"] = "historique_court"; r["jours_manquants"] = JOURS_VALIDES_MIN - n; return r  # noqa: E702
    r["reference"] = round(ref)
    excedent = actif_jour - ref
    if excedent <= 0:
        r["cause"] = "jour_ordinaire"; return r  # noqa: E702
    plein = TAUX_CREDIT * excedent
    r["excedent"] = round(excedent); r["credit_plein"] = plein  # noqa: E702
    if plein < BONUS_MIN:
        r["cause"] = "jour_ordinaire"; return r  # noqa: E702
    if plein >= BONUS_MAX:
        r["bonus"] = BONUS_MAX; r["cause"] = "bonus_plafonne"; return r  # noqa: E702
    r["bonus"] = int(plein // ARRONDI) * ARRONDI
    r["cause"] = "bonus"
    return r


def exces_du_jour(consomme, objectif_base, b):
    """Excès à donner à plan_rattrapage (v6) à la place de consomme - objectif_base.
    b = résultat de bonus_du_jour pour ce jour. Rend (excès, proposer)."""
    exces = consomme - (objectif_base + b["bonus"])
    if exces < SEUIL_EXCES:
        return max(0, exces), False
    if b["cause"] == "bonus_plafonne" and consomme - objectif_base - b["credit_plein"] < SEUIL_EXCES:
        return exces, False          # journée exceptionnelle : l'activité couvre l'écart
    return exces, True


def pente_poids(pesees):
    """pesees : [(jour 0..27, kg)]. Moindres carrés. Rend (pente kg/j, erreur type kg/j)."""
    n = len(pesees)
    mt = sum(t for t, _ in pesees) / n
    mp = sum(p for _, p in pesees) / n
    sxx = sum((t - mt) ** 2 for t, _ in pesees)
    pente = sum((t - mt) * (p - mp) for t, p in pesees) / sxx
    residus = sum((p - (mp + pente * (t - mt))) ** 2 for t, p in pesees)
    return pente, math.sqrt(residus / (n - 2) / sxx)


def bilan_observe(repas_28j, pesees, mb, jours_de_suivi_avant_fenetre):
    """repas_28j : kcal saisies par jour (None = rien). Rend {"motif"} ou le bilan."""
    if jours_de_suivi_avant_fenetre < JOURS_AMORCE:
        return {"motif": "amorce"}
    complets = [k for k in repas_28j[-FENETRE_BILAN:] if k is not None and k >= PART_JOUR_COMPLET * mb]
    if len(complets) < JOURS_REPAS_MIN:
        return {"motif": "repas_incomplets", "jours_complets": len(complets)}
    jours = [t for t, _ in pesees]
    if len(pesees) < PESEES_MIN or max(jours) - min(jours) < ETENDUE_PESEES_MIN:
        return {"motif": "pesees_insuffisantes", "pesees": len(pesees)}
    pente, et = pente_poids(pesees)
    mange = sum(complets) / len(complets)
    return {"motif": None, "mange_moyen": round(mange), "perte_kg": round(-pente * FENETRE_BILAN, 1),
            "depense_observee": round(mange - KCAL_PAR_KG * pente),
            "erreur_type": round(KCAL_PAR_KG * et)}


def proposition_hebdo(bilan, mb, coef, bonus_moyen_28j=0.0,
                      jours_depuis_changement=None, jours_depuis_refus_hausse=None,
                      jours_depuis_refus_baisse=None):
    """Rend {"sens": +1|-1|0, "coef_propose", "motif", "ecart", "seuil", ...}."""
    if bilan["motif"]:
        return {"sens": 0, "motif": bilan["motif"]}
    comptee = mb * coef + bonus_moyen_28j
    ecart = bilan["depense_observee"] - comptee
    seuil = max(PART_SEUIL_PALIER * PAS_COEF * mb, NB_ERREURS_TYPES * bilan["erreur_type"])
    r = {"sens": 0, "motif": "palier_adapte", "ecart": round(ecart), "seuil": round(seuil),
         "depense_comptee": round(comptee), "coef_propose": coef}
    if abs(ecart) < seuil:
        if abs(ecart) >= PART_SEUIL_PALIER * PAS_COEF * mb:
            r["motif"] = "ecart_incertain"
        return r
    sens = 1 if ecart > 0 else -1
    i = COEFS.index(coef) + sens
    if not (0 <= i < len(COEFS)):
        r["motif"] = "dernier_palier"; return r  # noqa: E702
    if jours_depuis_changement is not None and jours_depuis_changement < GEL_JOURS:
        r["motif"] = "gel_apres_changement"; return r  # noqa: E702
    refus = jours_depuis_refus_hausse if sens > 0 else jours_depuis_refus_baisse
    if refus is not None and refus < GEL_JOURS:
        r["motif"] = "gel_apres_refus"; return r  # noqa: E702
    r.update(sens=sens, motif="proposition", coef_propose=COEFS[i])
    return r


def budget_jour(objectif_base, retrait, bonus, depense, poids) -> dict:
    """Budget du jour = objectif du jour (de base, ou réduit par un plan de rattrapage, plancher déjà appliqué) + bonus
    (Fable). Le plafond de 1 % et le plancher ne rognent jamais le bonus : ils bornent le déficit, et le bonus ne fait
    que le réduire. ``depense`` et ``poids`` sont rendus pour les contrôles (déficit du jour)."""
    objectif = objectif_base - (retrait or 0)
    budget = objectif + bonus
    return {"objectif_kcal": objectif, "bonus_kcal": bonus, "budget_kcal": budget,
            "deficit_kcal": None if depense is None else depense - budget}


# libellés du lot v7, regroupés : ceux de Fable (carte t_a6f5023b, commentaire 2/4), mot pour mot, les niveaux
# d'activité nommés par leur libellé dans Merlin (« × 1,55 » → « Modérément actif », comme Fable le demande)
LIBELLES_V7 = {
    # écran du jour
    "puce": "+{bonus} activité",
    "puce_max": "+{bonus} activité (max)",
    "ligne_objectif": "Objectif {objectif} + {bonus} activité = {budget} kcal",
    "detail_bonus": "{quand} : {actif} kcal d'activité. Ta référence : {reference}. Merlin ajoute la moitié de "
                    "l'écart : +{bonus} kcal.",
    "detail_plafonne": "Grosse journée : {actif} kcal d'activité pour une référence de {reference}. Le bonus "
                       "s'arrête à 300 kcal, parce que la montre peut se tromper. Si tu as faim, mange.",
    "detail_ordinaire": "Activité du jour : {actif} kcal, dans tes habitudes.",
    "historique_court": "Bonus d'activité : Merlin apprend ton rythme, encore {jours_manquants} jour{s}.",
    "pas_de_donnee_du_jour": "Activité : en attente de ta montre.",
    "donnees_perimees": "Pas de données Santé depuis {jours} jours : bonus d'activité en pause.",
    "valeur_aberrante": "Donnée d'activité illisible aujourd'hui : pas de bonus.",
    "plan_bonus": " · {puce}",
    "journee_exceptionnelle": "Journée très active : pas de rattrapage proposé.",
    "exces_bonus": " (bonus d'activité compris)",
    # écran Semaine
    "semaine_bonus": "Bonus d'activité cette semaine : +{kcal} kcal sur {jours} jour{s}",
    "palier_adapte": "Sur 4 semaines : dépense réelle d'environ {depense} kcal par jour. Ton niveau « {libelle} » colle.",
    "ecart_incertain": "Sur 4 semaines : dépense réelle d'environ {depense} kcal par jour, mais tes pesées varient "
                       "trop pour trancher. Merlin attend.",
    "pesees_insuffisantes": "Bilan des 4 semaines : il manque des pesées ({pesees} sur 8, étalées sur 3 semaines).",
    "repas_incomplets": "Bilan des 4 semaines : il manque des journées saisies ({jours} sur 24).",
    "amorce": "Bilan des 4 semaines : disponible à partir du {date}.",
    # proposition du lundi
    "titre_hausse": "Tu dépenses plus que prévu",
    "titre_baisse": "Tu dépenses moins que prévu",
    "texte_hausse": "Sur 4 semaines, tu as mangé {mange} kcal par jour en moyenne et {perdu} {perte} kg. Ça correspond "
                    "à une dépense d'environ {observee} kcal par jour. Merlin comptait {comptee}. Avec le niveau "
                    "« {libelle_vers} », ton objectif passerait de {objectif_de} à {objectif_vers} kcal.",
    "texte_baisse": "Sur 4 semaines, tu as mangé {mange} kcal par jour en moyenne et {perdu} {perte} kg. Ça correspond "
                    "à une dépense d'environ {observee} kcal par jour. Merlin comptait {comptee}. La formule de départ "
                    "est une estimation, la balance la corrige : rien à voir avec tes efforts. Avec le niveau "
                    "« {libelle_vers} », ton objectif passerait de {objectif_de} à {objectif_vers} kcal.",
    "accepter": "Passer à « {libelle_vers} »",
    "refuser": "Garder « {libelle_de} »",
    "sans_reponse": "Sans réponse, rien ne change.",
    "accepte": "C'est fait : niveau « {libelle_vers} », objectif {objectif_vers} kcal. Tu peux revenir en arrière "
               "pendant 4 semaines.",
    "refuse": "C'est noté : on garde « {libelle_de} ». Merlin n'en reparle pas avant 4 semaines.",
    "revenir": "Revenir à « {libelle_de} »",
    "annule": "Revenu à « {libelle_de} ». Objectif : {objectif_de} kcal.",
    "rattrapage_recalcule": " Ton rattrapage du {jour} a été recalculé.",
    # réglages
    "interrupteur": "Bonus d'activité",
    "interrupteur_aide": "Ajoute à l'objectif la moitié de l'activité au-dessus de ton habitude, jusqu'à 300 kcal.",
}


def _entier_fr(v) -> str:
    """1812.25 → « 1 812 » (espace fine insécable, comme l'appli)."""
    return f"{round(v):,}".replace(",", "\u202f")


def _decimal_fr(v) -> str:
    return f"{v:.1f}".replace(".", ",")


def textes_activite(b: dict, objectif_kcal, budget_kcal, *, actif=None, heures=None, ce_jour: bool = True) -> dict:
    """Ce que l'écran du jour dit du bonus (libellés de Fable) : ``puce`` (« +110 activité »), ``ligne`` (« Objectif
    1 800 + 110 activité = 1 910 kcal »), ``etat`` (ligne grise discrète sous l'anneau, le jour même seulement) et
    ``detail`` (« Comment Merlin calcule »). Un jour calme, coupé ou sans Apple Santé : rien sur l'écran. ``actif`` :
    l'énergie active du jour ; ``heures`` : depuis la dernière réception d'Apple Santé."""
    L = LIBELLES_V7
    out = {"puce": None, "ligne": None, "etat": None, "detail": None}
    cause = b.get("cause")
    if objectif_kcal is None or cause is None:
        return out
    v = {"bonus": b.get("bonus", 0), "objectif": _entier_fr(objectif_kcal),
         "budget": _entier_fr(budget_kcal if budget_kcal is not None else objectif_kcal),
         "actif": _entier_fr(actif) if isinstance(actif, (int, float)) else "—",
         "reference": _entier_fr(b["reference"]) if b.get("reference") is not None else "—",
         "quand": "Aujourd'hui" if ce_jour else "Ce jour-là"}
    if cause in ("bonus", "bonus_plafonne"):
        out["puce"] = (L["puce_max"] if cause == "bonus_plafonne" else L["puce"]).format(**v)
        out["ligne"] = L["ligne_objectif"].format(**v)
        out["detail"] = (L["detail_plafonne"] if cause == "bonus_plafonne" else L["detail_bonus"]).format(**v)
    elif cause == "jour_ordinaire" and isinstance(actif, (int, float)):
        out["detail"] = L["detail_ordinaire"].format(**v)
    elif cause == "historique_court":
        n = b.get("jours_manquants") or 1
        out["detail"] = L["historique_court"].format(jours_manquants=n, s="s" if n > 1 else "")
    elif cause == "pas_de_donnee_du_jour" and ce_jour:
        out["detail"] = L["pas_de_donnee_du_jour"]
    elif cause == "donnees_perimees":
        h = heures
        out["detail"] = L["donnees_perimees"].format(jours=max(2, int(h // 24)) if isinstance(h, (int, float)) else 2)
    elif cause == "valeur_aberrante":
        out["detail"] = L["valeur_aberrante"]
    if ce_jour and cause in ("historique_court", "pas_de_donnee_du_jour", "donnees_perimees", "valeur_aberrante"):
        out["etat"] = out["detail"]
    return out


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
