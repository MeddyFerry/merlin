"""Lot web v4, partie C (demande de Meddy du 27/11) : énergie de l'Apple Watch, pas et poids venus d'Apple Santé.

Une web app ne lit pas HealthKit : le téléphone envoie lui-même ses données sur POST /api/sante, au format de
l'export « REST API » de Health Auto Export (doc officielle : help.healthyapps.dev, « Sync Apple Health Data to
REST API » et « JSON Export Format - Health Metrics », mises à jour le 31/10/2026 : corps {"data": {"metrics":
[{"name", "units", "data": [{"qty", "date": "yyyy-MM-dd HH:mm:ss Z"}]}]}}, en-tête Authorization: Bearer …),
ou au format simple d'un raccourci iOS. Authentifié par un jeton propre à l'utilisateur (créé dans Moi → Apple
Santé, montré une fois, révocable, gardé haché), jamais par le cookie de session. Un jour reçu remplace le même
jour reçu avant ; le poids reçu devient une pesée, sauf si une pesée a été notée à la main ce jour-là (la saisie
manuelle prime).
"""
import hashlib
import http.client
import json
import sqlite3
import tempfile
import threading
import types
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

J = date(2026, 11, 27)
REGLAGE = dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger", objectif="perdre", poids_vise_kg=77)


def hae(*metriques):
    """Corps d'une requête de Health Auto Export (export « REST API », JSON, version 2)."""
    return {"data": {"metrics": [{"name": n, "units": u, "data": d} for n, u, d in metriques], "workouts": []}}


def point(qty, quand):
    return {"qty": qty, "date": quand, "source": "Apple Watch de Meddy"}


