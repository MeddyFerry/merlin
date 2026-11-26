"""Données de l'utilisateur : base séparée, WAL, une ligne de journal copie les valeurs."""
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from merlin_web import calcul
from merlin_web.donnees import Donnees, EntreeInvalide
from merlin_web.recherche import Catalogue

from .fabrique import construire

JOUR = date(2026, 11, 26)


class Journal(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.chemin_cat = construire(d)
        self.cat = Catalogue(self.chemin_cat)
        self.chemin = d / "merlin.db"
        self.db = Donnees(self.chemin)
        r = calcul.valider_reglage(dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger",
                                        objectif="perdre", poids_vise_kg=77))
        self.db.ecrire_profil(1, r, calcul.calculer(r, JOUR))

    def tearDown(self):
        self.cat.fermer()
        self.db.fermer()
        self.tmp.cleanup()

    def test_base_separee_wal_et_user_id(self):
        self.assertNotEqual(self.chemin.resolve(), self.chemin_cat.resolve())
        cx = sqlite3.connect(self.chemin)
        self.assertEqual(cx.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        for table in ("profil", "journal"):
            cols = [r[1] for r in cx.execute(f"PRAGMA table_info({table})")]
            self.assertIn("user_id", cols)
        cx.close()

    def test_copie_des_valeurs_au_moment_de_l_ajout(self):
        ligne = self.db.ajouter(1, self.cat.aliment("ciqual:26037"), 150, "midi", JOUR)
        self.assertAlmostEqual(ligne["energie_kcal"], 307.5)
        self.assertEqual(ligne["source"], "ciqual")
        self.assertEqual(ligne["licence"], "Etalab 2.0")
        # le catalogue est rechargé avec une autre valeur : le passé ne bouge pas
        cx = sqlite3.connect(self.chemin_cat)
        cx.execute("UPDATE aliment SET energie_kcal = 999, nom_fr = 'autre' WHERE cle = 'ciqual:26037'")
        cx.commit()
        cx.close()
        j = self.db.jour(1, JOUR)
        midi = j["repas"]["midi"]["lignes"][0]
        self.assertEqual(midi["nom"], "Saumon, cuit au four")
        self.assertAlmostEqual(midi["energie_kcal"], 307.5)
        self.assertAlmostEqual(midi["energie_kcal_100g"], 205)
        self.assertAlmostEqual(midi["proteines_g"], 33.75)

    def test_resume_du_jour(self):
        self.db.ajouter(1, self.cat.aliment("ciqual:26037"), 150, "midi", JOUR)
        self.db.ajouter(1, self.cat.aliment("ciqual:19024"), 200, "matin", JOUR)
        self.db.ajouter(1, self.cat.aliment("ciqual:19024"), 100, "matin", date(2026, 11, 25))
        j = self.db.jour(1, JOUR)
        self.assertAlmostEqual(j["mange_kcal"], 307.5 + 122)
        self.assertAlmostEqual(j["reste_kcal"], 1812.25 - 429.5)
        self.assertAlmostEqual(j["proteines_g"], 33.75 + 21)
        self.assertAlmostEqual(j["cible_proteines_g"], 138.6)
        self.assertEqual(list(j["repas"]), ["matin", "midi", "soir", "collation"])
        self.assertAlmostEqual(j["repas"]["matin"]["energie_kcal"], 122)
        self.assertEqual(j["repas"]["soir"]["lignes"], [])

    def test_valeur_absente_reste_absente(self):
        a = dict(self.cat.aliment("ciqual:26036"))
        ligne = self.db.ajouter(1, a, 100, "soir", JOUR)
        self.assertIsNone(ligne["glucides_g"])

    def test_entrees_refusees(self):
        a = self.cat.aliment("ciqual:26037")
        for g, repas in ((0, "midi"), (-5, "midi"), (10000, "midi"), (100, "brunch"), ("x", "midi")):
            with self.subTest(g=g, repas=repas), self.assertRaises(EntreeInvalide):
                self.db.ajouter(1, a, g, repas, JOUR)

    def test_retirer_seulement_sa_ligne(self):
        ligne = self.db.ajouter(1, self.cat.aliment("ciqual:26037"), 100, "midi", JOUR)
        self.assertFalse(self.db.retirer(2, ligne["id"]))
        self.assertTrue(self.db.retirer(1, ligne["id"]))
        self.assertEqual(self.db.jour(1, JOUR)["mange_kcal"], 0)

    def test_utilisateurs_separes(self):
        self.db.ajouter(1, self.cat.aliment("ciqual:26037"), 100, "midi", JOUR)
        self.assertEqual(self.db.jour(2, JOUR)["mange_kcal"], 0)
        self.assertIsNone(self.db.lire_profil(2))

    def test_semaine_sept_jours(self):
        self.db.ajouter(1, self.cat.aliment("ciqual:19024"), 100, "matin", date(2026, 11, 20))
        self.db.ajouter(1, self.cat.aliment("ciqual:19024"), 100, "matin", date(2026, 11, 19))  # hors fenêtre
        s = self.db.semaine(1, JOUR)
        self.assertEqual([j["date"] for j in s][0], "2026-11-20")
        self.assertEqual(len(s), 7)
        self.assertEqual(s[-1]["date"], "2026-11-26")
        self.assertAlmostEqual(s[0]["mange_kcal"], 61)

    def test_recents_sans_doublon(self):
        for cle in ("ciqual:26037", "ciqual:19024", "ciqual:26037"):
            self.db.ajouter(1, self.cat.aliment(cle), 120, "midi", JOUR)
        r = self.db.recents(1)
        self.assertEqual([x["cle"] for x in r], ["ciqual:26037", "ciqual:19024"])
        self.assertEqual(r[0]["quantite"], 120)

    def test_profil_relu(self):
        p = self.db.lire_profil(1)
        self.assertEqual(p["reglage"]["activite"], "leger")
        self.assertAlmostEqual(p["calcul"]["cible_kcal"], 1812.25)

    def test_ecritures_concurrentes(self):
        """Deux connexions qui écrivent en même temps : pas de « database is locked »."""
        import threading
        autre = Donnees(self.chemin)
        a = self.cat.aliment("ciqual:19024")
        erreurs = []

        def boucle(db):
            try:
                for _ in range(40):
                    db.ajouter(1, a, 10, "collation", JOUR)
            except Exception as e:  # pragma: no cover - échec du test
                erreurs.append(e)
        ts = [threading.Thread(target=boucle, args=(x,)) for x in (self.db, autre)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        autre.fermer()
        self.assertEqual(erreurs, [])
        self.assertEqual(len(self.db.jour(1, JOUR)["repas"]["collation"]["lignes"]), 80)


if __name__ == "__main__":
    unittest.main()
