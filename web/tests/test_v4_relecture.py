"""Relecture en aveugle du lot web v4 (carte t_578495a7), points côté serveur et doc, un test rouge d'abord :

- m3 : un entier géant (400 chiffres, ou un identifiant ≥ 2^63) rendait « 500 erreur interne » avec une trace dans le
  journal du service, sur `/api/sante` (`sante.py:65`), `/api/repas/copier` (`donnees.py:537`, `:559`) et
  `/api/journal/retirer` (`donnees.py:592`). Attendu : 400, ou valeur écartée et comptée ; aucune trace. Le même
  défaut, vu en corrigeant, sur `/api/journal` (quantité), `/api/pesees` et `/api/profil` (poids) : même attente.
- m4 : format simple du raccourci, l'unité écrite était ignorée (« 185 lb » lu 185 kg, « 2000 kJ » lu 2000 kcal,
  « 8,432 » lu 8 pas). Attendu : unité connue convertie, autre unité écartée et comptée.
- m5 : un réglage refait le jour d'une pesée reçue de Santé laissait deux pesées ce jour-là. Attendu : une seule, la
  manuelle.
- m8 : la mesure s'appelle « Basal Energy Burned » dans la doc officielle de Health Auto Export (« Supported Data
  and Metrics »), pas « Resting Energy ».

  cd web && /usr/bin/python3 -m unittest tests.test_v4_relecture -v
"""
import contextlib
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from merlin_web import calcul, sante, serveur
from merlin_web.donnees import Donnees
from merlin_web.recherche import Catalogue

from .fabrique import construire

RACINE = Path(__file__).resolve().parents[2]
J = date(2026, 11, 27)
REGLAGE = dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger", objectif="perdre", poids_vise_kg=77)
SAUMON = "ciqual:26037"
GEANT = 10 ** 400


class EntiersGeants(unittest.TestCase):
    """m3 : aucun entier ne fait tomber le service."""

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

    def setUp(self):
        self.auj = datetime.now(ZoneInfo("Europe/Paris")).date()
        with self.db.reserve.connexion() as cx, cx:
            for t in ("journal", "pesee", "sante_jour", "sante_jeton", "sante_reception"):
                cx.execute(f"DELETE FROM {t} WHERE 1 = 1")
        r = calcul.valider_reglage(REGLAGE)
        self.db.ecrire_profil(1, r, calcul.calculer(r, self.auj), jour=self.auj - timedelta(days=30))
        self.jeton = self.db.creer_jeton_sante(1)

    def appel(self, methode, chemin, corps, entetes=None):
        """Rend (code, réponse, sortie d'erreur du service pendant l'appel)."""
        h = {"Content-Type": "application/json", **(entetes or {})}
        req = urllib.request.Request(self.base + chemin, data=json.dumps(corps).encode(), method=methode, headers=h)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    code, texte = r.status, r.read().decode()
            except urllib.error.HTTPError as e:
                code, texte = e.code, e.read().decode()
        return code, json.loads(texte or "null"), err.getvalue()

    def sans_trace(self, code, err, *permis):
        self.assertIn(code, permis)
        self.assertNotIn("Traceback", err)

    def journal(self):
        return self.db.journal_periode(1, None, None)

    def test_1_sante_ecarte_et_compte(self):
        hae = {"data": {"metrics": [{"name": "step_count", "units": "count",
                                     "data": [{"qty": GEANT, "date": f"{self.auj.isoformat()} 08:00:00 +0100"}]}]}}
        for corps in ({"pas": GEANT}, {"poids_kg": GEANT}, {"energie_active_kcal": -GEANT},
                      {"energie_repos_kcal": GEANT, "pas": 5000}, hae):
            with self.subTest(corps=str(corps)[:60]):
                avant = self.db.pesees(1, None, None)
                code, r, err = self.appel("POST", "/api/sante", corps, {"Authorization": f"Bearer {self.jeton}"})
                self.sans_trace(code, err, 200, 400)
                if code == 200:
                    self.assertGreaterEqual(r["ignores"], 1)  # écartée et comptée
                self.assertEqual(self.db.pesees(1, None, None), avant)
        # seul le nombre de pas lisible du quatrième envoi est gardé
        self.assertEqual(self.db.sante_jour(1, self.auj)["pas"], 5000)

    def test_2_copier(self):
        src = self.db.ajouter(1, self.cat.aliment(SAUMON), 150, "midi", self.auj)
        demain = [{"jour": (self.auj + timedelta(days=1)).isoformat(), "repas": "midi"}]
        for nom, lignes in (("quantité géante", [{"id": src["id"], "quantite": GEANT}]),
                            ("quantité géante négative", [{"id": src["id"], "quantite": -GEANT}]),
                            ("id 2**63", [{"id": 2 ** 63, "quantite": 100}]),
                            ("id -2**63 - 1", [{"id": -(2 ** 63) - 1, "quantite": 100}]),
                            ("id géant", [{"id": GEANT, "quantite": 100}])):
            with self.subTest(nom):
                code, _, err = self.appel("POST", "/api/repas/copier", {"lignes": lignes, "vers": demain})
                self.sans_trace(code, err, 400)
        self.assertEqual(len(self.journal()), 1)

    def test_3_retirer(self):
        src = self.db.ajouter(1, self.cat.aliment(SAUMON), 150, "midi", self.auj)
        for ids in ([2 ** 63], [GEANT], [-(2 ** 63) - 1], [src["id"], 2 ** 64]):
            with self.subTest(ids=str(ids)[:40]):
                code, _, err = self.appel("POST", "/api/journal/retirer", {"ids": ids})
                self.sans_trace(code, err, 400)
        self.assertEqual(len(self.journal()), 1)  # rien de retiré

    def test_4_meme_defaut_sur_les_routes_d_avant(self):
        """Vu en corrigeant m3 : la quantité d'un ajout, le poids d'une pesée et du réglage."""
        code, _, err = self.appel("POST", "/api/journal", {"cle": SAUMON, "quantite": GEANT, "repas": "midi"})
        self.sans_trace(code, err, 400)
        code, _, err = self.appel("POST", "/api/pesees", {"poids_kg": GEANT})
        self.sans_trace(code, err, 400)
        code, _, err = self.appel("PUT", "/api/profil", {**REGLAGE, "poids_kg": GEANT})
        self.sans_trace(code, err, 400)
        self.assertEqual(self.journal(), [])


