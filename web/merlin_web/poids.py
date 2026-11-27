"""Suivi du poids (lot web v4, demande de Meddy du 27/11). Module pur, sans entrée-sortie.

« Pour le poids, suivi dans le temps avec la pesée quotidienne et une visualisation simple de l'évolution : poids
actuel, tendance et progression vers l'objectif. »

- Une valeur par jour : la dernière pesée du jour (la saisie manuelle prime déjà sur Santé à l'écriture).
- Tendance : moyenne des 7 derniers jours pesés (aujourd'hui compris), comparée à celle des 7 jours d'avant ; rien
  sans pesée dans l'une des deux fenêtres (pas de tendance inventée).
- Progression : depuis la première pesée (le départ, comme pour les jalons du lot v3) vers le poids visé :
  « −3,4 kg sur −10 ». Pas de progression pour « garder ».
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

PERIODES = (30, 90)
FENETRE = 7


def par_jour(pesees: list[dict]) -> list[dict]:
    """Pesées dans l'ordre chronologique → une par jour (la dernière), dans l'ordre."""
    jours: dict[str, dict] = {}
    for p in pesees:
        jours[p["jour"]] = {"jour": p["jour"], "poids_kg": p["poids_kg"], "origine": p.get("origine", "manuel")}
    return [jours[j] for j in sorted(jours)]


def moyenne(points: list[dict], du: date, au: date) -> Optional[float]:
    vals = [p["poids_kg"] for p in points if du.isoformat() <= p["jour"] <= au.isoformat()]
    return sum(vals) / len(vals) if vals else None


def resume(pesees: list[dict], aujourdhui: date, *, objectif: Optional[str], poids_vise_kg: Optional[float],
           jours: int = 30) -> dict:
    pts = [p for p in par_jour(pesees) if p["jour"] <= aujourdhui.isoformat()]
    debut = aujourdhui - timedelta(days=jours - 1)
    m7 = moyenne(pts, aujourdhui - timedelta(days=FENETRE - 1), aujourdhui)
    m7_avant = moyenne(pts, aujourdhui - timedelta(days=2 * FENETRE - 1), aujourdhui - timedelta(days=FENETRE))
    actuel = pts[-1] if pts else None
    depart = pts[0] if pts else None
    progression = None
    if actuel and depart and objectif in ("perdre", "muscle") and poids_vise_kg is not None:
        progression = {"fait_kg": round(actuel["poids_kg"] - depart["poids_kg"], 3),
                       "total_kg": round(poids_vise_kg - depart["poids_kg"], 3)}
    return {
        "periode": jours,
        "points": [p for p in pts if p["jour"] >= debut.isoformat()],
        "actuel": actuel,
        "aujourdhui": actuel if actuel and actuel["jour"] == aujourdhui.isoformat() else None,
        "depart": depart,
        "moyenne_7j": m7,
        "moyenne_7j_avant": m7_avant,
        "tendance_kg": None if m7 is None or m7_avant is None else m7 - m7_avant,
        "objectif": objectif,
        "poids_vise_kg": poids_vise_kg,
        "progression": progression,
    }
