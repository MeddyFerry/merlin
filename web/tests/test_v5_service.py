"""Lot web v5 (demandes de Meddy, Telegram du 27/11), côté serveur.

« J'aimerais bien pouvoir retourner sur les jours précédents pour voir ce que j'ai mangé […] et surtout pouvoir
ajouter des repas pour le lundi, le mardi… anticiper sur la semaine, voir les repas qui se sont succédés la semaine
d'avant et voir les repas qui peuvent arriver la semaine d'après. »

- Planifier : un aliment ou une copie vers un jour à venir (13 jours devant au plus, comme les copies du lot v4) est
  « prévu » (`journal.prevu`) ; il ne compte pas dans ce qui est déjà passé (série, récents, habituels, moments) ;
  le jour venu, il devient le journal du jour, avec une confirmation douce (« Tu as bien mangé ça ? ») :
  `POST /api/journal/confirmer`, quantité modifiable (`PATCH /api/journal/<id>`).
- Une fonction de service unique, `service.journal(donnees, uid, du, au)`, rend toutes les données d'une période
  (repas, macros, poids, énergie, pas, colonne « prévu ») ; l'API (`GET /api/journal`, `GET /api/semaine?lundi=`)
  et l'export (CSV, Excel) passent par elle ; le serveur MCP (lot 4) l'appellera aussi.
- Q2 (décision Jarvis, meilleure expérience) : cibles de lipides et de glucides réglables (g ou %), par défaut
  lipides 1 g/kg de poids visé et glucides pour le reste ; la protéine reste prioritaire.

  cd web && python3 -m unittest tests.test_v5_service -v
"""
import io
import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from merlin_web import calcul, serveur
from merlin_web.donnees import Donnees, EntreeInvalide
from merlin_web.recherche import Catalogue

from .fabrique import construire

PARIS = ZoneInfo("Europe/Paris")
SAUMON, RIZ, SKYR, LAITUE = "ciqual:26037", "ciqual:9125", "ciqual:19024", "ciqual:20031"
REGLAGE = dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger", objectif="perdre", poids_vise_kg=77)
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}


def auj():
    return datetime.now(PARIS).date()


def cellules(xml: bytes) -> list[list]:
    """Valeurs d'une feuille, rang par rang (texte en ligne ou valeur)."""
    racine = ET.fromstring(xml)
    rangs = []
    for row in racine.find("m:sheetData", NS):
        rang = []
        for c in row:
            t = c.find("m:is/m:t", NS)
            v = c.find("m:v", NS)
            rang.append(t.text if t is not None else (v.text if v is not None else None))
        rangs.append(rang)
    return rangs


class Base(unittest.TestCase):
    """Base jetable, profil fait (cible 1 812,25 kcal, protéines 138,6 g), serveur sur un port libre."""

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
            for t in ("journal", "pesee", "profil", "brouillon", "sante_jour"):
                cx.execute(f"DELETE FROM {t} WHERE 1 = 1")
        r = calcul.valider_reglage(REGLAGE)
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

    def note(self, jour, nom_repas, *aliments, prevu=False, cree_le=None):
        return [self.db.ajouter(1, self.cat.aliment(c), q, nom_repas, jour, prevu=prevu, cree_le=cree_le)
                for c, q in aliments]

    def ajoute(self, jour, cle=SKYR, quantite=100, nom_repas="midi"):
        return self.json("POST", "/api/journal", dict(cle=cle, quantite=quantite, repas=nom_repas, jour=jour.isoformat()))


