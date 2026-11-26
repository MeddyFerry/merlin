"""Relecture en aveugle du lot web (carte t_0ec388e2) : chaque constat reproduit avant correction.

I2 : recherche des marques (OFF vendus en France écartés, doublons, fiches à 0 kcal, mot de 2 lettres).
M2 : corps d'une requête acceptée resté dans la connexion. M3 : 500 au lieu de 400.
M4 : ligne de requête mal formée. M5 : plancher affiché « appliqué » sous la dépense. M8 : doublon au réessai.
"""
import contextlib
import io
import json
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from merlin_catalogue import stockage
from merlin_catalogue.modele import Aliment

from merlin_web import calcul, recherche, serveur
from merlin_web.donnees import Donnees
from merlin_web.recherche import Catalogue

from .fabrique import construire

PARIS = ZoneInfo("Europe/Paris")


def _off(code, nom, marque, kcal, pays):
    return Aliment("off", code, nom, marque=marque, code_barres=None, energie_kcal=kcal, proteines_g=5.0,
                   autres={"pays": pays}, licence="ODbL 1.0", version_source="2026-11-26")


def catalogue_marques(dossier: Path) -> Path:
    """Index où des produits étrangers à nom court passent devant (bm25) un produit vendu en France."""
    chemin = dossier / "marques.db"
    cx = stockage.ouvrir(chemin)
    etrangers = [_off(f"100{i}", "Ice cream", f"Brand{i}", 200 + i, ["en:united-states"]) for i in range(6)]
    francais = [
        _off("2001", "Crème glacée vanille, ice cream façon artisanale de Bretagne", "Glaces de Bretagne", 210,
             ["en:france"]),
        # même produit en plusieurs fiches (contributions OFF) : 544, 546, 0 et 336 kcal
        _off("3001", "Nutella", "Nutella", 544, ["en:france"]),
        _off("3002", "Nutella", "Nutella", 546, ["en:france"]),
        _off("3003", "Nutella", "Nutella", 0, ["en:france"]),
        _off("3004", "Nutella", "Nutella", 336, ["en:france"]),
        _off("4001", "Jambon", None, 0, ["en:france"]),
        _off("4002", "Jambon", None, 120, ["en:france"]),
        _off("4003", "Jambon supérieur", "Herta", 110, ["en:france"]),
        _off("5001", "Petit Beurre", "LU", 440, ["en:france"]),
    ]
    stockage.charger(cx, etrangers + francais, source="off", version="test", lot="off")
    stockage.charger(cx, [Aliment("ciqual", "28001", "Jambon cuit", energie_kcal=115, licence="Etalab 2.0",
                                  version_source="test")], source="ciqual", version="test", lot="ciqual")
    cx.close()
    return chemin