class Lecture(unittest.TestCase):
    def test_1_export_health_auto_export(self):
        corps = hae(
            ("active_energy", "kcal", [point(210.5, "2026-11-26 00:00:00 +0100"), point(300, "2026-11-27 00:00:00 +0100")]),
            ("basal_energy_burned", "kJ", [point(7000, "2026-11-27 00:00:00 +0100")]),
            ("step_count", "count", [point(4000, "2026-11-27 09:00:00 +0100"), point(4432, "2026-11-27 18:00:00 +0100")]),
            ("weight_body_mass", "lb", [point(185, "2026-11-27 07:10:00 +0100")]),
            ("heart_rate", "count/min", [{"Min": 50, "Avg": 60, "Max": 90, "date": "2026-11-27 00:00:00 +0100"}]),
        )
        r = sante.lire(corps, aujourdhui=J)
        self.assertEqual(set(r.jours), {date(2026, 11, 26), date(2026, 11, 27)})
        self.assertEqual(r.jours[date(2026, 11, 26)], {"energie_active_kcal": 210.5})
        j = r.jours[J]
        self.assertEqual(j["energie_active_kcal"], 300)
        self.assertAlmostEqual(j["energie_repos_kcal"], 7000 / 4.184)
        self.assertEqual(j["pas"], 8432)  # points d'un même jour additionnés
        self.assertAlmostEqual(j["poids_kg"], 185 * 0.45359237)
        self.assertIn("heart_rate", " ".join(r.ignores))

    def test_2_jour_du_telephone_et_derniere_pesee_du_jour(self):
        corps = hae(("step_count", "count", [point(1200, "2026-11-26 23:30:00 -0800")]),  # 27/11 à Paris
                    ("weight_body_mass", "kg", [point(83.6, "2026-11-27 21:00:00 +0100"),
                                                point(84.0, "2026-11-27 07:00:00 +0100")]))
        r = sante.lire(corps, aujourdhui=J)
        self.assertEqual(r.jours[date(2026, 11, 26)], {"pas": 1200})  # le jour du téléphone, pas celui de Paris
        self.assertEqual(r.jours[J]["poids_kg"], 83.6)  # la plus tardive, quel que soit l'ordre

    def test_3_format_simple_du_raccourci(self):
        r = sante.lire({"energie_active_kcal": "512,5", "pas": "8\u202f432", "poids_kg": 84.2,
                        "energie_repos_kcal": "1 650 kcal"}, aujourdhui=J)
        self.assertEqual(r.jours, {J: {"energie_active_kcal": 512.5, "pas": 8432, "poids_kg": 84.2,
                                       "energie_repos_kcal": 1650}})
        r = sante.lire({"jours": [{"date": "2026-11-26", "pas": 9000}, {"date": "2026-11-27", "energie_repos_kcal": 1650}]},
                       aujourdhui=J)
        self.assertEqual(r.jours, {date(2026, 11, 26): {"pas": 9000}, J: {"energie_repos_kcal": 1650}})
        r = sante.lire({"date": "2026-11-25", "pas": 100}, aujourdhui=J)
        self.assertEqual(r.jours, {date(2026, 11, 25): {"pas": 100}})

    def test_4_valeurs_hors_bornes_ou_dates_impossibles_ecartees(self):
        corps = hae(("step_count", "count", [point(-5, "2026-11-25 00:00:00 +0100"), point(300000, "2026-11-24 00:00:00 +0100"),
                                             point(10, "2026-11-30 00:00:00 +0100"), point(10, "pas une date"),
                                             point("x", "2026-11-23 00:00:00 +0100"), point(50, "2026-11-22 00:00:00 +0100")]),
                    ("weight_body_mass", "kg", [point(500, "2026-11-27 07:00:00 +0100")]),
                    ("active_energy", "furlongs", [point(1, "2026-11-27 07:00:00 +0100")]))
        r = sante.lire(corps, aujourdhui=J)
        self.assertEqual(r.jours, {date(2026, 11, 22): {"pas": 50}})
        self.assertGreaterEqual(len(r.ignores), 7)

    def test_5_corps_illisibles(self):
        for corps in ([], {"data": {"metrics": "x"}}, {"data": []}, {"inconnu": 1}, {"jours": "x"},
                      {"jours": [{"date": "2026-11-27"}]}):
            with self.subTest(corps=corps):
                with self.assertRaises(sante.CorpsInvalide):
                    sante.lire(corps, aujourdhui=J)
        self.assertEqual(sante.lire(hae(), aujourdhui=J).jours, {})  # rien sur la période : pas une erreur
        trop = hae(("step_count", "count", [point(1, "2026-11-27 00:00:00 +0100")] * (sante.POINTS_MAX + 1)))
        with self.assertRaises(sante.CorpsInvalide):
            sante.lire(trop, aujourdhui=J)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Donnees(Path(self.tmp.name) / "merlin.db")

    def tearDown(self):
        self.db.fermer()
        self.tmp.cleanup()

    def pesees(self, jour):
        return [(p["poids_kg"], p["origine"]) for p in self.db.pesees(1, jour, jour)]