class Planifier(Base):
    def test_1_un_aliment_pour_un_jour_a_venir_est_prevu(self):
        jeudi = auj() + timedelta(days=3)
        code, r = self.ajoute(jeudi)
        self.assertEqual(code, 201, r)
        self.assertTrue(r["ligne"]["prevu"])
        self.assertEqual(r["moments"], [])  # rien à fêter pour un jour qui n'est pas arrivé
        self.assertTrue(r["jour"]["futur"])
        self.assertEqual(r["jour"]["point"], "prevu")
        code, r = self.ajoute(auj())
        self.assertFalse(r["ligne"]["prevu"])  # aujourd'hui : le journal, pas une prévision
        code, r = self.ajoute(auj() - timedelta(days=5))
        self.assertEqual(code, 201)
        self.assertFalse(r["ligne"]["prevu"])  # un jour passé se complète (consultation et modification)

    def test_2_horizon_de_13_jours_comme_les_copies(self):
        code, r = self.ajoute(auj() + timedelta(days=13))
        self.assertEqual(code, 201, r)
        code, r = self.ajoute(auj() + timedelta(days=14))
        self.assertEqual(code, 400)
        self.assertIn("13 jours", r["erreur"])
        self.assertEqual(self.ajoute(date(2099, 1, 1))[0], 400)

    def test_3_reessai_d_un_ajout_deplace_vers_aujourd_hui(self):
        """Même clé d'ajout, jour changé entre deux envois : la ligne suit, et son statut « prévu » aussi."""
        corps = dict(cle=SKYR, quantite=100, repas="midi", jour=(auj() + timedelta(days=2)).isoformat(),
                     id_client="cle-v5-0001")
        code, r = self.json("POST", "/api/journal", corps)
        self.assertTrue(r["ligne"]["prevu"])
        code, r = self.json("POST", "/api/journal", dict(corps, jour=auj().isoformat()))
        self.assertEqual(code, 200)
        self.assertFalse(r["ligne"]["prevu"])

    def test_4_copie_vers_des_jours_a_venir(self):
        (l,) = self.note(auj(), "midi", (SAUMON, 150))
        vers = [{"jour": auj().isoformat(), "repas": "soir"}, {"jour": (auj() + timedelta(days=4)).isoformat(),
                                                               "repas": "midi"}]
        code, r = self.json("POST", "/api/repas/copier", {"lignes": [{"id": l["id"], "quantite": 150}], "vers": vers})
        self.assertEqual(code, 201, r)
        prevus = {(x["jour"], x["repas"]): x["prevu"] for x in r["lignes"]}
        self.assertEqual(prevus, {(auj().isoformat(), "soir"): False,
                                  ((auj() + timedelta(days=4)).isoformat(), "midi"): True})

    def test_5_le_prevu_ne_compte_pas_dans_le_passe(self):
        """Série, récents et habituels ne voient pas un repas prévu tant que son jour n'est pas venu."""
        for n in (1, 2, 3):  # meal prep : le même repas prévu trois jours
            self.note(auj() + timedelta(days=n), "midi", (SAUMON, 150), (RIZ, 200), prevu=True)
        s = self.db.suggestions_repas(1, auj(), "midi", auj())
        self.assertEqual(s["recents"], [])
        self.assertEqual(s["habituels"], [])
        self.assertEqual(self.db.serie(1, auj()), 0)
        code, r = self.json("GET", f"/api/repas/suggestions?jour={(auj() + timedelta(days=4)).isoformat()}&repas=midi")
        self.assertEqual(code, 200)
        self.assertEqual((r["recents"], r["habituels"]), ([], []))

    def test_6_schema_6_et_migration_des_copies_a_venir(self):
        """Une base du lot v4 (schéma 5) : ses copies vers les jours à venir deviennent des repas prévus."""
        with tempfile.TemporaryDirectory() as t:
            chemin = Path(t) / "v4.db"
            db = Donnees(chemin)
            db.ajouter(1, self.cat.aliment(SKYR), 100, "midi", auj() + timedelta(days=2))
            db.ajouter(1, self.cat.aliment(SKYR), 100, "midi", auj() - timedelta(days=1))
            db.fermer()
            cx = sqlite3.connect(chemin)
            cx.execute("UPDATE journal SET prevu = 0 WHERE 1 = 1")  # état d'une base v5 (colonne absente = 0)
            cx.execute("PRAGMA user_version = 5")
            cx.commit()
            cx.close()
            db = Donnees(chemin)
            prevus = {x["jour"]: x["prevu"] for x in db.journal_periode(1, None, None)}
            db.fermer()
            self.assertEqual(prevus, {(auj() + timedelta(days=2)).isoformat(): True,
                                      (auj() - timedelta(days=1)).isoformat(): False})
            cx = sqlite3.connect(chemin)
            self.assertEqual(cx.execute("PRAGMA user_version").fetchone()[0], 8)  # 7 : lot web v6, 8 : lot web v7, migrés aussi
            cx.close()


