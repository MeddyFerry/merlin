"""Lot web v4, partie B (demande de Meddy du 27/11) : hub du jour et suivi du poids.

« Hub d'accueil : centraliser les principales métriques quotidiennes […] protéines, lipides, glucides, dépense
énergétique issue de l'Apple Watch, nombre de pas si disponible, poids du jour. Pour le poids, suivi dans le temps
avec la pesée quotidienne et une visualisation simple de l'évolution : poids actuel, tendance et progression vers
l'objectif. »

- Cibles de lipides et de glucides : lot v5 (Q2 de la relecture v4, décision Jarvis du 27/11, que Meddy a laissée
  à « la meilleure expérience utilisateur ») : lipides 1 g par kg de poids visé, glucides pour le reste, après les
  protéines (4 kcal/g) et les lipides (9 kcal/g) ; réglables en g ou en % (tests/test_v5_service.py). Avant (lot
  v4) : lipides à 35 % de la cible.
- État d'une pastille : protéines atteintes à 100 % (règle du lot v3) ; lipides et glucides « atteints » de 90 à
  110 % de la cible, « au-delà » au-dessus (neutre, sans reproche).
- Poids : une valeur par jour (la dernière pesée du jour), moyenne des 7 derniers jours (tendance, comparée aux 7
  d'avant), progression depuis la première pesée vers le poids visé (« −3,4 kg sur −10 »), période de 30 ou 90 jours.
"""
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from merlin_web import calcul, moments, poids, serveur
from merlin_web.donnees import Donnees
from merlin_web.recherche import Catalogue

from .fabrique import construire

AUJ = date(2026, 11, 27)
REGLAGE = dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger", objectif="perdre", poids_vise_kg=77)


class Cibles(unittest.TestCase):
    def test_1_lipides_1_g_par_kg_vise_glucides_le_reste(self):
        # lot v5 (Q2) : lipides 1 g/kg de poids visé (35 % de la cible en v4)
        m = calcul.macros_cibles(1812.25, 138.6, poids_vise_kg=77)
        self.assertAlmostEqual(m["lipides_g"], 77.0)
        self.assertAlmostEqual(m["glucides_g"], (1812.25 - 4 * 138.6 - 9 * m["lipides_g"]) / 4)
        self.assertEqual(calcul.macros_cibles(1000, 300, poids_vise_kg=77)["glucides_g"], 0)  # jamais négatif

    def test_2_dans_le_calcul(self):
        c = calcul.calculer(calcul.valider_reglage(REGLAGE), AUJ)
        self.assertAlmostEqual(c["lipides_g"], 77.0)  # lot v5 (Q2) : 1 g/kg de poids visé
        self.assertAlmostEqual(c["glucides_g"], calcul.macros_cibles(c["cible_kcal"], c["proteines_g"],
                                                                     poids_vise_kg=77)["glucides_g"])

    def test_3_etat_des_pastilles(self):
        self.assertEqual(moments.etat_macro(None, 10), "sans_cible")
        self.assertEqual(moments.etat_macro(100, 50, minimum=True), "en_cours")
        self.assertEqual(moments.etat_macro(100, 100, minimum=True), "atteinte")
        self.assertEqual(moments.etat_macro(100, 300, minimum=True), "atteinte")  # protéines : un minimum
        self.assertEqual(moments.etat_macro(100, 89), "en_cours")
        self.assertEqual(moments.etat_macro(100, 90), "atteinte")
        self.assertEqual(moments.etat_macro(100, 110), "atteinte")
        self.assertEqual(moments.etat_macro(100, 111), "au_dela")


