"""Données d'Apple Santé reçues par POST /api/sante (lot web v4, demande de Meddy du 27/11). Module pur.

Une web app ne lit pas HealthKit : c'est le téléphone qui envoie. Deux formats sont lus.

1. L'export « REST API » de l'appli Health Auto Export, format JSON, version 2. Source : documentation officielle,
   help.healthyapps.dev, pages « Sync Apple Health Data to REST API » et « JSON Export Format - Health Metrics »
   (mises à jour le 31/10/2026) :
     {"data": {"metrics": [{"name": "step_count", "units": "count",
                            "data": [{"qty": 8500, "date": "2024-02-06 14:30:00 -0800", "source": "Apple Watch"}]}],
               "workouts": [...]}}
   Noms en snake_case du nom affiché (« Active Energy » → active_energy, « Basal Energy Burned » →
   basal_energy_burned, « Step Count » → step_count, « Weight & Body Mass » → weight_body_mass) ; date au format
   `yyyy-MM-dd HH:mm:ss Z`, dont le décalage dit le fuseau du téléphone. Le jour retenu est celui du téléphone
   (comme pour une pesée). Les points d'un même jour s'additionnent (énergie, pas) ; pour le poids, le plus tardif
   du jour.
2. Le format simple d'un raccourci iOS (« Obtenir le contenu de l'URL », corps JSON) :
     {"date": "AAAA-MM-JJ" (facultatif : aujourd'hui), "energie_active_kcal": 512, "energie_repos_kcal": 1650,
      "pas": 8432, "poids_kg": 84.2}   ou   {"jours": [{"date": …, …}, …]}
   Un nombre vient en JSON ou en texte : virgule ou point décimal (« 512,5 »), espaces de milliers (« 8 432 »), et
   son unité s'il le faut, lue et convertie (relecture v4, m4) : kcal ou kJ pour l'énergie (« 2000 kJ » → 478 kcal),
   kg, lb ou g pour le poids (« 185 lb » → 83,9 kg), rien ou « pas » pour les pas. Toute autre unité (« 13 st »,
   « 300 W ») est écartée et comptée (« unité inconnue »). Les pas sont un nombre entier : « 8,432 » et « 8.432 » s'y
   lisent 8 432 (milliers à l'anglaise) ; une énergie écrite ainsi (« 2,000 kcal ») est ambiguë, donc écartée et
   comptée ; un poids garde sa virgule décimale (« 84,215 »).

Unités converties : kJ → kcal (÷ 4,184), lb → kg (× 0,45359237), g → kg. Une valeur hors bornes (un entier géant de
400 chiffres compris : jamais une erreur interne, relecture v4, m3), une date impossible ou plus loin que demain, une
mesure ou une unité inconnue sont écartées (dites dans `ignores`) ; un corps sans structure lisible lève
CorpsInvalide.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Optional

CORPS_MAX = 1024 * 1024  # 1 Mio : un export de plusieurs jours, résumé par jour, tient très largement
POINTS_MAX = 50_000
JOURS_MAX = 400
DATE_MIN = date(2000, 1, 1)
CHAMPS = ("energie_active_kcal", "energie_repos_kcal", "pas", "poids_kg")
CUMULES = ("energie_active_kcal", "energie_repos_kcal", "pas")
BORNES = {"energie_active_kcal": (0.0, 20000.0), "energie_repos_kcal": (0.0, 10000.0), "pas": (0.0, 200000.0),
          "poids_kg": (30.0, 300.0)}
METRIQUES = {"active_energy": "energie_active_kcal", "active_energy_burned": "energie_active_kcal",
             "basal_energy_burned": "energie_repos_kcal", "resting_energy": "energie_repos_kcal",
             "step_count": "pas", "weight_body_mass": "poids_kg", "body_mass": "poids_kg", "weight": "poids_kg"}
UNITES = {"energie_active_kcal": {"kcal": 1.0, "cal": 1.0, "kj": 1 / 4.184},
          "energie_repos_kcal": {"kcal": 1.0, "cal": 1.0, "kj": 1 / 4.184},
          "pas": {"count": 1.0, "steps": 1.0, "": 1.0},
          "poids_kg": {"kg": 1.0, "lb": 0.45359237, "lbs": 0.45359237, "g": 0.001}}
# unités du format simple (texte en minuscules, sans espace) ; « » : pas d'unité écrite
UNITES_SIMPLE = {"energie_active_kcal": {"": 1.0, "kcal": 1.0, "cal": 1.0, "kj": 1 / 4.184},
                 "energie_repos_kcal": {"": 1.0, "kcal": 1.0, "cal": 1.0, "kj": 1 / 4.184},
                 "pas": {"": 1.0, "pas": 1.0, "count": 1.0, "steps": 1.0},
                 "poids_kg": {"": 1.0, "kg": 1.0, "lb": 0.45359237, "lbs": 0.45359237, "g": 0.001}}
GRAND = 1e15  # au-delà, un nombre n'est pas une mesure : écarté (et un entier géant ne lève jamais)
_NOMBRE = re.compile(r"^\s*(-?\d+(?:[.,]\d+)?)\s*$")  # nombre seul
_NOMBRE_UNITE = re.compile(r"^\s*(-?)(\d+)(?:([.,])(\d+))?\s*(\D*?)\s*$")  # nombre, puis son unité éventuelle
_MILLIERS = re.compile(r"(?<=\d)[\s\u00a0\u202f](?=\d)")  # « 8 432 », espace fine insécable comprise


class CorpsInvalide(ValueError):
    """Corps illisible : le message dit pourquoi."""


@dataclass
class Recu:
    jours: dict = field(default_factory=dict)  # date → {champ: valeur}
    ignores: list = field(default_factory=list)


def nombre(v) -> Optional[float]:
    """Nombre JSON, ou texte d'un nombre seul (« 512,5 », « 8 432 ») ; None sinon. Un entier géant rend None
    (écarté), jamais une erreur : math.isfinite et float() lèvent OverflowError sur lui (relecture v4, m3)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return float(v) if abs(v) <= GRAND else None
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, str):
        m = _NOMBRE.match(_MILLIERS.sub("", v[:40]))
        if m:
            return float(m.group(1).replace(",", "."))
    return None


