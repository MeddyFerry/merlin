"""Vitesse de la recherche sur le vrai catalogue (4,8 M d'aliments, 2,1 Go), ouvert en lecture seule par `Catalogue`.
Sauté si le catalogue est absent (MERLIN_CATALOGUE pour un autre chemin).

Demande du 26/11 (test d'interface : « saumon » 1,2 s, « skyr » 0,7 s par /api/chercher) : moins de 300 ms.
- au chaud (requête déjà passée une fois) : médiane de 5 passages sous 300 ms, pour chaque requête ;
- à froid, le temps dépend du cache du système (non maîtrisé ici : le vider ralentirait le serveur en service) ; ce
  qui le fait, ce sont les pages que SQLite lit au hasard : on les compte (octets lus par le processus,
  /proc/self/io), connexions neuves, donc cache de SQLite vide. Avant le correctif, lues en série : 7 000 à 13 500
  pages pour 9 requêtes sur 14 (« saumon » 10 300 pages, 1,6 s cache du système vidé ; « poulet » 13 500, 2,2 s).
  Maintenant au plus ~6 200 (« poulet »), lues sur 6 fils en parallèle : 260 ms cache du système vidé.
"""
import os
import statistics
import time
import unittest
from pathlib import Path

from merlin_web.recherche import Catalogue

CATALOGUE = Path(os.environ.get("MERLIN_CATALOGUE", "/opt/data/merlin_data/db/catalogue.db"))
REQUETES = ("saumon", "skyr", "poulet", "riz", "pomme", "yaourt", "pain", "oeuf", "banane", "nutella", "coca",
            "emmental", "saumon cuit", "yaourt grec")
PASSAGES = 5
MEDIANE_MAX_S = 0.300
PAGES_MAX = 7000
PAGE = 4096


def octets_lus() -> int:
    for ligne in Path("/proc/self/io").read_text().splitlines():
        if ligne.startswith("rchar:"):
            return int(ligne.split(":")[1])
    raise RuntimeError("rchar absent de /proc/self/io")


@unittest.skipUnless(CATALOGUE.is_file(), f"catalogue réel absent : {CATALOGUE}")
class VitesseReelle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = Catalogue(CATALOGUE)
        assert cls.cat.attendre(180), "longueurs des fiches non chargées"

    @classmethod
    def tearDownClass(cls):
        cls.cat.fermer()

    def test_mediane_au_chaud_sous_300_ms(self):
        for q in REQUETES:  # mise en chaud
            self.cat.chercher_detail(q)
        for q in REQUETES:
            temps, d = [], {}
            for _ in range(PASSAGES):
                t = time.perf_counter()
                d = self.cat.chercher_detail(q)
                temps.append(time.perf_counter() - t)
            with self.subTest(q=q):
                self.assertTrue(d["resultats"])
                self.assertFalse(d["partiel"])
                self.assertLess(statistics.median(temps), MEDIANE_MAX_S, [round(x * 1000) for x in temps])

    @unittest.skipUnless(Path("/proc/self/io").is_file(), "compte des octets lus : Linux seulement")
    def test_pages_lues_connexions_neuves(self):
        for q in REQUETES:
            self.cat.reserve.fermer()  # connexions neuves : rien dans le cache de SQLite
            avant = octets_lus()
            self.cat.chercher_detail(q)
            pages = (octets_lus() - avant) // PAGE
            with self.subTest(q=q):
                self.assertLessEqual(pages, PAGES_MAX)


if __name__ == "__main__":
    unittest.main()
