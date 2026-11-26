"""Recherche : Ciqual en tête, puis USDA génériques ; pour les marques, OFF vendus en France,
puis USDA Branded, puis le reste d'OFF."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from merlin_web.recherche import Catalogue

from .fabrique import CODE_NUTELLA, CODE_USDA_SEUL, construire


class Recherche(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cat = Catalogue(construire(Path(cls.tmp.name)))

    @classmethod
    def tearDownClass(cls):
        cls.cat.fermer()
        cls.tmp.cleanup()

    def cles(self, q, **k):
        return [r["cle"] for r in self.cat.chercher(q, **k)]

    def test_ciqual_en_tete_puis_off_france_puis_autres(self):
        c = self.cles("saumon")
        # Ciqual d'abord, ceux qui commencent par le mot et les plus courts devant
        self.assertEqual(c[:3], ["ciqual:26036", "ciqual:26037", "ciqual:17645"])
        self.assertLess(c.index("off:3263670114416"), c.index("off:4005500074113"))

    def test_mot_entier_avant_prefixe(self):
        c = self.cles("lait")
        self.assertLess(c.index("ciqual:19024b"), c.index("ciqual:20031"))

    def test_sans_energie_exclu(self):
        self.assertNotIn("ciqual:99001", self.cles("saumon"))

    def test_generiques_usda_avant_marques_usda(self):
        c = self.cles("salmon")
        self.assertLess(c.index("usda:175168"), c.index("usda:900001"))
        self.assertTrue(c[0].startswith("ciqual:"))  # nom anglais de Ciqual

    def test_marque_off_france_avant_usda_branded(self):
        c = self.cles("nutella")
        self.assertEqual(c[0], f"off:{CODE_NUTELLA}")
        self.assertIn("usda:900002", c)

    def test_accents_et_plusieurs_mots(self):
        self.assertEqual(self.cles("saumon cuit")[0], "ciqual:26037")
        self.assertIn(f"off:{CODE_NUTELLA}", self.cles("pate a tartiner"))
        self.assertEqual(self.cles("RIZ basmati")[0], "ciqual:9125")

    def test_requetes_vides_ou_bizarres(self):
        for q in ("", "   ", '"', "*", "a", "(-)", "' OR 1=1 --", "NEAR(x y)"):
            with self.subTest(q=q):
                self.assertIsInstance(self.cat.chercher(q), list)

    def test_limite(self):
        self.assertEqual(len(self.cat.chercher("saumon", limite=2)), 2)

    def test_champs_publics(self):
        r = self.cat.chercher("skyr")[0]
        for k in ("cle", "nom", "marque", "source", "source_libelle", "energie_kcal", "proteines_g", "unite"):
            self.assertIn(k, r)
        self.assertEqual(r["source_libelle"], "Ciqual (Anses)")
        self.assertEqual(r["unite"], "g")

    def test_aliment_par_cle(self):
        a = self.cat.aliment("ciqual:26037")
        self.assertEqual(a["nom"], "Saumon, cuit au four")
        self.assertEqual(a["energie_kcal"], 205)
        self.assertEqual(a["licence"], "Etalab 2.0")
        self.assertIsNone(self.cat.aliment("ciqual:inconnu"))

    def test_code_barres(self):
        self.assertEqual(self.cat.par_code(CODE_NUTELLA)["cle"], f"off:{CODE_NUTELLA}")  # OFF FR avant USDA
        self.assertEqual(self.cat.par_code("012345678905")["cle"], "usda:900001")  # UPC-A normalisé
        self.assertIsNone(self.cat.par_code("3017620422004"))  # clé de contrôle fausse
        self.assertIsNone(self.cat.par_code("pas un code"))

    def test_lecture_seule(self):
        with self.cat.reserve.connexion() as cx, self.assertRaises(sqlite3.OperationalError):
            cx.execute("DELETE FROM aliment WHERE cle = 'ciqual:26037'")


if __name__ == "__main__":
    unittest.main()
