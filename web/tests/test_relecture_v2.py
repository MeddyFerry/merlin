"""Relecture en aveugle du lot web v2 (carte t_df0e01a1) : chaque constat reproduit avant correction.

N1 : produits réellement à 0 kcal écartés de la recherche (« eau »). N2 : sans liste d'adresses, le premier
compte Google venu reprend l'utilisateur 1. N3 : CSP de la page servie hors session (styles de Google).
m1 : jeton sans nonce accepté. m2 : nonces évincés par 1 001 GET /api/session. m3 : réessai modifié ignoré.
m4 : injection CSV (saut de ligne, pleine chasse) et code-barres lu en nombre. m5 : regroupement après la
coupe. m6 : pesées (date du téléphone, demain, même poids, pesée initiale). m7 : une pesée efface le
brouillon. m9 : caractères de contrôle au journal. m11 : budget atteint à froid, aucune marque.
m12 : base de version supérieure remise à 3. Q4 : valeurs exactes dans le .xlsx.
"""
import contextlib
import http.client
import io
import json
import socket
import sqlite3
import tempfile
import threading
import unittest
import urllib.parse
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from merlin_catalogue import stockage
from merlin_catalogue.modele import Aliment

from merlin_web import __main__ as principal
from merlin_web import calcul, recherche, serveur
from merlin_web.donnees import Donnees
from merlin_web.recherche import Catalogue

from .fabrique import CODE_USDA_SEUL, construire

try:
    import jwt  # noqa: F401

    from .emetteur import CLIENT_ID, EmetteurFactice
except ImportError:  # pragma: no cover - interpréteur sans les dépendances de web/requirements.txt
    EmetteurFactice = None

PARIS = ZoneInfo("Europe/Paris")
SANS_DEPENDANCES = "PyJWT/cryptography absents : lancer avec /opt/data/venvs/merlin/bin/python"
REGLAGE = dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger", objectif="perdre", poids_vise_kg=77)
PROPRIETAIRE = "meddy@example.com"


def auj():
    return datetime.now(PARIS).date()


def _off(code, nom, marque, kcal, p=None, g=None, lip=None, pays=("en:france",)):
    return Aliment("off", code, nom, marque=marque, energie_kcal=kcal, proteines_g=p, glucides_g=g, lipides_g=lip,
                   autres={"pays": list(pays)}, licence="ODbL 1.0", version_source="2026-11-26")


def catalogue_eau(dossier: Path) -> Path:
    """Fiches d'eau vendues en France : les justes sont à 0 kcal et 0 g ; d'autres sont fausses (OFF)."""
    chemin = dossier / "eau.db"
    cx = stockage.ouvrir(chemin)
    stockage.charger(cx, [
        _off("1001", "Eau", "Cristaline", 23, p=35, g=2.7, lip=0),  # macros qui contredisent l'énergie
        _off("1002", "Eau", "Cristaline", 0, p=0, g=0, lip=0),  # la fiche juste
        _off("1003", "Eau minérale naturelle", "Evian", 0, p=0, g=0, lip=0),
        _off("1004", "Eau de source", "Lidl", 60, p=0, g=68, lip=0),  # 4 × 68 = 272 kcal annoncées par les macros
        _off("1005", "Eau", "Volvic", 0),  # 0 kcal, aucune macro : on ne sait pas
        _off("1006", "Eau pétillante", "Perrier", 0, p=0, g=0, lip=0),
        _off("1007", "Eau aromatisée pêche", "Volvic", 18, p=0, g=4.4, lip=0),
    ], source="off", version="test", lot="off")
    stockage.charger(cx, [Aliment("ciqual", "18066", "Eau du robinet", energie_kcal=0, proteines_g=0, glucides_g=0,
                                  lipides_g=0, licence="Etalab 2.0", version_source="test")],
                     source="ciqual", version="test", lot="ciqual")
    cx.close()
    return chemin


