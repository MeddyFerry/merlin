"""API HTTP : serveur réel sur un port éphémère de 127.0.0.1, catalogue de test."""
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from merlin_web import serveur
from merlin_web.donnees import Donnees
from merlin_web.recherche import Catalogue

from .fabrique import CODE_NUTELLA, construire

RACINE = Path(__file__).resolve().parents[2]
REGLAGE = dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger", objectif="perdre",
               poids_vise_kg=77)


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.cat = Catalogue(construire(d))
        cls.db = Donnees(d / "merlin.db")
        cls.srv = serveur.creer_serveur("127.0.0.1", 0, cls.cat, cls.db, journal=False)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        cls.th = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.th.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.cat.fermer()
        cls.db.fermer()
        cls.tmp.cleanup()

    def appel(self, methode, chemin, corps=None, entetes=None):
        data = None if corps is None else json.dumps(corps).encode()
        h = {"Content-Type": "application/json"} if corps is not None else {}
        h.update(entetes or {})
        req = urllib.request.Request(self.base + chemin, data=data, method=methode, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                brut = r.read()
                return r.status, dict(r.headers), brut
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def json(self, methode, chemin, corps=None, **k):
        code, h, brut = self.appel(methode, chemin, corps, **k)
        return code, json.loads(brut or b"null")

    # --- réglage et cible
    def test_00_profil_absent_puis_reglage(self):
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("DELETE FROM profil WHERE user_id = 1")
        code, r = self.json("GET", "/api/profil")
        self.assertEqual((code, r["profil"]), (200, None))
        code, r = self.json("POST", "/api/calcul", REGLAGE)
        self.assertEqual(code, 200)
        self.assertAlmostEqual(r["calcul"]["cible_kcal"], 1812.25)
        self.assertIsNone(self.json("GET", "/api/profil")[1]["profil"])  # aperçu : rien d'écrit
        code, r = self.json("PUT", "/api/profil", REGLAGE)
        self.assertEqual(code, 200)
        self.assertAlmostEqual(self.json("GET", "/api/profil")[1]["profil"]["calcul"]["cible_kcal"], 1812.25)

    def test_reglage_invalide(self):
        code, r = self.json("PUT", "/api/profil", dict(REGLAGE, age=5))
        self.assertEqual(code, 400)
        self.assertIn("erreur", r)

    # --- chercher, ajouter, jour
    def test_chercher(self):
        code, r = self.json("GET", "/api/chercher?q=saumon")
        self.assertEqual(code, 200)
        # test d'interface du 26/11 (Meddy) : pour un seul mot, le saumon cuit passe avant le fumé
        self.assertEqual(r["resultats"][0]["cle"], "ciqual:26037")
        self.assertEqual(self.json("GET", "/api/chercher?q=")[1]["resultats"], [])

    def test_code_barres(self):
        code, r = self.json("GET", f"/api/code?code={CODE_NUTELLA}")
        self.assertEqual((code, r["aliment"]["source"]), (200, "off"))
        self.assertEqual(self.json("GET", "/api/code?code=123")[0], 404)

    def test_ajouter_puis_jour(self):
        self.json("PUT", "/api/profil", REGLAGE)
        code, r = self.json("POST", "/api/journal",
                            {"cle": "ciqual:26037", "quantite": 150, "repas": "midi", "jour": "2026-11-20"})
        self.assertEqual(code, 201)
        self.assertAlmostEqual(r["ligne"]["energie_kcal"], 307.5)
        self.assertAlmostEqual(r["jour"]["mange_kcal"], 307.5)
        code, j = self.json("GET", "/api/jour?date=2026-11-20")
        self.assertEqual(code, 200)
        self.assertAlmostEqual(j["reste_kcal"], 1812.25 - 307.5)
        self.assertEqual(j["repas"]["midi"]["lignes"][0]["nom"], "Saumon, cuit au four")
        # retirer
        code, r2 = self.json("DELETE", f"/api/journal/{r['ligne']['id']}")
        self.assertEqual(code, 200)
        self.assertEqual(r2["jour"]["mange_kcal"], 0)
        self.assertEqual(self.json("DELETE", f"/api/journal/{r['ligne']['id']}")[0], 404)

    def test_ajout_refuse(self):
        for corps in ({"cle": "ciqual:inconnu", "quantite": 100, "repas": "midi"},
                      {"cle": "ciqual:26037", "quantite": 0, "repas": "midi"},
                      {"cle": "ciqual:26037", "quantite": 100, "repas": "nuit"},
                      {"cle": "ciqual:26037", "quantite": 100, "repas": "midi", "jour": "26/11/2026"}):
            with self.subTest(corps=corps):
                self.assertIn(self.json("POST", "/api/journal", corps)[0], (400, 404))

    def test_semaine_et_recents(self):
        code, r = self.json("GET", "/api/semaine?fin=2026-11-26")
        self.assertEqual((code, len(r["jours"])), (200, 7))
        self.assertEqual(self.json("GET", "/api/recents")[0], 200)

    def test_export(self):
        code, h, brut = self.appel("GET", "/api/export")
        self.assertEqual(code, 200)
        self.assertIn("attachment", h.get("Content-Disposition", ""))
        self.assertIn("journal", json.loads(brut))

    # --- garde-fous
    def test_connexions_bornees(self):
        """Un fil par requête ne doit pas laisser une connexion ouverte par requête."""
        for _ in range(40):
            self.json("GET", "/api/chercher?q=saumon")
            self.json("GET", "/api/jour?date=2026-11-26")
        self.assertLessEqual(self.cat.reserve.ouvertes, self.cat.reserve.taille)
        self.assertLessEqual(self.db.reserve.ouvertes, self.db.reserve.taille)

    def test_corps_non_lu_ne_pollue_pas_la_connexion(self):
        """Refus avant lecture du corps (403, 421) : la connexion est fermée, pas relue."""
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=5)
        for entetes in ({"Origin": "https://mechant.example"}, {"Host": "mechant.example"}):
            with self.subTest(entetes=entetes):
                c.request("PUT", "/api/profil", body=b"{}", headers={"Content-Type": "application/json", **entetes})
                r = c.getresponse()
                r.read()
                self.assertIn(r.status, (403, 421))
                self.assertEqual(r.getheader("Connection"), "close")
                c.request("GET", "/api/profil")
                r = c.getresponse()
                r.read()
                self.assertEqual(r.status, 200)
        c.close()

    def test_parametres_trop_nombreux(self):
        q = "&".join(f"x{i}=1" for i in range(30))
        self.assertEqual(self.appel("GET", f"/api/chercher?{q}")[0], 400)

    def test_ecriture_exige_json(self):
        req = urllib.request.Request(self.base + "/api/journal", data=b"cle=x", method="POST",
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(e.exception.code, 415)

    def test_origine_etrangere_refusee(self):
        code, _, _ = self.appel("PUT", "/api/profil", REGLAGE, entetes={"Origin": "https://mechant.example"})
        self.assertEqual(code, 403)

    def test_hote_inconnu_refuse(self):
        code, _, _ = self.appel("GET", "/api/profil", entetes={"Host": "mechant.example"})
        self.assertEqual(code, 421)

    def test_json_casse(self):
        req = urllib.request.Request(self.base + "/api/profil", data=b"{pas du json", method="PUT",
                                     headers={"Content-Type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(e.exception.code, 400)

    def test_route_inconnue(self):
        self.assertEqual(self.appel("GET", "/api/rien")[0], 404)
        self.assertEqual(self.appel("GET", "/../../etc/passwd")[0], 404)
        self.assertEqual(self.appel("GET", "/%2e%2e/%2e%2e/etc/passwd")[0], 404)

    # --- fichiers de l'appli
    def test_logo_servi_tel_quel(self):
        code, h, brut = self.appel("GET", "/logo.svg")
        self.assertEqual(code, 200)
        self.assertEqual(brut, (RACINE / "design" / "Merlin_Logo.svg").read_bytes())
        self.assertTrue(h["Content-Type"].startswith("image/svg+xml"))

    def test_coquille_pwa(self):
        code, h, brut = self.appel("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn(b'rel="manifest"', brut)
        self.assertIn("default-src 'self'", h["Content-Security-Policy"])
        self.assertEqual(h["X-Content-Type-Options"], "nosniff")
        code, h, brut = self.appel("GET", "/manifest.webmanifest")
        m = json.loads(brut)
        self.assertEqual((m["display"], m["start_url"]), ("standalone", "/"))
        for icone in m["icons"]:
            self.assertEqual(self.appel("GET", icone["src"])[0], 200)
        code, h, _ = self.appel("GET", "/sw.js")
        self.assertEqual(code, 200)
        self.assertIn("javascript", h["Content-Type"])
        self.assertEqual(self.appel("GET", "/fonts/Kosko-Bold.woff2")[0], 200)


class Sauvegarde(unittest.TestCase):
    """Tout ce que l'utilisateur saisit est écrit côté serveur et relu : brouillon du réglage,
    profil modifiable à tout moment, pesées historisées avec leur date, cible recalculée."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.cat = Catalogue(construire(d))
        self.db = Donnees(d / "merlin.db")
        self.srv = serveur.creer_serveur("127.0.0.1", 0, self.cat, self.db, journal=False)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.aujourdhui = self.srv.aujourdhui().isoformat()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.cat.fermer()
        self.db.fermer()
        self.tmp.cleanup()

    json = Api.json
    appel = Api.appel

    def test_brouillon_du_reglage(self):
        self.assertEqual(self.json("GET", "/api/brouillon"), (200, {"brouillon": None}))
        b = {"reglage": {"poids_kg": 85.7, "taille_cm": 174, "age": 29, "sexe": "homme"}, "etape": "activite"}
        code, r = self.json("PUT", "/api/brouillon", b)
        self.assertEqual(code, 200)
        code, r = self.json("GET", "/api/brouillon")
        self.assertEqual((r["brouillon"]["reglage"], r["brouillon"]["etape"]), (b["reglage"], "activite"))
        # le réglage terminé efface le brouillon
        self.assertEqual(self.json("PUT", "/api/profil", REGLAGE)[0], 200)
        self.assertEqual(self.json("GET", "/api/brouillon")[1], {"brouillon": None})

    def test_brouillon_refuse(self):
        for b in ({"reglage": {"poids_kg": "beaucoup"}}, {"reglage": {}, "etape": "nulle-part"},
                  {"reglage": {"sexe": "autre"}}, {"reglage": []}, {"reglage": {"poids_kg": 1e9}}):
            with self.subTest(b=b):
                self.assertEqual(self.json("PUT", "/api/brouillon", b)[0], 400)
        code, _ = self.json("PUT", "/api/brouillon", {"reglage": {"poids_kg": 80, "inconnu": 1}})
        self.assertEqual(code, 200)
        self.assertNotIn("inconnu", self.json("GET", "/api/brouillon")[1]["brouillon"]["reglage"])

    def test_pesees_historisees_et_cible_recalculee(self):
        code, r = self.json("PUT", "/api/profil", REGLAGE)
        cible_87 = r["profil"]["cible_kcal"]
        code, r = self.json("GET", "/api/pesees")
        self.assertEqual(code, 200)
        self.assertEqual([(p["jour"], p["poids_kg"]) for p in r["pesees"]], [(self.aujourdhui, 87)])
        # même poids, autre réglage : pas de nouvelle pesée
        self.json("PUT", "/api/profil", dict(REGLAGE, activite="modere"))
        self.assertEqual(len(self.json("GET", "/api/pesees")[1]["pesees"]), 1)
        # nouvelle pesée : historisée, profil et cible recalculés
        code, r = self.json("POST", "/api/pesees", {"poids_kg": 85.5})
        self.assertEqual(code, 201)
        self.assertEqual(r["profil"]["reglage"]["poids_kg"], 85.5)
        self.assertEqual(r["profil"]["reglage"]["activite"], "modere")
        self.assertNotEqual(r["profil"]["cible_kcal"], cible_87)
        pesees = self.json("GET", "/api/pesees")[1]["pesees"]
        self.assertEqual([p["poids_kg"] for p in pesees], [87, 85.5])
        self.assertTrue(all(p["jour"] == self.aujourdhui and p["cree_le"] for p in pesees))
        # relu au lancement : le profil a le dernier poids
        self.assertEqual(self.json("GET", "/api/profil")[1]["profil"]["reglage"]["poids_kg"], 85.5)

    def test_modifier_le_profil_a_tout_moment(self):
        self.json("PUT", "/api/profil", REGLAGE)
        for champ, valeur in (("taille_cm", 175), ("age", 33), ("activite", "tres"), ("objectif", "garder"),
                              ("sexe", "femme")):
            with self.subTest(champ=champ):
                code, r = self.json("PUT", "/api/profil", dict(self.json("GET", "/api/profil")[1]["profil"]["reglage"],
                                                               **{champ: valeur}))
                self.assertEqual(code, 200)
                self.assertEqual(self.json("GET", "/api/profil")[1]["profil"]["reglage"][champ], valeur)

    def test_pesee_sous_le_poids_vise(self):
        self.json("PUT", "/api/profil", REGLAGE)  # perdre jusqu'à 77 kg
        code, r = self.json("POST", "/api/pesees", {"poids_kg": 76.5})
        self.assertEqual(code, 201)
        self.assertIn("objectif", r["alerte"])
        self.assertEqual([p["poids_kg"] for p in self.json("GET", "/api/pesees")[1]["pesees"]], [87, 76.5])

    def test_pesee_refusee(self):
        for corps in ({"poids_kg": 5}, {"poids_kg": "lourd"}, {}, {"poids_kg": 80, "jour": "demain"}):
            with self.subTest(corps=corps):
                self.assertEqual(self.json("POST", "/api/pesees", corps)[0], 400)

    def test_ajout_relu(self):
        """Ajouter un aliment, relire comme au relancement : il est au journal."""
        self.json("PUT", "/api/profil", REGLAGE)
        self.json("POST", "/api/journal", {"cle": "ciqual:26037", "quantite": 120, "repas": "soir"})
        j = self.json("GET", f"/api/jour?date={self.aujourdhui}")[1]
        self.assertEqual([x["nom"] for x in j["repas"]["soir"]["lignes"]], ["Saumon, cuit au four"])


if __name__ == "__main__":
    unittest.main()
