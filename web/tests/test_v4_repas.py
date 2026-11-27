"""Lot web v4, partie A (demande de Meddy du 27/11) : dupliquer un repas plutôt que tout ressaisir.

« Copier le repas du midi, copier un repas récent, ou directement suggérer les repas les plus fréquemment
utilisés […] Quand on fait du meal prep, on mange souvent le même repas plusieurs fois dans la semaine. »

- A1 : sur un repas vide, « Reprendre le <même repas> d'hier », « Repas récents » (5 derniers repas distincts,
  contenu résumé, total kcal), « Tes habituels » (même ensemble d'aliments au moins deux fois sur 30 jours,
  quantités moyennes) ; un même ensemble n'est montré qu'une fois (hier, puis récents, puis habituels), un récent
  qui est aussi un habituel porte son nombre de fois.
- A2 : copier un repas vers un autre repas, demain, ou plusieurs jours d'un coup (jusqu'à la fin de la semaine
  prochaine, 13 jours devant).
- A3 : après le premier aliment d'un repas, « Comme d'habitude ? » propose le reste d'un habituel qui le contient.
- A4 : une copie recopie les valeurs enregistrées dans le journal (jamais celles du catalogue du jour), quantité par
  quantité ; une clé de lot rend un réessai sans doublon ; « Annuler » retire les lignes de la copie.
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

from merlin_web import calcul, repas, serveur
from merlin_web.donnees import Donnees, EntreeInvalide
from merlin_web.recherche import Catalogue

from .fabrique import construire

AUJ = date(2026, 11, 27)  # un vendredi
SAUMON, RIZ, SKYR, LAITUE, LAIT = "ciqual:26037", "ciqual:9125", "ciqual:19024", "ciqual:20031", "ciqual:19024b"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.cat = Catalogue(construire(d))
        self.db = Donnees(d / "merlin.db")
        r = calcul.valider_reglage(dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger",
                                        objectif="perdre", poids_vise_kg=77))
        self.db.ecrire_profil(1, r, calcul.calculer(r, AUJ), jour=AUJ)

    def tearDown(self):
        self.cat.fermer()
        self.db.fermer()
        self.tmp.cleanup()

    def note(self, jour, nom_repas, *aliments, uid=1):
        """aliments : (clé, grammes) ; rend les lignes notées."""
        return [self.db.ajouter(uid, self.cat.aliment(c), q, nom_repas, jour) for c, q in aliments]

    def sugg(self, jour=AUJ, nom_repas="midi"):
        return self.db.suggestions_repas(1, jour, nom_repas, AUJ)


class Resume(unittest.TestCase):
    def test_resume_noms_courts(self):
        lignes = [{"nom": "Saumon, cuit au four"}, {"nom": "Riz basmati, cuit, sans sel ajouté"}]
        self.assertEqual(repas.resume(lignes), "Saumon, Riz basmati")
        quatre = lignes + [{"nom": "Laitue, crue"}, {"nom": "Skyr, nature"}]
        self.assertEqual(repas.resume(quatre), "Saumon, Riz basmati, Laitue + 1")

    def test_rang_des_repas_dans_la_journee(self):
        self.assertEqual(sorted(repas.RANG_REPAS, key=repas.RANG_REPAS.get), ["matin", "midi", "collation", "soir"])


class Hier(Base):
    def test_1_reprendre_le_midi_d_hier(self):
        self.note(AUJ - timedelta(days=1), "midi", (SAUMON, 150), (RIZ, 200))
        h = self.sugg()["hier"]
        self.assertEqual(h["type"], "hier")
        self.assertEqual((h["jour"], h["repas"]), ((AUJ - timedelta(days=1)).isoformat(), "midi"))
        self.assertEqual([(x["cle"], x["quantite"]) for x in h["lignes"]], [(SAUMON, 150), (RIZ, 200)])
        self.assertAlmostEqual(h["energie_kcal"], 1.5 * 205 + 2 * 130.4)
        self.assertEqual(h["resume"], "Saumon, Riz basmati")
        self.assertTrue(all(isinstance(x["source_id"], int) for x in h["lignes"]))

    def test_2_rien_hier_au_meme_repas(self):
        self.note(AUJ - timedelta(days=1), "soir", (SAUMON, 150))
        self.assertIsNone(self.sugg()["hier"])

    def test_3_hier_par_rapport_au_jour_affiche(self):
        self.note(AUJ - timedelta(days=3), "matin", (SKYR, 150))
        h = self.sugg(AUJ - timedelta(days=2), "matin")["hier"]
        self.assertEqual(h["jour"], (AUJ - timedelta(days=3)).isoformat())


class Recents(Base):
    def test_1_cinq_derniers_repas_distincts(self):
        j = lambda n: AUJ - timedelta(days=n)  # noqa: E731
        self.note(j(1), "soir", (SAUMON, 150), (RIZ, 200))      # A, le plus récent
        self.note(j(1), "matin", (SKYR, 150))                   # B
        self.note(j(2), "soir", (RIZ, 200), (SAUMON, 140))      # A encore : pas deux fois
        self.note(j(2), "midi", (LAITUE, 80), (SAUMON, 120))    # C
        self.note(j(3), "collation", (LAIT, 250))               # D
        self.note(j(4), "midi", (SKYR, 100), (LAIT, 100))       # E
        self.note(j(5), "midi", (LAITUE, 50))                   # F
        self.note(j(6), "midi", (RIZ, 100))                     # G : sixième ensemble, trop loin
        r = self.sugg(AUJ, "midi")["recents"]  # rien hier au midi : pas de tête « hier »
        self.assertEqual(len(r), 5)
        self.assertEqual([(x["jour"], x["repas"]) for x in r],
                         [(j(1).isoformat(), "soir"), (j(1).isoformat(), "matin"), (j(2).isoformat(), "midi"),
                          (j(3).isoformat(), "collation"), (j(4).isoformat(), "midi")])
        self.assertTrue(all(x["type"] == "recent" for x in r))
        self.assertEqual(r[0]["resume"], "Saumon, Riz basmati")
        self.assertAlmostEqual(r[3]["energie_kcal"], 2.5 * 46)

    def test_2_ni_le_repas_vise_ni_le_futur_ni_hier_en_double(self):
        self.note(AUJ, "midi", (SKYR, 100))  # le repas visé lui-même
        self.note(AUJ + timedelta(days=2), "midi", (LAIT, 200))  # meal prep à venir : pas encore mangé
        self.note(AUJ - timedelta(days=1), "midi", (SAUMON, 150), (RIZ, 200))  # hier : déjà proposé en tête
        self.note(AUJ - timedelta(days=3), "soir", (RIZ, 210), (SAUMON, 150))  # même ensemble qu'hier
        self.note(AUJ - timedelta(days=4), "soir", (LAITUE, 60))
        s = self.sugg(AUJ, "midi")
        self.assertIsNotNone(s["hier"])
        self.assertEqual([(x["jour"], x["repas"]) for x in s["recents"]],
                         [((AUJ - timedelta(days=4)).isoformat(), "soir")])

    def test_3_ordre_des_repas_dans_un_meme_jour(self):
        j1 = AUJ - timedelta(days=1)
        self.note(j1, "matin", (SKYR, 100))
        self.note(j1, "soir", (SAUMON, 100))
        self.note(j1, "collation", (LAIT, 100))
        self.note(j1, "midi", (RIZ, 100))
        r = self.sugg(AUJ, "matin")["recents"]
        # hier matin est la tête (« Reprendre le matin d'hier »), puis la journée d'hier du soir au midi
        self.assertEqual([x["repas"] for x in r], ["soir", "collation", "midi"])


class Habituels(Base):
    def test_1_meme_ensemble_deux_fois_sur_30_jours_quantites_moyennes(self):
        j = lambda n: AUJ - timedelta(days=n)  # noqa: E731
        # A : saumon + riz, 3 fois entre 10 et 20 jours, assez loin pour ne pas être parmi les 5 récents
        self.note(j(20), "midi", (SAUMON, 150), (RIZ, 200))
        self.note(j(15), "soir", (RIZ, 180), (SAUMON, 170))
        self.note(j(10), "midi", (SAUMON, 160), (RIZ, 190))
        # cinq repas distincts plus récents
        for n, cle in ((1, SKYR), (2, LAIT), (3, LAITUE), (4, "ciqual:26036"), (5, "off:3017620422003")):
            self.note(j(n), "matin", (cle, 50))
        # hors fenêtre (31 jours) et repas d'un seul aliment : jamais habituels
        self.note(j(31), "midi", (LAITUE, 50), (LAIT, 50))
        self.note(j(32), "midi", (LAITUE, 50), (LAIT, 50))
        self.note(j(25), "collation", (SKYR, 100))
        self.note(j(26), "collation", (SKYR, 100))
        s = self.sugg(AUJ, "midi")
        self.assertEqual(len(s["habituels"]), 1)
        h = s["habituels"][0]
        self.assertEqual(h["type"], "habituel")
        self.assertEqual(h["fois"], 3)
        q = {x["cle"]: x["quantite"] for x in h["lignes"]}
        self.assertAlmostEqual(q[SAUMON], 160)
        self.assertAlmostEqual(q[RIZ], 190)
        self.assertAlmostEqual(h["energie_kcal"], 1.6 * 205 + 1.9 * 130.4)
        self.assertEqual(h["jour"], j(10).isoformat())  # la dernière fois

    def test_2_un_recent_qui_est_habituel_porte_ses_fois_et_n_est_pas_repete(self):
        j = lambda n: AUJ - timedelta(days=n)  # noqa: E731
        self.note(j(2), "midi", (SAUMON, 150), (RIZ, 200))
        self.note(j(4), "midi", (SAUMON, 150), (RIZ, 200))
        self.note(j(6), "soir", (SKYR, 100), (LAIT, 200))
        self.note(j(8), "soir", (LAIT, 200), (SKYR, 100))
        self.note(j(9), "soir", (LAIT, 200), (SKYR, 120))
        s = self.sugg(AUJ, "soir")
        self.assertEqual(s["habituels"], [])
        fois = {x["resume"]: x.get("fois") for x in s["recents"]}
        self.assertEqual(fois, {"Saumon, Riz basmati": 2, "Skyr, Lait demi-écrémé": 3})

    def test_3_classement_par_nombre_de_fois_puis_repas_vise(self):
        j = lambda n: AUJ - timedelta(days=n)  # noqa: E731
        for n in (20, 21):  # B au soir, deux fois
            self.note(j(n), "soir", (LAITUE, 50), (SAUMON, 100))
        for n in (22, 23):  # C au midi, deux fois
            self.note(j(n), "midi", (LAIT, 50), (RIZ, 100))
        for n in (24, 25, 26):  # D, trois fois
            self.note(j(n), "matin", (SKYR, 100), (LAIT, 100))
        for n in range(1, 6):
            self.note(j(n), "collation", (["ciqual:26036", "off:3017620422003", LAITUE, LAIT, RIZ][n - 1], 10 * n))
        h = self.sugg(AUJ, "soir")["habituels"]
        self.assertEqual([x["fois"] for x in h], [3, 2, 2])
        self.assertEqual(h[1]["repas"], "soir")  # à égalité, celui du repas visé d'abord


class CommeDHabitude(Base):
    def test_1_le_reste_de_l_habituel(self):
        j = lambda n: AUJ - timedelta(days=n)  # noqa: E731
        self.note(j(3), "soir", (SAUMON, 150), (RIZ, 200), (LAITUE, 40))
        self.note(j(5), "soir", (SAUMON, 130), (RIZ, 220), (LAITUE, 60))
        self.note(AUJ, "soir", (SAUMON, 140))
        c = self.db.comme_habitude(1, AUJ, "soir", AUJ)
        self.assertIsNotNone(c)
        self.assertEqual(c["fois"], 2)
        self.assertEqual({x["cle"]: x["quantite"] for x in c["lignes"]}, {RIZ: 210, LAITUE: 50})
        self.assertAlmostEqual(c["energie_kcal"], 2.1 * 130.4 + 0.5 * 15)
        self.assertEqual(c["resume"], "Riz basmati, Laitue")

    def test_2_rien_sans_habituel_ni_apres_le_premier_aliment(self):
        self.note(AUJ - timedelta(days=2), "soir", (SAUMON, 150), (RIZ, 200))  # une seule fois
        self.note(AUJ, "soir", (SAUMON, 140))
        self.assertIsNone(self.db.comme_habitude(1, AUJ, "soir", AUJ))
        self.note(AUJ - timedelta(days=4), "soir", (SAUMON, 150), (RIZ, 200))
        self.assertIsNotNone(self.db.comme_habitude(1, AUJ, "soir", AUJ))
        self.note(AUJ, "soir", (SKYR, 100))  # deuxième aliment : plus de suggestion
        self.assertIsNone(self.db.comme_habitude(1, AUJ, "soir", AUJ))


class Copier(Base):
    def test_1_valeurs_enregistrees_quantites_par_ligne(self):
        a = dict(self.cat.aliment(SAUMON), energie_kcal=999.0, proteines_g=11.0)  # valeurs d'une ancienne version
        src = self.db.ajouter(1, a, 150, "midi", AUJ)
        riz = self.db.ajouter(1, self.cat.aliment(RIZ), 200, "midi", AUJ)
        vers = [(AUJ + timedelta(days=k), "midi") for k in range(3, 8)]  # lundi à vendredi prochains
        lignes, nouvelles = self.db.copier(1, [{"id": src["id"], "quantite": 180}, {"id": riz["id"], "quantite": 200}],
                                           vers, lot="lot-essai-0001")
        self.assertTrue(nouvelles)
        self.assertEqual(len(lignes), 10)
        saumons = [x for x in lignes if x["cle"] == SAUMON]
        self.assertEqual({x["jour"] for x in saumons}, {d.isoformat() for d, _ in vers})
        for x in saumons:
            self.assertEqual(x["energie_kcal_100g"], 999.0)  # pas les 205 du catalogue
            self.assertEqual(x["proteines_g_100g"], 11.0)
            self.assertEqual(x["quantite"], 180)
            self.assertAlmostEqual(x["energie_kcal"], 1.8 * 999)
            self.assertEqual(x["origine"], "copie")
            self.assertEqual(x["copie_de"], src["id"])
        self.assertEqual(len(self.db.journal_periode(1, AUJ, AUJ)), 2)  # la source ne bouge pas

    def test_2_reessai_du_meme_lot_sans_doublon(self):
        src = self.note(AUJ, "midi", (SAUMON, 150))[0]
        vers = [(AUJ + timedelta(days=1), "midi")]
        a, n1 = self.db.copier(1, [{"id": src["id"], "quantite": 150}], vers, lot="lot-essai-0002")
        b, n2 = self.db.copier(1, [{"id": src["id"], "quantite": 150}], vers, lot="lot-essai-0002")
        self.assertEqual((n1, n2), (True, False))
        self.assertEqual([x["id"] for x in a], [x["id"] for x in b])
        self.assertEqual(len(self.db.journal_periode(1, AUJ + timedelta(days=1), None)), 1)

    def test_3_refus(self):
        src = self.note(AUJ, "midi", (SAUMON, 150))[0]
        autre = self.note(AUJ, "midi", (RIZ, 100), uid=2)[0]
        vers = [(AUJ, "soir")]
        cas = {
            "ligne d'un autre utilisateur": ([{"id": autre["id"], "quantite": 100}], vers),
            "ligne inconnue": ([{"id": 99999, "quantite": 100}], vers),
            "quantité nulle": ([{"id": src["id"], "quantite": 0}], vers),
            "quantité énorme": ([{"id": src["id"], "quantite": 5001}], vers),
            "quantité texte": ([{"id": src["id"], "quantite": "100"}], vers),
            "aucune ligne": ([], vers),
            "aucune destination": ([{"id": src["id"], "quantite": 100}], []),
            "repas inconnu": ([{"id": src["id"], "quantite": 100}], [(AUJ, "brunch")]),
            "trop de destinations": ([{"id": src["id"], "quantite": 100}],
                                     [(AUJ + timedelta(days=k), r) for k in range(5) for r in repas.RANG_REPAS]),
            "sur elle-même": ([{"id": src["id"], "quantite": 100}], [(AUJ, "midi")]),
        }
        for nom, (lignes, dest) in cas.items():
            with self.subTest(nom):
                with self.assertRaises(EntreeInvalide):
                    self.db.copier(1, lignes, dest)
        self.assertEqual(len(self.db.journal_periode(1, None, None)), 1)

    def test_4_annuler_retire_les_lignes_de_la_copie_seulement(self):
        src = self.note(AUJ, "midi", (SAUMON, 150))[0]
        lignes, _ = self.db.copier(1, [{"id": src["id"], "quantite": 150}], [(AUJ, "soir"), (AUJ, "collation")])
        autre = self.note(AUJ, "midi", (RIZ, 100), uid=2)[0]
        n = self.db.retirer_lignes(1, [x["id"] for x in lignes] + [autre["id"]])
        self.assertEqual(n, 2)  # la ligne d'un autre utilisateur reste
        self.assertEqual(len(self.db.journal_periode(1, None, None)), 1)
        self.assertEqual(len(self.db.journal_periode(2, None, None)), 1)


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

    def setUp(self):
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("DELETE FROM journal WHERE 1 = 1")
        r = calcul.valider_reglage(dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger",
                                        objectif="perdre", poids_vise_kg=77))
        self.auj = datetime.now(ZoneInfo("Europe/Paris")).date()
        self.db.ecrire_profil(1, r, calcul.calculer(r, self.auj), jour=self.auj)

    def json(self, methode, chemin, corps=None):
        data = None if corps is None else json.dumps(corps).encode()
        h = {"Content-Type": "application/json"} if corps is not None else {}
        req = urllib.request.Request(self.base + chemin, data=data, method=methode, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def test_1_suggestions(self):
        hier = self.auj - timedelta(days=1)
        self.db.ajouter(1, self.cat.aliment(SAUMON), 150, "midi", hier)
        code, r = self.json("GET", f"/api/repas/suggestions?jour={self.auj.isoformat()}&repas=midi")
        self.assertEqual(code, 200)
        self.assertEqual(r["hier"]["lignes"][0]["cle"], SAUMON)
        # « vide » : l'appli ne montre les raccourcis que sur un repas encore vide (champ ajouté au code de l'appli)
        self.assertEqual(set(r), {"hier", "recents", "habituels", "vide"})
        self.assertIs(r["vide"], True)
        self.db.ajouter(1, self.cat.aliment(RIZ), 100, "midi", self.auj)
        self.assertIs(self.json("GET", f"/api/repas/suggestions?jour={self.auj.isoformat()}&repas=midi")[1]["vide"], False)
        self.assertEqual(self.json("GET", "/api/repas/suggestions?jour=2026-11-27&repas=brunch")[0], 400)

    def test_2_copier_puis_annuler(self):
        src = self.db.ajouter(1, self.cat.aliment(SAUMON), 150, "midi", self.auj)
        corps = {"lignes": [{"id": src["id"], "quantite": 120}], "lot": "lot-api-00000001",
                 "vers": [{"jour": (self.auj + timedelta(days=k)).isoformat(), "repas": "midi"} for k in range(1, 6)]}
        code, r = self.json("POST", "/api/repas/copier", corps)
        self.assertEqual(code, 201)
        self.assertEqual(len(r["lignes"]), 5)
        code, r2 = self.json("POST", "/api/repas/copier", corps)  # réponse perdue, réessai
        self.assertEqual((code, [x["id"] for x in r2["lignes"]]), (200, [x["id"] for x in r["lignes"]]))
        code, r3 = self.json("POST", "/api/journal/retirer", {"ids": [x["id"] for x in r["lignes"]]})
        self.assertEqual((code, r3["retirees"]), (200, 5))
        self.assertEqual(len(self.db.journal_periode(1, None, None)), 1)

    def test_3_copie_vers_aujourd_hui_rend_le_jour_et_les_moments(self):
        src = self.db.ajouter(1, self.cat.aliment(SAUMON), 150, "midi", self.auj - timedelta(days=1))
        code, r = self.json("POST", "/api/repas/copier", {"lignes": [{"id": src["id"], "quantite": 150}],
                                                          "vers": [{"jour": self.auj.isoformat(), "repas": "midi"}]})
        self.assertEqual(code, 201)
        self.assertEqual(r["jour"]["date"], self.auj.isoformat())
        self.assertEqual([m["type"] for m in r["moments"]], ["premier"])  # premier aliment de la journée

    def test_4_jusqu_a_la_fin_de_la_semaine_prochaine(self):
        src = self.db.ajouter(1, self.cat.aliment(SAUMON), 150, "midi", self.auj)
        base = {"lignes": [{"id": src["id"], "quantite": 150}]}
        ok = self.json("POST", "/api/repas/copier", dict(base, vers=[{"jour": (self.auj + timedelta(days=13)).isoformat(),
                                                                      "repas": "midi"}]))
        self.assertEqual(ok[0], 201)
        trop = self.json("POST", "/api/repas/copier", dict(base, vers=[{"jour": (self.auj + timedelta(days=14)).isoformat(),
                                                                        "repas": "midi"}]))
        self.assertEqual(trop[0], 400)
        for mauvais in ({"lignes": "x", "vers": []}, {"lignes": [{"id": "1", "quantite": 1}], "vers": [{}]},
                        dict(base, lot="trop court"), dict(base, vers=[{"jour": "27/11/2026", "repas": "midi"}])):
            with self.subTest(mauvais=mauvais):
                self.assertEqual(self.json("POST", "/api/repas/copier", mauvais)[0], 400)
        self.assertEqual(self.json("POST", "/api/journal/retirer", {"ids": "1"})[0], 400)

    def test_5_ajout_du_premier_aliment_propose_comme_d_habitude(self):
        for n in (2, 3):
            j = self.auj - timedelta(days=n)
            self.db.ajouter(1, self.cat.aliment(SKYR), 150, "matin", j)
            self.db.ajouter(1, self.cat.aliment(LAIT), 200, "matin", j)
        code, r = self.json("POST", "/api/journal", {"cle": SKYR, "quantite": 150, "repas": "matin",
                                                     "jour": self.auj.isoformat()})
        self.assertEqual(code, 201)
        self.assertEqual([x["cle"] for x in r["habitude"]["lignes"]], [LAIT])
        code, r = self.json("POST", "/api/journal", {"cle": LAITUE, "quantite": 50, "repas": "matin",
                                                     "jour": self.auj.isoformat()})
        self.assertIsNone(r["habitude"])  # deuxième aliment : plus rien


if __name__ == "__main__":
    unittest.main()