class FormatSimpleUnites(unittest.TestCase):
    """m4 : l'unité écrite dans le format simple est lue ; inconnue, la valeur est écartée et comptée."""

    def lit(self, corps):
        return sante.lire(corps, aujourdhui=J)

    def test_1_unites_connues_converties(self):
        for corps, champ, attendu in (
                ({"poids_kg": "185 lb"}, "poids_kg", 185 * 0.45359237),
                ({"poids_kg": "185 lbs"}, "poids_kg", 185 * 0.45359237),
                ({"poids_kg": "84,2 kg"}, "poids_kg", 84.2),
                ({"poids_kg": "84 200 g"}, "poids_kg", 84.2),
                ({"energie_active_kcal": "2000 kJ"}, "energie_active_kcal", 2000 / 4.184),
                ({"energie_active_kcal": "512,5 kcal"}, "energie_active_kcal", 512.5),
                ({"energie_repos_kcal": "1 650 kcal"}, "energie_repos_kcal", 1650),
                ({"energie_repos_kcal": "7 000 kJ"}, "energie_repos_kcal", 7000 / 4.184),
                ({"pas": "8 432 pas"}, "pas", 8432)):
            with self.subTest(corps=corps):
                r = self.lit(corps)
                self.assertEqual(r.ignores, [])
                self.assertAlmostEqual(r.jours[J][champ], attendu)

    def test_2_autre_unite_ecartee_et_comptee(self):
        for corps in ({"poids_kg": "13 st"}, {"poids_kg": "85 kilos de trop"}, {"pas": "5 km"},
                      {"energie_active_kcal": "300 W"}, {"energie_repos_kcal": "1650 kcal/j"}):
            with self.subTest(corps=corps):
                r = self.lit({**corps, "pas": "1000"} if "pas" not in corps else {**corps, "poids_kg": 84})
                champ = next(iter(corps))
                self.assertNotIn(champ, r.jours.get(J, {}))  # pas lu avec une autre unité
                self.assertEqual(len(r.ignores), 1, r.ignores)
                self.assertIn("unité", r.ignores[0])

    def test_3_separateur_des_milliers(self):
        # des pas sont un nombre entier : « 8,432 » et « 8.432 » s'écrivent ainsi avec les milliers à l'anglaise
        for texte in ("8,432", "8.432", "8 432", "8\u202f432", "8432"):
            with self.subTest(texte=texte):
                self.assertEqual(self.lit({"pas": texte}).jours[J]["pas"], 8432)
        # une énergie de « 2,000 kcal » est ambiguë (2 kcal ou 2 000 kcal ?) : écartée et comptée, jamais devinée
        r = self.lit({"energie_active_kcal": "2,000 kcal", "pas": 100})
        self.assertNotIn("energie_active_kcal", r.jours[J])
        self.assertEqual(len(r.ignores), 1)
        # un poids garde sa virgule décimale (84,215 kg)
        self.assertAlmostEqual(self.lit({"poids_kg": "84,215"}).jours[J]["poids_kg"], 84.215)

    def test_4_doc_accordee(self):
        """README et en-tête du module disent ce qui est lu."""
        readme = (RACINE / "README.md").read_text(encoding="utf-8")
        for mot in ("185 lb", "2000 kJ", "unité inconnue", "8,432"):
            with self.subTest(mot=mot):
                self.assertTrue(mot in readme, f"README : « {mot} » absent")
                self.assertTrue(mot in (sante.__doc__ or ""), f"en-tête de sante.py : « {mot} » absent")