def catalogue_cola(dossier: Path) -> Path:
    """Dix fiches du même produit (contributions OFF) mieux notées par bm25 que trois autres produits."""
    chemin = dossier / "cola.db"
    cx = stockage.ouvrir(chemin)
    meme = [_off(f"20{i:02d}", "Coca-Cola", "Coca-Cola", 42 + i % 2, g=10.6, lip=0, p=0) for i in range(10)]
    autres = [_off("3001", "Coca-Cola zéro sucres, canette de 33 cl", "Coca-Cola", 0.3, p=0, g=0, lip=0),
              _off("3002", "Coca-Cola cherry, bouteille plastique de 50 cl", "Coca-Cola", 45, p=0, g=11.2, lip=0),
              _off("3003", "Coca-Cola vanille, saveur vanille, bouteille de 50 cl", "Coca-Cola", 44, p=0, g=11, lip=0)]
    stockage.charger(cx, meme + autres, source="off", version="test", lot="off")
    cx.close()
    return chemin


class _ConnexionLente:
    """Connexion dont la requête classée par pertinence (ORDER BY f.rank) est coupée par le budget, comme à
    froid sur le catalogue réel (relecture m11 : « ice cream » 3,13 s, partiel, 0 marque)."""

    def __init__(self, cx):
        self._cx = cx

    def execute(self, sql, *args):
        if "ORDER BY f.rank" in sql:
            raise sqlite3.OperationalError("interrupted")
        return self._cx.execute(sql, *args)

    def __getattr__(self, nom):
        return getattr(self._cx, nom)


