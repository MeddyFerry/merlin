"""Recherche dans le catalogue (lecture seule) pour la web app.

Ordre voulu (carte du lot web) : Ciqual en tête pour les aliments bruts, puis les
génériques USDA ; pour les produits de marque, Open Food Facts vendus en France,
puis USDA Branded, puis le reste d'Open Food Facts.

Mesure du 26/11 sur la base réelle (4,8 M d'aliments) : la requête du lot 1
(jointure puis tri par source sur toutes les correspondances) prend 4 à 7 s pour
« poulet » ou « lait ». D'où deux voies :
- les génériques (Ciqual + USDA Foundation et SR Legacy, ~11 700 fiches) sont
  gardés en mémoire et classés en Python ;
- les produits de marque passent par l'index plein texte, limité aux N fiches les
  plus pertinentes, puis reclassés par rang de source ; un budget de temps coupe
  une requête trop longue (résultat partiel signalé).
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from pathlib import Path
from typing import Optional

from merlin_catalogue import stockage
from merlin_catalogue.modele import NUTRIMENTS_PRINCIPAUX
from merlin_catalogue.valeurs import code_barres as normaliser_code

from .reserve import Reserve

LOTS_GENERIQUES = ("ciqual", "usda_foundation", "usda_sr_legacy")
RANG_LOT = {"ciqual": 0, "usda_foundation": 1, "usda_sr_legacy": 1, "usda_branded": 3}
RANG_OFF_FRANCE, RANG_OFF_AUTRE, RANG_INCONNU = 2, 4, 5
SOURCE_LIBELLE = {"ciqual": "Ciqual (Anses)", "usda": "USDA FoodData Central", "off": "Open Food Facts"}
CANDIDATS_FTS = 400
BUDGET_S = 3.0
MAX_MOTS = 6

_COLS = ("cle, source, lot, nom_fr, nom_en, marque, code_barres, base, autres, licence, version_source, "
         + ", ".join(NUTRIMENTS_PRINCIPAUX))


def mots(texte: Optional[str]) -> list[str]:
    return re.findall(r"\w+", stockage.normaliser(texte or ""))


def rang(lot: str, autres: Optional[str]) -> int:
    if lot in RANG_LOT:
        return RANG_LOT[lot]
    if lot == "off":
        try:
            pays = (json.loads(autres or "{}") or {}).get("pays") or []
        except (ValueError, AttributeError):
            pays = []
        return RANG_OFF_FRANCE if "en:france" in pays else RANG_OFF_AUTRE
    return RANG_INCONNU


def _position(requete: list[str], nom: list[str]) -> Optional[tuple[int, int]]:
    """Si chaque mot de la requête préfixe un mot du nom : (mots seulement préfixes, position du
    premier mot) ; sinon None. « lait » classe « Lait entier » (mot entier) avant « Laitue »."""
    premier, partiels = 0, 0
    for i, q in enumerate(requete):
        pos = next((j for j, m in enumerate(nom) if m == q), None)
        if pos is None:
            pos = next((j for j, m in enumerate(nom) if m.startswith(q)), None)
            partiels += 1
        if pos is None:
            return None
        if i == 0:
            premier = pos
    return partiels, premier


def public(r: sqlite3.Row | dict) -> dict:
    d = {
        "cle": r["cle"],
        "nom": r["nom_fr"] or r["nom_en"],
        "marque": r["marque"],
        "source": r["source"],
        "source_libelle": SOURCE_LIBELLE.get(r["source"], r["source"]),
        "lot": r["lot"],
        "rang": rang(r["lot"], r["autres"]),
        "code_barres": r["code_barres"],
        "unite": "ml" if (r["base"] or "").lower().startswith("100ml") else "g",
        "licence": r["licence"],
        "version_source": r["version_source"],
    }
    for n in NUTRIMENTS_PRINCIPAUX:
        d[n] = r[n]
    return d


class Catalogue:
    def __init__(self, chemin: Path | str, *, budget_s: float = BUDGET_S):
        if not Path(chemin).is_file():  # sqlite créerait une base vide à la place
            raise FileNotFoundError(f"catalogue introuvable : {chemin}")
        self.chemin = str(chemin)
        self.budget_s = budget_s
        self.reserve = Reserve(lambda: stockage.ouvrir_lecture(self.chemin, check_same_thread=False))
        self.generiques: list[tuple[dict, list[str], list[str]]] = []
        place = ",".join("?" * len(LOTS_GENERIQUES))
        with self.reserve.connexion() as cx:
            for r in cx.execute(
                    f"SELECT {_COLS} FROM aliment WHERE lot IN ({place}) AND energie_kcal IS NOT NULL",
                    LOTS_GENERIQUES):
                self.generiques.append((public(r), mots(r["nom_fr"]), mots(r["nom_en"])))

    def fermer(self) -> None:
        self.reserve.fermer()

    # --- recherche
    def _generiques(self, q: list[str]) -> list[tuple]:
        out = []
        for d, fr, en in self.generiques:
            pos, langue, nom = _position(q, fr), 0, fr
            if pos is None:
                pos, langue, nom = _position(q, en), 1, en
            if pos is not None:
                out.append(((d["rang"], langue, *pos, len(nom), len(d["nom"] or "")), d))
        out.sort(key=lambda x: x[0])
        return [d for _, d in out]

    def _marques(self, q: list[str]) -> tuple[list[dict], bool]:
        utiles = [m for m in q if len(m) >= 2][:MAX_MOTS]
        if not utiles or max(len(m) for m in utiles) < 3:
            return [], False
        requete = " ".join(f'"{m}"*' for m in utiles)
        with self.reserve.connexion() as cx:
            return self._marques_sql(cx, requete, utiles)

    def _marques_sql(self, cx: sqlite3.Connection, requete: str, utiles: list[str]) -> tuple[list[dict], bool]:
        fin = time.monotonic() + self.budget_s
        cx.set_progress_handler(lambda: 1 if time.monotonic() > fin else 0, 20000)
        try:
            cles = [r[0] for r in cx.execute(
                "SELECT cle FROM aliment_fts WHERE aliment_fts MATCH ? ORDER BY rank LIMIT ?",
                (requete, CANDIDATS_FTS))]
            if not cles:
                return [], False
            rows = cx.execute(
                f"SELECT {_COLS} FROM aliment WHERE cle IN ({','.join('?' * len(cles))}) "
                f"AND energie_kcal IS NOT NULL AND lot NOT IN ({','.join('?' * len(LOTS_GENERIQUES))})",
                (*cles, *LOTS_GENERIQUES)).fetchall()
        except sqlite3.OperationalError as e:
            if "interrupt" in str(e).lower():
                return [], True
            raise
        finally:
            cx.set_progress_handler(None, 0)
        ordre = {c: i for i, c in enumerate(cles)}
        classes = []
        for r in rows:
            d = public(r)
            pos = _position(utiles, mots(d["nom"]))
            classes.append(((d["rang"], *((99, 99) if pos is None else pos), ordre[d["cle"]]), d))
        classes.sort(key=lambda x: x[0])
        vus, out = set(), []
        for _, d in classes:
            k = (stockage.normaliser(d["nom"] or ""), stockage.normaliser(d["marque"] or ""),
                 round(d["energie_kcal"] or 0))
            if k not in vus:
                vus.add(k)
                out.append(d)
        return out, False

    def chercher_detail(self, requete: str, limite: int = 30) -> dict:
        limite = max(1, min(int(limite), 60))
        q = mots(requete)[:MAX_MOTS]
        if not q:
            return {"resultats": [], "partiel": False}
        gen = self._generiques(q)
        marques, partiel = self._marques(q)
        part_gen = gen[:max(limite // 2, limite - len(marques))]
        return {"resultats": (part_gen + marques)[:limite], "partiel": partiel}

    def chercher(self, requete: str, limite: int = 30) -> list[dict]:
        return self.chercher_detail(requete, limite)["resultats"]

    # --- fiches
    def aliment(self, cle: str) -> Optional[dict]:
        if not isinstance(cle, str) or len(cle) > 64:
            return None
        with self.reserve.connexion() as cx:
            r = cx.execute(f"SELECT {_COLS} FROM aliment WHERE cle = ?", (cle,)).fetchone()
        return public(r) if r else None

    def par_code(self, code: str) -> Optional[dict]:
        c = normaliser_code(code) if isinstance(code, str) and len(code) <= 32 else None
        if c is None:
            return None
        with self.reserve.connexion() as cx:
            rows = cx.execute(
                f"SELECT {_COLS} FROM aliment WHERE code_barres = ? AND energie_kcal IS NOT NULL", (c,)).fetchall()
        if not rows:
            return None
        return min((public(r) for r in rows), key=lambda d: d["rang"])