class Ecriture(Base):
    def test_1_un_jour_recu_remplace_le_meme_jour(self):
        self.assertFalse(self.db.sante_reliee(1))
        self.db.ecrire_sante(1, {J: {"energie_active_kcal": 300, "pas": 8432}})
        self.db.ecrire_sante(1, {J: {"energie_active_kcal": 350}})  # plus tard dans la journée
        s = self.db.sante_jour(1, J)
        self.assertEqual((s["energie_active_kcal"], s["pas"], s["energie_repos_kcal"]), (350, 8432, None))
        self.assertIsNone(self.db.sante_jour(1, J - timedelta(days=1)))
        self.assertIsNone(self.db.sante_jour(2, J))
        self.assertTrue(self.db.sante_reliee(1))
        self.assertFalse(self.db.sante_reliee(2))

    def test_2_le_poids_recu_devient_une_pesee_sans_doublon(self):
        r = self.db.ecrire_sante(1, {J - timedelta(days=1): {"poids_kg": 84.0}})
        self.assertEqual(r["pesees"], 1)
        self.db.ecrire_sante(1, {J - timedelta(days=1): {"poids_kg": 83.8}})  # même jour, nouvel envoi
        self.assertEqual(self.pesees(J - timedelta(days=1)), [(83.8, "sante")])

    def test_3_la_saisie_manuelle_prime(self):
        self.db.ajouter_pesee(1, 84.5, J)
        r = self.db.ecrire_sante(1, {J: {"poids_kg": 84.1}})
        self.assertEqual(r["pesees"], 0)
        self.assertEqual(self.pesees(J), [(84.5, "manuel")])
        j2 = J - timedelta(days=2)
        self.db.ecrire_sante(1, {j2: {"poids_kg": 84.1}})
        self.db.ajouter_pesee(1, 84.3, j2)  # pesée notée à la main après coup : celle de Santé part
        self.assertEqual(self.pesees(j2), [(84.3, "manuel")])

    def test_4_schema_version_5_et_colonnes(self):
        cx = sqlite3.connect(Path(self.tmp.name) / "merlin.db")
        self.assertEqual(cx.execute("PRAGMA user_version").fetchone()[0], 8)  # 6 : lot web v5 (journal.prevu) ; 7 : lot web v6 ; 8 : lot web v7
        cols = {r[1] for r in cx.execute("PRAGMA table_info(pesee)")}
        self.assertIn("origine", cols)
        self.assertIn("copie_de", {r[1] for r in cx.execute("PRAGMA table_info(journal)")})
        tables = {r[0] for r in cx.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertTrue({"sante_jour", "sante_jeton"} <= tables)
        cx.close()


class Jeton(Base):
    def test_1_garde_seulement_l_empreinte(self):
        t = self.db.creer_jeton_sante(1)
        self.assertGreaterEqual(len(t), 40)
        self.assertEqual(self.db.uid_jeton_sante(t), 1)
        with self.db.reserve.connexion() as cx:
            lignes = [tuple(r) for r in cx.execute("SELECT * FROM sante_jeton")]
        self.assertNotIn(t, json.dumps(lignes))
        self.assertIn(hashlib.sha256(t.encode()).hexdigest(), json.dumps(lignes))
        e = self.db.etat_sante(1)
        self.assertIsNotNone(e["jeton"]["cree_le"])
        self.assertNotIn(t, json.dumps(e))

    def test_2_un_nouveau_jeton_remplace_l_ancien_et_la_revocation_coupe(self):
        t1 = self.db.creer_jeton_sante(1)
        t2 = self.db.creer_jeton_sante(1)
        self.assertIsNone(self.db.uid_jeton_sante(t1))
        self.assertEqual(self.db.uid_jeton_sante(t2), 1)
        self.assertTrue(self.db.revoquer_jeton_sante(1))
        self.assertIsNone(self.db.uid_jeton_sante(t2))
        self.assertIsNone(self.db.etat_sante(1)["jeton"])
        for mauvais in (None, "", "x" * 500):
            self.assertIsNone(self.db.uid_jeton_sante(mauvais))


class Api(unittest.TestCase):
    google = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.cat = Catalogue(construire(d))
        cls.db = Donnees(d / "merlin.db")
        options = {"google": cls.google} if cls.google else {}
        cls.srv = serveur.creer_serveur("127.0.0.1", 0, cls.cat, cls.db, journal=False, **options)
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
            for t in ("sante_jour", "sante_jeton", "pesee", "journal"):
                cx.execute(f"DELETE FROM {t} WHERE 1 = 1")
        r = calcul.valider_reglage(REGLAGE)
        self.db.ecrire_profil(1, r, calcul.calculer(r, self.auj), jour=self.auj - timedelta(days=30))

    def appel(self, methode, chemin, corps=None, entetes=None, brut=None):
        data = brut if brut is not None else (None if corps is None else json.dumps(corps).encode())
        h = {"Content-Type": "application/json"} if data is not None else {}
        h.update(entetes or {})
        req = urllib.request.Request(self.base + chemin, data=data, method=methode, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def json(self, *a, **k):
        code, texte = self.appel(*a, **k)
        return code, json.loads(texte or "null")

    def quand(self, jours_avant=0, heure="08:00:00"):
        return f"{(self.auj - timedelta(days=jours_avant)).isoformat()} {heure} +0100"

    def test_1_sans_jeton_rien_ne_passe(self):
        corps = hae(("step_count", "count", [point(100, self.quand())]))
        for entetes in ({}, {"Authorization": "Bearer faux-jeton-inconnu-0000000000000000000000"},
                        {"Authorization": "Basic YWJjOmRlZg=="}, {"Authorization": "Bearer"}):
            with self.subTest(entetes=entetes):
                self.assertEqual(self.appel("POST", "/api/sante", corps, entetes)[0], 401)
        self.assertFalse(self.db.sante_reliee(1))

    def test_2_jeton_cree_montre_une_fois_puis_donnees_recues(self):
        code, r = self.json("GET", "/api/sante")
        self.assertEqual((code, r["jeton"], r["reliee"]), (200, None, False))
        code, r = self.json("POST", "/api/sante/jeton", {})
        self.assertEqual(code, 201)
        t = r["jeton"]
        code, texte = self.appel("GET", "/api/sante")
        self.assertNotIn(t, texte)  # montré une fois, jamais relu
        corps = hae(("active_energy", "kcal", [point(410, self.quand(0, "00:00:00"))]),
                    ("step_count", "count", [point(6000, self.quand(0, "00:00:00")), point(3000, self.quand(1, "00:00:00"))]),
                    ("weight_body_mass", "kg", [point(85.0, self.quand(0, "07:30:00"))]))
        code, r = self.json("POST", "/api/sante", corps, {"Authorization": f"Bearer {t}", "automation-period": "default",
                                                         "automation-aggregation": "days"})
        self.assertEqual(code, 200)
        self.assertEqual((r["jours"], r["pesees"]), (2, 1))
        code, j = self.json("GET", f"/api/jour?date={self.auj.isoformat()}")
        self.assertEqual((j["sante"]["energie_active_kcal"], j["sante"]["pas"], j["sante_reliee"]), (410, 6000, True))
        self.assertEqual(j["poids"]["jour_kg"], 85.0)
        # la pesée reçue est la plus récente : le profil suit, la cible se recalcule
        p = self.json("GET", "/api/profil")[1]["profil"]
        self.assertEqual(p["reglage"]["poids_kg"], 85.0)
        self.assertLess(p["cible_kcal"], calcul.calculer(calcul.valider_reglage(REGLAGE), self.auj)["cible_kcal"])
        e = self.json("GET", "/api/sante")[1]
        self.assertTrue(e["reliee"])
        self.assertEqual((e["reception"]["jours"], e["reception"]["periode"]), (2, "default"))
        self.assertIsNotNone(e["jeton"]["dernier_usage"])
        # schéma « bearer » sans majuscule : accepté (RFC 9110, le schéma ne tient pas compte de la casse)
        self.assertEqual(self.appel("POST", "/api/sante", hae(), {"Authorization": f"bearer {t}"})[0], 200)

    def test_3_remplacer_puis_revoquer(self):
        t1 = self.json("POST", "/api/sante/jeton", {})[1]["jeton"]
        t2 = self.json("POST", "/api/sante/jeton", {})[1]["jeton"]
        corps = hae(("step_count", "count", [point(100, self.quand())]))
        self.assertEqual(self.appel("POST", "/api/sante", corps, {"Authorization": f"Bearer {t1}"})[0], 401)
        self.assertEqual(self.appel("POST", "/api/sante", corps, {"Authorization": f"Bearer {t2}"})[0], 200)
        self.assertEqual(self.json("DELETE", "/api/sante/jeton")[0], 200)
        self.assertEqual(self.appel("POST", "/api/sante", corps, {"Authorization": f"Bearer {t2}"})[0], 401)

    def test_4_gros_envoi_accepte_tres_gros_refuse(self):
        t = self.json("POST", "/api/sante/jeton", {})[1]["jeton"]
        pts = [point(1, self.quand(k % 20, f"{k % 24:02d}:{k % 60:02d}:00")) for k in range(4000)]
        corps = json.dumps(hae(("step_count", "count", pts))).encode()
        self.assertGreater(len(corps), 200_000)
        self.assertEqual(self.appel("POST", "/api/sante", brut=corps, entetes={"Authorization": f"Bearer {t}"})[0], 200)
        # corps annoncé au-delà de la borne : refusé sur l'en-tête, avant toute lecture (rien n'est envoyé ici)
        cx = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
        cx.putrequest("POST", "/api/sante")
        for k, v in {"Content-Type": "application/json", "Content-Length": str(sante.CORPS_MAX + 1),
                     "Authorization": f"Bearer {t}", **({"Cookie": self.cookie} if self.google else {})}.items():
            cx.putheader(k, v)
        cx.endheaders()
        self.assertEqual(cx.getresponse().status, 413)
        cx.close()
        self.assertEqual(self.appel("POST", "/api/sante", brut=b"[", entetes={"Authorization": f"Bearer {t}"})[0], 400)
        # une autre route garde sa borne de 16 Kio
        self.assertEqual(self.appel("POST", "/api/pesees", brut=b'{"poids_kg": 80, "x": "' + b"a" * 20000 + b'"}')[0], 413)

    def test_5_poids_de_sante_et_saisie_manuelle(self):
        t = self.json("POST", "/api/sante/jeton", {})[1]["jeton"]
        self.assertEqual(self.json("POST", "/api/pesees", {"poids_kg": 86.0, "jour": self.auj.isoformat()})[0], 201)
        corps = hae(("weight_body_mass", "kg", [point(85.2, self.quand(0, "07:00:00"))]))
        code, r = self.json("POST", "/api/sante", corps, {"Authorization": f"Bearer {t}"})
        self.assertEqual((code, r["pesees"]), (200, 0))
        ps = self.json("GET", f"/api/pesees?du={self.auj.isoformat()}")[1]["pesees"]
        self.assertEqual([(p["poids_kg"], p["origine"]) for p in ps], [(86.0, "manuel")])

    def test_6_origine_etrangere_refusee(self):
        t = self.json("POST", "/api/sante/jeton", {})[1]["jeton"]
        code, _ = self.appel("POST", "/api/sante", hae(), {"Authorization": f"Bearer {t}", "Origin": "https://pirate.example"})
        self.assertEqual(code, 403)


class ApiCompteGoogle(Api):
    """Mode compte Google : la session (cookie) ouvre l'API de l'appli, jamais /api/sante."""
    google = types.SimpleNamespace(client_id="essai.apps.googleusercontent.com", proprietaire="meddy@example.com")

    def setUp(self):
        super().setUp()
        self.cookie = f"{serveur.COOKIE_SESSION}={self.db.creer_session(1)}"

    def appel(self, methode, chemin, corps=None, entetes=None, brut=None):
        h = {"Cookie": self.cookie}
        h.update(entetes or {})
        return super().appel(methode, chemin, corps, h, brut)

    def test_7_le_cookie_seul_ne_suffit_pas(self):
        self.assertEqual(self.appel("GET", f"/api/jour?date={self.auj.isoformat()}")[0], 200)  # session valable
        self.assertEqual(self.appel("POST", "/api/sante", hae())[0], 401)
        t = self.json("POST", "/api/sante/jeton", {})[1]["jeton"]
        sans_cookie = Api.appel(self, "POST", "/api/sante", hae(), {"Authorization": f"Bearer {t}"})
        self.assertEqual(sans_cookie[0], 200)  # le jeton seul suffit (Health Auto Export n'a pas de cookie)
        self.assertEqual(Api.appel(self, "POST", "/api/sante/jeton", {})[0], 401)  # créer un jeton : la session


if __name__ == "__main__":
    unittest.main()
