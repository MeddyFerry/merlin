"""Lot web v7 (Meddy, Telegram du 03/12/2026 : « un double mécanisme journalier et hebdo »), côté serveur.

1. Coefficient d'activité par jour : un changement de coefficient (réglage refait, recalage hebdomadaire accepté)
   vaut à partir de son jour ; un jour passé garde le coefficient qu'il avait, donc son objectif de base (« un jour
   passé ne change pas d'objectif après coup »). Table `activite_jour` (schéma 8). Le jour, la semaine et le journal
   (API, export, futur MCP) donnent le même objectif, le même coefficient, le même bonus et le même budget par jour :
   un seul calcul (`Donnees.objectifs_jours`).

  cd web && python3 -m unittest tests.test_v7_serveur -v
"""
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from merlin_web import calcul, service
from merlin_web.donnees import Donnees

from . import test_v6_serveur as v6s  # module : ses classes de test ne doivent pas être rejouées ici

SAUMON, SKYR = v6s.SAUMON, v6s.SKYR
PERDRE = v6s.PERDRE
auj = v6s.auj
TABLES_V7 = ("activite_jour", "recalage")


def vider_v7(db):
    """Tables du lot v7 vidées ; absentes avant le lot (preuve du rouge : le comportement, pas « no such table »)."""
    with db.reserve.connexion() as cx, cx:
        for t in TABLES_V7:
            try:
                cx.execute(f"DELETE FROM {t} WHERE 1 = 1")
            except sqlite3.OperationalError:
                pass


def cible_avec(activite, reglage=PERDRE):
    r = calcul.valider_reglage(dict(reglage, activite=activite))
    return calcul.calculer(r, auj())


class Base(v6s.Base):
    def setUp(self):
        vider_v7(self.db)
        super().setUp()  # profil « léger » écrit il y a 40 jours

    def refait(self, activite, jour, reglage=PERDRE):
        """Réglage refait avec un autre coefficient, ce jour-là (Moi → Objectif)."""
        r = calcul.valider_reglage(dict(reglage, activite=activite))
        return self.db.ecrire_profil(1, r, calcul.calculer(r, jour), jour=jour)

    def le(self, d):
        return mock.patch.object(self.srv, "aujourdhui", lambda: d)