class Recherche(unittest.TestCase):
    """N1, m5, m11 (recherche.py)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.eau = Catalogue(catalogue_eau(Path(cls.tmp.name)))
        cls.cola = Catalogue(catalogue_cola(Path(cls.tmp.name)))

    @classmethod
    def tearDownClass(cls):
        cls.eau.fermer()
        cls.cola.fermer()
        cls.tmp.cleanup()

    def marques(self, cat, q):
        return [r for r in cat.chercher(q, 60) if r["rang"] >= 2]

    def verifier_eau(self, cles):
        # les fiches justes à 0 kcal sont là ; pour « Eau · Cristaline », la fiche juste représente le produit
        for juste in ("off:1002", "off:1003", "off:1006"):
            self.assertIn(juste, cles)
        self.assertNotIn("off:1001", cles)
        # elles passent devant les fiches dont les macros contredisent l'énergie, ou qui n'en ont pas
        derniere_juste = max(cles.index(c) for c in ("off:1002", "off:1003", "off:1006"))
        for douteuse in ("off:1004", "off:1005"):
            self.assertIn(douteuse, cles)
            self.assertGreater(cles.index(douteuse), derniere_juste, cles)

    def test_n1_eau_a_zero_kcal_montree(self):
        self.verifier_eau([r["cle"] for r in self.marques(self.eau, "eau")])

    def test_n1_eau_quand_la_france_suffit(self):
        # sur le catalogue réel, la requête « vendus en France » remplit la coupe : plus de seconde requête
        # (3 produits retenus : lesquels, c'est bm25 qui le dit ; aucun n'est écarté pour ses 0 kcal)
        with mock.patch.object(recherche, "CANDIDATS_FRANCE", 3):
            r = self.marques(self.eau, "eau")
        cles = [x["cle"] for x in r]
        self.assertIn("off:1002", cles)
        self.assertNotIn("off:1001", cles)
        self.assertTrue(any(x["energie_kcal"] == 0 and x["cle"] != "off:1005" for x in r), cles)

    def test_m5_regroupement_avant_la_coupe(self):
        with mock.patch.object(recherche, "CANDIDATS_FRANCE", 4):
            cles = [r["cle"] for r in self.marques(self.cola, "coca cola")]
        self.assertEqual(sum(1 for c in cles if c.startswith("off:20")), 1, cles)
        for autre in ("off:3001", "off:3002", "off:3003"):
            self.assertIn(autre, cles)

    def test_m11_requete_classee_coupee_garde_des_marques(self):
        reelle = self.eau.reserve.connexion

        @contextlib.contextmanager
        def lente():
            with reelle() as cx:
                yield _ConnexionLente(cx)

        with mock.patch.object(self.eau.reserve, "connexion", lente):
            d = self.eau.chercher_detail("eau", 30)
        self.assertTrue(d["partiel"])
        cles = [r["cle"] for r in d["resultats"] if r["rang"] >= 2]
        self.assertIn("off:1003", cles)


class _ServeurBase(unittest.TestCase):
    google = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.cat = Catalogue(construire(d))
        cls.db = Donnees(d / "merlin.db")
        r = calcul.valider_reglage(REGLAGE)
        cls.db.ecrire_profil(1, r, calcul.calculer(r, auj()), jour=auj())
        cls.srv = serveur.creer_serveur("127.0.0.1", 0, cls.cat, cls.db, journal=False)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.cat.fermer()
        cls.db.fermer()
        cls.tmp.cleanup()

    def appel(self, methode, chemin, corps=None, entetes=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Origin": f"http://127.0.0.1:{self.port}", **(entetes or {})}
        data = None
        if corps is not None:
            data = json.dumps(corps).encode()
            h["Content-Type"] = "application/json"
        c.request(methode, chemin, body=data, headers=h)
        r = c.getresponse()
        brut = r.read()
        c.close()
        try:
            return r.status, json.loads(brut or b"null"), r.headers
        except ValueError:
            return r.status, brut, r.headers


class SansCompte(_ServeurBase):
    """m3, m6 (c, même poids), m7, N3 (mode sans compte : CSP inchangée)."""

    def test_m3_reessai_modifie_met_la_ligne_a_jour(self):
        corps = dict(cle="ciqual:26037", quantite=100, repas="midi", jour=auj().isoformat(),
                     id_client="cle-m3-0000000001")
        st1, r1, _ = self.appel("POST", "/api/journal", corps)
        st2, r2, _ = self.appel("POST", "/api/journal", dict(corps, quantite=150, repas="soir"))
        self.assertEqual(st1, 201)
        self.assertEqual(st2, 200, r2)
        self.assertEqual(r2["ligne"]["id"], r1["ligne"]["id"])
        self.assertEqual((r2["ligne"]["quantite"], r2["ligne"]["repas"]), (150, "soir"))
        lignes = [x for x in self.db.journal_periode(1, auj(), auj()) if x["cle"] == "ciqual:26037"]
        self.assertEqual([(x["quantite"], x["repas"]) for x in lignes], [(150, "soir")])
        # même clé pour un autre aliment : conflit, rien n'est écrasé
        st3, r3, _ = self.appel("POST", "/api/journal", dict(corps, cle="ciqual:19024"))
        self.assertEqual(st3, 409, r3)
        self.appel("DELETE", f"/api/journal/{r1['ligne']['id']}")

    def test_m6_pesee_datee_par_le_telephone_jusqu_a_demain(self):
        demain = (auj() + timedelta(days=1)).isoformat()
        st, r, _ = self.appel("POST", "/api/pesees", {"poids_kg": 86.5, "jour": demain})
        self.assertEqual(st, 201, r)  # comme le journal : téléphone en avance d'un fuseau
        self.assertEqual(r["pesee"]["jour"], demain)
        st, _, _ = self.appel("POST", "/api/pesees", {"poids_kg": 86.5, "jour": (auj() + timedelta(days=2)).isoformat()})
        self.assertEqual(st, 400)
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("DELETE FROM pesee WHERE jour = ?", (demain,))

    def test_m6_meme_poids_un_autre_jour_puis_le_meme_jour(self):
        hier = (auj() - timedelta(days=1)).isoformat()
        self.db.ajouter_pesee(1, 84.0, date.fromisoformat(hier))
        try:
            avant = len(self.db.pesees(1, None, None))
            st, r, _ = self.appel("POST", "/api/pesees", {"poids_kg": 84.0, "jour": auj().isoformat()})
            self.assertEqual(st, 201, r)
            self.assertEqual(len(self.db.pesees(1, None, None)), avant + 1)
            # même poids, même jour (Entrée puis sortie du champ) : pas de doublon
            st, r2, _ = self.appel("POST", "/api/pesees", {"poids_kg": 84.0, "jour": auj().isoformat()})
            self.assertEqual(st, 200, r2)
            self.assertEqual(r2["pesee"]["id"], r["pesee"]["id"])
            self.assertEqual(len(self.db.pesees(1, None, None)), avant + 1)
        finally:
            with self.db.reserve.connexion() as cx, cx:
                cx.execute("DELETE FROM pesee WHERE poids_kg = 84.0")
            r = calcul.valider_reglage(REGLAGE)
            self.db.ecrire_profil(1, r, calcul.calculer(r, auj()), jour=auj())

    def test_m7_une_pesee_garde_le_brouillon(self):
        self.db.ecrire_brouillon(1, {"poids_kg": 91, "taille_cm": 183}, "taille")
        try:
            st, r, _ = self.appel("POST", "/api/pesees", {"poids_kg": 86.0, "jour": auj().isoformat()})
            self.assertEqual(st, 201, r)
            b = self.db.lire_brouillon(1)
            self.assertIsNotNone(b)
            self.assertEqual(b["etape"], "taille")
        finally:
            with self.db.reserve.connexion() as cx, cx:
                cx.execute("DELETE FROM brouillon")
                cx.execute("DELETE FROM pesee WHERE poids_kg = 86.0")
            r = calcul.valider_reglage(REGLAGE)
            self.db.ecrire_profil(1, r, calcul.calculer(r, auj()), jour=auj())

    def test_n3_csp_sans_compte_inchangee(self):
        _, _, h = self.appel("GET", "/")
        self.assertNotIn("unsafe-inline", h["Content-Security-Policy"])
        self.assertNotIn("accounts.google.com", h["Content-Security-Policy"])


class Journal(unittest.TestCase):
    """m9 : le journal du serveur échappe les caractères de contrôle du chemin et de la méthode."""

    def test_m9_caracteres_de_controle_echappes(self):
        with tempfile.TemporaryDirectory() as t:
            cat = Catalogue(construire(Path(t)))
            db = Donnees(Path(t) / "m.db")
            srv = serveur.creer_serveur("127.0.0.1", 0, cat, db, journal=True)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            err = io.StringIO()
            try:
                with contextlib.redirect_stderr(err):
                    for brut in (b"GET /x\x1b[31mROUGE\x1b[0m HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n",
                                 b"BR\x1bEW /y HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"):
                        with socket.create_connection(("127.0.0.1", srv.server_address[1]), timeout=5) as s:
                            s.sendall(brut)
                            while s.recv(65536):
                                pass
            finally:
                srv.shutdown()
                srv.server_close()
                cat.fermer()
                db.fermer()
            journal = err.getvalue()
            self.assertIn("ROUGE", journal)
            self.assertNotIn("\x1b", journal)
            self.assertIn("\\x1b", journal)


class Base(unittest.TestCase):
    """m6 (d), m12 : migration de la base de l'utilisateur."""

    def test_m6_migration_cree_la_pesee_du_profil(self):
        with tempfile.TemporaryDirectory() as t:
            chemin = Path(t) / "merlin.db"
            # base d'avant la v2 : profil seul, pas de table des pesées
            cx = sqlite3.connect(chemin)
            cx.executescript("""
              CREATE TABLE utilisateur (id INTEGER PRIMARY KEY, nom TEXT NOT NULL, cree_le TEXT NOT NULL);
              CREATE TABLE profil (user_id INTEGER PRIMARY KEY REFERENCES utilisateur(id), reglage TEXT NOT NULL,
                calcul TEXT NOT NULL, cible_kcal REAL NOT NULL, cible_proteines_g REAL NOT NULL, maj TEXT NOT NULL);
            """)
            r = calcul.valider_reglage(dict(REGLAGE, poids_kg=85.7))
            c = calcul.calculer(r, date(2026, 11, 26))
            cx.execute("INSERT INTO utilisateur VALUES (1, 'Meddy', '2026-11-26T15:54:00+00:00')")
            cx.execute("INSERT INTO profil VALUES (1, ?, ?, ?, ?, '2026-11-26T15:54:12+00:00')",
                       (json.dumps(r.vers_dict()), json.dumps(c), c["cible_kcal"], c["proteines_g"]))
            cx.commit()
            cx.close()
            db = Donnees(chemin)
            try:
                pesees = db.pesees(1, None, None)
                self.assertEqual([(p["jour"], p["poids_kg"], p["cree_le"]) for p in pesees],
                                 [("2026-11-26", 85.7, "2026-11-26T15:54:12+00:00")])
            finally:
                db.fermer()
            db = Donnees(chemin)  # seconde ouverture : rien de plus
            try:
                self.assertEqual(len(db.pesees(1, None, None)), 1)
            finally:
                db.fermer()

    def test_m12_base_plus_recente_refusee(self):
        with tempfile.TemporaryDirectory() as t:
            chemin = Path(t) / "merlin.db"
            Donnees(chemin).fermer()
            cx = sqlite3.connect(chemin)
            cx.execute("PRAGMA user_version = 9")
            cx.close()
            with self.assertRaises(RuntimeError):
                Donnees(chemin)
            cx = sqlite3.connect(chemin)
            self.assertEqual(cx.execute("PRAGMA user_version").fetchone()[0], 9)
            cx.close()