class RechercheMarques(unittest.TestCase):
    """I2 (recherche.py:137, 158-161, 126)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cat = Catalogue(catalogue_marques(Path(cls.tmp.name)))

    @classmethod
    def tearDownClass(cls):
        cls.cat.fermer()
        cls.tmp.cleanup()

    def cles(self, q):
        return [r["cle"] for r in self.cat.chercher(q)]

    def test_off_france_pas_ecarte_par_la_coupe(self):
        # la coupe de l'index (400 sur la base réelle) ne laisse entrer que des produits étrangers
        with mock.patch.object(recherche, "CANDIDATS_FTS", 4):
            c = self.cles("ice cream")
        self.assertIn("off:2001", c)
        etrangers = [x for x in c if x.startswith("off:100")]
        self.assertLess(c.index("off:2001"), c.index(etrangers[0]))

    def test_doublons_regroupes_sans_fiche_a_zero(self):
        r = [x for x in self.cat.chercher("nutella") if x["marque"] == "Nutella"]
        self.assertEqual(len(r), 1, [x["energie_kcal"] for x in r])
        self.assertGreater(r[0]["energie_kcal"], 0)

    def test_fiches_sans_marque_ou_a_zero_derriere(self):
        c = self.cles("jambon")
        self.assertEqual(c[0], "ciqual:28001")  # générique d'abord
        marques = [x for x in c if x.startswith("off:")]
        # Herta d'abord ; les deux « Jambon » sans marque n'en font qu'un, celui qui a des calories
        self.assertEqual(marques, ["off:4003", "off:4002"])

    def test_mot_de_deux_lettres_cherche_les_marques(self):
        self.assertIn("off:5001", self.cles("lu"))


class Serveur(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.cat = Catalogue(construire(d))
        cls.db = Donnees(d / "merlin.db")
        r = calcul.valider_reglage(dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger",
                                        objectif="perdre", poids_vise_kg=77))
        cls.db.ecrire_profil(1, r, calcul.calculer(r, cls.auj()), jour=cls.auj())
        cls.srv = serveur.creer_serveur("127.0.0.1", 0, cls.cat, cls.db, journal=True)
        cls.port = cls.srv.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.cat.fermer()
        cls.db.fermer()
        cls.tmp.cleanup()

    @staticmethod
    def auj():
        return datetime.now(PARIS).date()

    def appel(self, methode, chemin, corps=None):
        data = None if corps is None else json.dumps(corps).encode()
        req = urllib.request.Request(self.base + chemin, data=data, method=methode, headers={
            "Content-Type": "application/json", "Origin": self.base})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def brut(self, octets: bytes) -> bytes:
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as s:
            s.sendall(octets)
            recu = b""
            while True:
                try:
                    morceau = s.recv(65536)
                except socket.timeout:
                    break
                if not morceau:
                    break
                recu += morceau
        return recu

    # M2
    def test_corps_d_une_requete_acceptee_non_relu(self):
        passagere = b"GET /route-passagere HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"
        req = (f"GET /api/profil HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n"
               f"Content-Length: {len(passagere)}\r\n\r\n").encode() + passagere
        recu = self.brut(req)
        self.assertEqual(recu.count(b"HTTP/1.1 "), 1, recu[:400])
        self.assertTrue(recu.startswith(b"HTTP/1.1 "))

    # M3
    def test_rythme_minuscule_pas_d_erreur_500(self):
        st, r = self.appel("POST", "/api/calcul", dict(poids_kg=87, taille_cm=180, age=32, sexe="homme",
                                                         activite="leger", objectif="perdre", poids_vise_kg=77,
                                                         rythme_pct=1e-9))
        self.assertIn(st, (200, 400), r)
        if st == 200:
            self.assertIsNone(r["calcul"]["date_visee"])

    def test_dates_hors_calendrier_400(self):
        for chemin in ("/api/semaine?fin=0001-01-03", "/api/jour?date=0001-01-01", "/api/semaine?fin=9999-12-31"):
            with self.subTest(chemin=chemin):
                self.assertEqual(self.appel("GET", chemin)[0], 400)

    def test_ajout_dans_un_futur_lointain_refuse(self):
        st, _ = self.appel("POST", "/api/journal", dict(cle="ciqual:26037", quantite=100, repas="midi",
                                                          jour="2099-01-01"))
        self.assertEqual(st, 400)
        demain = (self.auj() + timedelta(days=1)).isoformat()  # téléphone en avance sur le serveur : permis
        st, r = self.appel("POST", "/api/journal", dict(cle="ciqual:26037", quantite=100, repas="midi", jour=demain))
        self.assertEqual(st, 201, r)
        self.appel("DELETE", f"/api/journal/{r['ligne']['id']}")

    # M4
    def test_ligne_de_requete_mal_formee(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            recu = self.brut(b"GET /x HTTP/9.9\r\n\r\n")
        self.assertRegex(recu[:20], rb"^HTTP/1\.[01] (400|505)")
        self.assertNotIn("AttributeError", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())

    # M8
    def test_reessai_avec_la_meme_cle_sans_doublon(self):
        corps = dict(cle="ciqual:19024", quantite=125, repas="matin", jour=self.auj().isoformat(),
                     id_client="5d1f8c1e-0d7a-4c55-9a51-2b1d8d6f0a11")
        st1, r1 = self.appel("POST", "/api/journal", corps)
        st2, r2 = self.appel("POST", "/api/journal", corps)
        self.assertEqual(st1, 201)
        self.assertIn(st2, (200, 201))
        self.assertEqual(r1["ligne"]["id"], r2["ligne"]["id"])
        lignes = [x for x in self.db.journal_periode(1, self.auj(), self.auj()) if x["cle"] == "ciqual:19024"]
        self.assertEqual(len(lignes), 1)
        st3, _ = self.appel("POST", "/api/journal", dict(corps, id_client="pas une clé <script>"))
        self.assertEqual(st3, 400)
        self.appel("DELETE", f"/api/journal/{r1['ligne']['id']}")


class Plancher(unittest.TestCase):
    """M5 (calcul.py:134-137) : dépense déjà sous le plancher."""

    def test_sous_le_plancher_dit_tel_quel(self):
        r = calcul.valider_reglage(dict(poids_kg=45, taille_cm=150, age=80, sexe="femme", activite="sedentaire",
                                        objectif="perdre", poids_vise_kg=43))
        c = calcul.calculer(r, date(2026, 11, 26))
        self.assertLess(c["dej"], c["plancher_kcal"])
        self.assertTrue(c["sous_plancher"])
        self.assertAlmostEqual(c["cible_kcal"], c["dej"])
        self.assertEqual(c["ajustement"], 0)

    def test_plancher_ordinaire(self):
        r = calcul.valider_reglage(dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger",
                                        objectif="perdre", poids_vise_kg=77))
        self.assertFalse(calcul.calculer(r, date(2026, 11, 26))["sous_plancher"])


if __name__ == "__main__":
    unittest.main()