def valeur_simple(v, champ: str) -> tuple[Optional[float], Optional[str]]:
    """Valeur d'un champ du format simple, dans l'unité du champ : (valeur, None) ou (None, raison de l'écart).
    L'unité écrite est lue et convertie ; inconnue, la valeur est écartée (relecture v4, m4)."""
    if not isinstance(v, str):
        n = nombre(v)
        return (n, None) if n is not None else (None, f"{champ} : nombre illisible")
    t = _MILLIERS.sub("", v[:40])
    m = _NOMBRE_UNITE.match(t)
    if not m:
        return None, f"{champ} : nombre illisible"
    signe, entier, sep, decimales, unite = m.groups()
    facteur = UNITES_SIMPLE[champ].get(unite.strip().lower())
    if facteur is None:
        return None, f"{champ} : unité inconnue « {unite.strip()[:12]} »"
    if sep and len(decimales) == 3 and champ != "poids_kg":
        if champ != "pas":
            return None, f"{champ} : « {t.strip()[:20]} » ambigu (milliers ou décimales ?) : écris 2000 ou 2 000"
        texte = entier + decimales  # des pas, nombre entier : « 8,432 » a ses milliers à l'anglaise
    else:
        texte = entier + ("." + decimales if sep else "")
    return float(signe + texte) * facteur, None