class Export(unittest.TestCase):
    """m4 (injection CSV, code-barres), Q4 (valeurs exactes dans le .xlsx)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.cat = Catalogue(construire(d))
        self.db = Donnees(d / "m.db")

    def tearDown(self):
        self.cat.fermer()
        self.db.fermer()
        self.tmp.cleanup()

    def csv(self):
        from merlin_web import export
        f = export.lire_filtres({})
        return export.vers_csv(self.db.journal_periode(1, None, None), f, PARIS).decode("utf-8-sig")

    def test_m4_debuts_dangereux_neutralises(self):
        base = self.cat.aliment("ciqual:19024")
        for i, nom in enumerate(("\n=1+1", "\uff1d1+1", "\uff0bcmd", "\uff0d2+3", "\uff20SOMME(A1)")):
            self.db.ajouter(1, dict(base, cle=f"ciqual:x{i}", nom=nom), 10, "midi", date(2026, 11, 26),
                            cree_le=f"2026-11-26T11:0{i}:00+00:00")
        import csv as module_csv
        rangs = list(module_csv.reader(io.StringIO(self.csv()), delimiter=";"))[1:]
        self.assertEqual(len(rangs), 5)
        for rang in rangs:
            with self.subTest(aliment=rang[3]):
                self.assertTrue(rang[3].startswith("'"), rang[3])

    def test_m4_code_barres_garde_ses_zeros(self):
        self.db.ajouter(1, self.cat.aliment("usda:900001"), 10, "midi", date(2026, 11, 26),
                        cree_le="2026-11-26T11:00:00+00:00")
        self.db.ajouter(1, dict(self.cat.aliment("usda:900001"), cle=f"off:{CODE_USDA_SEUL}", source="off"), 10,
                        "midi", date(2026, 11, 26), cree_le="2026-11-26T11:01:00+00:00")
        lignes = self.csv().splitlines()[1:]
        # Excel ouvre un CSV en format « Standard » : un champ numérique, même entre guillemets, perd son zéro
        # de tête (et passe en notation 1,23E+10) ; ="…" est lu comme du texte
        self.assertIn(f';"=""{CODE_USDA_SEUL}""";', lignes[1])
        self.assertIn(';"=""900001""";', lignes[0])

    def test_q4_xlsx_valeurs_exactes(self):
        from merlin_web import export
        base = dict(self.cat.aliment("ciqual:19024"), lipides_g=0.4)  # 10 g → 0,04 g de lipides
        for i in range(3):
            self.db.ajouter(1, dict(base, cle=f"ciqual:q{i}"), 10, "midi", date(2026, 11, 26),
                            cree_le=f"2026-11-26T11:0{i}:00+00:00")
        f = export.lire_filtres({"totaux": "1"})
        classeur = export.vers_xlsx(self.db.journal_periode(1, None, None), [], f, PARIS)
        with zipfile.ZipFile(io.BytesIO(classeur)) as z:
            ws = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
        ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        colonne_lipides = [c for c in ws.iter("{%s}c" % ns["m"]) if c.get("r").startswith("J") and c.get("r") != "J1"]
        valeurs = [float(c.find("m:v", ns).text) for c in colonne_lipides]
        self.assertEqual(len(valeurs), 4)  # 3 lignes et le total du jour
        self.assertAlmostEqual(sum(valeurs[:3]), valeurs[3], places=9)
        self.assertAlmostEqual(valeurs[0], 0.04, places=9)
        styles = {c.get("s") for c in colonne_lipides}
        self.assertTrue(styles <= {"4", "7"}, styles)  # format 0.0 : l'affichage reste à 1 décimale


