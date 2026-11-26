"""Relecture du lot web, constat M7 (stockage.py:54, 65-66).

- après un chargement, le fichier -wal ne doit pas garder la taille du lot tant qu'un lecteur reste ouvert ;
- ouvrir_lecture ne doit rien écrire : sur une base encore en journal classique, avec un écrivain actif,
  elle doit lire au lieu d'échouer sur « database is locked ».
"""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from merlin_catalogue import stockage
from merlin_catalogue.modele import Aliment


def lot(n):
    for i in range(n):
        yield Aliment("off", f"{10_000_000 + i}", f"Produit de test numéro {i} avec un nom assez long pour peser",
                      marque=f"Marque {i % 97}", energie_kcal=100 + i % 400, proteines_g=5.0,
                      autres={"pays": ["en:france"], "note": "x" * 200}, licence="ODbL 1.0", version_source="test")


class Wal(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.chemin = Path(self.tmp.name) / "catalogue.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_wal_vide_apres_chargement_lecteur_ouvert(self):
        cx = stockage.ouvrir(self.chemin)
        cx.close()
        lecteur = stockage.ouvrir_lecture(self.chemin)
        lecteur.execute("SELECT count(*) FROM aliment").fetchone()
        cx = stockage.ouvrir(self.chemin)
        stockage.charger(cx, lot(20_000), source="off", version="test", lot="off")
        cx.close()
        wal = Path(str(self.chemin) + "-wal")
        taille = wal.stat().st_size if wal.exists() else 0
        self.assertLess(taille, 1_000_000, f"-wal : {taille} octets, base : {os.path.getsize(self.chemin)}")
        self.assertEqual(lecteur.execute("SELECT count(*) FROM aliment").fetchone()[0], 20_000)
        lecteur.close()

    def test_lecture_sans_ecriture_sur_base_classique(self):
        brut = sqlite3.connect(self.chemin)
        brut.executescript(stockage.SCHEMA)
        brut.execute("INSERT INTO aliment(cle, source, lot, source_id, rang_source, base, autres, licence, "
                     "version_source) VALUES ('off:1', 'off', 'off', '1', 2, '100g', '{}', 'ODbL', 't')")
        brut.commit()
        self.assertEqual(brut.execute("PRAGMA journal_mode").fetchone()[0], "delete")
        brut.execute("BEGIN IMMEDIATE")  # un écrivain garde son verrou
        brut.execute("UPDATE aliment SET licence = 'ODbL 1.0'")
        try:
            lecteur = stockage.ouvrir_lecture(self.chemin, delai_s=0.2)
            self.assertEqual(lecteur.execute("SELECT count(*) FROM aliment").fetchone()[0], 1)
            with self.assertRaises(sqlite3.OperationalError):
                lecteur.execute("DELETE FROM aliment")
            lecteur.close()
        finally:
            brut.rollback()
            brut.close()


if __name__ == "__main__":
    unittest.main()
