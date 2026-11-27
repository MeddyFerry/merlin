"""Moments de Merlin (lot web v3, direction artistique demandée par Meddy le 26/11).

« Au lieu d'afficher uniquement des écrans de formulaire, introduis des moments. » Ce module décide,
sans E/S, de ce qui se fête ou se signale après une action ; l'appli ne fait que l'afficher.

- Un moment ne se déclenche qu'au **passage** d'un seuil (avant : non, après : oui), donc une seule fois
  pour ce passage ; le serveur n'en rend aucun pour un réessai d'ajout (même `id_client`).
- La liste rendue est triée par importance : événement (série, jalon de poids) > résultat (cible, protéines)
  > signal neutre (dépassement) > petit encouragement (premier aliment, pesée).
- Chaque moment porte un titre en toutes lettres : la couleur n'est jamais le seul signal (WCAG 1.4.1).
- Le dépassement se dit sans reproche : l'écart, un ton neutre.
- Tons : ``action`` (violet), ``succes`` (menthe), ``attention`` (doré), ``erreur`` (corail), ``info``.
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Iterable, Optional

BANDE = 0.05  # cible du jour atteinte à ± 5 %
SERIES = (3, 7, 30)  # jours d'affilée qui se fêtent


def _entier(v: float) -> str:
    """1812.25 → « 1 812 » (espace fine insécable, comme Intl.NumberFormat fr-FR)."""
    return f"{round(v):,}".replace(",", "\u202f")


def _decimal(v: float) -> str:
    t = f"{v:.1f}".rstrip("0").rstrip(".")
    return t.replace(".", ",")


def etat_jour(cible_kcal: Optional[float], mange_kcal: float) -> str:
    """« sans_cible », « en_cours », « atteinte » (± 5 % de la cible) ou « depasse » (au-delà de + 5 %)."""
    if not cible_kcal or cible_kcal <= 0:
        return "sans_cible"
    if mange_kcal > cible_kcal * (1 + BANDE) + 1e-9:
        return "depasse"
    if mange_kcal >= cible_kcal * (1 - BANDE) - 1e-9:
        return "atteinte"
    return "en_cours"


def proteines_atteintes(cible_g: Optional[float], proteines_g: float) -> bool:
    return bool(cible_g) and proteines_g >= cible_g - 1e-9  # type: ignore[operator]


BANDE_MACROS = 0.10  # lipides et glucides : cible atteinte de 90 à 110 % (lot web v4)


def etat_macro(cible: Optional[float], consomme: float, *, minimum: bool = False) -> str:
    """État d'une pastille du hub : « sans_cible », « en_cours », « atteinte », ou « au_dela » (au-dessus de la
    bande, dit sans reproche). ``minimum`` : une cible à atteindre au moins (les protéines), jamais « au_dela »."""
    if not cible or cible <= 0:
        return "sans_cible"
    if minimum:
        return "atteinte" if proteines_atteintes(cible, consomme) else "en_cours"
    if consomme > cible * (1 + BANDE_MACROS) + 1e-9:
        return "au_dela"
    return "atteinte" if consomme >= cible * (1 - BANDE_MACROS) - 1e-9 else "en_cours"


def serie(jours_notes: Iterable, jusqu_a: date) -> int:
    """Jours d'affilée avec au moins un aliment noté, en finissant par ``jusqu_a`` (dates ou AAAA-MM-JJ)."""
    jours = {j if isinstance(j, date) else date.fromisoformat(j) for j in jours_notes}
    n, j = 0, jusqu_a
    while j in jours:
        n += 1
        j -= timedelta(days=1)
    return n


def _nb_lignes(j: dict) -> int:
    if "nb_lignes" in j:
        return int(j["nb_lignes"])
    return sum(len(r["lignes"]) for r in (j.get("repas") or {}).values())


def resume_jour(j: dict) -> dict:
    """Champs d'état ajoutés à la réponse du jour : l'appli colore l'anneau, le badge et le bandeau d'après eux."""
    etat = etat_jour(j.get("cible_kcal"), j["mange_kcal"])
    return {"etat": etat, "proteines_atteintes": proteines_atteintes(j.get("cible_proteines_g"), j["proteines_g"]),
            "ecart_kcal": round(j["mange_kcal"] - j["cible_kcal"]) if etat == "depasse" else None,
            "nb_lignes": _nb_lignes(j)}


POINTS = ("vide", "rempli", "atteinte", "prevu")  # point d'un jour du bandeau semaine (lot web v5)


def point_jour(j: dict, lignes: list[dict], *, futur: bool) -> str:
    """Point d'un jour du bandeau semaine et du calendrier (lot web v5) : « vide » (rien de noté), « prevu » (jour à
    venir, ou seulement des repas prévus pas encore confirmés), « atteinte » (cible du jour atteinte à ± 5 %) ou
    « rempli »."""
    if not lignes:
        return "vide"
    if futur or all(x.get("prevu") for x in lignes):
        return "prevu"
    return "atteinte" if etat_jour(j.get("cible_kcal"), j["mange_kcal"]) == "atteinte" else "rempli"