class Confirmer(Base):
    """Le jour venu, un repas prévu devient le journal du jour : « Tu as bien mangé ça ? », modifiable."""

    def test_1_a_confirmer_dans_le_jour(self):
        lignes = self.note(auj(), "midi", (SAUMON, 150), (RIZ, 200), prevu=True)
        code, j = self.json("GET", f"/api/jour?date={auj().isoformat()}")
        self.assertFalse(j["futur"])
        self.assertAlmostEqual(j["mange_kcal"], 1.5 * 205 + 2 * 130.4)  # il compte : c'est le journal du jour
        self.assertEqual(len(j["a_confirmer"]), 1)
        a = j["a_confirmer"][0]
        self.assertEqual(a["repas"], "midi")
        self.assertEqual(sorted(a["ids"]), sorted(x["id"] for x in lignes))
        self.assertEqual(a["resume"], "Saumon, Riz basmati")
        code, r = self.json("POST", "/api/journal/confirmer", {"ids": a["ids"]})
        self.assertEqual(code, 200, r)
        self.assertEqual(r["confirmees"], 2)
        self.assertEqual(r["jour"]["a_confirmer"], [])
        self.assertFalse(any(x["prevu"] for x in r["jour"]["repas"]["midi"]["lignes"]))

    def test_2_un_jour_a_venir_ne_se_confirme_pas(self):
        (l,) = self.note(auj() + timedelta(days=2), "midi", (SKYR, 100), prevu=True)
        code, r = self.json("POST", "/api/journal/confirmer", {"ids": [l["id"]]})
        self.assertEqual((code, r["confirmees"]), (200, 0))
        self.assertTrue(self.db.journal_periode(1, None, None)[0]["prevu"])
        code, j = self.json("GET", f"/api/jour?date={(auj() + timedelta(days=2)).isoformat()}")
        self.assertEqual(j["a_confirmer"], [])  # rien à confirmer avant le jour venu

    def test_3_quantite_modifiable(self):
        (l,) = self.note(auj(), "midi", (SAUMON, 150), prevu=True)
        code, r = self.json("PATCH", f"/api/journal/{l['id']}", {"quantite": 120})
        self.assertEqual(code, 200, r)
        self.assertEqual(r["ligne"]["quantite"], 120)
        self.assertAlmostEqual(r["ligne"]["energie_kcal"], 1.2 * 205)
        self.assertFalse(r["ligne"]["prevu"])  # corriger, c'est répondre : la ligne est confirmée
        self.assertAlmostEqual(r["jour"]["mange_kcal"], 1.2 * 205)
        (f,) = self.note(auj() + timedelta(days=3), "soir", (SKYR, 100), prevu=True)
        code, r = self.json("PATCH", f"/api/journal/{f['id']}", {"quantite": 150})
        self.assertTrue(r["ligne"]["prevu"])  # un jour à venir reste prévu
        for corps in ({"quantite": 0}, {"quantite": 5001}, {"quantite": "x"}, {"quantite": 10 ** 400}, {}):
            with self.subTest(corps=str(corps)[:30]):
                self.assertEqual(self.json("PATCH", f"/api/journal/{l['id']}", corps)[0], 400)
        self.assertEqual(self.json("PATCH", "/api/journal/999999", {"quantite": 10})[0], 404)

    def test_4_lignes_d_un_autre_utilisateur(self):
        a = self.db.ajouter(2, self.cat.aliment(SKYR), 100, "midi", auj(), prevu=True)
        self.assertEqual(self.db.confirmer(1, [a["id"]], auj()), 0)
        self.assertIsNone(self.db.modifier_quantite(1, a["id"], 50, auj()))
        self.assertTrue(self.db.journal_periode(2, None, None)[0]["prevu"])
        for ids in ("x", [True], [2 ** 63], list(range(601))):
            with self.subTest(ids=str(ids)[:20]), self.assertRaises(EntreeInvalide):
                self.db.confirmer(1, ids, auj())
        self.assertEqual(self.db.confirmer(1, [a["id"]], auj(), annuler=True), 0)

    def test_5_oui_s_annule(self):
        """« Annuler » juste après « Oui » (principe : annulation possible) : les lignes redeviennent prévues, et la
        carte « Tu as bien mangé ça ? » revient ; rien d'autre ne bouge (quantités, autres lignes)."""
        lignes = self.note(auj(), "midi", (SAUMON, 150), (RIZ, 200), prevu=True)
        (deja,) = self.note(auj(), "matin", (SKYR, 100))
        ids = [x["id"] for x in lignes]
        self.assertEqual(self.json("POST", "/api/journal/confirmer", {"ids": ids})[1]["confirmees"], 2)
        code, r = self.json("POST", "/api/journal/confirmer", {"ids": ids, "annuler": True})
        self.assertEqual(code, 200, r)
        self.assertEqual(r["annulees"], 2)
        self.assertEqual([a["repas"] for a in r["jour"]["a_confirmer"]], ["midi"])
        self.assertAlmostEqual(r["jour"]["mange_kcal"], 1.5 * 205 + 2 * 130.4 + deja["energie_kcal"])  # il compte
        self.assertEqual([x["prevu"] for x in self.db.journal_periode(1, auj(), auj()) if x["repas"] == "matin"], [False])
        for corps in ({"ids": ids, "annuler": "oui"}, {"ids": ids, "annuler": 1}):
            with self.subTest(corps=corps):
                self.assertEqual(self.json("POST", "/api/journal/confirmer", corps)[0], 400)
        self.assertEqual(self.db.confirmer(1, [deja["id"]], auj() - timedelta(days=1), annuler=True), 0)  # pas d'un autre jour


