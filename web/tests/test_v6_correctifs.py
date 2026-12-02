"""Correctifs v6 (carte t_80e4c39d, ordre de Meddy du 01/12 soir), côté serveur. Écrits avant le code : rouges sur
`61031a5`.

A. Relecture en aveugle t_ca680d84 :
   - I1 : la clé du fournisseur de vision ne sort jamais, ni au journal ni dans une réponse. Fichier lu en retirant
     les blancs de fin ; une clé sur plusieurs lignes (ou avec un blanc, ou hors ASCII imprimable) est refusée sans
     être citée ; toute autre panne de l'appel (réponse coupée, en-tête refusé…) rend 502, jamais 500 avec une trace ;
     une redirection n'est pas suivie (l'en-tête Authorization ne part pas ailleurs).
   - I2 : rapprochement photo → catalogue par aliment simple (l'aliment reconnu est l'aliment principal de la fiche,
     jamais un ingrédient d'un plat), état de préparation demandé au modèle et utilisé (cuit, cru, boisson prête,
     autre), Ciqual générique d'abord, règle du catalogue sans état dit (cuit d'abord sauf fruits et légumes). Mesure
     sur le vrai catalogue (lecture seule) : tests/noms_photo.py, objectif ≥ 90 %.
   - m3 : la corbeille se vide passé 10 minutes, sans attendre une autre suppression.
   - m4 : « Annuler » après la modification d'une ligne prévue la rend prévue.
B. Règle du rattrapage tranchée par Fable (carte t_09b2930e) : sa fonction de référence (`rattrapage_ref.py`, 14 cas)
   et les cas d'état de l'appli (T7a refus, T7b annulation au jour 2, T8 garde du cycle, T10 jour de plan à
   l'objectif de base, T11 acceptation tardive), le recalcul quand le jour en excès est corrigé (T7c, T7d), la
   validité de J+1 à J+3, le plan qui en remplace un autre. L'excès se mesure toujours sur l'objectif de base
   (réponse à la question m2 de la relecture).

  cd web && python3 -m unittest tests.test_v6_correctifs -v
"""
import http.server
import io
import json
import os
import socket
import threading
import unittest
import urllib.request
from datetime import timedelta
from pathlib import Path
from unittest import mock

from merlin_web import calcul

from . import noms_photo
from . import test_v6_serveur as v6s  # module : ses classes de test ne doivent pas être rejouées ici

CATALOGUE_REEL = Path(os.environ.get("MERLIN_CATALOGUE", "/opt/data/merlin_data/db/catalogue.db"))
JPEG = v6s.JPEG
SAUMON = v6s.SAUMON
FAUSSE_CLE = "sk-test-FAUSSEaZ9qW3xR7tY1uI0oP5"


def reconnaissance():
    from merlin_web import reconnaissance as rec
    return rec


def fragments(texte, cle=FAUSSE_CLE, n=8):
    """Morceaux de la clé (8 caractères) présents dans un texte : aucun ne doit y être."""
    return sorted({cle[i:i + n] for i in range(len(cle) - n + 1) if cle[i:i + n] in texte})


def port_libre():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


