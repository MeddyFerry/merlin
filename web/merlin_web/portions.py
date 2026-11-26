"""Portions usuelles (pot, tranche, c. à soupe…) lues dans portions.db.

Le fichier est construit à part par le catalogue (``python -m merlin_catalogue portions``) et
mis en place d'un bloc (``os.replace``). Il est facultatif : s'il manque, ou s'il est illisible,
``lire`` rend une liste vide sans erreur. Connexion SQLite en lecture seule (URI ``mode=ro`` :
aucun fichier n'est créé ni modifié), partagée entre fils d'exécution sous un verrou, rouverte
d'elle-même si le fichier est remplacé par une nouvelle construction.
"""
from __future__ import annotations

import logging
import os
import sqlite3
import threading
from pathlib import Path
from typing import Optional

PAR_ALIMENT = 4
DELAI_S = 5.0

_log = logging.getLogger(__name__)


class Portions:
    def __init__(self, chemin: Path | str | None):
        self.chemin = Path(chemin) if chemin else None
        self._verrou = threading.Lock()
        self._cx: Optional[sqlite3.Connection] = None
        self._signature: Optional[tuple] = None  # fichier de la connexion ouverte
        self._illisible: Optional[tuple] = None  # fichier déjà trouvé illisible : pas de nouvel essai

    def _fermer_cx(self) -> None:
        if self._cx is not None:
            try:
                self._cx.close()
            except sqlite3.Error:
                pass
        self._cx, self._signature = None, None

    def _signature_fichier(self) -> Optional[tuple]:
        if self.chemin is None:
            return None
        try:
            st = os.stat(self.chemin)
        except OSError:
            return None
        return (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)

    def lire(self, cle: str) -> list[dict]:
        """Portions de l'aliment ``cle`` (ex. « off:3017620422003 »), triées par quantité,
        au plus 4 : [{"libelle", "quantite", "unite"}]. Liste vide si rien n'est connu."""
        if not cle or not isinstance(cle, str) or self.chemin is None:
            return []
        with self._verrou:
            signature = self._signature_fichier()
            if signature is None or signature == self._illisible:
                self._fermer_cx()
                return []
            try:
                if self._cx is None or signature != self._signature:
                    # nouveau fichier (première lecture ou reconstruction) : nouvelle connexion
                    self._fermer_cx()
                    uri = self.chemin.resolve().as_uri() + "?mode=ro"
                    self._cx = sqlite3.connect(uri, uri=True, timeout=DELAI_S, check_same_thread=False)
                    self._signature = signature
                    self._cx.execute("PRAGMA query_only=ON")
                lignes = self._cx.execute(
                    "SELECT libelle, quantite, unite FROM portion WHERE cle = ? "
                    "ORDER BY quantite, libelle LIMIT ?", (cle, PAR_ALIMENT)).fetchall()
            except sqlite3.Error as e:
                # fichier abîmé, autre format… les portions sont un plus : on s'en passe
                _log.warning("portions illisibles (%s) : %s", self.chemin, e)
                self._fermer_cx()
                self._illisible = signature
                return []
        return [{"libelle": l, "quantite": q, "unite": u} for l, q, u in lignes]

    def fermer(self) -> None:
        with self._verrou:
            self._fermer_cx()