class CoefficientParJour(Base):
    def test_1_un_jour_passe_garde_son_coefficient(self):
        a = auj()
        leger, modere = cible_avec("leger"), cible_avec("modere")
        self.refait("modere", a)
        hier, avant = self.db.jour(1, a - timedelta(days=1), a), self.db.jour(1, a - timedelta(days=12), a)
        for j in (hier, avant):
            self.assertEqual((j["activite"], j["coefficient"]), ("leger", 1.375))
            self.assertAlmostEqual(j["cible_base_kcal"], leger["cible_kcal"], places=6)
        for d in (a, a + timedelta(days=3)):
            j = self.db.jour(1, d, a)
            self.assertEqual((j["activite"], j["coefficient"]), ("modere", 1.55))
            self.assertAlmostEqual(j["cible_base_kcal"], modere["cible_kcal"], places=6)
        # le profil, lui, a le nouveau coefficient
        self.assertEqual(self.db.lire_profil(1)["reglage"]["activite"], "modere")

    def test_2_sans_changement_tous_les_jours_ont_le_coefficient_du_profil(self):
        a = auj()
        leger = cible_avec("leger")
        for k in (-30, -1, 0, 5):
            j = self.db.jour(1, a + timedelta(days=k), a)
            self.assertEqual(j["coefficient"], 1.375)
            self.assertAlmostEqual(j["cible_base_kcal"], leger["cible_kcal"], places=6)

    def test_3_deux_reglages_le_meme_jour_le_dernier_vaut(self):
        a = auj()
        self.refait("tres", a)
        self.refait("modere", a)
        self.assertEqual(self.db.jour(1, a, a)["activite"], "modere")
        self.assertEqual(self.db.jour(1, a - timedelta(days=1), a)["activite"], "leger")

    def test_4_aller_retour_les_jours_du_milieu_gardent_le_leur(self):
        a = auj()
        self.refait("modere", a - timedelta(days=10))
        self.refait("leger", a)
        self.assertEqual(self.db.jour(1, a - timedelta(days=11), a)["activite"], "leger")
        self.assertEqual(self.db.jour(1, a - timedelta(days=10), a)["activite"], "modere")
        self.assertEqual(self.db.jour(1, a - timedelta(days=1), a)["activite"], "modere")
        self.assertEqual(self.db.jour(1, a, a)["activite"], "leger")

    def test_5_une_pesee_ne_change_pas_le_coefficient_des_jours(self):
        a = auj()
        code, _ = self.json("POST", "/api/pesees", {"poids_kg": 86.0, "jour": a.isoformat()})
        self.assertIn(code, (200, 201))
        self.assertEqual(self.db.jour(1, a - timedelta(days=5), a)["coefficient"], 1.375)

    def test_6_api_du_jour_et_journal(self):
        a = auj()
        self.refait("modere", a)
        with self.le(a):
            code, j = self.json("GET", f"/api/jour?date={(a - timedelta(days=1)).isoformat()}")
            self.assertEqual(code, 200)
            self.assertEqual((j["activite"], j["coefficient"]), ("leger", 1.375))
            code, p = self.json("GET", f"/api/journal?du={(a - timedelta(days=2)).isoformat()}&au={a.isoformat()}")
        self.assertEqual(code, 200)
        self.assertEqual([x["coefficient"] for x in p["jours"]], [1.375, 1.375, 1.55])
        for x in p["jours"]:
            for cle in ("activite", "coefficient", "cible_base_kcal", "objectif_kcal", "bonus_kcal", "budget_kcal",
                        "cible_kcal", "bonus"):
                self.assertIn(cle, x)

    def test_7_meme_chiffre_partout(self):
        """Jour, semaine et journal : le même objectif de base, le même budget, le même coefficient, par jour."""
        a = auj()
        self.refait("modere", a - timedelta(days=3))
        du, au = a - timedelta(days=9), a + timedelta(days=4)
        p = service.journal(self.db, 1, du, au, aujourdhui=a)
        semaine = {x["date"]: x for x in self.db.semaine(1, au, n=14, aujourdhui=a)}
        for x in p["jours"]:
            j = self.db.jour(1, date.fromisoformat(x["date"]), a)
            with self.subTest(jour=x["date"]):
                for cle in ("activite", "coefficient", "cible_base_kcal", "objectif_kcal", "bonus_kcal", "budget_kcal",
                            "cible_kcal"):
                    self.assertEqual(j[cle], x[cle], cle)
                self.assertEqual(semaine[x["date"]]["cible_kcal"], x["cible_kcal"])
                self.assertEqual(x["budget_kcal"], x["cible_kcal"])

    def test_8_un_nouveau_profil_repart_de_zero(self):
        """Profil effacé puis réécrit (nouvel utilisateur, remise à zéro) : l'historique d'avant ne compte plus."""
        a = auj()
        self.refait("modere", a - timedelta(days=5))
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("DELETE FROM profil WHERE user_id = 1")
        self.refait("tres", a - timedelta(days=1))
        for k in (-20, -3, 0):
            self.assertEqual(self.db.jour(1, a + timedelta(days=k), a)["activite"], "tres")