class ReglageEtPeseeDeSante(unittest.TestCase):
    """m5 : un réglage refait le jour d'une pesée reçue de Santé : une seule pesée ce jour-là, la manuelle."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Donnees(Path(self.tmp.name) / "merlin.db")
        r = calcul.valider_reglage(REGLAGE)
        self.db.ecrire_profil(1, r, calcul.calculer(r, J), jour=J - timedelta(days=30))

    def tearDown(self):
        self.db.fermer()
        self.tmp.cleanup()

    def test_1_la_saisie_du_reglage_prime(self):
        self.db.ecrire_sante(1, {J: {"poids_kg": 84.0}})
        self.assertEqual([(p["poids_kg"], p["origine"]) for p in self.db.pesees(1, J, J)], [(84.0, "sante")])
        r = calcul.valider_reglage({**REGLAGE, "poids_kg": 83.5})
        self.db.ecrire_profil(1, r, calcul.calculer(r, J), jour=J)
        self.assertEqual([(p["poids_kg"], p["origine"]) for p in self.db.pesees(1, J, J)], [(83.5, "manuel")])
        # Santé renvoie son poids ensuite : la saisie manuelle reste seule
        self.db.ecrire_sante(1, {J: {"poids_kg": 84.1}})
        self.assertEqual([(p["poids_kg"], p["origine"]) for p in self.db.pesees(1, J, J)], [(83.5, "manuel")])

    def test_2_les_autres_jours_ne_bougent_pas(self):
        veille = J - timedelta(days=1)
        self.db.ecrire_sante(1, {veille: {"poids_kg": 84.4}})
        r = calcul.valider_reglage({**REGLAGE, "poids_kg": 83.5})
        self.db.ecrire_profil(1, r, calcul.calculer(r, J), jour=J)
        self.assertEqual([(p["jour"], p["poids_kg"], p["origine"]) for p in self.db.pesees(1, veille, J)],
                         [(veille.isoformat(), 84.4, "sante"), (J.isoformat(), 83.5, "manuel")])


class NomDeLaMesure(unittest.TestCase):
    """m8 : « Basal Energy Burned » (doc officielle de Health Auto Export, « Supported Data and Metrics »)."""

    def test_1_nom_officiel(self):
        for chemin in ("README.md", "web/static/index.html"):
            with self.subTest(chemin=chemin):
                texte = (RACINE / chemin).read_text(encoding="utf-8")
                self.assertFalse("Resting Energy" in texte, f"{chemin} : « Resting Energy »")
                self.assertTrue("Basal Energy Burned" in texte, f"{chemin} : pas de « Basal Energy Burned »")


if __name__ == "__main__":
    unittest.main()