class Journal(Base):
    """La fonction de service unique : toutes les données d'une période, jour par jour."""

    def remplir(self):
        a = auj()
        self.note(a - timedelta(days=2), "midi", (SAUMON, 150), (RIZ, 200))
        self.note(a - timedelta(days=1), "soir", (SKYR, 100))
        self.note(a + timedelta(days=3), "midi", (SKYR, 200), prevu=True)
        self.db.ajouter_pesee(1, 85.4, a - timedelta(days=2))
        self.db.ecrire_sante(1, {a - timedelta(days=1): {"energie_active_kcal": 512.5, "energie_repos_kcal": 1780,
                                                          "pas": 8432, "poids_kg": 85.1}})

    def test_1_jour_par_jour(self):
        from merlin_web import service
        self.remplir()
        a = auj()
        r = service.journal(self.db, 1, a - timedelta(days=3), a + timedelta(days=4), aujourdhui=a)
        self.assertEqual((r["du"], r["au"], r["aujourdhui"]), ((a - timedelta(days=3)).isoformat(),
                                                               (a + timedelta(days=4)).isoformat(), a.isoformat()))
        jours = {j["date"]: j for j in r["jours"]}
        self.assertEqual(len(r["jours"]), 8)  # chaque jour de la période, même vide
        d2, d1, f3 = (jours[(a + timedelta(days=n)).isoformat()] for n in (-2, -1, 3))
        self.assertAlmostEqual(d2["energie_kcal"], 1.5 * 205 + 2 * 130.4)
        self.assertAlmostEqual(d2["proteines_g"], 1.5 * 22.5 + 2 * 2.9)
        self.assertAlmostEqual(d2["lipides_g"], 1.5 * 12.7 + 2 * 0.4)
        self.assertAlmostEqual(d2["glucides_g"], 2 * 28.0)
        self.assertEqual(d2["poids_kg"], 85.4)
        self.assertEqual([x["nom"] for x in d2["repas"]["midi"]["lignes"]], ["Saumon, cuit au four",
                                                                            "Riz basmati, cuit, sans sel ajouté"])
        self.assertEqual(d2["repas"]["midi"]["resume"], "Saumon, Riz basmati")
        self.assertEqual(d1["sante"], {"energie_active_kcal": 512.5, "energie_repos_kcal": 1780, "pas": 8432})
        self.assertEqual(d1["poids_kg"], 85.1)
        self.assertEqual(d1["pesees"][0]["origine"], "sante")
        self.assertTrue(f3["futur"] and f3["prevu"] and f3["repas"]["midi"]["prevu"])
        self.assertEqual(f3["point"], "prevu")
        self.assertEqual(jours[a.isoformat()]["point"], "vide")
        self.assertFalse(jours[a.isoformat()]["futur"])
        self.assertEqual(d1["point"], "rempli")
        for j in r["jours"]:  # cibles du profil, les mêmes chaque jour
            self.assertAlmostEqual(j["cible_kcal"], self.c["cible_kcal"])
            self.assertAlmostEqual(j["cible_lipides_g"], 77.0)

    def test_2_point_cible_atteinte(self):
        from merlin_web import service
        a = auj() - timedelta(days=1)
        self.note(a, "midi", (SAUMON, 884))  # 1 812,2 kcal : dans la cible à ± 5 %
        (j,) = service.journal(self.db, 1, a, a, aujourdhui=auj())["jours"]
        self.assertEqual(j["point"], "atteinte")

    def test_3_bornes(self):
        from merlin_web import service
        self.remplir()
        a = auj()
        r = service.journal(self.db, 1, None, None, aujourdhui=a, jours_vides=False)
        # bornes tirées des données (la pesée du réglage, il y a 40 jours, comprise) ; jours sans rien : sautés
        self.assertEqual([j["date"] for j in r["jours"]],
                         [(a + timedelta(days=n)).isoformat() for n in (-40, -2, -1, 3)])
        self.assertEqual((r["du"], r["au"]), ((a - timedelta(days=40)).isoformat(), (a + timedelta(days=3)).isoformat()))
        with self.assertRaises(ValueError):
            service.journal(self.db, 1, a, a + timedelta(days=service.JOURS_MAX), aujourdhui=a)
        with self.assertRaises(ValueError):
            service.journal(self.db, 1, a, a - timedelta(days=1), aujourdhui=a)
        vide = service.journal(self.db, 2, None, None, aujourdhui=a, jours_vides=False)
        self.assertEqual(vide["jours"], [])

    def test_4_api_journal_et_semaine_passent_par_le_service(self):
        from merlin_web import service
        self.remplir()
        a = auj()
        lundi = a - timedelta(days=a.weekday())
        vrai = service.journal
        with mock.patch.object(service, "journal", wraps=vrai) as espion:
            code, r = self.json("GET", f"/api/journal?du={(a - timedelta(days=2)).isoformat()}&au={(a + timedelta(days=3)).isoformat()}")
            self.assertEqual(code, 200, r)
            self.assertEqual(len(r["jours"]), 6)
            code, s = self.json("GET", f"/api/semaine?lundi={lundi.isoformat()}")
            self.assertEqual(code, 200, s)
            self.assertEqual([j["date"] for j in s["jours"]], [(lundi + timedelta(days=n)).isoformat() for n in range(7)])
            self.assertEqual(espion.call_count, 2)
        for q in ("", "du=2026-11-01", f"du={a.isoformat()}&au={(a + timedelta(days=500)).isoformat()}",
                  f"du={a.isoformat()}&au={(a - timedelta(days=1)).isoformat()}", "du=2026-02-30&au=2026-03-01"):
            with self.subTest(q=q):
                self.assertEqual(self.json("GET", "/api/journal?" + q)[0], 400)
        self.assertEqual(self.json("GET", f"/api/semaine?lundi={(lundi + timedelta(days=1)).isoformat()}")[0], 400)
        code, ancien = self.json("GET", f"/api/semaine?fin={a.isoformat()}")  # 7 derniers jours : inchangé
        self.assertEqual((code, len(ancien["jours"])), (200, 7))


