"""Lecture des portions usuelles côté web (portions.db facultatif, lecture seule)."""
import os
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from merlin_catalogue.portions import SCHEMA
from merlin_web.portions import Portions

YAOURT = "off:3760000000014"


def fabriquer(chemin: Path, lignes: list[tuple]) -> None:
    """Écrit un portions.db comme le catalogue (fichier temporaire puis os.replace)."""
    tmp = chemin.with_name(chemin.name + ".tmp")
    tmp.unlink(missing_ok=True)
    cx = sqlite3.connect(tmp)
    try:
        cx.executescript(SCHEMA)
        cx.executemany("INSERT INTO portion(cle, libelle, quantite, unite, source) VALUES (?, ?, ?, ?, ?)", lignes)
        cx.execute("INSERT INTO meta VALUES ('schema', '1')")
        cx.commit()
    finally:
        cx.close()
    os.replace(tmp, chemin)


LIGNES = [
    (YAOURT, "1 pot (125 g)", 125.0, "g", "off"),
    ("usda:2001", "1 tasse, haché (160 g)", 160.0, "g", "usda_sr_legacy"),
    ("usda:2001", "1 c. à soupe (10 g)", 10.0, "g", "usda_sr_legacy"),
    ("usda:2001", "1 de grande taille (150 g)", 150.0, "g", "usda_sr_legacy"),
    ("usda:2001", "1 tranche (14 g)", 14.0, "g", "usda_sr_legacy"),
    ("usda:2001", "1 bol (300 g)", 300.0, "g", "usda_sr_legacy"),  # 5e : jamais rendue
    ("usda:1006", "1 tasse (240 ml)", 240.0, "ml", "usda_branded"),
]


class LecturePortions(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dossier = Path(self._tmp.name)
        self.chemin = self.dossier / "portions.db"

    def tearDown(self):
        self._tmp.cleanup()

    def test_fichier_absent(self):
        p = Portions(self.chemin)
        self.assertEqual(p.lire(YAOURT), [])
        self.assertFalse(self.chemin.exists())  # rien n'est créé
        self.assertEqual(os.listdir(self.dossier), [])
        p.fermer()
        self.assertEqual(Portions(None).lire(YAOURT), [])
        Portions(None).fermer()

    def test_lecture_triee_au_plus_4(self):
        fabriquer(self.chemin, LIGNES)
        p = Portions(self.chemin)
        try:
            self.assertEqual(p.lire(YAOURT), [{"libelle": "1 pot (125 g)", "quantite": 125.0, "unite": "g"}])
            self.assertEqual(p.lire("usda:2001"), [
                {"libelle": "1 c. à soupe (10 g)", "quantite": 10.0, "unite": "g"},
                {"libelle": "1 tranche (14 g)", "quantite": 14.0, "unite": "g"},
                {"libelle": "1 de grande taille (150 g)", "quantite": 150.0, "unite": "g"},
                {"libelle": "1 tasse, haché (160 g)", "quantite": 160.0, "unite": "g"},
            ])
            self.assertEqual(p.lire("usda:1006")[0]["unite"], "ml")
            self.assertEqual(p.lire("ciqual:26037"), [])
            self.assertEqual(p.lire(""), [])
        finally:
            p.fermer()
        # lecture seule : ni journal ni WAL créés à côté du fichier
        self.assertEqual(sorted(os.listdir(self.dossier)), ["portions.db"])

    def test_fichier_apparu_puis_remplace(self):
        p = Portions(self.chemin)
        try:
            self.assertEqual(p.lire(YAOURT), [])
            fabriquer(self.chemin, LIGNES[:1])
            self.assertEqual([x["libelle"] for x in p.lire(YAOURT)], ["1 pot (125 g)"])
            fabriquer(self.chemin, [(YAOURT, "1 pot (150 g)", 150.0, "g", "off")])  # reconstruction
            self.assertEqual([x["libelle"] for x in p.lire(YAOURT)], ["1 pot (150 g)"])
            self.chemin.unlink()
            self.assertEqual(p.lire(YAOURT), [])
        finally:
            p.fermer()

    def test_fichier_illisible(self):
        self.chemin.write_bytes(b"ceci n'est pas une base SQLite" * 200)
        p = Portions(self.chemin)
        with self.assertLogs("merlin_web.portions", level="WARNING"):
            self.assertEqual(p.lire(YAOURT), [])
        self.assertEqual(p.lire(YAOURT), [])  # pas de nouvel essai tant que le fichier est le même
        fabriquer(self.chemin, LIGNES[:1])
        self.assertEqual(len(p.lire(YAOURT)), 1)
        p.fermer()
        # base SQLite sans table portion
        autre = self.dossier / "autre.db"
        sqlite3.connect(autre).close()
        q = Portions(autre)
        with self.assertLogs("merlin_web.portions", level="WARNING"):
            self.assertEqual(q.lire(YAOURT), [])
        q.fermer()

    def test_fermer_puis_relire(self):
        fabriquer(self.chemin, LIGNES)
        p = Portions(self.chemin)
        self.assertEqual(len(p.lire("usda:2001")), 4)
        p.fermer()
        p.fermer()  # deux fois : sans effet
        self.assertEqual(len(p.lire("usda:2001")), 4)
        p.fermer()

    def test_fils_concurrents(self):
        fabriquer(self.chemin, LIGNES)
        p = Portions(self.chemin)
        erreurs, resultats = [], []

        def lecteur():
            try:
                for _ in range(200):
                    resultats.append(len(p.lire("usda:2001")) + len(p.lire(YAOURT)))
            except Exception as e:  # noqa: BLE001 — on veut voir toute erreur
                erreurs.append(e)

        fils = [threading.Thread(target=lecteur) for _ in range(8)]
        for f in fils:
            f.start()
        for f in fils:
            f.join()
        p.fermer()
        self.assertEqual(erreurs, [])
        self.assertEqual(len(resultats), 1600)
        self.assertEqual(set(resultats), {5})


if __name__ == "__main__":
    unittest.main()