@unittest.skipIf(EmetteurFactice is None, SANS_DEPENDANCES)
class CompteGoogle(unittest.TestCase):
    """N3, m1, m2 : serveur réel en mode Google, faux émetteur local (aucun appel à Google)."""
    options: dict = {"proprietaire": PROPRIETAIRE}

    def setUp(self):
        from merlin_web.comptes import VerificateurGoogle
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.em = EmetteurFactice()
        self.cat = Catalogue(construire(d))
        self.db = Donnees(d / "merlin.db")
        r = calcul.valider_reglage(REGLAGE)
        self.db.ecrire_profil(1, r, calcul.calculer(r, auj()), jour=auj())
        self.db.ajouter(1, self.cat.aliment("ciqual:26037"), 150, "midi", auj())
        g = VerificateurGoogle(CLIENT_ID, certs_url=self.em.url, **self.options)
        self.srv = serveur.creer_serveur("127.0.0.1", 0, self.cat, self.db, journal=False, google=g)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.cat.fermer()
        self.db.fermer()
        self.em.fermer()
        self.tmp.cleanup()

    def requete(self, methode, chemin, corps=None, entetes=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(methode, chemin, body=corps, headers=entetes or {})
        r = c.getresponse()
        brut = r.read()
        c.close()
        return r.status, r.headers, brut

    def nonce(self):
        return json.loads(self.requete("GET", "/api/session")[2])["nonce"]

    def connexion(self, jeton):
        corps = urllib.parse.urlencode({"credential": jeton, "g_csrf_token": "c1"}).encode()
        st, h, _ = self.requete("POST", "/connexion/google", corps, {
            "Content-Type": "application/x-www-form-urlencoded", "Cookie": "g_csrf_token=c1",
            "Origin": "https://accounts.google.com"})
        cookie = next((v.split(";")[0] for v in h.get_all("Set-Cookie") or [] if v.startswith("__Host-merlin=")), "")
        return st, h["Location"], cookie

    def profil(self, cookie):
        return json.loads(self.requete("GET", "/api/profil", entetes={"Cookie": cookie})[2])["profil"]

    def test_m1_jeton_sans_nonce_refuse(self):
        st, ou, cookie = self.connexion(self.em.jeton(nonce=None))
        self.assertTrue(ou.startswith("/?connexion=refusee&raison=nonce"), ou)
        self.assertEqual(cookie, "")

    def test_m2_nonces_pas_evinces(self):
        n0 = self.nonce()
        for _ in range(1001):
            self.nonce()
        st, ou, cookie = self.connexion(self.em.jeton(nonce=n0))
        self.assertEqual(ou, "/")
        self.assertTrue(cookie)
        st, ou, cookie = self.connexion(self.em.jeton(nonce=n0))  # rejeu : refusé
        self.assertTrue(ou.startswith("/?connexion=refusee&raison=nonce"), ou)

    def test_n3_styles_en_ligne_hors_session_seulement(self):
        _, h, _ = self.requete("GET", "/")
        csp = h["Content-Security-Policy"]
        self.assertIn("style-src 'self' 'unsafe-inline' https://accounts.google.com/gsi/style", csp)
        _, _, moi = self.connexion(self.em.jeton(nonce=self.nonce()))
        for chemin in ("/", "/app.js"):
            _, h, _ = self.requete("GET", chemin, entetes={"Cookie": moi})
            self.assertNotIn("unsafe-inline", h["Content-Security-Policy"], chemin)
        _, h, _ = self.requete("GET", "/api/session")
        self.assertNotIn("unsafe-inline", h["Content-Security-Policy"])


class CompteProprietaire(CompteGoogle):
    """N2 : l'utilisateur 1 (données saisies sans compte) n'est rattaché qu'à l'adresse du propriétaire ;
    toute adresse hors de la liste est refusée."""
    options = {"proprietaire": PROPRIETAIRE, "emails": ["invite@example.com"]}

    def test_n2_premier_venu_ne_prend_pas_l_utilisateur_1(self):
        st, ou, invite = self.connexion(self.em.jeton(nonce=self.nonce(), sub="666", email="invite@example.com"))
        self.assertEqual((st, ou), (303, "/"))
        self.assertIsNone(self.profil(invite))
        st, ou, moi = self.connexion(self.em.jeton(nonce=self.nonce()))  # le propriétaire, ensuite
        self.assertEqual((st, ou), (303, "/"))
        self.assertEqual(self.profil(moi)["reglage"]["poids_kg"], 87)

    def test_n2_adresse_hors_liste_refusee(self):
        st, ou, cookie = self.connexion(self.em.jeton(nonce=self.nonce(), sub="777", email="inconnu@gmail.com"))
        self.assertTrue(ou.startswith("/?connexion=refusee&raison=compte"), ou)
        self.assertEqual(cookie, "")

    def test_n2_donnees_rattachees_a_l_adresse_nommee(self):
        uid = self.db.utilisateur_google("888", "autre@example.com", "Autre", proprietaire=PROPRIETAIRE)
        self.assertNotEqual(uid, 1)
        self.assertEqual(self.db.utilisateur_google("110", PROPRIETAIRE, "Meddy", proprietaire=PROPRIETAIRE), 1)

    def test_n2_proprietaire_obligatoire(self):
        from merlin_web.comptes import VerificateurGoogle
        for mauvais in ("", "pas-une-adresse", None):
            with self.subTest(proprietaire=mauvais), self.assertRaises((ValueError, TypeError)):
                VerificateurGoogle(CLIENT_ID, certs_url=self.em.url, proprietaire=mauvais)


class Lancement(unittest.TestCase):
    """N2 : en mode Google, le serveur refuse de démarrer sans adresse du propriétaire."""

    def test_n2_refus_sans_proprietaire(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.dict("os.environ", {}, clear=False) as env:
            for k in ("MERLIN_GOOGLE_EMAILS", "MERLIN_GOOGLE_PROPRIETAIRE"):
                env.pop(k, None)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = principal.main(["--catalogue", f"{t}/absent.db", "--donnees", f"{t}/m.db", "--port", "0",
                                       "--google-client-id", "1234567890-merlintest.apps.googleusercontent.com"])
            self.assertEqual(code, 2, err.getvalue())
            self.assertIn("MERLIN_GOOGLE_PROPRIETAIRE", err.getvalue())
            self.assertFalse(Path(f"{t}/m.db").exists())


if __name__ == "__main__":
    unittest.main()