def apres_ajout(avant: dict, apres: dict, *, serie_jours: int = 0) -> list[dict]:
    """Moments d'un ajout. ``avant`` et ``apres`` : le jour (cible_kcal, mange_kcal, proteines_g,
    cible_proteines_g, nb_lignes ou repas) ; ``serie_jours`` : jours d'affilée finissant ce jour-là si c'est
    aujourd'hui (0 sinon)."""
    out: list[dict] = []
    premier = _nb_lignes(avant) == 0 and _nb_lignes(apres) > 0
    if premier and serie_jours in SERIES:
        out.append({"type": "serie", "ton": "attention", "jours": serie_jours,
                    "titre": f"{serie_jours} jours d'affilée",
                    "texte": f"Tu as noté tes repas {serie_jours} jours de suite."})
    cible = apres.get("cible_kcal")
    e_avant, e_apres = etat_jour(cible, avant["mange_kcal"]), etat_jour(cible, apres["mange_kcal"])
    if e_apres == "atteinte" and e_avant != "atteinte":
        out.append({"type": "cible", "ton": "succes", "titre": "Cible du jour atteinte",
                    "texte": f"{_entier(apres['mange_kcal'])} kcal pour {_entier(cible)}, à 5 % près."})
    cp = apres.get("cible_proteines_g")
    if proteines_atteintes(cp, apres["proteines_g"]) and not proteines_atteintes(cp, avant["proteines_g"]):
        out.append({"type": "proteines", "ton": "succes", "titre": "Protéines atteintes",
                    "texte": f"{_entier(apres['proteines_g'])} g pour {_entier(cp)} g visés."})
    if e_apres == "depasse" and e_avant != "depasse":
        ecart = round(apres["mange_kcal"] - cible)
        out.append({"type": "depassement", "ton": "erreur", "ecart_kcal": ecart,
                    "titre": f"{_entier(ecart)} kcal au-dessus de ta cible",
                    "texte": "Une journée ne fait pas la semaine."})
    if premier and serie_jours not in SERIES:
        out.append({"type": "premier", "ton": "action", "titre": "Bien commencé",
                    "texte": "Premier aliment de la journée."})
    return out


def apres_pesee(poids_avant: list[float], poids_kg: float, objectif: Optional[str]) -> list[dict]:
    """Moments d'une pesée. ``poids_avant`` : pesées précédentes, dans l'ordre (la première est le départ).
    Un jalon par kilo perdu depuis le départ, quand l'objectif est de perdre ; seul compte le record :
    remonter puis redescendre au même kilo n'en fait pas un nouveau."""
    if objectif == "perdre" and poids_avant:
        depart, record = poids_avant[0], min(poids_avant)
        avant = math.floor(round(depart - record, 3))
        apres = math.floor(round(depart - poids_kg, 3))
        if apres >= 1 and apres > avant:
            return [{"type": "jalon", "ton": "attention", "kg": apres, "titre": f"{apres} kg de moins",
                     "texte": f"Pesée notée : {_decimal(poids_kg)} kg, depuis {_decimal(depart)} kg au départ."}]
    return [{"type": "pesee", "ton": "attention", "poids_kg": poids_kg, "titre": "Pesée notée",
             "texte": f"{_decimal(poids_kg)} kg"}]


def bilan_semaine(jours: list[dict], cible_proteines_g: Optional[float], pesees: list[dict],
                  poids_avant: Optional[float]) -> Optional[dict]:
    """Carte du lundi : la semaine écoulée (``jours`` : 7 jours de ``Donnees.semaine``, du lundi au dimanche ;
    ``pesees`` : pesées de la semaine dans l'ordre ; ``poids_avant`` : dernière pesée d'avant la semaine).
    Rien si aucun jour n'a été noté."""
    notes = [j for j in jours if j["lignes"]]
    if not notes:
        return None
    cible = jours[-1].get("cible_kcal")
    reference = poids_avant if poids_avant is not None else (pesees[0]["poids_kg"] if len(pesees) > 1 else None)
    variation = round(pesees[-1]["poids_kg"] - reference, 1) if pesees and reference is not None else None
    return {
        "du": jours[0]["date"], "au": jours[-1]["date"],
        "jours_notes": len(notes),
        "moyenne_kcal": sum(j["mange_kcal"] for j in notes) / len(notes),
        "cible_kcal": cible,
        "jours_dans_cible": sum(1 for j in notes if etat_jour(cible, j["mange_kcal"]) == "atteinte"),
        "jours_proteines": sum(1 for j in notes if proteines_atteintes(cible_proteines_g, j["proteines_g"])),
        "variation_kg": variation,
    }