class Export(Base):
    """L'export couvre toute la période choisie (passé et futur, colonne « Prévu ») et toutes les métriques."""

    def remplir(self):
        a = auj()
        self.note(a - timedelta(days=2), "midi", (SAUMON, 150), cree_le=f"{(a - timedelta(days=2)).isoformat()}T11:00:00+00:00")
        self.note(a + timedelta(days=3), "midi", (SKYR, 200), prevu=True,
                  cree_le=f"{a.isoformat()}T09:00:00+00:00")
        self.db.ajouter_pesee(1, 85.4, a - timedelta(days=2), cree_le=f"{(a - timedelta(days=2)).isoformat()}T06:00:00+00:00")
        self.db.ecrire_sante(1, {a - timedelta(days=1): {"energie_active_kcal": 512.5, "energie_repos_kcal": 1780,
                                                          "pas": 8432}})

    def periode(self):
        a = auj()
        return f"du={(a - timedelta(days=7)).isoformat()}&au={(a + timedelta(days=7)).isoformat()}"

    def test_1_csv_journal_avec_colonne_prevu(self):
        self.remplir()
        code, h, brut = self.appel("GET", f"/api/export?format=csv&{self.periode()}")
        self.assertEqual(code, 200)
        lignes = brut.decode("utf-8-sig").splitlines()
        self.assertEqual(lignes[0].split(";")[-1], "Prévu")
        self.assertEqual(len(lignes), 3)  # passé et futur
        self.assertTrue(lignes[1].startswith((auj() - timedelta(days=2)).strftime("%d/%m/%Y")))
        self.assertEqual(lignes[1].split(";")[-1], "")
        self.assertTrue(lignes[2].startswith((auj() + timedelta(days=3)).strftime("%d/%m/%Y")))
        self.assertEqual(lignes[2].split(";")[-1], "oui")

    def test_2_csv_des_jours(self):
        self.remplir()
        code, h, brut = self.appel("GET", f"/api/export?format=csv&quoi=jours&{self.periode()}")
        self.assertEqual(code, 200)
        self.assertIn("merlin_jours_", h["Content-Disposition"])
        rangs = [x.split(";") for x in brut.decode("utf-8-sig").splitlines()]
        entete = rangs[0]
        for col in ("Date", "Prévu", "kcal", "Protéines (g)", "Glucides (g)", "Lipides (g)", "Cible kcal", "Poids (kg)",
                    "Énergie active (kcal)", "Énergie au repos (kcal)", "Pas"):
            self.assertIn(col, entete)
        par_date = {r[0]: dict(zip(entete, r)) for r in rangs[1:]}
        a = auj()
        self.assertEqual(sorted(par_date), sorted(d.strftime("%d/%m/%Y") for d in
                                                  (a - timedelta(days=2), a - timedelta(days=1), a + timedelta(days=3))))
        hier = par_date[(a - timedelta(days=1)).strftime("%d/%m/%Y")]
        self.assertEqual((hier["Pas"], hier["Énergie active (kcal)"], hier["Énergie au repos (kcal)"]),
                         ("8432", "512,5", "1780"))
        self.assertEqual(par_date[(a - timedelta(days=2)).strftime("%d/%m/%Y")]["Poids (kg)"], "85,4")
        futur = par_date[(a + timedelta(days=3)).strftime("%d/%m/%Y")]
        self.assertEqual((futur["Prévu"], futur["kcal"]), ("oui", "122"))

    def test_3_excel_trois_feuilles(self):
        self.remplir()
        code, h, brut = self.appel("GET", f"/api/export?format=xlsx&{self.periode()}")
        self.assertEqual(code, 200)
        with zipfile.ZipFile(io.BytesIO(brut)) as z:
            self.assertIsNone(z.testzip())
            wb = ET.fromstring(z.read("xl/workbook.xml"))
            self.assertEqual([s.get("name") for s in wb.findall("m:sheets/m:sheet", NS)], ["Journal", "Pesées", "Jours"])
            journal = cellules(z.read("xl/worksheets/sheet1.xml"))
            jours = cellules(z.read("xl/worksheets/sheet3.xml"))
        self.assertEqual(journal[0][-1], "Prévu")
        self.assertEqual([r[-1] for r in journal[1:]], [None, "oui"])
        self.assertIn("Pas", jours[0])
        self.assertEqual(len(jours), 1 + 3)

    def test_4_apercu_et_export_par_le_service(self):
        from merlin_web import service
        self.remplir()
        with mock.patch.object(service, "journal", wraps=service.journal) as espion:
            code, r = self.json("GET", f"/api/export?format=apercu&{self.periode()}")
            self.assertEqual(code, 200)
            self.assertEqual(r, {"lignes": 2, "pesees": 1, "prevues": 1, "jours": 3})
            self.appel("GET", f"/api/export?format=xlsx&{self.periode()}")
            self.appel("GET", f"/api/export?format=csv&quoi=jours&{self.periode()}")
            self.assertEqual(espion.call_count, 3)
        self.assertEqual(self.json("GET", "/api/export?format=csv&quoi=autre")[0], 400)

    def test_5_json_complet_avec_les_jours(self):
        self.remplir()
        code, r = self.json("GET", "/api/export")
        self.assertEqual(code, 200)
        self.assertEqual(len(r["journal"]), 2)
        self.assertEqual([j["date"] for j in r["jours"]],  # la pesée du réglage, il y a 40 jours, comprise
                         [(auj() + timedelta(days=n)).isoformat() for n in (-40, -2, -1, 3)])


