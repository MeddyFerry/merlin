"""Réserve de connexions SQLite partagée par les fils du serveur.

Le serveur ouvre un fil par requête : une connexion par fil serait ouverte à chaque
requête et jamais refermée. Ici, une connexion est prêtée le temps d'une requête,
puis rendue ; au plus `taille` connexions restent ouvertes au repos.
"""
from __future__ import annotations

import queue
import sqlite3
import threading
from contextlib import contextmanager
from typing import Callable, Iterator


class Reserve:
    def __init__(self, fabrique: Callable[[], sqlite3.Connection], taille: int = 4):
        self._fabrique = fabrique
        self._libres: queue.LifoQueue[sqlite3.Connection] = queue.LifoQueue()
        self._ouvertes: set[sqlite3.Connection] = set()
        self._verrou = threading.Lock()
        self.taille = taille

    @contextmanager
    def connexion(self) -> Iterator[sqlite3.Connection]:
        try:
            cx = self._libres.get_nowait()
        except queue.Empty:
            cx = self._fabrique()
            with self._verrou:
                self._ouvertes.add(cx)
        try:
            yield cx
        finally:
            try:
                if cx.in_transaction:
                    cx.rollback()
                garder = self._libres.qsize() < self.taille
            except sqlite3.Error:
                garder = False
            if garder:
                self._libres.put(cx)
            else:
                self._jeter(cx)

    def _jeter(self, cx: sqlite3.Connection) -> None:
        with self._verrou:
            self._ouvertes.discard(cx)
        try:
            cx.close()
        except sqlite3.Error:
            pass

    @property
    def ouvertes(self) -> int:
        with self._verrou:
            return len(self._ouvertes)

    def fermer(self) -> None:
        with self._verrou:
            tout = list(self._ouvertes)
            self._ouvertes.clear()
        for cx in tout:
            try:
                cx.close()
            except sqlite3.Error:
                pass
        self._libres = queue.LifoQueue()