# ---------------------------------------------------------------------------------------------------------- I1
class CleDuFournisseur(unittest.TestCase):
    """Aucun appel à OpenAI : les fausses clés sont écrites ici, les requêtes vont vers une fausse ouverture ou vers
    127.0.0.1 (port 9, rien n'y répond)."""

    def setUp(self):
        self.tmp = Path(self._tmp().name)

    def _tmp(self):
        import tempfile
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        return t

    def fichier(self, contenu: bytes, nom="cle"):
        p = self.tmp / nom
        p.write_bytes(contenu)
        os.chmod(p, 0o600)
        return p

    @staticmethod
    def ouvreur():
        appels = []

        class R:
            def read(self, n=-1):
                return json.dumps({"status": "completed", "output": [{"type": "message", "content": [
                    {"type": "output_text", "text": json.dumps({"aliments": []})}]}]}).encode()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def ouvrir(req, timeout=None):
            appels.append(req)
            return R()
        return ouvrir, appels

    def test_1_blancs_de_fin_retires(self):
        rec = reconnaissance()
        for contenu in (FAUSSE_CLE.encode() + b"\n", FAUSSE_CLE.encode() + b"\r\n", FAUSSE_CLE.encode() + b"  \n\n",
                        b"\xef\xbb\xbf" + FAUSSE_CLE.encode() + b"\n"):
            with self.subTest(contenu=contenu[-6:]):
                ouvrir, appels = self.ouvreur()
                rec.OpenAI(cle_fichier=self.fichier(contenu), ouvrir=ouvrir).reconnaitre(JPEG, "image/jpeg")
                self.assertEqual(appels[0].get_header("Authorization"), "Bearer " + FAUSSE_CLE)

    def test_2_cle_sur_plusieurs_lignes_refusee_sans_etre_citee(self):
        rec = reconnaissance()
        mauvais = {
            "deux lignes": FAUSSE_CLE.encode() + b"\n" + FAUSSE_CLE.encode() + b"\n",
            "clé et commentaire": FAUSSE_CLE.encode() + "\n# clé de Merlin\n".encode(),
            "fichier Windows à deux lignes": FAUSSE_CLE.encode() + b"\r\nautre\r\n",
            "blanc au milieu": FAUSSE_CLE[:10].encode() + b" " + FAUSSE_CLE[10:].encode(),
            "hors ASCII": FAUSSE_CLE.encode() + "é".encode(),
            "octets illisibles": FAUSSE_CLE.encode() + b"\xff\xfe",
        }
        for nom, contenu in mauvais.items():
            with self.subTest(nom):
                ouvrir, appels = self.ouvreur()
                with self.assertRaises(rec.ReconnaissanceIndisponible) as ctx:
                    rec.OpenAI(cle_fichier=self.fichier(contenu), ouvrir=ouvrir).reconnaitre(JPEG, "image/jpeg")
                self.assertEqual(appels, [])  # rien ne part avec une clé douteuse
                self.assertEqual(fragments(str(ctx.exception) + repr(ctx.exception)), [])
                self.assertIn("illisible", str(ctx.exception))

    def test_3_toute_autre_panne_de_l_appel_est_un_502_sans_trace(self):
        import http.client
        rec = reconnaissance()
        cle = self.fichier(FAUSSE_CLE.encode() + b"\n")
        for exc in (http.client.IncompleteRead(b"{"), http.client.BadStatusLine("x"), http.client.RemoteDisconnected("x"),
                    ValueError("Invalid header value b'Bearer " + FAUSSE_CLE + "'"), RuntimeError(FAUSSE_CLE)):
            with self.subTest(type(exc).__name__):
                def ouvrir(req, timeout=None, exc=exc):
                    raise exc
                with self.assertRaises(rec.ReconnaissanceIndisponible) as ctx:
                    rec.OpenAI(cle_fichier=cle, ouvrir=ouvrir).reconnaitre(JPEG, "image/jpeg")
                self.assertEqual(fragments(str(ctx.exception)), [])  # seulement le nom du type
                self.assertIsNone(ctx.exception.__cause__)
                self.assertTrue(ctx.exception.__suppress_context__)

    def test_4_pas_de_redirection(self):
        """urllib suit un 302 en gardant l'en-tête Authorization (observation de la relecture) : la clé partirait
        chez un autre hôte. Deux serveurs locaux : le premier redirige, le second note ce qu'il reçoit."""
        rec = reconnaissance()
        recu = []

        class Ailleurs(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                recu.append(dict(self.headers))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"{}")
            do_POST = do_GET

            def log_message(self, *a):
                pass

        ailleurs = http.server.HTTPServer(("127.0.0.1", 0), Ailleurs)
        threading.Thread(target=ailleurs.serve_forever, daemon=True).start()
        self.addCleanup(ailleurs.server_close)
        self.addCleanup(ailleurs.shutdown)
        cible = f"http://127.0.0.1:{ailleurs.server_address[1]}/vole"

        class Redirige(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.send_response(302)
                self.send_header("Location", cible)
                self.end_headers()

            def log_message(self, *a):
                pass

        r = http.server.HTTPServer(("127.0.0.1", 0), Redirige)
        threading.Thread(target=r.serve_forever, daemon=True).start()
        self.addCleanup(r.server_close)
        self.addCleanup(r.shutdown)
        with mock.patch.object(rec, "URL_OPENAI", f"http://127.0.0.1:{r.server_address[1]}/v1/responses"):
            with self.assertRaises(rec.ReconnaissanceIndisponible):
                rec.OpenAI(cle_fichier=self.fichier(FAUSSE_CLE.encode())).reconnaitre(JPEG, "image/jpeg")
        self.assertEqual(recu, [])


class CleAuJournalDuServeur(v6s.Base):
    """I1 de bout en bout : POST /api/photo avec le vrai fournisseur OpenAI, une fausse clé sur deux lignes, l'adresse
    du fournisseur remplacée par 127.0.0.1:9 (aucun appel à OpenAI). Ni le journal du serveur ni la réponse ne
    contiennent un morceau de la clé ; la réponse est 502, pas 500."""

    def test_1_ni_journal_ni_reponse(self):
        import tempfile
        rec = reconnaissance()
        for nom, contenu in (("deux lignes", FAUSSE_CLE + "\n" + FAUSSE_CLE + "\n"),
                             ("clé et commentaire", FAUSSE_CLE + "\n# la clé de Merlin\n"),
                             ("CRLF puis une ligne", FAUSSE_CLE + "\r\nautre\r\n"),
                             ("une ligne", FAUSSE_CLE + "\n")):
            with self.subTest(nom), tempfile.TemporaryDirectory() as t:
                cle = Path(t) / "cle"
                cle.write_text(contenu, encoding="utf-8")
                self.srv.reconnaissance = rec.OpenAI(cle_fichier=cle, ouvrir=urllib.request.urlopen, delai_s=3)
                journal = io.StringIO()
                with mock.patch.object(rec, "URL_OPENAI", "http://127.0.0.1:9/v1/responses"), \
                        mock.patch.object(self.srv, "journal", True), mock.patch("sys.stderr", journal):
                    code, r = v6s.Photo.envoie(self, JPEG)
                sortie = journal.getvalue()
                self.assertEqual(code, 502, (r, sortie[-300:]))
                self.assertEqual(fragments(json.dumps(r, ensure_ascii=False)), [])
                self.assertEqual(fragments(sortie), [], "un morceau de la clé est au journal")
                self.assertNotIn("Traceback", sortie)
                self.assertIn("scan photo", sortie)  # la panne est dite, sans la clé


# ---------------------------------------------------------------------------------------------------------- I2
def fiche(cle, nom_fr, kcal, *, lot="ciqual", fl=False, nom_en=None):
    from merlin_web.recherche import RANG_LOT
    d = {"cle": cle, "nom": nom_fr or nom_en, "lot": lot, "source": lot.split("_")[0], "rang": RANG_LOT.get(lot, 2),
         "energie_kcal": kcal, "unite": "g"}
    return (d, [], [], ((), 1), ((), 1), fl), (nom_fr, nom_en)


class FauxCatalogue:
    """Les pièges relevés par la relecture sur le vrai catalogue, en petit (noms de Ciqual et d'USDA tels quels)."""
    LISTE = [
        fiche("ciqual:25065", "Boeuf aux carottes, préemballé", 95),
        fiche("ciqual:2006", "Jus de carotte, pur jus", 29),
        fiche("ciqual:20009", "Carotte, crue", 30, fl=True),
        fiche("ciqual:20353", "Carotte, cuite (aliment moyen)", 33, fl=True),
        fiche("ciqual:20092", "Carotte, déshydratée", 317, fl=True),
        fiche("usda:170490", None, 35, lot="usda_sr_legacy", fl=True, nom_en="Carrots, cooked, boiled, drained"),
        fiche("ciqual:18003", "Café, moulu", 341),
        fiche("ciqual:18005", "Café, poudre soluble", 291),
        fiche("ciqual:18073", "Café, instantané, sans sucres ajoutés, prêt à boire", 2),
        fiche("ciqual:20359", "Lentille, sèche (aliment moyen)", 327, fl=True),
        fiche("ciqual:20360", "Lentille, bouillie/cuite à l'eau (aliment moyen)", 125, fl=True),
        fiche("ciqual:25900", "Soupe aux lentilles, préemballée à réchauffer", 63),
        fiche("ciqual:18041", "Lait de coco", 199),
        fiche("ciqual:19021", "Lait en poudre, entier", 508),
        fiche("ciqual:19039", "Lait, sans précision sur la teneur en matière grasse, UHT (aliment moyen)", 48),
        fiche("ciqual:7180", "Pain pita", 249),
        fiche("ciqual:7000", "Pain (aliment moyen)", 276),
        fiche("ciqual:7004", "Pain blanc, passé au grille-pain", 317),
        fiche("ciqual:7001", "Pain blanc (par ex. : baguette, boule…)", 287),
        fiche("ciqual:25519", "Sandwich baguette, pâté cornichons", 304, nom_en="Baguette sandwich, pâté and gherkins"),
        fiche("ciqual:6254", "Boeuf, steak haché 15% MG cru", 215),
        fiche("ciqual:6259", "Boeuf, steak haché, cuit (aliment moyen)", 229),
        fiche("ciqual:8400", "Fromage de tête", 184),
        fiche("ciqual:12999", "Fromage (aliment moyen)", 324),
        fiche("ciqual:13014", "Fraise, crue", 35, fl=True),
        fiche("ciqual:23450", "Tarte aux fraises", 318),
        fiche("ciqual:39518", "Omelette norvégienne", 212),
        fiche("ciqual:22500", "Omelette nature, faite maison", 196),
        fiche("ciqual:17270", "Huile d'olive vierge extra", 899),
        fiche("ciqual:17701", "Huile combinée, mélange d'huile d'olive et de graines", 900),
        fiche("ciqual:25997", "Cabillaud, cuit, sans précision (aliment moyen)", 100),
        fiche("ciqual:28727", "Filet de bacon", 118),
        fiche("ciqual:25174", "Poulet au curry et au lait de coco, préemballé", 125),
        fiche("ciqual:23472", "Profiterole avec glace vanille et sauce chocolat", 286),
        fiche("ciqual:39527", "Glace ou crème glacée, bac ou pot (aliment moyen)", 171),
    ]
    MARQUES = [{"cle": "off:3017620422003", "nom": "Nutella pâte à tartiner", "lot": "off", "rang": 2,
                "energie_kcal": 539, "proteines_g": 6.3, "glucides_g": 57.5, "lipides_g": 30.9, "unite": "g"},
               {"cle": "off:1", "nom": "Biscuit fourré au Nutella", "lot": "off", "rang": 2, "energie_kcal": 480,
                "proteines_g": 6, "glucides_g": 60, "lipides_g": 20, "unite": "g"}]

    def __init__(self):
        self.generiques = [g for g, _ in self.LISTE]
        self.noms_generiques = [n for _, n in self.LISTE]

    def chercher(self, q, limite=30):
        mots = q.lower().split()
        return [d for d in self.MARQUES if all(m in d["nom"].lower() for m in mots)][:limite]


class Rapprochement(unittest.TestCase):
    def setUp(self):
        from merlin_web.rapprochement import Rapprocheur
        self.r = Rapprocheur(FauxCatalogue())

    def cle(self, nom, etat=None):
        a = self.r.rapprocher(nom, etat)
        return a and a["cle"]

    def test_1_l_aliment_principal_pas_un_ingredient(self):
        self.assertEqual(self.cle("carottes", "cuit"), "ciqual:20353")  # pas « Boeuf aux carottes »
        self.assertEqual(self.cle("fraises", "cru"), "ciqual:13014")  # pas « Tarte aux fraises »
        self.assertEqual(self.cle("omelette", "cuit"), "ciqual:22500")  # pas « Omelette norvégienne »
        self.assertEqual(self.cle("fromage", "autre"), "ciqual:12999")  # pas « Fromage de tête »
        self.assertEqual(self.cle("lait", "boisson"), "ciqual:19039")  # pas « Lait de coco », ni en poudre
        self.assertEqual(self.cle("pain", "autre"), "ciqual:7000")  # pas « Pain pita »
        self.assertEqual(self.cle("baguette", "autre"), "ciqual:7001")  # pas « Sandwich baguette… »
        self.assertEqual(self.cle("huile d'olive", "autre"), "ciqual:17270")
        self.assertEqual(self.cle("curry de poulet", "cuit"), "ciqual:25174")  # le plat lui-même
        self.assertEqual(self.cle("glace vanille", "autre"), "ciqual:39527")  # pas un dessert qui en contient
        self.assertEqual(self.cle("filet de cabillaud", "cuit"), "ciqual:25997")  # pas « Filet de bacon »

    def test_2_etat_demande_au_modele_et_utilise(self):
        self.assertEqual(self.cle("carottes", "cru"), "ciqual:20009")
        self.assertEqual(self.cle("carottes", "cuit"), "ciqual:20353")
        self.assertEqual(self.cle("carottes râpées", None), "ciqual:20009")
        self.assertEqual(self.cle("café", "boisson"), "ciqual:18073")  # prêt à boire, pas moulu (341 kcal)
        self.assertEqual(self.cle("lentilles", "cuit"), "ciqual:20360")  # pas sèche (327 kcal)
        self.assertEqual(self.cle("steak haché", "cuit"), "ciqual:6259")
        self.assertEqual(self.cle("steak haché", "cru"), "ciqual:6254")
        # sans état dit : la règle du catalogue (cuit d'abord, sauf fruits et légumes)
        self.assertEqual(self.cle("steak haché"), "ciqual:6259")
        self.assertEqual(self.cle("carottes"), "ciqual:20009")
        self.assertEqual(self.cle("café"), "ciqual:18073")  # jamais une forme qui n'est pas d'assiette

    def test_3_ciqual_d_abord(self):
        self.assertEqual(self.cle("carottes cuites"), "ciqual:20353")  # pas USDA ni Open Food Facts

    def test_4_rien_de_sur_a_choisir(self):
        self.assertIsNone(self.r.rapprocher("zzz inconnu", "cuit"))
        self.assertIsNone(self.r.rapprocher("navet", "cuit"))

    def test_5_open_food_facts_en_dernier_et_seulement_l_aliment(self):
        a = self.r.rapprocher("nutella", "autre")
        self.assertEqual(a["cle"], "off:3017620422003")  # pas « Biscuit fourré au Nutella »


@unittest.skipUnless(CATALOGUE_REEL.is_file(), f"catalogue réel absent : {CATALOGUE_REEL}")
class RapprochementReel(unittest.TestCase):
    """Le vrai catalogue (lecture seule) : jeu de noms courants de tests/noms_photo.py (les 71 noms de la relecture et
    d'autres) et trois jeux de contrôle. Objectif de la carte : au moins 90 % de bons rapprochements. NOMS et CONTROLE
    ont servi au réglage ; les mesures uniques de CONTROLE_2 et CONTROLE_3 sont dans les preuves."""

    @classmethod
    def setUpClass(cls):
        import re
        from merlin_catalogue import stockage
        from merlin_web.rapprochement import Rapprocheur
        from merlin_web.recherche import Catalogue
        cls.re, cls.normaliser = re, staticmethod(stockage.normaliser)
        cls.cat = Catalogue(CATALOGUE_REEL)
        cls.r = Rapprocheur(cls.cat)

    @classmethod
    def tearDownClass(cls):
        cls.cat.fermer()

    def mesure(self, jeu):
        faux = []
        for nom, etat, motif in jeu:
            a = self.r.rapprocher(nom, etat)
            n = self.normaliser((a or {}).get("nom") or "").replace("œ", "oe")
            if not a or not self.re.search(motif, n):
                faux.append((nom, (a or {}).get("nom")))
        return 1 - len(faux) / len(jeu), faux

    def test_1_au_moins_90_pour_cent_sur_les_noms_courants(self):
        self.assertGreaterEqual(len(noms_photo.NOMS), 30)
        taux, faux = self.mesure(noms_photo.NOMS)
        self.assertGreaterEqual(taux, noms_photo.SEUIL, faux)

    def test_2_jeu_de_controle(self):
        taux, faux = self.mesure(noms_photo.CONTROLE)
        self.assertGreaterEqual(taux, noms_photo.SEUIL, faux)

    def test_2b_jeux_de_controle_2_et_3_plancher_mesure(self):
        """CONTROLE_2 et CONTROLE_3 (noms_photo.py) ont chacun été mesurés une fois avant d'être utilisés (86,7 % et
        84,4 %, sous l'objectif) ; CONTROLE_2 a ensuite servi au réglage. Ceci n'est pas l'objectif de 90 % : c'est le
        plancher mesuré à la remise (28/30 et 27/32), pour qu'aucun changement ne le fasse baisser sans le dire. Relecture
        t_c8ab9189 (n6) : deux vérités de CONTROLE_3 étaient mal écrites ; corrigées, le plancher est 29/32."""
        self.assertGreaterEqual(30 - len(self.mesure(noms_photo.CONTROLE_2)[1]), 28)
        self.assertGreaterEqual(32 - len(self.mesure(noms_photo.CONTROLE_3)[1]), 29)

    def test_3_pieges_de_la_relecture(self):
        for nom, etat, pas in (("carottes", "cuit", "boeuf"), ("tomates", "cru", "caviar"), ("fraises", "cru", "tarte"),
                               ("lentilles", "cuit", "soupe"), ("café", "boisson", "moulu"), ("lait", "boisson", "coco"),
                               ("pain", "autre", "pita"), ("baguette", "autre", "sandwich"), ("fromage", "autre", "tete"),
                               ("omelette", "cuit", "norvegienne"), ("pommes de terre", "cuit", "tartiflette")):
            with self.subTest(nom):
                a = self.r.rapprocher(nom, etat)
                self.assertIsNotNone(a)
                self.assertNotIn(pas, self.normaliser(a["nom"]))
                self.assertEqual(a["lot"], "ciqual")


class PhotoAvecEtat(v6s.Base):
    """Le serveur demande l'état au modèle (schéma) et s'en sert pour choisir la fiche."""

    def test_1_schema_et_consigne(self):
        rec = reconnaissance()
        item = rec.SCHEMA["properties"]["aliments"]["items"]
        self.assertEqual(sorted(item["properties"]), ["confiance", "etat", "nom", "quantite", "unite"])
        self.assertEqual(item["properties"]["etat"]["enum"], ["cuit", "cru", "boisson", "autre"])
        self.assertIn("etat", item["required"])
        self.assertIn("aliment principal", rec.CONSIGNE)
        self.assertIn("singulier", rec.CONSIGNE)
        self.assertEqual(rec.valider_sortie([{"nom": "carottes", "quantite": 80, "unite": "g", "confiance": 0.8,
                                              "etat": "cuit", "kcal": 1}]),
                         [{"nom": "carottes", "quantite": 80, "unite": "g", "confiance": 0.8, "etat": "cuit"}])
        self.assertEqual(rec.valider_sortie([{"nom": "x", "quantite": 8, "unite": "g", "confiance": 0.8, "etat": "frit"}]),
                         [{"nom": "x", "quantite": 8, "unite": "g", "confiance": 0.8}])  # état inconnu : non dit

    def test_2_l_etat_choisit_la_fiche(self):
        self.srv.reconnaissance = v6s.Faux([{"nom": "saumon", "quantite": 150, "unite": "g", "confiance": 0.9, "etat": "cru"},
                                            {"nom": "saumon", "quantite": 150, "unite": "g", "confiance": 0.9, "etat": "cuit"},
                                            {"nom": "lait", "quantite": 200, "unite": "ml", "confiance": 0.9, "etat": "boisson"}])
        code, r = v6s.Photo.envoie(self, JPEG)
        self.assertEqual(code, 200, r)
        e = r["elements"]
        self.assertEqual([x["aliment"]["cle"] for x in e], ["ciqual:26036", SAUMON, "ciqual:19024b"])
        self.assertEqual(e[0]["reconnu"]["etat"], "cru")


# ---------------------------------------------------------------------------------------------------------- m3, m4
class CorbeilleEtAnnulation(v6s.Base):
    def test_1_la_corbeille_se_vide_passe_10_minutes(self):
        ligne = self.note(v6s.auj(), "midi", (SAUMON, 150))[0]
        self.assertEqual(self.json("DELETE", f"/api/journal/{ligne['id']}")[0], 200)
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("UPDATE journal_corbeille SET supprime_le = '2020-01-01T00:00:00+00:00' WHERE 1 = 1")
        self.json("GET", f"/api/jour?date={v6s.auj().isoformat()}")  # une lecture, aucune autre suppression
        with self.db.reserve.connexion() as cx:
            self.assertEqual(cx.execute("SELECT COUNT(*) FROM journal_corbeille").fetchone()[0], 0)

    def test_2_annuler_une_modification_rend_la_ligne_prevue(self):
        auj = v6s.auj()
        ligne = self.db.ajouter(1, self.cat.aliment(SAUMON), 150, "midi", auj, prevu=True, aujourdhui=auj)
        self.assertTrue(ligne["prevu"])
        code, r = self.json("PATCH", f"/api/journal/{ligne['id']}", {"quantite": 200})
        self.assertEqual(code, 200, r)
        self.assertFalse(r["ligne"]["prevu"])  # corriger, c'est répondre
        self.assertTrue(r["avant"]["prevu"])
        a = r["avant"]
        code, r = self.json("PATCH", f"/api/journal/{ligne['id']}",
                            {"quantite": a["quantite"], "repas": a["repas"], "jour": a["jour"], "prevu": True})
        self.assertEqual(code, 200, r)
        self.assertTrue(r["ligne"]["prevu"])
        self.assertEqual(r["ligne"]["quantite"], 150)
        # un jour passé n'est jamais prévu
        hier = self.db.ajouter(1, self.cat.aliment(SAUMON), 100, "midi", auj - timedelta(days=1))
        self.assertEqual(self.json("PATCH", f"/api/journal/{hier['id']}", {"prevu": True})[0], 400)
        self.assertEqual(self.json("PATCH", f"/api/journal/{ligne['id']}", {"prevu": "oui"})[0], 400)


# ---------------------------------------------------------------------------------------------------------- B
class RegleDeFable(unittest.TestCase):
    """Fonction de référence de Fable (carte t_09b2930e, `rattrapage_ref.py`, sha256 6da23f8a…29f7), reprise telle
    quelle dans calcul.plan_rattrapage, et ses 14 cas avec leurs quatre invariants. Dépense 2 530, poids 87 kg,
    plancher 1 530, plafond 6 699 kcal sur 7 jours."""
    MB, POIDS = 1840, 87
    DEP = round(1840 * 1.375)

    def cas(self, c, o, suiv, dep=None, poids=None, **kw):
        dep, poids = dep or self.DEP, poids or self.POIDS
        r = calcul.plan_rattrapage(c, o, suiv, dep, poids, **kw)
        exces, deja = c - o, kw.get("deja_rattrape", 0)
        if r["jours"]:  # invariants de Fable
            self.assertEqual(r["rattrape"] + r["abandonne"] + deja, exces)
            plancher = max(calcul.PLANCHER_ABS, dep - calcul.DEFICIT_JOUR_MAX)
            for j in r["jours"]:
                self.assertTrue(0 <= j["reduction"] <= calcul.REDUC_MAX_JOUR)
                self.assertTrue(j["objectif"] >= plancher or j["reduction"] == 0)
            obj = list(suiv) + [suiv[-1]] * (7 - len(suiv))
            self.assertLessEqual(sum(dep - x for x in obj[:7]) + r["rattrape"],
                                 calcul.PLAFOND_PCT * poids * calcul.KCAL_PAR_KG + 1e-6)
            self.assertTrue(calcul.JOURS_MIN <= len(r["jours"]) <= calcul.JOURS_MAX or deja)
            self.assertGreaterEqual(r["rattrape"], calcul.PLAN_MIN)
        return r

    def test_parametres(self):
        self.assertEqual((calcul.SEUIL_EXCES, calcul.REDUC_MAX_JOUR, calcul.JOURS_MIN, calcul.JOURS_MAX,
                          calcul.PLANCHER_ABS, calcul.DEFICIT_JOUR_MAX, calcul.PLAFOND_PCT, calcul.KCAL_PAR_KG,
                          calcul.PLAN_MIN), (300, 300, 2, 4, 1500, 1000, 0.01, 7700, 200))
        self.assertEqual(calcul.GARDE_CYCLE, (3, 14))
        self.assertEqual(calcul.VALIDITE_JOURS, 3)

    def test_T1_petit_exces(self):
        r = self.cas(2050, 1800, [1800])
        self.assertEqual((r["motif"], r["jours"], r["abandonne"]), ("sous_le_seuil", [], 0))

    def test_T2_au_seuil(self):
        r = self.cas(2100, 1800, [1800])
        self.assertEqual([j["reduction"] for j in r["jours"]], [150, 150])
        self.assertEqual(r["abandonne"], 0)

    def test_T3_moyen(self):
        r = self.cas(2700, 1800, [1800])
        self.assertEqual([j["reduction"] for j in r["jours"]], [225] * 4)

    def test_T4_le_28_11(self):
        r = self.cas(4060, 1800, [1800])
        self.assertEqual([j["objectif"] for j in r["jours"]], [1530] * 4)
        self.assertEqual((r["rattrape"], r["abandonne"]), (1080, 1180))
        self.assertEqual(self.cas(4060, 1900, [1900])["rattrape"], 1200)
        self.assertEqual(self.cas(4060, 1900, [1900])["abandonne"], 960)
        self.assertEqual((self.cas(4060, 1700, [1700])["rattrape"], self.cas(4060, 1700, [1700])["abandonne"]), (680, 1680))

    def test_T5_hors_bornes(self):
        r = self.cas(6000, 1800, [1800])
        self.assertEqual((r["rattrape"], r["abandonne"]), (1080, 3120))

    def test_T6_jours_suivants_deja_en_deficit(self):
        r = self.cas(2700, 1573, [1573])
        self.assertEqual((r["motif"], r["jours"], r["abandonne"]), ("pas_de_marge", [], 1127))
        self.assertEqual(self.cas(2700, 1600, [1600])["motif"], "pas_de_marge")
        r = self.cas(2700, 1800, [1800, 1530, 1900, 1800, 1800, 1800, 1800])
        self.assertEqual([j["reduction"] for j in r["jours"]], [270, 0, 300, 270])
        self.assertEqual(r["abandonne"], 60)
        r = self.cas(2700, 1700, [1700], poids=80)
        self.assertEqual((r["rattrape"], r["abandonne"]), (350, 650))
        self.assertEqual([j["reduction"] for j in r["jours"]], [117, 117, 116])

    def test_T7c_T7d_recalcul(self):
        r = self.cas(2500, 1800, [1800], deja_rattrape=270, jours_max=3)
        self.assertEqual([j["reduction"] for j in r["jours"]], [215, 215])
        self.assertEqual(r["abandonne"], 0)
        r = self.cas(2000, 1800, [1800], deja_rattrape=270, jours_max=3)
        self.assertEqual((r["motif"], r["jours"]), ("sous_le_seuil", []))

    def test_T9_autre_coefficient(self):
        dep = round(self.MB * 1.55)
        r = self.cas(3500, 2100, [2100], dep=dep)
        self.assertTrue(all(j["objectif"] >= 1852 for j in r["jours"]))
        self.assertEqual([j["objectif"] for j in r["jours"]], [1852] * 4)
        self.assertEqual((r["rattrape"], r["abandonne"]), (992, 408))


class RattrapageEtatDeLAppli(v6s.Base):
    """Les cas d'état de Fable (T7a, T7b, T8, T10, T11) et le reste de sa règle, par l'API. Objectif de base fixé à
    1 800 kcal (dépense 2 530, poids 87 kg) : les chiffres sont ceux de la carte t_09b2930e."""
    reglage = v6s.PERDRE

    def profil(self, reglage, cible=1800.0):
        r = calcul.valider_reglage(reglage)
        self.c = calcul.calculer(r, v6s.auj())
        self.c["cible_kcal"] = cible
        self.db.ecrire_profil(1, r, self.c, jour=v6s.auj() - timedelta(days=40))

    def mange(self, jour, kcal, repas="soir"):
        """Une ligne de ``kcal`` kcal (100 kcal pour 100 g : la quantité en g est le nombre de kcal)."""
        return self.note(jour, repas, (SAUMON, kcal), valeurs={"energie_kcal": 100})[0]

    def le(self, d):
        return mock.patch.object(self.srv, "aujourdhui", lambda: d)

    def objectif(self, jour, auj):
        with self.le(auj):
            return self.json("GET", f"/api/jour?date={jour.isoformat()}")[1]["cible_kcal"]

    def etat(self, auj):
        with self.le(auj):
            return self.json("GET", "/api/rattrapage")[1]

    def decide(self, j, decision, auj):
        with self.le(auj):
            return self.json("POST", "/api/rattrapage", {"jour_exces": j.isoformat(), "decision": decision})

    def test_1_proposition_du_28_11(self):
        d = v6s.auj()
        j = d - timedelta(days=1)
        self.mange(j, 4060)
        p = self.etat(d)["proposition"]
        self.assertEqual((p["type"], p["jour_exces"], p["exces_kcal"], p["objectif_base"]), ("plan", j.isoformat(), 2260, 1800))
        self.assertEqual([(x["date"], x["objectif"], x["reduction"]) for x in p["jours"]],
                         [((d + timedelta(days=k)).isoformat(), 1530, 270) for k in range(4)])
        self.assertEqual((p["rattrape"], p["abandonne"], p["plancher"]), (1080, 1180, 1530))
        self.assertEqual((p["kg"], p["jours_parcours"]), (0.3, 3))  # 2 260 ÷ 7 700 ; 2 260 ÷ (2 530 − 1 800)
        self.assertEqual(p["fin"], (d + timedelta(days=3)).isoformat())
        self.assertIsNone(p["remplace"])

    def test_2_T11_acceptation_tardive_le_plan_commence_demain(self):
        d = v6s.auj()
        j = d - timedelta(days=1)
        self.mange(j, 4060)
        self.mange(d, 1600, "midi")  # plus que 1 800 − 300 : aujourd'hui n'entre pas dans le plan
        p = self.etat(d)["proposition"]
        self.assertEqual(p["debut"], (d + timedelta(days=1)).isoformat())
        self.assertEqual(self.decide(j, "accepte", d)[0], 200)
        self.assertEqual(self.objectif(d, d), 1800)
        self.assertEqual(self.objectif(d + timedelta(days=1), d), 1530)

    def test_3_T7a_refus(self):
        d = v6s.auj()
        j = d - timedelta(days=1)
        self.mange(j, 4060)
        self.assertEqual(self.decide(j, "refuse", d)[0], 200)
        self.assertEqual(self.objectif(d, d), 1800)
        for k in range(0, 3):  # jamais reproposé pour ce jour, même plus tard dans la fenêtre
            self.assertIsNone(self.etat(d + timedelta(days=k))["proposition"])

    def test_4_T7b_acceptation_puis_annulation_au_jour_2(self):
        d = v6s.auj()
        j = d - timedelta(days=1)
        self.mange(j, 4060)
        self.assertEqual(self.decide(j, "accepte", d)[0], 200)
        d2 = d + timedelta(days=1)
        a = self.etat(d2)["actif"]
        self.assertEqual((a["jour_exces"], a["rattrape"], a["fait"]), (j.isoformat(), 1080, 270))
        with self.le(d2):
            code, r = self.json("POST", "/api/rattrapage/annuler", {"jour_exces": j.isoformat()})
        self.assertEqual(code, 200, r)
        self.assertEqual(self.objectif(d, d2), 1530)  # le jour passé garde son objectif
        for k in range(1, 4):
            self.assertEqual(self.objectif(d + timedelta(days=k), d2), 1800)
        e = self.etat(d2)
        self.assertIsNone(e["proposition"])
        self.assertIsNone(e["actif"])

    def test_5_T7c_jour_en_exces_corrige_apres_un_jour_de_plan(self):
        d = v6s.auj()
        j = d - timedelta(days=1)
        ligne = self.mange(j, 4060)
        self.decide(j, "accepte", d)
        d2 = d + timedelta(days=1)
        with self.le(d2):
            self.assertEqual(self.json("PATCH", f"/api/journal/{ligne['id']}", {"quantite": 2500})[0], 200)
        self.assertEqual(self.objectif(d, d2), 1530)  # passé : inchangé
        self.assertEqual([self.objectif(d + timedelta(days=k), d2) for k in (1, 2, 3)], [1585, 1585, 1800])
        e = self.etat(d2)
        self.assertEqual(e["actif"]["rattrape"], 270 + 430)
        self.assertIn({"type": "mis_a_jour", "jour_exces": j.isoformat()}, e["notes"])

    def test_6_T7d_corrige_sous_le_seuil_le_plan_est_retire(self):
        d = v6s.auj()
        j = d - timedelta(days=1)
        ligne = self.mange(j, 4060)
        self.decide(j, "accepte", d)
        d2 = d + timedelta(days=1)
        with self.le(d2):
            self.json("PATCH", f"/api/journal/{ligne['id']}", {"quantite": 2000})
        self.assertEqual(self.objectif(d, d2), 1530)
        self.assertEqual([self.objectif(d + timedelta(days=k), d2) for k in (1, 2, 3)], [1800] * 3)
        e = self.etat(d2)
        self.assertIsNone(e["actif"])
        self.assertIn({"type": "retire", "jour_exces": j.isoformat()}, e["notes"])

    def test_7_T8_troisieme_exces_en_14_jours(self):
        d = v6s.auj()
        j = d - timedelta(days=1)
        for k in (11, 6):
            self.mange(j - timedelta(days=k), 2200)  # 400 au-dessus
        self.mange(j, 4060)
        p = self.etat(d)["proposition"]
        self.assertEqual((p["type"], p["jour_exces"], p["jours"]), ("garde", j.isoformat(), []))
        self.assertEqual(self.decide(j, "accepte", d)[0], 409)
        self.assertEqual(self.decide(j, "vu", d)[0], 200)
        self.assertIsNone(self.etat(d)["proposition"])
        # deux excès en 14 jours (un samedi sur deux) : le rattrapage reste proposé
        self.remise_tables()
        self.mange(j - timedelta(days=13), 2200)
        self.mange(j - timedelta(days=14), 2200)
        self.mange(j, 4060)
        self.assertEqual(self.etat(d)["proposition"]["type"], "plan")

    def remise_tables(self):
        with self.db.reserve.connexion() as cx, cx:
            for t in ("journal", "rattrapage"):
                cx.execute(f"DELETE FROM {t} WHERE 1 = 1")

    def test_8_T10_jour_de_plan_mange_a_l_objectif_de_base(self):
        d = v6s.auj()
        j = d - timedelta(days=1)
        self.mange(j, 4060)
        self.decide(j, "accepte", d)
        self.mange(d, 1800, "midi")  # 270 au-dessus de son objectif ajusté, 0 au-dessus de la base
        e = self.etat(d + timedelta(days=1))
        self.assertIsNone(e["proposition"])
        self.assertEqual(e["actif"]["jour_exces"], j.isoformat())  # pas de report, pas de message

    def test_9_seuil_validite_et_pas_de_marge(self):
        d = v6s.auj()
        self.mange(d - timedelta(days=1), 2050)  # 250 : sous le seuil
        self.assertIsNone(self.etat(d)["proposition"])
        self.remise_tables()
        self.mange(d - timedelta(days=3), 2100)  # J+3 : encore proposé
        p = self.etat(d)["proposition"]
        self.assertEqual([x["reduction"] for x in p["jours"]], [150, 150])
        self.remise_tables()
        self.mange(d - timedelta(days=4), 4060)  # J+4 : plus proposé, rien ne change
        self.assertIsNone(self.etat(d)["proposition"])
        self.remise_tables()
        self.profil(self.reglage, cible=1573.0)  # déficit déjà au plafond de 1 % : pas de marge
        self.mange(d - timedelta(days=1), 2700)
        p = self.etat(d)["proposition"]
        self.assertEqual((p["type"], p["jours"], p["kg"]), ("pas_de_marge", [], 0.1))
        self.assertEqual(self.decide(d - timedelta(days=1), "accepte", d)[0], 409)
        self.assertEqual(self.decide(d - timedelta(days=1), "vu", d)[0], 200)
        self.assertIsNone(self.etat(d)["proposition"])

    def test_10_l_exces_se_mesure_sur_l_objectif_de_base(self):
        """Question m2 de la relecture, tranchée par Fable : jamais sur l'objectif réduit par un plan."""
        d = v6s.auj()
        j = d - timedelta(days=1)
        self.mange(j, 4060)
        self.decide(j, "accepte", d)
        self.mange(d, 2050, "midi")  # 520 au-dessus de 1 530, 250 au-dessus de la base : rien
        self.assertIsNone(self.etat(d + timedelta(days=1))["proposition"])
        self.mange(d, 100, "soir")  # 350 au-dessus de la base : proposé, et il remplacerait le plan en cours
        p = self.etat(d + timedelta(days=1))["proposition"]
        self.assertEqual((p["jour_exces"], p["exces_kcal"], p["remplace"]), (d.isoformat(), 350, j.isoformat()))

    def test_11_un_seul_plan_le_nouveau_remplace_l_ancien(self):
        d = v6s.auj()
        j = d - timedelta(days=1)
        self.mange(j, 4060)
        self.decide(j, "accepte", d)  # plan de d à d+3
        self.mange(d, 2200, "midi")  # 400 au-dessus de la base
        d2 = d + timedelta(days=1)
        self.assertEqual(self.decide(d, "accepte", d2)[0], 200)
        self.assertEqual(self.objectif(d, d2), 1530)  # passé : gardé
        with self.le(d2):
            j2 = self.json("GET", f"/api/jour?date={d2.isoformat()}")[1]
        self.assertEqual([x["jour_exces"] for x in j2["rattrapages"]], [d.isoformat()])  # le solde de l'ancien part
        e = self.etat(d2)
        self.assertEqual(e["actif"]["jour_exces"], d.isoformat())
        self.assertEqual([a["jour_exces"] for a in e["actifs"]], [d.isoformat()])

    def test_12_jour_de_plan_et_macros(self):
        d = v6s.auj()
        j = d - timedelta(days=1)
        self.mange(j, 4060)
        base = self.json("GET", f"/api/jour?date={d.isoformat()}")[1]
        self.decide(j, "accepte", d)
        with self.le(d):
            x = self.json("GET", f"/api/jour?date={d.isoformat()}")[1]
        self.assertEqual((x["cible_kcal"], x["cible_base_kcal"], x["ajustement_kcal"]), (1530, 1800, -270))
        self.assertEqual(x["rattrapages"], [{"jour_exces": j.isoformat(), "kcal": 270, "jour_n": 1, "jours_total": 4}])
        self.assertEqual(x["cible_proteines_g"], base["cible_proteines_g"])  # les protéines ne baissent pas
        self.assertAlmostEqual(x["cible_glucides_g"], base["cible_glucides_g"] - 270 / 4, places=3)
        self.assertEqual(x["cible_lipides_g"], base["cible_lipides_g"])

    def test_13_fin_du_plan(self):
        d = v6s.auj()
        j = d - timedelta(days=1)
        self.mange(j, 4060)
        self.decide(j, "accepte", d)
        fin = d + timedelta(days=4)
        e = self.etat(fin)
        self.assertIsNone(e["actif"])
        self.assertIn({"type": "fin", "jour_exces": j.isoformat()}, e["notes"])
        self.assertNotIn({"type": "fin", "jour_exces": j.isoformat()}, self.etat(fin + timedelta(days=1))["notes"])

    def test_14_annuler_juste_apres_rend_la_proposition(self):
        """« Annuler » du bandeau, juste après « Rattraper en douceur » : la décision s'efface (convention de l'appli :
        chaque geste se défait) ; un plan remplacé revient tel qu'il était."""
        d = v6s.auj()
        j = d - timedelta(days=1)
        self.mange(j, 4060)
        self.decide(j, "accepte", d)
        self.mange(d, 2200, "midi")
        d2 = d + timedelta(days=1)
        self.decide(d, "accepte", d2)
        with self.le(d2):
            code, r = self.json("POST", "/api/rattrapage/annuler", {"jour_exces": d.isoformat(), "defaire": True})
        self.assertEqual(code, 200, r)
        self.assertEqual(r["proposition"]["jour_exces"], d.isoformat())
        self.assertEqual(r["actif"]["jour_exces"], j.isoformat())
        self.assertEqual(self.objectif(d2, d2), 1530)


if __name__ == "__main__":
    unittest.main()