class Jour(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.cat = Catalogue(construire(d))
        self.db = Donnees(d / "merlin.db")
        r = calcul.valider_reglage(REGLAGE)
        self.c = calcul.calculer(r, AUJ)
        self.db.ecrire_profil(1, r, self.c, jour=AUJ - timedelta(days=3))

    def tearDown(self):
        self.cat.fermer()
        self.db.fermer()
        self.tmp.cleanup()

    def test_1_macros_consommees_et_cibles(self):
        self.db.ajouter(1, self.cat.aliment("ciqual:26037"), 200, "midi", AUJ)  # lipides 12,7, glucides 0
        self.db.ajouter(1, self.cat.aliment("ciqual:9125"), 100, "midi", AUJ)   # glucides 28, lipides 0,4
        self.db.ajouter(1, self.cat.aliment("ciqual:20031"), 50, "midi", AUJ)   # ni lipides ni glucides connus
        j = self.db.jour(1, AUJ)
        self.assertAlmostEqual(j["lipides_g"], 2 * 12.7 + 0.4)
        self.assertAlmostEqual(j["glucides_g"], 28.0)
        m = calcul.macros_cibles(self.c["cible_kcal"], self.c["proteines_g"], poids_vise_kg=77)  # lot v5 (Q2)
        self.assertAlmostEqual(j["cible_lipides_g"], m["lipides_g"])
        self.assertAlmostEqual(j["cible_glucides_g"], m["glucides_g"])
        self.assertEqual(j["macros"], {"proteines": "en_cours", "lipides": "en_cours", "glucides": "en_cours"})

    def test_2_sante_et_poids_du_jour(self):
        j = self.db.jour(1, AUJ)
        self.assertIsNone(j["sante"])
        self.assertFalse(j["sante_reliee"])
        self.assertEqual(j["poids"], {"jour_kg": None, "dernier_kg": 87, "dernier_jour": (AUJ - timedelta(days=3)).isoformat()})
        self.db.ajouter_pesee(1, 86.4, AUJ)
        self.db.ecrire_sante(1, {AUJ: {"energie_active_kcal": 420, "pas": 7300}})
        j = self.db.jour(1, AUJ)
        self.assertEqual((j["sante"]["energie_active_kcal"], j["sante"]["pas"]), (420, 7300))
        self.assertTrue(j["sante_reliee"])
        self.assertEqual(j["poids"]["jour_kg"], 86.4)
        hier = self.db.jour(1, AUJ - timedelta(days=1))
        self.assertIsNone(hier["sante"])  # relié, mais rien reçu pour ce jour
        self.assertTrue(hier["sante_reliee"])
        self.assertIsNone(hier["poids"]["jour_kg"])


def pesees(*valeurs, debut=AUJ - timedelta(days=40)):
    """valeurs : (décalage en jours depuis debut, kg) → pesées chronologiques."""
    out = []
    for i, (k, kg) in enumerate(valeurs):
        j = debut + timedelta(days=k)
        out.append({"id": i + 1, "jour": j.isoformat(), "poids_kg": kg, "cree_le": f"{j.isoformat()}T07:{i % 60:02d}:00+00:00",
                    "origine": "manuel"})
    return out


class Poids(unittest.TestCase):
    def test_1_une_valeur_par_jour_la_derniere(self):
        ps = pesees((0, 87.0), (5, 86.5), (5, 86.1))
        self.assertEqual([(p["jour"], p["poids_kg"]) for p in poids.par_jour(ps)],
                         [((AUJ - timedelta(days=40)).isoformat(), 87.0), ((AUJ - timedelta(days=35)).isoformat(), 86.1)])

    def test_2_actuel_tendance_progression(self):
        # départ 87 il y a 40 jours ; 7 jours d'avant à 84,5 en moyenne ; 7 derniers jours à 83,9 ; aujourd'hui 83,6
        ps = pesees((0, 87.0), *[(k, 84.5) for k in range(27, 34)], (34, 84.2), (36, 83.9), (38, 83.9), (40, 83.6))
        r = poids.resume(ps, AUJ, objectif="perdre", poids_vise_kg=77, jours=30)
        self.assertEqual(r["actuel"], {"jour": AUJ.isoformat(), "poids_kg": 83.6, "origine": "manuel"})
        self.assertEqual(r["aujourdhui"]["poids_kg"], 83.6)
        self.assertAlmostEqual(r["moyenne_7j"], (84.2 + 83.9 + 83.9 + 83.6) / 4)
        self.assertAlmostEqual(r["moyenne_7j_avant"], 84.5)
        self.assertAlmostEqual(r["tendance_kg"], r["moyenne_7j"] - 84.5)
        self.assertEqual(r["depart"]["poids_kg"], 87.0)
        self.assertAlmostEqual(r["progression"]["fait_kg"], -3.4)
        self.assertAlmostEqual(r["progression"]["total_kg"], -10)
        self.assertEqual(r["periode"], 30)
        self.assertEqual(r["points"][0]["jour"], (AUJ - timedelta(days=13)).isoformat())  # 30 jours : pas le départ
        r90 = poids.resume(ps, AUJ, objectif="perdre", poids_vise_kg=77, jours=90)
        self.assertEqual(r90["points"][0]["poids_kg"], 87.0)
        self.assertEqual(len(r90["points"]), 12)

    def test_3_objectifs_garder_et_muscle_et_sans_pesee(self):
        ps = pesees((0, 70.0), (40, 71.2))
        self.assertIsNone(poids.resume(ps, AUJ, objectif="garder", poids_vise_kg=70, jours=30)["progression"])
        m = poids.resume(ps, AUJ, objectif="muscle", poids_vise_kg=73, jours=30)["progression"]
        self.assertAlmostEqual(m["fait_kg"], 1.2)
        self.assertAlmostEqual(m["total_kg"], 3)
        vide = poids.resume([], AUJ, objectif="perdre", poids_vise_kg=77, jours=30)
        self.assertEqual((vide["actuel"], vide["points"], vide["moyenne_7j"], vide["progression"]), (None, [], None, None))
        seule = poids.resume(pesees((40, 80.0)), AUJ, objectif="perdre", poids_vise_kg=77, jours=30)
        self.assertIsNone(seule["tendance_kg"])  # rien avant : pas de tendance inventée


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.cat = Catalogue(construire(d))
        cls.db = Donnees(d / "merlin.db")
        cls.srv = serveur.creer_serveur("127.0.0.1", 0, cls.cat, cls.db, journal=False)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.cat.fermer()
        cls.db.fermer()
        cls.tmp.cleanup()

    def json(self, chemin):
        try:
            with urllib.request.urlopen(self.base + chemin, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def test_1_poids(self):
        auj = datetime.now(ZoneInfo("Europe/Paris")).date()
        r = calcul.valider_reglage(REGLAGE)
        self.db.ecrire_profil(1, r, calcul.calculer(r, auj), jour=auj - timedelta(days=60))
        self.db.ajouter_pesee(1, 85.0, auj)
        code, p = self.json("/api/poids?jours=90")
        self.assertEqual(code, 200)
        self.assertEqual((p["actuel"]["poids_kg"], p["depart"]["poids_kg"], p["periode"]), (85.0, 87, 90))
        self.assertAlmostEqual(p["progression"]["total_kg"], -10)
        self.assertEqual(len(self.json("/api/poids")[1]["points"]), 1)  # 30 jours par défaut
        self.assertEqual(self.json("/api/poids?jours=7")[0], 400)

    def test_2_jour(self):
        code, j = self.json("/api/jour")
        self.assertEqual(code, 200)
        for cle in ("lipides_g", "glucides_g", "cible_lipides_g", "cible_glucides_g", "macros", "sante", "sante_reliee",
                    "poids"):
            self.assertIn(cle, j)


if __name__ == "__main__":
    unittest.main()
