"""Compte Google : vérification de l'ID token (faux émetteur local), session par cookie,
rattachement des données de l'utilisateur 1 au premier compte, isolation des comptes.

Demande PyJWT et cryptography (web/requirements.txt) :
  cd web && /opt/data/venvs/merlin/bin/python -m unittest tests.test_comptes -v
"""
import http.client
import json
import tempfile
import threading
import time
import unittest
import urllib.parse
from datetime import date
from pathlib import Path

try:
    import jwt  # noqa: F401
    from cryptography.hazmat.primitives import serialization

    from .emetteur import CLIENT_ID, EmetteurFactice
except ImportError:  # pragma: no cover - interpréteur sans les dépendances de web/requirements.txt
    EmetteurFactice = None

from merlin_web import calcul, serveur
from merlin_web.donnees import Donnees
from merlin_web.recherche import Catalogue

from .fabrique import construire

SANS_DEPENDANCES = "PyJWT/cryptography absents : lancer avec /opt/data/venvs/merlin/bin/python"
REGLAGE = dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger", objectif="perdre", poids_vise_kg=77)


@unittest.skipIf(EmetteurFactice is None, SANS_DEPENDANCES)
class Verification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from merlin_web.comptes import VerificateurGoogle
        cls.em = EmetteurFactice()
        cls.v = VerificateurGoogle(CLIENT_ID, certs_url=cls.em.url, proprietaire="meddy@example.com")

    @classmethod
    def tearDownClass(cls):
        cls.em.fermer()

    def refuse(self, jeton, code=None):
        from merlin_web.comptes import ConnexionRefusee
        with self.assertRaises(ConnexionRefusee) as e:
            self.v.verifier(jeton)
        if code:
            self.assertEqual(e.exception.code, code)

    def test_jeton_valide(self):
        c = self.v.verifier(self.em.jeton())
        self.assertEqual((c["sub"], c["email"], c["nom"]), ("110169484474386276334", "meddy@example.com", "Meddy"))
        c = self.v.verifier(self.em.jeton(iss="accounts.google.com"))  # les deux émetteurs de Google
        self.assertEqual(c["sub"], "110169484474386276334")

    def test_audience(self):
        self.refuse(self.em.jeton(aud="999-autre.apps.googleusercontent.com"), "jeton")
        self.refuse(self.em.jeton(aud=None), "jeton")

    def test_emetteur(self):
        self.refuse(self.em.jeton(iss="https://accounts.google.com.mechant.example"), "jeton")
        self.refuse(self.em.jeton(iss=None), "jeton")

    def test_expiration(self):
        passe = int(time.time()) - 7200
        self.refuse(self.em.jeton(iat=passe - 3600, nbf=passe - 3600, exp=passe), "expire")
        self.refuse(self.em.jeton(exp=None), "jeton")

    def test_email_verifie(self):
        self.refuse(self.em.jeton(email_verified=False), "email")
        self.refuse(self.em.jeton(email_verified=None), "email")
        self.refuse(self.em.jeton(email_verified="true"), "email")  # booléen JSON exigé

    def test_signature(self):
        self.refuse(self.em.jeton(cle=self.em.autre_cle), "jeton")  # bon kid, mauvaise clé
        self.refuse(self.em.jeton(kid="inconnu"), "cles")
        pem = self.em.cle.public_key().public_bytes(serialization.Encoding.PEM,
                                                    serialization.PublicFormat.SubjectPublicKeyInfo)
        # confusion d'algorithme : HS256 signé avec la clé publique comme secret
        tete = {"alg": "HS256", "typ": "JWT", "kid": self.em.kid}
        import base64
        import hashlib
        import hmac
        b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=")  # noqa: E731
        corps = b64(json.dumps(tete).encode()) + b"." + b64(json.dumps(self.em.revendications()).encode())
        faux = corps + b"." + b64(hmac.new(pem, corps, hashlib.sha256).digest())
        self.refuse(faux.decode(), "jeton")
        aucun = b64(json.dumps({"alg": "none", "kid": self.em.kid}).encode()) + b"." + \
            b64(json.dumps(self.em.revendications()).encode()) + b"."
        self.refuse(aucun.decode())
        for illisible in ("", "abc", "a.b.c", "x" * 10000, None, 12):
            with self.subTest(jeton=illisible):
                self.refuse(illisible)

    def test_cles_en_cache(self):
        avant = self.em.appels
        for _ in range(3):
            self.v.verifier(self.em.jeton())
        self.assertLessEqual(self.em.appels - avant, 1)

    def test_liste_d_adresses(self):
        from merlin_web.comptes import VerificateurGoogle
        v = VerificateurGoogle(CLIENT_ID, certs_url=self.em.url, proprietaire="Meddy@Example.com")
        self.assertEqual(v.verifier(self.em.jeton())["email"], "meddy@example.com")
        from merlin_web.comptes import ConnexionRefusee
        with self.assertRaises(ConnexionRefusee) as e:
            v.verifier(self.em.jeton(email="autre@example.com"))
        self.assertEqual(e.exception.code, "compte")

    def test_identifiant_client_invalide(self):
        from merlin_web.comptes import VerificateurGoogle
        for mauvais in ("", "pas-un-id", "123-abc.apps.googleusercontent.com.mechant.example"):
            with self.subTest(id=mauvais), self.assertRaises(ValueError):
                VerificateurGoogle(mauvais, certs_url=self.em.url, proprietaire="meddy@example.com")


