"""Données de l'utilisateur : base SQLite séparée du catalogue (mode WAL, délai d'attente).

Un seul utilisateur pour l'instant (Meddy, `user_id` 1), mais chaque table porte
`user_id` pour la suite. Une ligne de journal copie les valeurs de l'aliment au
moment de l'ajout (nom, source, licence, version, valeurs pour 100 g) : un
rechargement du catalogue ne réécrit pas le passé.
"""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from merlin_catalogue.modele import NUTRIMENTS_PRINCIPAUX

from .calcul import Reglage
from .reserve import Reserve

REPAS = ("matin", "midi", "soir", "collation")
QUANTITE_MAX = 5000.0
DELAI_S = 30.0
UTILISATEUR_DEFAUT = 1

_COLS_100 = [f"{n}_100g" for n in NUTRIMENTS_PRINCIPAUX]

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS utilisateur (
  id INTEGER PRIMARY KEY,
  nom TEXT NOT NULL,
  cree_le TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS profil (
  user_id INTEGER PRIMARY KEY REFERENCES utilisateur(id),
  reglage TEXT NOT NULL,
  calcul TEXT NOT NULL,
  cible_kcal REAL NOT NULL,
  cible_proteines_g REAL NOT NULL,
  maj TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS journal (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES utilisateur(id),
  jour TEXT NOT NULL,
  repas TEXT NOT NULL CHECK (repas IN ('matin', 'midi', 'soir', 'collation')),
  cle TEXT NOT NULL,
  nom TEXT NOT NULL,
  marque TEXT,
  source TEXT NOT NULL,
  lot TEXT,
  licence TEXT,
  version_source TEXT,
  unite TEXT NOT NULL DEFAULT 'g',
  quantite REAL NOT NULL CHECK (quantite > 0),
  {", ".join(f"{c} REAL" for c in _COLS_100)},
  origine TEXT NOT NULL DEFAULT 'web',
  cree_le TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS journal_user_jour ON journal(user_id, jour);
"""


class EntreeInvalide(ValueError):
    """Ajout refusé ; le message dit pourquoi."""


def _maintenant() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _somme(valeurs) -> float:
    return sum(v for v in valeurs if v is not None)


class Donnees:
    def __init__(self, chemin: Path | str, *, delai_s: float = DELAI_S):
        self.chemin = str(chemin)
        self.delai_s = delai_s
        self.reserve = Reserve(self._ouvrir)
        with self.reserve.connexion() as cx:
            cx.executescript(SCHEMA)
            cx.execute("INSERT OR IGNORE INTO utilisateur(id, nom, cree_le) VALUES (?, ?, ?)",
                       (UTILISATEUR_DEFAUT, "Meddy", _maintenant()))
            cx.commit()

    # --- connexions : prêtées par la réserve le temps d'une opération
    def _ouvrir(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.chemin, timeout=self.delai_s, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA synchronous=NORMAL")
        return c

    def fermer(self) -> None:
        self.reserve.fermer()

    @staticmethod
    def _utilisateur(cx: sqlite3.Connection, user_id: int) -> None:
        cx.execute("INSERT OR IGNORE INTO utilisateur(id, nom, cree_le) VALUES (?, ?, ?)",
                   (user_id, f"utilisateur {user_id}", _maintenant()))

    # --- profil et cible
    def ecrire_profil(self, user_id: int, reglage: Reglage, calcul: dict) -> dict:
        with self.reserve.connexion() as cx, cx:
            self._utilisateur(cx, user_id)
            cx.execute(
                """INSERT INTO profil(user_id, reglage, calcul, cible_kcal, cible_proteines_g, maj)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET reglage = excluded.reglage, calcul = excluded.calcul,
                     cible_kcal = excluded.cible_kcal, cible_proteines_g = excluded.cible_proteines_g,
                     maj = excluded.maj""",
                (user_id, json.dumps(reglage.vers_dict()), json.dumps(calcul), calcul["cible_kcal"],
                 calcul["proteines_g"], _maintenant()))
        return self.lire_profil(user_id)

    def lire_profil(self, user_id: int) -> Optional[dict]:
        with self.reserve.connexion() as cx:
            r = cx.execute("SELECT * FROM profil WHERE user_id = ?", (user_id,)).fetchone()
        if r is None:
            return None
        return {"reglage": json.loads(r["reglage"]), "calcul": json.loads(r["calcul"]),
                "cible_kcal": r["cible_kcal"], "cible_proteines_g": r["cible_proteines_g"], "maj": r["maj"]}

    # --- journal
    def ajouter(self, user_id: int, aliment: dict, quantite, repas: str, jour: date,
                origine: str = "web") -> dict:
        if not aliment or not aliment.get("cle"):
            raise EntreeInvalide("aliment inconnu")
        if isinstance(quantite, bool) or not isinstance(quantite, (int, float)) or not math.isfinite(quantite):
            raise EntreeInvalide("quantité : nombre attendu")
        if not 0 < quantite <= QUANTITE_MAX:
            raise EntreeInvalide(f"quantité : entre 0 et {QUANTITE_MAX:g}")
        if repas not in REPAS:
            raise EntreeInvalide("repas : " + ", ".join(REPAS))
        if aliment.get("energie_kcal") is None:
            raise EntreeInvalide("aliment sans valeur énergétique")
        cols = ["user_id", "jour", "repas", "cle", "nom", "marque", "source", "lot", "licence", "version_source",
                "unite", "quantite", *_COLS_100, "origine", "cree_le"]
        vals = [user_id, jour.isoformat(), repas, aliment["cle"], aliment["nom"], aliment.get("marque"),
                aliment["source"], aliment.get("lot"), aliment.get("licence"), aliment.get("version_source"),
                aliment.get("unite") or "g", float(quantite),
                *(aliment.get(n) for n in NUTRIMENTS_PRINCIPAUX), origine, _maintenant()]
        with self.reserve.connexion() as cx:
            with cx:
                self._utilisateur(cx, user_id)
                cur = cx.execute(f"INSERT INTO journal({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                                 vals)
            r = cx.execute("SELECT * FROM journal WHERE id = ?", (cur.lastrowid,)).fetchone()
        return self._ligne(r)

    def retirer(self, user_id: int, ligne_id: int) -> bool:
        with self.reserve.connexion() as cx, cx:
            n = cx.execute("DELETE FROM journal WHERE id = ? AND user_id = ?", (ligne_id, user_id)).rowcount
        return n == 1

    def jour_de_ligne(self, user_id: int, ligne_id: int) -> Optional[str]:
        with self.reserve.connexion() as cx:
            r = cx.execute("SELECT jour FROM journal WHERE id = ? AND user_id = ?", (ligne_id, user_id)).fetchone()
        return r["jour"] if r else None

    @staticmethod
    def _ligne(r: sqlite3.Row) -> dict:
        f = r["quantite"] / 100.0
        d = {k: r[k] for k in ("id", "jour", "repas", "cle", "nom", "marque", "source", "licence",
                               "version_source", "unite", "quantite", "origine", "cree_le")}
        for n in NUTRIMENTS_PRINCIPAUX:
            v = r[f"{n}_100g"]
            d[f"{n}_100g"] = v
            d[n] = None if v is None else v * f
        return d

    def jour(self, user_id: int, jour: date) -> dict:
        with self.reserve.connexion() as cx:
            lignes = [self._ligne(r) for r in cx.execute(
                "SELECT * FROM journal WHERE user_id = ? AND jour = ? ORDER BY id", (user_id, jour.isoformat()))]
        profil = self.lire_profil(user_id)
        cible = profil["cible_kcal"] if profil else None
        cible_p = profil["cible_proteines_g"] if profil else None
        repas = {}
        for nom in REPAS:
            ls = [x for x in lignes if x["repas"] == nom]
            repas[nom] = {"energie_kcal": _somme(x["energie_kcal"] for x in ls),
                          "proteines_g": _somme(x["proteines_g"] for x in ls), "lignes": ls}
        mange = _somme(x["energie_kcal"] for x in lignes)
        return {
            "date": jour.isoformat(),
            "cible_kcal": cible,
            "mange_kcal": mange,
            "reste_kcal": None if cible is None else cible - mange,
            "proteines_g": _somme(x["proteines_g"] for x in lignes),
            "cible_proteines_g": cible_p,
            "repas": repas,
        }

    def semaine(self, user_id: int, fin: date, n: int = 7) -> list[dict]:
        debut = fin - timedelta(days=n - 1)
        with self.reserve.connexion() as cx:
            rows = cx.execute(
                """SELECT jour, SUM(energie_kcal_100g * quantite / 100.0) AS kcal,
                          SUM(proteines_g_100g * quantite / 100.0) AS prot, COUNT(*) AS n
                   FROM journal WHERE user_id = ? AND jour BETWEEN ? AND ? GROUP BY jour""",
                (user_id, debut.isoformat(), fin.isoformat())).fetchall()
        par_jour = {r["jour"]: r for r in rows}
        profil = self.lire_profil(user_id)
        cible = profil["cible_kcal"] if profil else None
        out = []
        for i in range(n):
            j = (debut + timedelta(days=i)).isoformat()
            r = par_jour.get(j)
            out.append({"date": j, "mange_kcal": (r["kcal"] or 0.0) if r else 0.0,
                        "proteines_g": (r["prot"] or 0.0) if r else 0.0,
                        "lignes": r["n"] if r else 0, "cible_kcal": cible})
        return out

    def recents(self, user_id: int, n: int = 8) -> list[dict]:
        with self.reserve.connexion() as cx:
            rows = cx.execute(
                """SELECT j.cle, j.nom, j.marque, j.source, j.unite, j.quantite, j.energie_kcal_100g
                   FROM journal j JOIN (SELECT cle, MAX(id) AS dernier FROM journal WHERE user_id = ?
                                        GROUP BY cle ORDER BY dernier DESC LIMIT ?) d ON j.id = d.dernier
                   ORDER BY j.id DESC""", (user_id, n)).fetchall()
        return [dict(r) for r in rows]

    def exporter(self, user_id: int) -> dict:
        with self.reserve.connexion() as cx:
            lignes = [self._ligne(r) for r in cx.execute(
                "SELECT * FROM journal WHERE user_id = ? ORDER BY jour, id", (user_id,))]
        return {"exporte_le": _maintenant(), "profil": self.lire_profil(user_id), "journal": lignes}