class Macros(Base):
    """Q2 : lipides 1 g/kg de poids visé par défaut, glucides pour le reste, réglables en g ou en %."""

    def test_1_par_defaut(self):
        m = calcul.macros_cibles(1812.25, 138.6, poids_vise_kg=77)
        self.assertAlmostEqual(m["lipides_g"], 77.0)
        self.assertAlmostEqual(m["glucides_g"], (1812.25 - 4 * 138.6 - 9 * 77) / 4)
        self.assertEqual((m["lipides_mode"], m["glucides_mode"]), ("auto", "auto"))
        c = calcul.calculer(calcul.valider_reglage(REGLAGE), auj())
        self.assertAlmostEqual(c["lipides_g"], 77.0)
        garder = calcul.calculer(calcul.valider_reglage(dict(REGLAGE, objectif="garder", poids_vise_kg=None)), auj())
        self.assertAlmostEqual(garder["lipides_g"], 87.0)  # garder : le poids visé est le poids

    def test_2_proteine_prioritaire(self):
        m = calcul.macros_cibles(1000, 200, poids_vise_kg=77)  # 800 kcal de protéines : 200 kcal pour le reste
        self.assertAlmostEqual(m["lipides_g"], 200 / 9)
        self.assertEqual(m["glucides_g"], 0)
        self.assertTrue(m["lipides_plafonne"])
        m = calcul.macros_cibles(700, 200, poids_vise_kg=77)
        self.assertEqual((m["lipides_g"], m["glucides_g"]), (0, 0))  # jamais négatif

    def test_3_en_grammes_ou_en_pourcentage(self):
        p = calcul.valider_macros({"lipides": {"mode": "pct", "valeur": 30}, "glucides": {"mode": "g", "valeur": 150}})
        m = calcul.macros_cibles(1812.25, 138.6, poids_vise_kg=77, preferences=p)
        self.assertAlmostEqual(m["lipides_g"], 1812.25 * 0.30 / 9)
        self.assertAlmostEqual(m["glucides_g"], 150)
        p = calcul.valider_macros({"lipides": {"mode": "g", "valeur": 60}, "glucides": {"mode": "pct", "valeur": 90}})
        m = calcul.macros_cibles(1812.25, 138.6, poids_vise_kg=77, preferences=p)
        self.assertAlmostEqual(m["glucides_g"], (1812.25 - 4 * 138.6 - 9 * 60) / 4)  # plafonné au reste
        self.assertTrue(m["glucides_plafonne"])
        for d in ({"lipides": {"mode": "kg", "valeur": 1}}, {"lipides": {"mode": "g", "valeur": 0}},
                  {"lipides": {"mode": "pct", "valeur": 101}}, {"glucides": {"mode": "g", "valeur": 10 ** 400}},
                  {"glucides": {"mode": "g", "valeur": "x"}}, {"lipides": "auto"}, []):
            with self.subTest(d=str(d)[:40]), self.assertRaises(calcul.ReglageInvalide):
                calcul.valider_macros(d)

    def test_4_api_et_jour(self):
        code, r = self.json("PUT", "/api/macros", {"lipides": {"mode": "pct", "valeur": 30},
                                                   "glucides": {"mode": "auto"}})
        self.assertEqual(code, 200, r)
        self.assertEqual(r["profil"]["macros"]["lipides"], {"mode": "pct", "valeur": 30})
        self.assertAlmostEqual(r["profil"]["cibles"]["lipides_g"], self.c["cible_kcal"] * 0.30 / 9)
        code, j = self.json("GET", f"/api/jour?date={auj().isoformat()}")
        self.assertAlmostEqual(j["cible_lipides_g"], self.c["cible_kcal"] * 0.30 / 9)
        # un réglage refait garde les cibles choisies
        self.json("PUT", "/api/profil", dict(REGLAGE, poids_kg=86))
        code, p = self.json("GET", "/api/profil")
        self.assertEqual(p["profil"]["macros"]["lipides"], {"mode": "pct", "valeur": 30})
        self.assertEqual(self.json("PUT", "/api/macros", {"lipides": {"mode": "g", "valeur": -3}})[0], 400)
        code, r = self.json("PUT", "/api/macros", {})  # tout en automatique
        self.assertAlmostEqual(r["profil"]["cibles"]["lipides_g"], 77.0)


if __name__ == "__main__":
    unittest.main()