@unittest.skipIf(EmetteurFactice is None, SANS_DEPENDANCES)
class Sessions(unittest.TestCase):
    """Serveur réel en mode Google, sur un port éphémère, avec le faux émetteur."""

    def setUp(self):
        from merlin_web.comptes import VerificateurGoogle
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.em = EmetteurFactice()
        self.cat = Catalogue(construire(d))
        self.db = Donnees(d / "merlin.db")
        # données d'avant les comptes : utilisateur 1 (réglage et une ligne de journal)
        r = calcul.valider_reglage(REGLAGE)
        self.db.ecrire_profil(1, r, calcul.calculer(r, date(2026, 11, 26)), jour=date(2026, 11, 26))
        self.db.ajouter(1, self.cat.aliment("ciqual:26037"), 150, "midi", date(2026, 11, 26))
        self.srv = serveur.creer_serveur("127.0.0.1", 0, self.cat, self.db, journal=False,
                                         google=VerificateurGoogle(CLIENT_ID, certs_url=self.em.url,
                                                                   proprietaire="meddy@example.com",
                                                                   emails=["autre@example.com"]))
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
        h = dict(entetes or {})
        if isinstance(corps, dict):
            corps = json.dumps(corps).encode()
            h.setdefault("Content-Type", "application/json")
        c.request(methode, chemin, body=corps, headers=h)
        r = c.getresponse()
        brut = r.read()
        c.close()
        return r.status, r.headers, brut

    def session(self):
        code, _, brut = self.requete("GET", "/api/session")
        self.assertEqual(code, 200)
        return json.loads(brut)

    def connexion(self, jeton, *, csrf="jeton-csrf-1", csrf_corps=None, origine="https://accounts.google.com"):
        corps = urllib.parse.urlencode({"credential": jeton, "g_csrf_token": csrf if csrf_corps is None else csrf_corps})
        h = {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"g_csrf_token={csrf}"}
        if origine:
            h["Origin"] = origine
        return self.requete("POST", "/connexion/google", corps.encode(), h)

    @staticmethod
    def cookie_session(entetes) -> str:
        for v in entetes.get_all("Set-Cookie") or []:
            if v.startswith("__Host-merlin="):
                return v
        return ""

    def se_connecter(self, **revendications):
        nonce = self.session()["nonce"]
        code, h, _ = self.connexion(self.em.jeton(nonce=nonce, **revendications))
        self.assertEqual(code, 303)
        self.assertEqual(h["Location"], "/")
        brut = self.cookie_session(h)
        self.assertTrue(brut, "cookie de session attendu")
        return {"Cookie": brut.split(";")[0]}

    def test_session_et_cookie(self):
        s = self.session()
        self.assertEqual((s["mode"], s["connecte"], s["google_client_id"]), ("google", False, CLIENT_ID))
        self.assertGreaterEqual(len(s["nonce"]), 20)
        self.assertEqual(self.requete("GET", "/api/profil")[0], 401)
        self.assertEqual(self.requete("GET", "/api/jour?date=2026-11-26")[0], 401)
        code, h, _ = self.connexion(self.em.jeton(nonce=s["nonce"]))
        self.assertEqual(code, 303)
        brut = self.cookie_session(h)
        attributs = [a.strip().lower() for a in brut.split(";")[1:]]
        for attendu in ("httponly", "secure", "samesite=lax", "path=/"):
            self.assertIn(attendu, attributs)
        self.assertTrue(any(a.startswith("max-age=") for a in attributs))
        self.assertFalse(any(a.startswith("domain=") for a in attributs))
        jeton_session = brut.split(";")[0].split("=", 1)[1]
        self.assertGreaterEqual(len(jeton_session), 40)
        # la base ne garde que l'empreinte du jeton de session
        with self.db.reserve.connexion() as cx:
            gardes = [r[0] for r in cx.execute("SELECT jeton_sha256 FROM session")]
        self.assertNotIn(jeton_session, gardes)
        entetes = {"Cookie": brut.split(";")[0]}
        s = json.loads(self.requete("GET", "/api/session", entetes=entetes)[2])
        self.assertEqual((s["connecte"], s["utilisateur"]["email"]), (True, "meddy@example.com"))

    def test_proprietaire_reprend_l_utilisateur_1(self):
        moi = self.se_connecter()
        code, _, brut = self.requete("GET", "/api/profil", entetes=moi)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(brut)["profil"]["reglage"]["poids_kg"], 87)
        j = json.loads(self.requete("GET", "/api/jour?date=2026-11-26", entetes=moi)[2])
        self.assertEqual(j["repas"]["midi"]["lignes"][0]["nom"], "Saumon, cuit au four")
        # même compte, nouvelle connexion : même utilisateur
        moi2 = self.se_connecter()
        self.assertEqual(json.loads(self.requete("GET", "/api/profil", entetes=moi2)[2])["profil"]["reglage"]["age"], 32)

    def test_second_compte_isole(self):
        self.se_connecter()
        autre = self.se_connecter(sub="2222", email="autre@example.com", name="Autre")
        self.assertIsNone(json.loads(self.requete("GET", "/api/profil", entetes=autre)[2])["profil"])
        j = json.loads(self.requete("GET", "/api/jour?date=2026-11-26", entetes=autre)[2])
        self.assertEqual(j["mange_kcal"], 0)
        # une ligne de l'utilisateur 1 ne peut pas être retirée par l'autre compte
        with self.db.reserve.connexion() as cx:
            lid = cx.execute("SELECT id FROM journal WHERE user_id = 1").fetchone()[0]
        self.assertEqual(self.requete("DELETE", f"/api/journal/{lid}", entetes=autre)[0], 404)
        code, h, brut = self.requete("GET", "/api/export?format=csv", entetes=autre)
        self.assertEqual(code, 200)
        self.assertNotIn("Saumon".encode(), brut)

    def test_refus(self):
        nonce = self.session()["nonce"]
        cas = {
            "csrf différent": dict(jeton=self.em.jeton(nonce=nonce), csrf_corps="autre"),
            "csrf absent": dict(jeton=self.em.jeton(nonce=nonce), csrf="", csrf_corps=""),
            "audience": dict(jeton=self.em.jeton(nonce=nonce, aud="9-x.apps.googleusercontent.com")),
            "nonce inconnu": dict(jeton=self.em.jeton(nonce="jamais-emis")),
            "e-mail non vérifié": dict(jeton=self.em.jeton(nonce=nonce, email_verified=False)),
        }
        for nom, k in cas.items():
            with self.subTest(cas=nom):
                code, h, _ = self.connexion(**k)
                self.assertEqual(code, 303)
                self.assertTrue(h["Location"].startswith("/?connexion=refusee"), h["Location"])
                self.assertEqual(self.cookie_session(h), "")

    def test_rejeu_refuse(self):
        nonce = self.session()["nonce"]
        jeton = self.em.jeton(nonce=nonce)
        self.assertTrue(self.cookie_session(self.connexion(jeton)[1]))
        code, h, _ = self.connexion(jeton)  # même jeton, nonce déjà consommé
        self.assertTrue(h["Location"].startswith("/?connexion=refusee"))
        self.assertEqual(self.cookie_session(h), "")

    def test_origine_etrangere(self):
        code, _, _ = self.connexion(self.em.jeton(), origine="https://mechant.example")
        self.assertEqual(code, 403)

    def test_deconnexion(self):
        moi = self.se_connecter()
        code, h, _ = self.requete("POST", "/api/deconnexion", {}, entetes=moi)
        self.assertEqual(code, 200)
        efface = self.cookie_session(h).lower()
        self.assertIn("max-age=0", efface)
        self.assertEqual(self.requete("GET", "/api/profil", entetes=moi)[0], 401)

    def test_session_expiree(self):
        moi = self.se_connecter()
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("UPDATE session SET expire_le = '2000-01-01T00:00:00+00:00'")
        self.assertEqual(self.requete("GET", "/api/profil", entetes=moi)[0], 401)

    def test_cookie_inconnu(self):
        self.assertEqual(self.requete("GET", "/api/profil", entetes={"Cookie": "__Host-merlin=faux; x=1"})[0], 401)
        self.assertEqual(self.requete("GET", "/api/profil", entetes={"Cookie": "n'importe quoi;;=="})[0], 401)

    def test_csp_autorise_google(self):
        code, h, _ = self.requete("GET", "/")
        csp = h["Content-Security-Policy"]
        self.assertIn("script-src 'self' https://accounts.google.com/gsi/client", csp)
        self.assertIn("frame-src https://accounts.google.com/gsi/", csp)
        self.assertIn("connect-src 'self' https://accounts.google.com/gsi/", csp)
        self.assertEqual(h["Referrer-Policy"], "strict-origin-when-cross-origin")


class SansCompte(unittest.TestCase):
    """Sans identifiant client Google : mode sans compte (utilisateur 1), comme avant."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.cat = Catalogue(construire(d))
        cls.db = Donnees(d / "merlin.db")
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

    def test_mode_sans_compte(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", "/api/session")
        r = c.getresponse()
        s = json.loads(r.read())
        self.assertEqual((r.status, s["mode"], s["connecte"]), (200, "sans_compte", True))
        self.assertNotIn("google_client_id", s)
        c.request("POST", "/connexion/google", body=b"credential=x",
                  headers={"Content-Type": "application/x-www-form-urlencoded"})
        r = c.getresponse()
        r.read()
        self.assertEqual(r.status, 404)
        c.close()


if __name__ == "__main__":
    unittest.main()
