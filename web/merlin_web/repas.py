"""Repas à reprendre (lot web v4, demande de Meddy du 27/11). Module pur, sans entrée-sortie.

« Dupliquer facilement un repas existant […] Copier le repas du midi, copier un repas récent, ou directement
suggérer les repas les plus fréquemment utilisés. L'objectif est de réduire au maximum la saisie manuelle. »

- Un repas est l'ensemble des lignes d'un jour et d'un moment (matin, midi, collation, soir) ; deux repas sont
  « les mêmes » quand ils contiennent le même ensemble d'aliments (clés du catalogue), quelles que soient les
  quantités.
- « Hier » : le même moment, la veille du jour affiché, s'il n'est pas vide.
- Récents : les 5 derniers repas distincts mangés (jusqu'à aujourd'hui, jamais un repas préparé pour plus tard),
  du plus récent au plus ancien, sur 60 jours ; ni le repas visé, ni le même ensemble que « hier ».
- Habituels : un ensemble d'au moins deux aliments mangé au moins deux fois sur les 30 derniers jours ; quantités
  moyennes, par aliment ; classés par nombre de fois, puis ceux du moment visé, puis les plus récents. Un ensemble
  déjà montré (hier, récents) n'est pas répété : le récent porte alors son nombre de fois.
- Chaque ligne proposée garde l'identifiant de la ligne du journal d'où elle vient (`source_id`) : la copie
  recopie les valeurs enregistrées dans le journal, pas celles du catalogue du jour.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Iterable, Optional

RANG_REPAS = {"matin": 0, "midi": 1, "collation": 2, "soir": 3}  # ordre dans la journée
JOURS_RECENTS = 60
JOURS_HABITUELS = 30
MAX_RECENTS = 5
MAX_HABITUELS = 3
FOIS_MIN = 2
NOMS_MAX = 3


def _court(nom: str) -> str:
    """« Riz basmati, cuit, sans sel ajouté » → « Riz basmati »."""
    return (nom or "").split(",")[0].strip() or nom


def resume(lignes: Iterable[dict]) -> str:
    noms = [_court(x["nom"]) for x in lignes]
    texte = ", ".join(noms[:NOMS_MAX])
    return texte + (f" + {len(noms) - NOMS_MAX}" if len(noms) > NOMS_MAX else "")


def _kcal(ligne: dict, quantite: float) -> Optional[float]:
    e = ligne.get("energie_kcal_100g")
    return None if e is None else e * quantite / 100.0


def _proposee(ligne: dict, quantite: float) -> dict:
    p = ligne.get("proteines_g_100g")
    return {"source_id": ligne["id"], "cle": ligne["cle"], "nom": ligne["nom"], "marque": ligne.get("marque"),
            "unite": ligne.get("unite") or "g", "quantite": quantite, "energie_kcal_100g": ligne.get("energie_kcal_100g"),
            "energie_kcal": _kcal(ligne, quantite), "proteines_g": None if p is None else p * quantite / 100.0}


def _total(lignes: list[dict]) -> float:
    return sum(x["energie_kcal"] for x in lignes if x["energie_kcal"] is not None)


def grouper(lignes: Iterable[dict]) -> list[dict]:
    """Lignes du journal → repas {jour, repas, lignes, ensemble}, du plus récent au plus ancien (jour, puis moment
    de la journée, du soir au matin)."""
    par: dict[tuple, list] = {}
    for x in lignes:
        par.setdefault((x["jour"], x["repas"]), []).append(x)
    out = [{"jour": j, "repas": r, "lignes": sorted(ls, key=lambda x: x["id"]),
            "ensemble": frozenset(x["cle"] for x in ls)} for (j, r), ls in par.items()]
    out.sort(key=lambda m: (m["jour"], RANG_REPAS.get(m["repas"], 9)), reverse=True)
    return out


def _carte(type_: str, m: dict, lignes: list[dict], fois: Optional[int] = None) -> dict:
    return {"type": type_, "jour": m["jour"], "repas": m["repas"], "lignes": lignes, "energie_kcal": _total(lignes),
            "resume": resume(lignes), "fois": fois}


def _telle_quelle(type_: str, m: dict, fois: Optional[int] = None) -> dict:
    return _carte(type_, m, [_proposee(x, x["quantite"]) for x in m["lignes"]], fois)


def _habituels(repas: list[dict], aujourdhui: date, repas_vise: Optional[str]) -> list[dict]:
    debut = (aujourdhui - timedelta(days=JOURS_HABITUELS - 1)).isoformat()
    fin = aujourdhui.isoformat()
    groupes: dict[frozenset, list] = {}
    for m in repas:  # du plus récent au plus ancien
        if debut <= m["jour"] <= fin and len(m["ensemble"]) >= 2:
            groupes.setdefault(m["ensemble"], []).append(m)
    out = []
    for ensemble, ms in groupes.items():
        if len(ms) < FOIS_MIN:
            continue
        dernier = ms[0]
        lignes = []
        vus = set()
        for x in dernier["lignes"]:  # ordre de la dernière fois ; une ligne par aliment, quantité moyenne
            if x["cle"] in vus:
                continue
            vus.add(x["cle"])
            q = sum(sum(y["quantite"] for y in m["lignes"] if y["cle"] == x["cle"]) for m in ms) / len(ms)
            lignes.append(_proposee(x, q))
        c = _carte("habituel", dernier, lignes, len(ms))
        c["_meme_moment"] = sum(1 for m in ms if m["repas"] == repas_vise)
        c["_ensemble"] = ensemble
        out.append(c)
    out.sort(key=lambda c: (c["fois"], c["_meme_moment"], c["jour"]), reverse=True)
    return out


def _propre(c: dict) -> dict:
    return {k: v for k, v in c.items() if not k.startswith("_")}


def suggestions(repas: list[dict], jour: date, repas_vise: str, aujourdhui: date) -> dict:
    """``repas`` : sortie de grouper(), sur assez de jours (60 avant aujourd'hui, et la veille du jour affiché)."""
    veille = (jour - timedelta(days=1)).isoformat()
    vise = (jour.isoformat(), repas_vise)
    fin = aujourdhui.isoformat()
    debut = (aujourdhui - timedelta(days=JOURS_RECENTS - 1)).isoformat()
    hier_m = next((m for m in repas if (m["jour"], m["repas"]) == (veille, repas_vise)), None)
    habituels = _habituels(repas, aujourdhui, repas_vise)
    fois = {c["_ensemble"]: c["fois"] for c in habituels}
    montres = set()
    hier = None
    if hier_m and hier_m["jour"] <= fin:
        hier = _telle_quelle("hier", hier_m, fois.get(hier_m["ensemble"]))
        montres.add(hier_m["ensemble"])
    recents = []
    for m in repas:
        if len(recents) >= MAX_RECENTS:
            break
        if not debut <= m["jour"] <= fin or (m["jour"], m["repas"]) == vise or m["ensemble"] in montres:
            continue
        montres.add(m["ensemble"])
        recents.append(_telle_quelle("recent", m, fois.get(m["ensemble"])))
    hab = [_propre(c) for c in habituels if c["_ensemble"] not in montres][:MAX_HABITUELS]
    return {"hier": hier, "recents": recents, "habituels": hab}


def comme_habitude(repas: list[dict], lignes_du_repas: list[dict], aujourdhui: date, repas_vise: str) -> Optional[dict]:
    """Après le premier aliment d'un repas : le reste du meilleur habituel qui le contient, ou None."""
    cles = {x["cle"] for x in lignes_du_repas}
    if len(lignes_du_repas) != 1:
        return None
    for c in _habituels(repas, aujourdhui, repas_vise):
        if cles < c["_ensemble"]:
            reste = [x for x in c["lignes"] if x["cle"] not in cles]
            return {"type": "habitude", "jour": c["jour"], "repas": c["repas"], "fois": c["fois"], "lignes": reste,
                    "energie_kcal": _total(reste), "resume": resume(reste)}
    return None
