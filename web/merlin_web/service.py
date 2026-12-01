"""Fonction de service unique du journal (lot web v5) : toutes les données d'une période, jour par jour.

`journal(donnees, uid, du, au)` rend, pour chaque jour : repas et lignes (prévus compris, colonne « prévu »), macros
mangées et visées, poids du jour et pesées, énergie active et au repos, pas, point du bandeau semaine. L'API
(`GET /api/journal`, `GET /api/semaine?lundi=`), l'export (CSV, Excel, JSON) et, au lot 4, le serveur MCP passent par
elle : un seul calcul, les mêmes chiffres partout. Lecture seule.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from . import moments
from . import repas as repas_mod
from .calcul import macros_du_profil
from .donnees import CHAMPS_SANTE, REPAS, Donnees

JOURS_MAX = 366  # une période jour par jour (avec les jours vides) : un an au plus


def _somme(valeurs) -> float:
    return sum(v for v in valeurs if v is not None)


def _bornes_des_donnees(donnees: Donnees, uid: int) -> tuple[Optional[date], Optional[date]]:
    """Premier et dernier jour où quelque chose est noté (journal, pesée, Apple Santé)."""
    with donnees.reserve.connexion() as cx:
        r = cx.execute("""SELECT MIN(d), MAX(f) FROM (
                            SELECT MIN(jour) AS d, MAX(jour) AS f FROM journal WHERE user_id = ?
                            UNION ALL SELECT MIN(jour), MAX(jour) FROM pesee WHERE user_id = ?
                            UNION ALL SELECT MIN(jour), MAX(jour) FROM sante_jour WHERE user_id = ?)""",
                       (uid, uid, uid)).fetchone()
    return (date.fromisoformat(r[0]) if r[0] else None, date.fromisoformat(r[1]) if r[1] else None)


def _sante(donnees: Donnees, uid: int, du: date, au: date) -> dict[str, dict]:
    with donnees.reserve.connexion() as cx:
        rows = cx.execute(f"SELECT jour, {', '.join(CHAMPS_SANTE)} FROM sante_jour WHERE user_id = ? AND jour BETWEEN ? "
                          "AND ?", (uid, du.isoformat(), au.isoformat())).fetchall()
    return {r["jour"]: {c: r[c] for c in CHAMPS_SANTE} for r in rows}


def jour_resume(date_iso: str, lignes: list[dict], pesees: list[dict], sante: Optional[dict], cibles: dict,
                aujourdhui: date) -> dict:
    """Un jour de la période : ce que le bandeau, la vue Semaine, l'export et le MCP en montrent."""
    repas = {}
    for nom in REPAS:
        ls = [x for x in lignes if x["repas"] == nom]
        repas[nom] = {"lignes": ls, "resume": repas_mod.resume(ls), "prevu": bool(ls) and all(x["prevu"] for x in ls),
                      **{n: _somme(x[n] for x in ls) for n in ("energie_kcal", "proteines_g", "lipides_g", "glucides_g")}}
    futur = date.fromisoformat(date_iso) > aujourdhui
    j = {"date": date_iso, "futur": futur, "prevu": any(x["prevu"] for x in lignes), "nb_lignes": len(lignes),
         **{n: _somme(x[n] for x in lignes) for n in ("energie_kcal", "proteines_g", "lipides_g", "glucides_g")},
         "cible_kcal": cibles["cible_kcal"], "cible_base_kcal": cibles.get("cible_base_kcal", cibles["cible_kcal"]),
         "ajustement_kcal": cibles.get("ajustement_kcal", 0.0), "cible_proteines_g": cibles["cible_proteines_g"],
         "cible_lipides_g": cibles["lipides_g"], "cible_glucides_g": cibles["glucides_g"], "repas": repas,
         "poids_kg": pesees[-1]["poids_kg"] if pesees else None, "pesees": pesees, "sante": sante}
    j["mange_kcal"] = j["energie_kcal"]
    j["etat"] = moments.etat_jour(j["cible_kcal"], j["mange_kcal"])
    j["point"] = moments.point_jour(j, lignes, futur=futur)
    return j


def journal(donnees: Donnees, uid: int, du: Optional[date], au: Optional[date], *, aujourdhui: date,
            jours_vides: bool = True) -> dict:
    """Toutes les données de ``du`` à ``au`` (bornes comprises), jour par jour, dans l'ordre. Une borne absente : le
    premier ou le dernier jour noté. ``jours_vides`` : chaque jour de la période, même sans rien (bandeau, Semaine,
    calendrier ; ``JOURS_MAX`` jours au plus) ; sinon, seulement les jours où quelque chose est noté (export).
    Lève ValueError pour une période à l'envers ou trop longue."""
    if du is None or au is None:
        d0, f0 = _bornes_des_donnees(donnees, uid)
        du, au = du or d0, au or f0
    base = {"du": du.isoformat() if du else None, "au": au.isoformat() if au else None,
            "aujourdhui": aujourdhui.isoformat(), "jours": []}
    if du is None or au is None:
        return base  # rien de noté
    if au < du:
        raise ValueError("période : « du » après « au »")
    n = (au - du).days + 1
    if jours_vides and n > JOURS_MAX:
        raise ValueError(f"période : {JOURS_MAX} jours au plus")
    profil = donnees.lire_profil(uid)
    m = macros_du_profil(profil)
    cibles = {"cible_kcal": profil["cible_kcal"] if profil else None,
              "cible_proteines_g": profil["cible_proteines_g"] if profil else None,
              "lipides_g": m["lipides_g"], "glucides_g": m["glucides_g"]}
    lignes, pesees = {}, {}
    for x in donnees.journal_periode(uid, du, au):
        lignes.setdefault(x["jour"], []).append(x)
    for p in donnees.pesees(uid, du, au):
        pesees.setdefault(p["jour"], []).append(p)
    sante = _sante(donnees, uid, du, au)
    if jours_vides:
        dates = [(du + timedelta(days=i)).isoformat() for i in range(n)]
    else:
        dates = sorted(set(lignes) | set(pesees) | set(sante))
    # lot web v6 : objectif ajusté par un rattrapage accepté, jour par jour (le même chiffre que l'écran du jour)
    adj = donnees.ajustements_jours(uid, profil, aujourdhui) if profil else {}

    def cibles_du(d: str) -> dict:
        retrait = adj.get(d, {}).get("kcal", 0.0)
        if not retrait or cibles["cible_kcal"] is None:
            return cibles
        return {**cibles, "cible_kcal": cibles["cible_kcal"] - retrait, "cible_base_kcal": cibles["cible_kcal"],
                "ajustement_kcal": -retrait}
    base["jours"] = [jour_resume(d, lignes.get(d, []), pesees.get(d, []), sante.get(d), cibles_du(d), aujourdhui)
                     for d in dates]
    return base
