"""Lot web v6 (Meddy, Telegram du 01/12/2026), côté serveur.

1. Un aliment d'un repas : sa fiche se modifie (quantité, repas, jour : `PATCH /api/journal/<id>`), il se duplique
   (`POST /api/journal/<id>/dupliquer`), il se supprime avec une annulation réelle : la ligne retirée passe par une
   corbeille (`journal_corbeille`) et `POST /api/journal/restaurer` la remet telle quelle (même identifiant, mêmes
   valeurs enregistrées).
3. Scan d'un plat par photo : `POST /api/photo` (image seule, taille bornée, jamais gardée) envoie la photo au module
   `reconnaissance` (fournisseur réglable ; décision de Meddy du 01/12 : OpenAI ; un faux fournisseur dans les tests,
   aucun appel réel) qui rend seulement {nom, quantité en g ou ml, confiance} ; chaque aliment reconnu est rapproché du
   catalogue (Ciqual, puis USDA, puis OFF ; cuit d'abord sauf fruits et légumes) et ses calories viennent du catalogue,
   jamais du modèle. Rien n'est écrit avant « Enregistrer » : `POST /api/journal/lot` (une clé de lot, sans doublon).
4. Rattraper un excès : `GET /api/rattrapage` propose une fois, `POST /api/rattrapage` décide, `POST
   /api/rattrapage/annuler` défait ; les objectifs ajustés se lisent dans le jour, la semaine et le journal. Chiffres
   de la règle tranchée par Fable (carte t_09b2930e ; correctifs v6, carte t_80e4c39d).

  cd web && python3 -m unittest tests.test_v6_serveur -v
"""
import base64
import http.client
import json
import os
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from merlin_web import calcul, serveur
from merlin_web.donnees import Donnees
from merlin_web.recherche import Catalogue

from .fabrique import construire

PARIS = ZoneInfo("Europe/Paris")
SAUMON, SAUMON_FUME, RIZ, SKYR, LAITUE = "ciqual:26037", "ciqual:26036", "ciqual:9125", "ciqual:19024", "ciqual:20031"
PERDRE = dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger", objectif="perdre", poids_vise_kg=77)
GARDER = dict(PERDRE, objectif="garder", poids_vise_kg=None)  # cible 2 530 kcal, métabolisme 1 840 : 690 de marge
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01" + bytes(range(256)) * 4
PNG = b"\x89PNG\r\n\x1a\n" + bytes(64)


def auj():
    return datetime.now(PARIS).date()


def reconnaissance():
    from merlin_web import reconnaissance as rec  # absent avant le lot v6 : chaque test le dit pour lui
    return rec


class Faux:
    """Faux fournisseur de reconnaissance : rend la sortie donnée, compte les appels, ne garde pas l'image."""
    nom = "faux"

    def __init__(self, sortie, panne=False):
        self.sortie, self.panne, self.appels = sortie, panne, []

    def actif(self):
        return True

    def reconnaitre(self, image, type_mime):
        self.appels.append((len(image), type_mime))
        if self.panne:
            raise reconnaissance().ReconnaissanceIndisponible("panne simulée")
        return self.sortie