def _jour_hae(texte) -> Optional[date]:
    if not isinstance(texte, str) or len(texte) > 40:
        return None
    for f in ("%Y-%m-%d %H:%M:%S %z", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            return datetime.strptime(texte.strip(), f).date()  # le jour du téléphone, dans son propre fuseau
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(texte.strip()).date()
    except ValueError:
        return None


def _jour_simple(texte, aujourdhui: date) -> Optional[date]:
    if texte in (None, ""):
        return aujourdhui
    if not isinstance(texte, str) or not re.match(r"^\d{4}-\d{2}-\d{2}$", texte):
        return _jour_hae(texte)
    try:
        return date.fromisoformat(texte)
    except ValueError:
        return None


def _dans_bornes(champ: str, v: float) -> bool:
    lo, hi = BORNES[champ]
    return lo <= v <= hi


class _Lecteur:
    def __init__(self, aujourdhui: date):
        self.aujourdhui = aujourdhui
        self.recu = Recu()
        self.points = 0
        self.poids_quand: dict = {}

    def ignore(self, raison: str) -> None:
        if len(self.recu.ignores) < 50:
            self.recu.ignores.append(raison)

    def compte(self) -> None:
        self.points += 1
        if self.points > POINTS_MAX:
            raise CorpsInvalide(f"trop de points (plus de {POINTS_MAX}) : envoie moins de jours à la fois")

    def jour_valable(self, j: Optional[date], texte) -> bool:
        if j is None:
            self.ignore(f"date illisible : {str(texte)[:40]}")
            return False
        if not DATE_MIN <= j <= self.aujourdhui + timedelta(days=1):
            self.ignore(f"date hors de la période permise : {j.isoformat()}")
            return False
        if j not in self.recu.jours and len(self.recu.jours) >= JOURS_MAX:
            raise CorpsInvalide(f"trop de jours (plus de {JOURS_MAX}) : envoie moins de jours à la fois")
        return True

    def note(self, j: date, champ: str, v: float, quand: float = 0.0) -> None:
        if not _dans_bornes(champ, v):
            self.ignore(f"{champ} hors bornes ({v:g}) le {j.isoformat()}")
            return
        jour = self.recu.jours.setdefault(j, {})
        if champ in CUMULES:
            jour[champ] = jour.get(champ, 0.0) + v
        else:  # poids : la valeur la plus tardive du jour
            cle = (j, champ)
            if cle not in self.poids_quand or quand >= self.poids_quand[cle]:
                self.poids_quand[cle] = quand
                jour[champ] = v

    def fin(self) -> Recu:
        for j in list(self.recu.jours):
            vals = self.recu.jours[j]
            for champ in CUMULES:
                if champ in vals:
                    if not _dans_bornes(champ, vals[champ]):
                        self.ignore(f"{champ} : total hors bornes le {j.isoformat()}")
                        del vals[champ]
                    elif champ == "pas":
                        vals[champ] = round(vals[champ])
            if not vals:
                del self.recu.jours[j]
        return self.recu


def _lire_hae(donnees: dict, l: _Lecteur) -> None:
    metriques = donnees.get("metrics", [])
    if not isinstance(metriques, list):
        raise CorpsInvalide("data.metrics : liste attendue")
    for m in metriques:
        if not isinstance(m, dict):
            raise CorpsInvalide("data.metrics : objets attendus")
        nom = str(m.get("name") or "")[:60]
        champ = METRIQUES.get(nom)
        if champ is None:
            l.ignore(f"mesure non lue : {nom}")
            continue
        unite = str(m.get("units") or "").strip().lower()
        facteur = UNITES[champ].get(unite)
        if facteur is None:
            l.ignore(f"{nom} : unité inconnue « {unite[:20]} »")
            continue
        points = m.get("data")
        if not isinstance(points, list):
            l.ignore(f"{nom} : data n'est pas une liste")
            continue
        for p in points:
            l.compte()
            if not isinstance(p, dict):
                l.ignore(f"{nom} : point illisible")
                continue
            q = nombre(p.get("qty"))
            if q is None:
                l.ignore(f"{nom} : quantité illisible")
                continue
            texte = p.get("date")
            j = _jour_hae(texte)
            if not l.jour_valable(j, texte):
                continue
            l.note(j, champ, q * facteur, _instant(texte))  # type: ignore[arg-type]


def _instant(texte) -> float:
    """Instant d'un point (secondes UTC), pour garder la pesée la plus tardive d'un jour quel que soit le fuseau."""
    for f in ("%Y-%m-%d %H:%M:%S %z", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            return datetime.strptime(str(texte).strip(), f).timestamp()
        except ValueError:
            pass
    return 0.0


def _lire_simple(jour: dict, l: _Lecteur) -> int:
    """Un jour du format simple ; rend le nombre de valeurs présentes (lues ou écartées)."""
    texte = jour.get("date")
    j = _jour_simple(texte, l.aujourdhui)
    presents = [c for c in CHAMPS if jour.get(c) is not None]
    if not presents or not l.jour_valable(j, texte):
        return len(presents)
    for champ in presents:
        l.compte()
        v, raison = valeur_simple(jour.get(champ), champ)
        if v is None:
            l.ignore(raison or f"{champ} : nombre illisible")
            continue
        l.note(j, champ, v)  # type: ignore[arg-type]
    return len(presents)


def lire(corps, *, aujourdhui: date) -> Recu:
    if not isinstance(corps, dict):
        raise CorpsInvalide("objet JSON attendu")
    l = _Lecteur(aujourdhui)
    if "data" in corps:
        if not isinstance(corps["data"], dict):
            raise CorpsInvalide("data : objet attendu (export Health Auto Export)")
        _lire_hae(corps["data"], l)
    elif "jours" in corps:
        if not isinstance(corps["jours"], list):
            raise CorpsInvalide("jours : liste attendue")
        trouves = 0
        for j in corps["jours"]:
            if not isinstance(j, dict):
                raise CorpsInvalide("jours : objets attendus")
            trouves += _lire_simple(j, l)
        if not trouves:
            raise CorpsInvalide("jours : aucune valeur (energie_active_kcal, energie_repos_kcal, pas, poids_kg)")
    else:
        if not _lire_simple(corps, l):
            raise CorpsInvalide("rien à lire : export Health Auto Export ({\"data\": {\"metrics\": …}}) ou "
                                "energie_active_kcal, energie_repos_kcal, pas, poids_kg")
    return l.fin()
