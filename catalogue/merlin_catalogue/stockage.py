"""Catalogue local SQLite (FTS5) : sert au développement, aux tests et au
serveur MCP local. La production vise PostgreSQL (voir ARCHITECTURE.md) ;
le schéma ci-dessous en est la transcription directe.
"""
from __future__ import annotations

import json
import sqlite3
import unicodedata
from pathlib import Path
from typing import Iterable, Optional

from .modele import NUTRIMENTS_PRINCIPAUX, RANG_SOURCE, Aliment, valider

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS aliment (
  cle TEXT PRIMARY KEY,
  source TEXT NOT NULL,
  lot TEXT NOT NULL,
  source_id TEXT NOT NULL,
  rang_source INTEGER NOT NULL,
  nom_fr TEXT, nom_en TEXT, marque TEXT, code_barres TEXT, groupe TEXT,
  base TEXT NOT NULL,
  {", ".join(f"{n} REAL" for n in NUTRIMENTS_PRINCIPAUX)},
  autres TEXT NOT NULL,
  licence TEXT NOT NULL,
  version_source TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS aliment_code_barres ON aliment(code_barres);
CREATE INDEX IF NOT EXISTS aliment_lot ON aliment(lot);
CREATE VIRTUAL TABLE IF NOT EXISTS aliment_fts USING fts5(
  cle UNINDEXED, texte, tokenize='unicode61 remove_diacritics 2'
);
CREATE TABLE IF NOT EXISTS chargement (
  source TEXT, lot TEXT, version TEXT, lus INTEGER, ecrits INTEGER, rejetes INTEGER,
  date TEXT DEFAULT (datetime('now'))
);
"""


def normaliser(texte: str) -> str:
    t = unicodedata.normalize("NFKD", texte or "")
    return "".join(c for c in t if not unicodedata.combining(c)).lower()


DELAI_S = 30.0


def ouvrir(chemin: Path | str, *, delai_s: float = DELAI_S) -> sqlite3.Connection:
    """Connexion de chargement. Mode WAL : les lecteurs ne sont jamais bloqués par un
    chargement en cours ; ``delai_s`` : attente maximale d'un verrou avant erreur."""
    cx = sqlite3.connect(str(chemin), timeout=delai_s)
    cx.row_factory = sqlite3.Row
    cx.execute("PRAGMA journal_mode=WAL")  # persistant ; sans effet sur une base en mémoire
    cx.executescript(SCHEMA)
    return cx


def ouvrir_lecture(chemin: Path | str, *, delai_s: float = DELAI_S,
                   check_same_thread: bool = True) -> sqlite3.Connection:
    """Connexion de lecture seule (serveurs) : n'écrit rien, pas même le passage en WAL
    (c'est le rôle de ``ouvrir``, côté chargement) ; refuse toute écriture (``query_only``).
    Relecture du lot web, M7 : sur une base encore en journal classique avec un écrivain
    actif, changer de mode échouait aussitôt (« database is locked »)."""
    cx = sqlite3.connect(str(chemin), timeout=delai_s, check_same_thread=check_same_thread)
    cx.row_factory = sqlite3.Row
    cx.execute("PRAGMA query_only=ON")
    return cx


def charger(cx: sqlite3.Connection, aliments: Iterable[Aliment], *, source: str, version: str,
            lot: Optional[str] = None, taille_lot: int = 5000) -> dict:
    """Remplace entièrement le lot ``lot`` (défaut : la source) par les aliments fournis."""
    lot = lot or source
    lus = ecrits = rejetes = 0
    rejets: dict[str, int] = {}
    cols = ["cle", "source", "lot", "source_id", "rang_source", "nom_fr", "nom_en", "marque", "code_barres",
            "groupe", "base", *NUTRIMENTS_PRINCIPAUX, "autres", "licence", "version_source"]
    sql = f"INSERT OR REPLACE INTO aliment ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
    tampon, fts = [], []
    cx.execute("DELETE FROM aliment_fts WHERE cle IN (SELECT cle FROM aliment WHERE lot = ?)", (lot,))
    cx.execute("DELETE FROM aliment WHERE lot = ?", (lot,))
    for a in aliments:
        lus += 1
        pb = valider(a)
        if pb:
            rejetes += 1
            for p in pb:
                rejets[p] = rejets.get(p, 0) + 1
            continue
        tampon.append((a.cle, a.source, lot, a.source_id, RANG_SOURCE[a.source], a.nom_fr, a.nom_en, a.marque,
                       a.code_barres, a.groupe, a.base, *(getattr(a, n) for n in NUTRIMENTS_PRINCIPAUX),
                       json.dumps(a.autres, ensure_ascii=False), a.licence, a.version_source))
        fts.append((a.cle, normaliser(" ".join(x for x in (a.nom_fr, a.nom_en, a.marque) if x))))
        if len(tampon) >= taille_lot:
            cx.executemany(sql, tampon)
            cx.executemany("INSERT INTO aliment_fts(cle, texte) VALUES (?, ?)", fts)
            ecrits += len(tampon)
            tampon, fts = [], []
    if tampon:
        cx.executemany(sql, tampon)
        cx.executemany("INSERT INTO aliment_fts(cle, texte) VALUES (?, ?)", fts)
        ecrits += len(tampon)
    cx.execute("INSERT INTO chargement(source, lot, version, lus, ecrits, rejetes) VALUES (?,?,?,?,?,?)",
               (source, lot, version, lus, ecrits, rejetes))
    cx.commit()
    # Le -wal garderait la taille du lot tant qu'un lecteur reste ouvert (serveur web) : on reporte
    # tout dans la base et on le tronque (relecture M7). Un lecteur au milieu d'une lecture rend
    # le report partiel (busy=1) : sans effet sur les données, le -wal sera repris au suivant.
    cx.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    return {"source": source, "lot": lot, "lus": lus, "ecrits": ecrits, "rejetes": rejetes, "motifs_rejet": rejets}


def chercher(cx: sqlite3.Connection, requete: str, limite: int = 20) -> list[dict]:
    """Recherche plein texte ; les sources de référence (Ciqual) passent devant."""
    mots = [m for m in normaliser(requete).replace('"', " ").split() if m]
    if not mots:
        return []
    q = " ".join(f'"{m}"*' for m in mots)
    rows = cx.execute(
        """SELECT a.*, bm25(aliment_fts) AS score FROM aliment_fts
           JOIN aliment a ON a.cle = aliment_fts.cle
           WHERE aliment_fts MATCH ?
           ORDER BY a.rang_source, score LIMIT ?""",
        (q, limite),
    ).fetchall()
    return [dict(r) for r in rows]


def par_code_barres(cx: sqlite3.Connection, code: str) -> Optional[dict]:
    r = cx.execute("SELECT * FROM aliment WHERE code_barres = ? ORDER BY rang_source LIMIT 1", (code,)).fetchone()
    return dict(r) if r else None