class Base(unittest.TestCase):
    reglage = PERDRE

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
        with self.db.reserve.connexion() as cx, cx:
            for t in ("journal", "pesee", "profil", "brouillon", "sante_jour", "journal_corbeille", "rattrapage"):
                cx.execute(f"DELETE FROM {t} WHERE 1 = 1")
        self.profil(self.reglage)
        self.srv.reconnaissance = None

    def profil(self, reglage):
        r = calcul.valider_reglage(reglage)
        self.c = calcul.calculer(r, auj())
        self.db.ecrire_profil(1, r, self.c, jour=auj() - timedelta(days=40))

    def appel(self, methode, chemin, corps=None):
        data = None if corps is None else json.dumps(corps).encode()
        h = {"Content-Type": "application/json"} if corps is not None else {}
        req = urllib.request.Request(self.base + chemin, data=data, method=methode, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def json(self, methode, chemin, corps=None):
        code, _, brut = self.appel(methode, chemin, corps)
        return code, json.loads(brut or b"null")

    def note(self, jour, nom_repas, *aliments, valeurs=None):
        return [self.db.ajouter(1, dict(self.cat.aliment(c), **(valeurs or {})), q, nom_repas, jour) for c, q in aliments]

    def lignes(self, jour):
        return self.db.journal_periode(1, jour, jour)


class AlimentDuRepas(Base):
    def test_1_supprimer_puis_annuler_rend_la_meme_ligne(self):
        ligne = self.note(auj(), "midi", (SAUMON, 150))[0]
        code, r = self.json("DELETE", f"/api/journal/{ligne['id']}")
        self.assertEqual(code, 200, r)
        self.assertEqual(r["ligne"]["nom"], "Saumon, cuit au four")  # pour le bandeau « Supprimé · Annuler »
        self.assertEqual(self.lignes(auj()), [])
        self.assertEqual(r["jour"]["mange_kcal"], 0)
        code, r = self.json("POST", "/api/journal/restaurer", {"ids": [ligne["id"]]})
        self.assertEqual(code, 200, r)
        self.assertEqual(len(r["lignes"]), 1)
        rendue = r["lignes"][0]
        for k in ("id", "jour", "repas", "cle", "nom", "source", "licence", "version_source", "quantite", "cree_le",
                  "energie_kcal_100g", "proteines_g_100g", "origine", "prevu"):
            self.assertEqual(rendue[k], ligne[k], k)
        self.assertAlmostEqual(r["jour"]["mange_kcal"], 307.5)
        self.assertEqual([x["id"] for x in self.lignes(auj())], [ligne["id"]])
        # une seconde annulation ne double rien
        code, r = self.json("POST", "/api/journal/restaurer", {"ids": [ligne["id"]]})
        self.assertEqual((code, r["lignes"]), (200, []))
        self.assertEqual(len(self.lignes(auj())), 1)

    def test_2_les_valeurs_enregistrees_reviennent_pas_celles_du_catalogue(self):
        ligne = self.note(auj(), "soir", (SAUMON, 100), valeurs={"energie_kcal": 199.0})[0]
        self.json("DELETE", f"/api/journal/{ligne['id']}")
        code, r = self.json("POST", "/api/journal/restaurer", {"ids": [ligne["id"]]})
        self.assertEqual(r["lignes"][0]["energie_kcal_100g"], 199.0)

    def test_3_restaurer_seulement_le_sien_et_le_recent(self):
        a, b = self.note(auj(), "midi", (SAUMON, 150), (RIZ, 100))
        self.json("DELETE", f"/api/journal/{a['id']}")
        self.json("DELETE", f"/api/journal/{b['id']}")
        with self.db.reserve.connexion() as cx, cx:  # la ligne b a été retirée il y a deux jours : trop tard
            cx.execute("UPDATE journal_corbeille SET supprime_le = ? WHERE id = ?",
                       ((datetime.now(PARIS) - timedelta(days=2)).isoformat(timespec="seconds"), b["id"]))
            cx.execute("INSERT OR IGNORE INTO utilisateur(id, nom, cree_le) VALUES (2, 'autre', '2026-01-01')")
            cx.execute("UPDATE journal_corbeille SET user_id = 2 WHERE id = ?", (a["id"],))  # un autre utilisateur
        code, r = self.json("POST", "/api/journal/restaurer", {"ids": [a["id"], b["id"]]})
        self.assertEqual((code, r["lignes"]), (200, []))
        for ids in ("1", [True], [2 ** 63], ["x"], list(range(601))):
            with self.subTest(ids=str(ids)[:30]):
                self.assertEqual(self.json("POST", "/api/journal/restaurer", {"ids": ids})[0], 400)

    def test_4_fiche_quantite_repas_et_jour(self):
        ligne = self.note(auj(), "midi", (SAUMON, 150))[0]
        hier, jeudi = auj() - timedelta(days=1), auj() + timedelta(days=3)
        code, r = self.json("PATCH", f"/api/journal/{ligne['id']}", {"quantite": 200, "repas": "soir",
                                                                      "jour": hier.isoformat()})
        self.assertEqual(code, 200, r)
        self.assertEqual((r["ligne"]["quantite"], r["ligne"]["repas"], r["ligne"]["jour"]), (200, "soir", hier.isoformat()))
        self.assertEqual(r["avant"]["jour"], auj().isoformat())  # ce qu'il faut pour « Annuler »
        self.assertEqual((r["jour"]["date"], round(r["jour"]["mange_kcal"])), (hier.isoformat(), 410))
        self.assertEqual(self.lignes(auj()), [])
        self.assertFalse(r["ligne"]["prevu"])
        code, r = self.json("PATCH", f"/api/journal/{ligne['id']}", {"jour": jeudi.isoformat()})
        self.assertTrue(r["ligne"]["prevu"])  # un jour à venir : prévu
        code, r = self.json("PATCH", f"/api/journal/{ligne['id']}", {"repas": "matin", "jour": auj().isoformat()})
        self.assertEqual((code, r["ligne"]["prevu"], r["ligne"]["repas"]), (200, False, "matin"))
        for corps in ({}, {"repas": "brunch"}, {"jour": (auj() + timedelta(days=14)).isoformat()}, {"jour": "hier"},
                      {"quantite": 0}, {"quantite": 10 ** 400}, {"quantite": True}):
            with self.subTest(corps=str(corps)[:40]):
                self.assertEqual(self.json("PATCH", f"/api/journal/{ligne['id']}", corps)[0], 400)
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("INSERT OR IGNORE INTO utilisateur(id, nom, cree_le) VALUES (2, 'autre', '2026-01-01')")
            cx.execute("UPDATE journal SET user_id = 2 WHERE id = ?", (ligne["id"],))
        self.assertEqual(self.json("PATCH", f"/api/journal/{ligne['id']}", {"quantite": 10})[0], 404)

    def test_5_dupliquer(self):
        ligne = self.note(auj(), "midi", (SAUMON, 150), valeurs={"energie_kcal": 210.0})[0]
        code, r = self.json("POST", f"/api/journal/{ligne['id']}/dupliquer", {"id_client": "dup-12345678"})
        self.assertEqual(code, 201, r)
        copie = r["ligne"]
        self.assertNotEqual(copie["id"], ligne["id"])
        self.assertEqual((copie["repas"], copie["jour"], copie["quantite"], copie["copie_de"], copie["energie_kcal_100g"]),
                         ("midi", auj().isoformat(), 150, ligne["id"], 210.0))
        self.assertAlmostEqual(r["jour"]["mange_kcal"], 630)
        code, r = self.json("POST", f"/api/journal/{ligne['id']}/dupliquer", {"id_client": "dup-12345678"})
        self.assertEqual((code, r["ligne"]["id"]), (200, copie["id"]))  # réessai : la même copie
        self.assertEqual(len(self.lignes(auj())), 2)
        self.assertEqual(self.json("POST", "/api/journal/999999/dupliquer", {})[0], 404)
        self.assertEqual(self.json("POST", f"/api/journal/{ligne['id']}/dupliquer", {"id_client": "x"})[0], 400)


class EnregistrerUnPlat(Base):
    def corps(self, **k):
        d = {"lignes": [{"cle": SAUMON, "quantite": 150}, {"cle": RIZ, "quantite": 180}], "repas": "midi",
             "jour": auj().isoformat(), "lot": "photo-12345678", "origine": "photo"}
        d.update(k)
        return d

    def test_1_un_toucher_tout_le_plat(self):
        code, r = self.json("POST", "/api/journal/lot", self.corps())
        self.assertEqual(code, 201, r)
        self.assertEqual([(x["cle"], x["quantite"], x["origine"]) for x in r["lignes"]],
                         [(SAUMON, 150, "photo"), (RIZ, 180, "photo")])
        self.assertAlmostEqual(r["jour"]["mange_kcal"], 205 * 1.5 + 130.4 * 1.8)  # le catalogue, rien d'autre
        self.assertTrue(r["moments"])  # premier aliment du jour
        code, r2 = self.json("POST", "/api/journal/lot", self.corps())  # réponse perdue, réessai : pas de doublon
        self.assertEqual((code, [x["id"] for x in r2["lignes"]]), (200, [x["id"] for x in r["lignes"]]))
        self.assertEqual(len(self.lignes(auj())), 2)

    def test_2_refus_sans_rien_ecrire(self):
        for nom, corps, attendu in (
                ("aliment inconnu", self.corps(lignes=[{"cle": SAUMON, "quantite": 150}, {"cle": "ciqual:0", "quantite": 1}]), 404),
                ("sans calories", self.corps(lignes=[{"cle": "ciqual:99001", "quantite": 100}]), 400),
                ("quantité", self.corps(lignes=[{"cle": SAUMON, "quantite": -3}]), 400),
                ("trop de lignes", self.corps(lignes=[{"cle": SAUMON, "quantite": 10}] * 21), 400),
                ("aucune ligne", self.corps(lignes=[]), 400),
                ("repas", self.corps(repas="goûter"), 400),
                ("lot", self.corps(lot="a b"), 400),
                ("origine", self.corps(origine="mcp"), 400),
                ("trop loin", self.corps(jour=(auj() + timedelta(days=14)).isoformat()), 400)):
            with self.subTest(nom):
                code, r = self.json("POST", "/api/journal/lot", corps)
                self.assertEqual(code, attendu, r)
        self.assertEqual(self.lignes(auj()), [])


class Photo(Base):
    SORTIE = [{"nom": "saumon", "quantite": 150, "unite": "g", "confiance": 0.92, "kcal": 99999},
              {"nom": "riz basmati", "quantite": 180, "unite": "g", "confiance": 0.71}]

    def envoie(self, octets, type_="image/jpeg", longueur=None):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
        c.putrequest("POST", "/api/photo")
        c.putheader("Content-Type", type_)
        c.putheader("Content-Length", str(len(octets) if longueur is None else longueur))
        c.endheaders()
        if longueur is None:
            c.send(octets)
        r = c.getresponse()
        corps = r.read()
        c.close()
        return r.status, json.loads(corps or b"null")

    def test_1_sans_fournisseur_pas_encore_active(self):
        self.assertEqual(self.json("GET", "/api/photo"), (200, {"active": False}))
        code, r = self.envoie(JPEG)
        self.assertEqual(code, 503)
        self.assertEqual(r, {"erreur": "Scan photo pas encore activé", "active": False})
        self.assertEqual(self.lignes(auj()), [])

    def test_2_le_modele_reconnait_le_catalogue_compte(self):
        faux = Faux(self.SORTIE)
        self.srv.reconnaissance = faux
        self.assertEqual(self.json("GET", "/api/photo"), (200, {"active": True}))
        code, r = self.envoie(JPEG)
        self.assertEqual(code, 200, r)
        self.assertEqual(faux.appels, [(len(JPEG), "image/jpeg")])  # une seule requête par photo
        e = r["elements"]
        self.assertEqual([x["aliment"]["cle"] for x in e], [SAUMON, RIZ])  # Ciqual, cuit d'abord
        self.assertEqual([x["reconnu"] for x in e], [{"nom": "saumon", "quantite": 150, "unite": "g", "confiance": 0.92},
                                                     {"nom": "riz basmati", "quantite": 180, "unite": "g", "confiance": 0.71}])
        self.assertAlmostEqual(e[0]["energie_kcal"], 307.5)  # 205 kcal pour 100 g, du catalogue ; jamais le « kcal » du modèle
        self.assertNotIn("99999", json.dumps(r))
        self.assertEqual(self.lignes(auj()), [])  # rien n'est écrit avant « Enregistrer »

    def test_3_rapprochement(self):
        self.srv.reconnaissance = Faux([{"nom": "laitue", "quantite": 40, "unite": "g", "confiance": 0.5},
                                        {"nom": "zzz inconnu", "quantite": 10, "unite": "g", "confiance": 0.2},
                                        {"nom": "lait", "quantite": 250, "unite": "ml", "confiance": 0.8}])
        code, r = self.envoie(PNG, "image/png")
        self.assertEqual(code, 200, r)
        e = r["elements"]
        self.assertEqual(e[0]["aliment"]["cle"], LAITUE)
        self.assertIsNone(e[1]["aliment"])  # rien de sûr dans le catalogue : l'écran demande de choisir
        self.assertIsNone(e[1]["energie_kcal"])
        self.assertEqual((e[2]["aliment"]["cle"], e[2]["quantite"]), ("ciqual:19024b", 250))  # 250 ml comptés 250 g

    def test_4_images_seulement_taille_bornee(self):
        faux = Faux(self.SORTIE)
        self.srv.reconnaissance = faux
        rec = reconnaissance()
        self.assertEqual(self.envoie(b"bonjour", "text/plain")[0], 415)
        self.assertEqual(self.envoie(b"GIF89a" + bytes(20), "image/gif")[0], 415)
        self.assertEqual(self.envoie(b"pas une image" * 10, "image/jpeg")[0], 400)  # le contenu doit être l'image dite
        self.assertEqual(self.envoie(b"", "image/jpeg")[0], 400)
        self.assertEqual(self.envoie(b"", "image/jpeg", longueur=rec.TAILLE_MAX + 1)[0], 413)  # refusé avant lecture
        self.assertEqual(faux.appels, [])
        code, _, _ = self.appel("POST", "/api/photo", {"image": base64.b64encode(JPEG).decode()})
        self.assertEqual(code, 415)

    def test_5_sortie_du_modele_validee(self):
        rec = reconnaissance()
        junk = [{"nom": "saumon", "quantite": "beaucoup", "unite": "g", "confiance": 0.9},
                {"nom": "", "quantite": 10, "unite": "g", "confiance": 0.9},
                {"nom": "riz", "quantite": 100, "unite": "kg", "confiance": 0.9},
                {"nom": "riz", "quantite": 100, "unite": "g", "confiance": 7},
                {"nom": "x" * 200, "quantite": 100, "unite": "g", "confiance": 0.5},
                "texte", None] + [{"nom": "skyr", "quantite": 100, "unite": "g", "confiance": 0.5}] * 30
        propres = rec.valider_sortie(junk)
        self.assertEqual(len(propres), rec.ELEMENTS_MAX)
        self.assertTrue(all(x == {"nom": "skyr", "quantite": 100, "unite": "g", "confiance": 0.5} for x in propres))
        self.assertEqual(rec.valider_sortie({"aliments": "non"}), [])
        self.assertEqual(rec.valider_sortie(None), [])
        self.srv.reconnaissance = Faux(junk)
        code, r = self.envoie(JPEG)
        self.assertEqual((code, len(r["elements"])), (200, rec.ELEMENTS_MAX))

    def test_6_fournisseur_en_panne_un_seul_essai(self):
        faux = Faux([], panne=True)
        self.srv.reconnaissance = faux
        code, r = self.envoie(JPEG)
        self.assertEqual(code, 502)
        self.assertEqual(r["erreur"], "Merlin n'a pas pu analyser la photo. Réessaie, ou cherche l'aliment.")
        self.assertNotIn("simulée", json.dumps(r))  # pas d'erreur brute
        self.assertEqual(len(faux.appels), 1)  # aucune nouvelle tentative automatique

    def test_7_rien_n_est_garde(self):
        self.srv.reconnaissance = Faux(self.SORTIE)
        avant = sorted(p.name for p in Path(self.tmp.name).rglob("*"))
        self.assertEqual(self.envoie(JPEG)[0], 200)
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).rglob("*")), avant)
        with self.db.reserve.connexion() as cx:
            for (sql,) in cx.execute("SELECT sql FROM sqlite_master WHERE type = 'table'"):
                self.assertNotIn("photo", (sql or "").lower())