class Schema8(Base):
    def test_1_version_8(self):
        cx = sqlite3.connect(Path(self.tmp.name) / "merlin.db")
        self.assertEqual(cx.execute("PRAGMA user_version").fetchone()[0], 8)
        tables = {r[0] for r in cx.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertTrue(set(TABLES_V7) <= tables)
        cx.close()

    def test_2_une_base_v6_s_ouvre_sans_perte(self):
        with tempfile.TemporaryDirectory() as t:
            chemin = Path(t) / "v6.db"
            db = Donnees(chemin)
            r = calcul.valider_reglage(PERDRE)
            db.ecrire_profil(1, r, calcul.calculer(r, auj()), jour=auj() - timedelta(days=30))
            db.ajouter(1, self.cat.aliment(SKYR), 100, "midi", auj())
            db.fermer()
            cx = sqlite3.connect(chemin)
            for t_ in TABLES_V7:
                cx.execute(f"DROP TABLE IF EXISTS {t_}")
            cx.execute("PRAGMA user_version = 7")
            cx.commit()
            cx.close()
            db = Donnees(chemin)
            self.assertEqual(len(db.journal_periode(1, None, None)), 1)
            # une base d'avant le lot : tous les jours ont le coefficient du profil
            self.assertEqual(db.jour(1, auj() - timedelta(days=60), auj())["coefficient"], 1.375)
            r2 = calcul.valider_reglage(dict(PERDRE, activite="tres"))
            db.ecrire_profil(1, r2, calcul.calculer(r2, auj()), jour=auj())
            self.assertEqual(db.jour(1, auj() - timedelta(days=60), auj())["coefficient"], 1.375)
            self.assertEqual(db.jour(1, auj(), auj())["coefficient"], 1.725)
            db.fermer()
            cx = sqlite3.connect(chemin)
            self.assertEqual(cx.execute("PRAGMA user_version").fetchone()[0], 8)
            cx.close()


def lundi_de(d):
    return d - timedelta(days=d.weekday())


class AvecSante(Base):
    def sante(self, jours: dict):
        """{date: énergie active} reçue d'Apple Santé (None : rien ce jour-là)."""
        self.db.ecrire_sante(1, {d: {"energie_active_kcal": v} for d, v in jours.items() if v is not None})

    def historique(self, v, jusqu_a, n=None):
        """``n`` jours (la fenêtre de référence par défaut) avant ``jusqu_a``, à ``v`` kcal d'énergie active."""
        n = calcul.REFERENCE_JOURS if n is None else n
        self.sante({jusqu_a - timedelta(days=k): v for k in range(1, n + 1)})

    def attendu(self, active, ref, jour, a):
        return calcul.bonus_activite(active, [ref] * calcul.REFERENCE_JOURS, jour=jour, aujourd_hui=a,
                                     derniere_donnee=jour, sante_reliee=True)


class BonusDuJour(AvecSante):
    def test_1_jour_actif_budget_objectif_et_bonus(self):
        a = auj()
        self.historique(400, a)
        self.sante({a: 800})
        self.note(a, "midi", (SAUMON, 200))
        j = self.db.jour(1, a, a)
        b = self.attendu(800, 400, a, a)
        self.assertGreater(b["kcal"], 0)
        self.assertEqual(j["bonus_kcal"], b["kcal"])
        self.assertEqual(j["bonus"]["cause"], b["cause"])
        self.assertAlmostEqual(j["objectif_kcal"], j["cible_base_kcal"])
        self.assertAlmostEqual(j["budget_kcal"], j["objectif_kcal"] + b["kcal"])
        self.assertAlmostEqual(j["cible_kcal"], j["budget_kcal"])
        self.assertAlmostEqual(j["reste_kcal"], j["budget_kcal"] - j["mange_kcal"])

    def test_2_sans_apple_sante(self):
        a = auj()
        j = self.db.jour(1, a, a)
        self.assertEqual((j["bonus_kcal"], j["bonus"]["cause"]), (0, "sans_sante"))
        self.assertAlmostEqual(j["cible_kcal"], j["cible_base_kcal"])

    def test_3_donnees_perimees_et_absentes(self):
        a = auj()
        self.historique(400, a - timedelta(days=calcul.SANTE_PERIMEE_JOURS + 1), n=calcul.REFERENCE_JOURS)
        self.sante({a - timedelta(days=calcul.SANTE_PERIMEE_JOURS + 1): 400})
        j = self.db.jour(1, a, a)
        self.assertEqual((j["bonus_kcal"], j["bonus"]["cause"]), (0, "perimees"))
        self.sante({a - timedelta(days=1): 400})
        j = self.db.jour(1, a, a)
        self.assertEqual((j["bonus_kcal"], j["bonus"]["cause"]), (0, "pas_de_donnees"))

    def test_4_jour_a_venir_sans_bonus(self):
        a = auj()
        self.historique(400, a)
        self.sante({a: 900, a + timedelta(days=1): 900})
        j = self.db.jour(1, a + timedelta(days=1), a)
        self.assertEqual((j["bonus_kcal"], j["bonus"]["cause"]), (0, "futur"))
        self.assertAlmostEqual(j["cible_kcal"], j["objectif_kcal"])

    def test_5_jour_passe_avec_son_propre_bonus(self):
        a = auj()
        d = a - timedelta(days=3)
        self.historique(400, d)
        self.sante({d: 900, d + timedelta(days=1): 400})
        self.assertEqual(self.db.jour(1, d, a)["bonus_kcal"], self.attendu(900, 400, d, a)["kcal"])
        self.assertEqual(self.db.jour(1, d + timedelta(days=1), a)["bonus_kcal"], 0)

    def test_6_meme_chiffre_jour_semaine_journal_api(self):
        a = auj()
        self.historique(400, a - timedelta(days=4), n=calcul.REFERENCE_JOURS + 4)
        self.sante({a - timedelta(days=k): v for k, v in ((4, 900), (3, 300), (2, 1200), (1, 650), (0, 700))})
        du, au = a - timedelta(days=6), a + timedelta(days=2)
        p = service.journal(self.db, 1, du, au, aujourdhui=a)
        semaine = {x["date"]: x for x in self.db.semaine(1, au, n=9, aujourdhui=a)}
        with self.le(a):
            code, api = self.json("GET", f"/api/journal?du={du.isoformat()}&au={au.isoformat()}")
        self.assertEqual(code, 200)
        self.assertGreater(sum(x["bonus_kcal"] for x in p["jours"]), 0)
        for x, y in zip(p["jours"], api["jours"]):
            j = self.db.jour(1, date.fromisoformat(x["date"]), a)
            with self.subTest(jour=x["date"]):
                for cle in ("bonus_kcal", "budget_kcal", "objectif_kcal", "cible_kcal", "coefficient",
                            "cible_glucides_g", "cible_lipides_g"):
                    self.assertEqual(j[cle], x[cle], cle)
                    self.assertEqual(y[cle], x[cle], cle)
                self.assertEqual(x["bonus"]["cause"], j["bonus"]["cause"])
                self.assertEqual(semaine[x["date"]]["cible_kcal"], x["cible_kcal"])

    def test_7_le_bonus_va_aux_glucides_jamais_aux_proteines(self):
        a = auj()
        self.historique(400, a)
        sans = self.db.jour(1, a, a)
        self.sante({a: 900})
        avec = self.db.jour(1, a, a)
        self.assertGreater(avec["bonus_kcal"], 0)
        self.assertEqual(avec["cible_proteines_g"], sans["cible_proteines_g"])
        self.assertGreater(avec["cible_glucides_g"], sans["cible_glucides_g"])

    def test_8_rattrapage_sur_l_objectif_de_base_jamais_sur_le_bonus(self):
        """Un plan de rattrapage (v6) retire ses kcal de l'objectif de base ; le bonus du jour s'ajoute ensuite, sans
        être rogné ni compté dans le plan."""
        self.profil(v6s.GARDER)
        a = auj()
        hier = a - timedelta(days=1)
        self.note(hier, "soir", (SAUMON, 1500))  # 3 075 kcal : 545 de plus que 2 530
        prop_sans = self.db.proposition_rattrapage(1, a)
        self.historique(400, a)
        self.sante({a: 900})
        prop_avec = self.db.proposition_rattrapage(1, a)
        self.assertEqual(prop_sans["jours"], prop_avec["jours"])  # le bonus du jour ne change pas le plan
        self.db.decider_rattrapage(1, hier, "accepte", a)
        j = self.db.jour(1, a, a)
        retrait = -j["ajustement_kcal"]
        self.assertGreater(retrait, 0)
        self.assertGreater(j["bonus_kcal"], 0)
        self.assertAlmostEqual(j["objectif_kcal"], j["cible_base_kcal"] - retrait)
        self.assertAlmostEqual(j["budget_kcal"], j["objectif_kcal"] + j["bonus_kcal"])

    def test_9_export_des_jours(self):
        from merlin_web import export
        for col in ("Objectif de base (kcal)", "Rattrapage (kcal)", "Bonus activité (kcal)", "Coefficient d'activité"):
            self.assertIn(col, export.COLONNES_JOURS)
        a = auj()
        self.historique(400, a)
        self.sante({a: 900})
        self.note(a, "midi", (SAUMON, 100))
        with self.le(a):
            code, h, brut = self.appel("GET", f"/api/export?format=csv&quoi=jours&du={a.isoformat()}&au={a.isoformat()}")
        self.assertEqual(code, 200)
        lignes = brut.decode("utf-8-sig").splitlines()
        tete, val = lignes[0].split(";"), lignes[1].split(";")
        j = self.db.jour(1, a, a)
        self.assertEqual(val[tete.index("Bonus activité (kcal)")], str(j["bonus_kcal"]))
        self.assertEqual(val[tete.index("Coefficient d'activité")], "1,375")


class RecalageHebdo(AvecSante):
    """Chaque lundi, Merlin compare l'énergie active des jours d'avant à celle que suppose le coefficient ; si l'écart
    est net, il propose le palier voisin, une fois. Accepter change le coefficient à partir de ce jour-là ; les jours
    passés gardent le leur ; « Annuler » juste après défait."""

    def lundi(self):
        return lundi_de(auj())

    def actif(self, lundi, activite="tres"):
        """Jours de référence d'un recalage : l'énergie active que suppose un palier plus haut, bien au-dessus."""
        mb = calcul.metabolisme_base(87, 180, 32, "homme")
        self.historique(calcul.activite_implicite(mb, activite) + 50, lundi, n=calcul.RECALAGE_JOURS)

    def test_1_proposition_le_lundi_une_fois(self):
        lundi = self.lundi()
        self.actif(lundi)
        with self.le(lundi):
            code, r = self.json("GET", "/api/recalage")
        self.assertEqual(code, 200, r)
        p = r["proposition"]
        self.assertEqual((p["lundi"], p["de"], p["vers"]), (lundi.isoformat(), "leger", "modere"))
        for cle in ("moyenne_kcal", "implicite_de_kcal", "implicite_vers_kcal", "jours", "libelle_de", "libelle_vers"):
            self.assertIn(cle, p)
        # visible toute la semaine tant que rien n'est décidé, jamais la semaine d'avant
        with self.le(lundi + timedelta(days=3)):
            self.assertEqual(self.json("GET", "/api/recalage")[1]["proposition"]["lundi"], lundi.isoformat())

    def test_2_accepter_change_le_coefficient_a_partir_d_aujourd_hui(self):
        lundi = self.lundi()
        self.actif(lundi)
        jour = lundi + timedelta(days=2)
        avant = {k: self.db.jour(1, lundi + timedelta(days=k), jour)["cible_base_kcal"] for k in range(-5, 2)}
        with self.le(jour):
            code, r = self.json("POST", "/api/recalage", {"lundi": lundi.isoformat(), "decision": "accepte"})
            self.assertEqual(code, 200, r)
            self.assertEqual(r["profil"]["reglage"]["activite"], "modere")
            self.assertEqual(r["jour"]["activite"], "modere")
            self.assertIsNone(self.json("GET", "/api/recalage")[1]["proposition"])  # une fois
        for k, v in avant.items():  # un jour passé ne change pas d'objectif après coup
            self.assertEqual(self.db.jour(1, lundi + timedelta(days=k), jour)["cible_base_kcal"], v)
        self.assertEqual(self.db.jour(1, jour, jour)["coefficient"], 1.55)
        self.assertEqual(self.db.jour(1, jour - timedelta(days=1), jour)["coefficient"], 1.375)

    def test_3_annuler_juste_apres_defait(self):
        lundi = self.lundi()
        self.actif(lundi)
        with self.le(lundi):
            self.json("POST", "/api/recalage", {"lundi": lundi.isoformat(), "decision": "accepte"})
            code, r = self.json("POST", "/api/recalage/annuler", {"lundi": lundi.isoformat()})
            self.assertEqual(code, 200, r)
            self.assertEqual(r["profil"]["reglage"]["activite"], "leger")
            self.assertEqual(self.db.jour(1, lundi, lundi)["activite"], "leger")
            self.assertEqual(self.json("GET", "/api/recalage")[1]["proposition"]["vers"], "modere")  # elle revient
            code, _ = self.json("POST", "/api/recalage/annuler", {"lundi": lundi.isoformat()})
            self.assertEqual(code, 404)

    def test_4_refuser(self):
        lundi = self.lundi()
        self.actif(lundi)
        with self.le(lundi):
            code, r = self.json("POST", "/api/recalage", {"lundi": lundi.isoformat(), "decision": "refuse"})
            self.assertEqual(code, 200, r)
            self.assertEqual(self.db.lire_profil(1)["reglage"]["activite"], "leger")
            self.assertIsNone(self.json("GET", "/api/recalage")[1]["proposition"])
            code, r = self.json("POST", "/api/recalage/annuler", {"lundi": lundi.isoformat()})  # « Annuler » du refus
            self.assertEqual(code, 200, r)
            self.assertIsNotNone(self.json("GET", "/api/recalage")[1]["proposition"])

    def test_5_erreurs(self):
        lundi = self.lundi()
        with self.le(lundi):
            self.assertEqual(self.json("POST", "/api/recalage", {"lundi": lundi.isoformat(), "decision": "accepte"})[0],
                             409)  # rien de proposé
            self.actif(lundi)
            for corps in ({"lundi": lundi.isoformat(), "decision": "peut-etre"}, {"decision": "accepte"},
                          {"lundi": (lundi + timedelta(days=1)).isoformat(), "decision": "accepte"}):
                with self.subTest(corps=corps):
                    self.assertEqual(self.json("POST", "/api/recalage", corps)[0], 400)
            self.assertEqual(self.json("POST", "/api/recalage", {"lundi": (lundi - timedelta(days=7)).isoformat(),
                                                                 "decision": "accepte"})[0], 409)

    def test_6_un_palier_toutes_les_deux_semaines(self):
        lundi = self.lundi() - timedelta(days=14)
        self.actif(lundi, "extreme")
        self.historique(3000, lundi + timedelta(days=14), n=14)
        with self.le(lundi):
            self.assertEqual(self.json("POST", "/api/recalage", {"lundi": lundi.isoformat(), "decision": "accepte"})[0],
                             200)
        with self.le(lundi + timedelta(days=7)):
            self.assertIsNone(self.json("GET", "/api/recalage")[1]["proposition"])  # une semaine après : non
        with self.le(lundi + timedelta(days=14)):
            p = self.json("GET", "/api/recalage")[1]["proposition"]
            self.assertEqual((p["de"], p["vers"]), ("modere", "tres"))  # deux semaines après : un palier de plus

    def test_7_un_reglage_refait_compte_comme_un_changement(self):
        lundi = self.lundi()
        self.actif(lundi, "extreme")
        self.refait("modere", lundi - timedelta(days=3))
        with self.le(lundi):
            self.assertIsNone(self.json("GET", "/api/recalage")[1]["proposition"])

    def test_8_sans_profil_ni_donnees(self):
        with self.le(self.lundi()):
            code, r = self.json("GET", "/api/recalage")
        self.assertEqual((code, r["proposition"]), (200, None))


class InvariantsParJour(AvecSante):
    """L'état de l'appli, jour par jour, sur six semaines : un historique Santé irrégulier (jours sans donnée compris),
    des repas, puis un réglage refait (coefficient changé). Pour chaque jour : budget = objectif + bonus ; objectif =
    objectif de base − rattrapage ; bonus jamais négatif ; le jour, la semaine et le journal disent les mêmes chiffres ;
    un jour passé garde son objectif de base quand le coefficient change."""

    def etat(self, du, au, a):
        p = service.journal(self.db, 1, du, au, aujourdhui=a)
        return {x["date"]: x for x in p["jours"]}

    def test_1_six_semaines(self):
        a = auj()
        du = a - timedelta(days=41)
        valeurs = [None if k % 9 == 4 else 250 + (k * 137) % 900 for k in range(56)]
        self.sante({du - timedelta(days=14) + timedelta(days=k): v for k, v in enumerate(valeurs)})
        for k in range(0, 42, 3):
            self.note(du + timedelta(days=k), "midi", (SAUMON, 150 + (k * 53) % 600))
        avant = self.etat(du, a + timedelta(days=6), a)
        self.refait("modere", a - timedelta(days=10))
        apres = self.etat(du, a + timedelta(days=6), a)
        semaine = {x["date"]: x for x in self.db.semaine(1, a + timedelta(days=6), n=49, aujourdhui=a)}
        for d, x in apres.items():
            with self.subTest(jour=d):
                self.assertGreaterEqual(x["bonus_kcal"], 0)
                self.assertAlmostEqual(x["budget_kcal"], x["objectif_kcal"] + x["bonus_kcal"])
                self.assertAlmostEqual(x["objectif_kcal"], x["cible_base_kcal"] + x["ajustement_kcal"])
                self.assertEqual(x["cible_kcal"], x["budget_kcal"])
                self.assertEqual(semaine[d]["cible_kcal"], x["cible_kcal"])
                if date.fromisoformat(d) > a:
                    self.assertEqual(x["bonus_kcal"], 0)
                if d < (a - timedelta(days=10)).isoformat():
                    self.assertEqual(x["cible_base_kcal"], avant[d]["cible_base_kcal"])
                    self.assertEqual(x["coefficient"], 1.375)
                else:
                    self.assertEqual(x["coefficient"], 1.55)
                j = self.db.jour(1, date.fromisoformat(d), a)
                for cle in ("cible_kcal", "budget_kcal", "objectif_kcal", "bonus_kcal", "cible_base_kcal"):
                    self.assertEqual(j[cle], x[cle], cle)


if __name__ == "__main__":
    unittest.main()