class FournisseurOpenAI(unittest.TestCase):
    """Décision de Meddy (01/12) : OpenAI, Responses API, image en entrée, sortie structurée (JSON Schema). Aucun appel
    réel : la requête est construite et lue avec une fausse ouverture d'URL ; la clé est un faux fichier."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cle = Path(self.tmp.name) / "cle"
        self.cle.write_text("cle-de-test-pas-une-vraie\n", encoding="utf-8")
        os.chmod(self.cle, 0o600)

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def reponse(texte=None, statut="completed", refus=None):
        contenu = [{"type": "refusal", "refusal": refus}] if refus else [{"type": "output_text", "text": texte, "annotations": []}]
        return {"id": "resp_x", "object": "response", "status": statut, "output": [
            {"type": "reasoning", "id": "rs_x", "summary": []},
            {"type": "message", "id": "msg_x", "status": "completed", "role": "assistant", "content": contenu}]}

    def ouvreur(self, corps=None, exc=None):
        appels = []

        class R:
            def __init__(self, b):
                self.b = b

            def read(self, n=-1):
                return self.b

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def ouvrir(req, timeout=None):
            appels.append((req, timeout))
            if exc:
                raise exc
            return R(json.dumps(corps).encode())
        return ouvrir, appels

    def test_1_actif_seulement_avec_une_cle_posee(self):
        rec = reconnaissance()
        self.assertTrue(rec.OpenAI(cle_fichier=self.cle).actif())
        self.assertFalse(rec.OpenAI(cle_fichier=Path(self.tmp.name) / "absente").actif())
        vide = Path(self.tmp.name) / "vide"
        vide.write_text("", encoding="utf-8")
        self.assertFalse(rec.OpenAI(cle_fichier=vide).actif())
        self.assertFalse(rec.OpenAI(cle_fichier=None).actif())

    def test_2_requete_selon_la_doc(self):
        rec = reconnaissance()
        ouvrir, appels = self.ouvreur(self.reponse(json.dumps({"aliments": [
            {"nom": "saumon", "quantite": 150, "unite": "g", "confiance": 0.9}]})))
        f = rec.OpenAI(cle_fichier=self.cle, ouvrir=ouvrir)
        sortie = f.reconnaitre(JPEG, "image/jpeg")
        self.assertEqual(sortie, [{"nom": "saumon", "quantite": 150, "unite": "g", "confiance": 0.9}])
        self.assertEqual(len(appels), 1)
        req, delai = appels[0]
        self.assertEqual((req.full_url, req.get_method()), ("https://api.openai.com/v1/responses", "POST"))
        self.assertEqual(req.get_header("Authorization"), "Bearer cle-de-test-pas-une-vraie")
        self.assertEqual(req.get_header("Content-type"), "application/json")
        self.assertTrue(0 < delai <= 30)
        corps = json.loads(req.data)
        self.assertEqual(corps["model"], rec.MODELE_DEFAUT)
        self.assertEqual(rec.MODELE_DEFAUT, "gpt-6-luna")
        self.assertIs(corps["store"], False)  # rien de gardé chez OpenAI non plus
        contenu = corps["input"][0]["content"]
        self.assertEqual(corps["input"][0]["role"], "user")
        self.assertEqual([c["type"] for c in contenu], ["input_text", "input_image"])
        self.assertEqual(contenu[1]["image_url"], "data:image/jpeg;base64," + base64.b64encode(JPEG).decode())
        fmt = corps["text"]["format"]
        self.assertEqual((fmt["type"], fmt["strict"]), ("json_schema", True))
        item = fmt["schema"]["properties"]["aliments"]["items"]
        # rien d'autre : pas de kcal ; l'état de préparation est demandé (correctifs v6, carte t_80e4c39d, I2)
        self.assertEqual(sorted(item["properties"]), ["confiance", "etat", "nom", "quantite", "unite"])
        self.assertEqual(item["required"], ["nom", "quantite", "unite", "confiance", "etat"])
        self.assertIs(item["additionalProperties"], False)
        self.assertEqual(item["properties"]["unite"]["enum"], ["g", "ml"])

    def test_3_reponses_lues_sans_nouvel_essai(self):
        rec = reconnaissance()
        for nom, corps, exc in (
                ("refus", self.reponse(refus="non"), None),
                ("incomplète", self.reponse("{\"aliments\": [", statut="incomplete"), None),
                ("JSON illisible", self.reponse("pas du json"), None),
                ("HTTP 429", None, urllib.error.HTTPError("https://api.openai.com/v1/responses", 429, "Too Many Requests", {}, None)),
                ("délai", None, TimeoutError("timed out")),
                ("réseau", None, urllib.error.URLError("refusé"))):
            with self.subTest(nom):
                ouvrir, appels = self.ouvreur(corps, exc)
                with self.assertRaises(rec.ReconnaissanceIndisponible) as ctx:
                    rec.OpenAI(cle_fichier=self.cle, ouvrir=ouvrir).reconnaitre(JPEG, "image/jpeg")
                self.assertEqual(len(appels), 1)
                self.assertNotIn("cle-de-test", str(ctx.exception))
        f = rec.OpenAI(cle_fichier=Path(self.tmp.name) / "absente", ouvrir=self.ouvreur({})[0])
        with self.assertRaises(rec.ReconnaissanceIndisponible):
            f.reconnaitre(JPEG, "image/jpeg")
        self.assertNotIn("cle-de-test", repr(rec.OpenAI(cle_fichier=self.cle)))

    def test_4_reglages_par_l_environnement(self):
        rec = reconnaissance()
        f = rec.depuis_env({"MERLIN_VISION_CLE_FICHIER": str(self.cle)})
        self.assertEqual((f.nom, f.modele, f.actif()), ("openai", "gpt-6-luna", True))
        f = rec.depuis_env({"MERLIN_VISION_CLE_FICHIER": str(self.cle), "MERLIN_VISION_MODELE": "gpt-6.1-terra"})
        self.assertEqual(f.modele, "gpt-6.1-terra")
        # sans chemin de clé : pas encore activé (le chemin prévu se pose dans web.env, rien n'est deviné)
        f = rec.depuis_env({})
        self.assertEqual((f.nom, f.cle_fichier, f.actif()), ("openai", None, False))
        self.assertIsNone(rec.depuis_env({"MERLIN_VISION_FOURNISSEUR": "aucun"}))
        with self.assertRaises(ValueError):
            rec.depuis_env({"MERLIN_VISION_FOURNISSEUR": "inconnu"})


class Rattrapage(Base):
    """Règle tranchée par Fable (carte t_09b2930e), qui remplace la règle provisoire du lot (correctifs v6, carte
    t_80e4c39d) : ces tests en suivent les chiffres. Profil « garder » : objectif de base 2 530 = dépense, plancher
    max(1 500, 2 530 − 1 000) = 1 530 ; 300 kcal de moins par jour au plus."""
    reglage = GARDER

    def exces_hier(self, grammes=1500):
        hier = auj() - timedelta(days=1)
        self.note(hier, "soir", (SAUMON, grammes))  # 205 kcal pour 100 g : 3 075 kcal pour 1 500 g
        return hier

    def cible(self, jour):
        return self.json("GET", f"/api/jour?date={jour.isoformat()}")[1]

    def test_1_une_proposition_pour_hier(self):
        self.assertEqual(self.json("GET", "/api/rattrapage")[1]["proposition"], None)
        hier = self.exces_hier()
        code, r = self.json("GET", "/api/rattrapage")
        self.assertEqual(code, 200)
        p = r["proposition"]
        self.assertEqual((p["type"], p["jour_exces"], p["exces_kcal"]), ("plan", hier.isoformat(), 545))
        self.assertEqual([j["date"] for j in p["jours"]], [auj().isoformat(), (auj() + timedelta(days=1)).isoformat()])
        self.assertEqual([j["reduction"] for j in p["jours"]], [273, 272])  # parts égales, le reste au 1er jour
        self.assertEqual((p["rattrape"], p["abandonne"], p["plancher"]), (545, 0, 1530))

    def test_2_accepter_ajuste_les_objectifs(self):
        hier = self.exces_hier()
        code, r = self.json("POST", "/api/rattrapage", {"jour_exces": hier.isoformat(), "decision": "accepte"})
        self.assertEqual(code, 200, r)
        j = self.cible(auj())
        self.assertEqual((j["cible_kcal"], j["cible_base_kcal"], j["ajustement_kcal"]), (2257, 2530, -273))
        self.assertEqual([x["jour_exces"] for x in j["rattrapages"]], [hier.isoformat()])
        self.assertEqual(self.cible(auj() + timedelta(days=1))["ajustement_kcal"], -272)
        self.assertEqual(self.cible(auj() + timedelta(days=2))["ajustement_kcal"], 0)
        self.assertEqual(self.cible(hier)["ajustement_kcal"], 0)  # l'excès se compte contre l'objectif de base
        self.assertIsNone(self.json("GET", "/api/rattrapage")[1]["proposition"])  # une fois
        actifs = self.json("GET", "/api/rattrapage")[1]["actifs"]
        self.assertEqual([a["jour_exces"] for a in actifs], [hier.isoformat()])
        # la même cible partout : semaine, journal (service), export
        lundi = auj() - timedelta(days=auj().weekday())
        jours = {x["date"]: x for x in self.json("GET", f"/api/semaine?lundi={lundi.isoformat()}")[1]["jours"]}
        self.assertEqual(jours[auj().isoformat()]["cible_kcal"], 2257)
        jours = {x["date"]: x for x in self.json("GET", f"/api/journal?du={auj().isoformat()}&au={auj().isoformat()}")[1]["jours"]}
        self.assertEqual(jours[auj().isoformat()]["cible_kcal"], 2257)

    def test_3_le_plan_suit_le_jour_en_exces(self):
        hier = self.exces_hier()
        self.json("POST", "/api/rattrapage", {"jour_exces": hier.isoformat(), "decision": "accepte"})
        ligne = self.lignes(hier)[0]
        self.json("PATCH", f"/api/journal/{ligne['id']}", {"quantite": 1400})  # 2 870 kcal : 340 au-dessus
        self.assertEqual(self.cible(auj())["ajustement_kcal"], -170)
        self.json("PATCH", f"/api/journal/{ligne['id']}", {"quantite": 1200})  # 2 460 : plus d'excès
        self.assertEqual(self.cible(auj())["ajustement_kcal"], 0)

    def test_4_annuler_ou_defaire(self):
        hier = self.exces_hier()
        self.json("POST", "/api/rattrapage", {"jour_exces": hier.isoformat(), "decision": "accepte"})
        code, r = self.json("POST", "/api/rattrapage/annuler", {"jour_exces": hier.isoformat()})
        self.assertEqual(code, 200, r)
        self.assertEqual(r["jour"]["ajustement_kcal"], 0)
        self.assertEqual(self.cible(auj())["cible_kcal"], 2530)  # aujourd'hui revient à la normale
        self.assertIsNone(self.json("GET", "/api/rattrapage")[1]["proposition"])  # annulé : pas reproposé
        self.json("DELETE", "/api/rattrapage")  # route inconnue : sans effet
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("DELETE FROM rattrapage WHERE 1 = 1")
        self.json("POST", "/api/rattrapage", {"jour_exces": hier.isoformat(), "decision": "accepte"})
        code, r = self.json("POST", "/api/rattrapage/annuler", {"jour_exces": hier.isoformat(), "defaire": True})
        self.assertEqual(code, 200)
        self.assertEqual(self.cible(auj())["ajustement_kcal"], 0)
        self.assertEqual(self.json("GET", "/api/rattrapage")[1]["proposition"]["jour_exces"], hier.isoformat())  # comme avant

    def test_5_refuser_ne_change_rien(self):
        hier = self.exces_hier()
        code, r = self.json("POST", "/api/rattrapage", {"jour_exces": hier.isoformat(), "decision": "refuse"})
        self.assertEqual(code, 200)
        self.assertEqual(self.cible(auj())["ajustement_kcal"], 0)
        self.assertIsNone(self.json("GET", "/api/rattrapage")[1]["proposition"])

    def test_6_perdre_le_plancher_n_est_plus_le_metabolisme(self):
        """Règle provisoire : objectif 1 812 sous le métabolisme de 1 840, rien ne se rattrapait. Règle de Fable :
        plancher 1 530, 282 kcal de moins par jour."""
        self.profil(PERDRE)
        hier = self.exces_hier()  # 3 075 pour 1 812 : 1 263 au-dessus
        p = self.json("GET", "/api/rattrapage")[1]["proposition"]
        self.assertEqual([j["reduction"] for j in p["jours"]], [282] * 4)
        self.assertEqual((p["rattrape"], p["abandonne"]), (1128, 135))
        self.assertEqual(self.json("POST", "/api/rattrapage", {"jour_exces": hier.isoformat(), "decision": "accepte"})[0], 200)

    def test_7_quels_jours(self):
        self.note(auj() - timedelta(days=4), "soir", (SAUMON, 1500))  # J+4 : trop ancien
        self.note(auj() - timedelta(days=1), "soir", (SAUMON, 1250))  # 2 562 kcal : sous le seuil de 300
        self.note(auj(), "soir", (SAUMON, 1500))  # aujourd'hui n'est pas passé
        self.assertIsNone(self.json("GET", "/api/rattrapage")[1]["proposition"])
        avant_hier = auj() - timedelta(days=2)
        self.note(avant_hier, "soir", (SAUMON, 1500))
        self.assertEqual(self.json("GET", "/api/rattrapage")[1]["proposition"]["jour_exces"], avant_hier.isoformat())

    def test_8_decisions_refusees(self):
        hier = self.exces_hier()
        for corps, attendu in (({"jour_exces": hier.isoformat(), "decision": "bof"}, 400),
                               ({"jour_exces": "hier", "decision": "accepte"}, 400),
                               ({"jour_exces": (auj() - timedelta(days=5)).isoformat(), "decision": "accepte"}, 409),
                               ({"jour_exces": hier.isoformat()}, 400)):
            with self.subTest(corps=corps):
                self.assertEqual(self.json("POST", "/api/rattrapage", corps)[0], attendu)
        self.assertEqual(self.json("POST", "/api/rattrapage/annuler", {"jour_exces": hier.isoformat()})[0], 404)


class Schema(Base):
    def test_1_version_7(self):
        cx = sqlite3.connect(Path(self.tmp.name) / "merlin.db")
        self.assertEqual(cx.execute("PRAGMA user_version").fetchone()[0], 8)  # 8 : lot web v7
        tables = {r[0] for r in cx.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertTrue({"journal_corbeille", "rattrapage"} <= tables)
        cx.close()

    def test_2_une_base_v5_s_ouvre_sans_perte(self):
        with tempfile.TemporaryDirectory() as t:
            chemin = Path(t) / "v5.db"
            db = Donnees(chemin)
            db.ajouter(1, self.cat.aliment(SKYR), 100, "midi", auj())
            db.fermer()
            cx = sqlite3.connect(chemin)
            cx.execute("DROP TABLE journal_corbeille")
            cx.execute("DROP TABLE rattrapage")
            cx.execute("PRAGMA user_version = 6")
            cx.commit()
            cx.close()
            db = Donnees(chemin)
            self.assertEqual(len(db.journal_periode(1, None, None)), 1)
            db.fermer()
            cx = sqlite3.connect(chemin)
            self.assertEqual(cx.execute("PRAGMA user_version").fetchone()[0], 8)  # 8 : lot web v7, migré aussi
            cx.close()


if __name__ == "__main__":
    unittest.main()
