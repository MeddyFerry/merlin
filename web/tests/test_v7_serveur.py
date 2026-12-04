"""Lot web v7 (Meddy, Telegram du 03/12/2026 : « un double mécanisme journalier et hebdo »), côté serveur.

1. Coefficient d'activité par jour : un changement de coefficient (réglage refait, recalage hebdomadaire accepté)
   vaut à partir de son jour ; un jour passé garde le coefficient qu'il avait, donc son objectif de base (« un jour
   passé ne change pas d'objectif après coup »). Table `activite_jour` (schéma 8). Le jour, la semaine et le journal
   (API, export, futur MCP) donnent le même objectif, le même coefficient, le même bonus et le même budget par jour :
   un seul calcul (`Donnees.objectifs_jours`).
2. Bonus d'activité du jour, rattrapage bonus compris, recalage du lundi sur le bilan observé, interrupteur : règle,
   libellés et cas de test de Fable (carte t_a6f5023b), dans l'état de l'appli.

  cd web && python3 -m unittest tests.test_v7_serveur -v
"""
import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from merlin_web import calcul, service
from merlin_web.donnees import Donnees

from . import test_v6_serveur as v6s  # module : ses classes de test ne doivent pas être rejouées ici

SAUMON, SKYR = v6s.SAUMON, v6s.SKYR
PERDRE = v6s.PERDRE
auj = v6s.auj
TABLES_V7 = ("activite_jour", "recalage", "bonus_jour")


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


H500 = [500] * 28
MB = calcul.metabolisme_base(87, 180, 32, "homme")  # 1 840


class AvecSante(Base):
    def sante(self, jours: dict):
        """{date: énergie active} reçue d'Apple Santé (None : rien ce jour-là) ; réception : maintenant."""
        self.db.ecrire_sante(1, {d: {"energie_active_kcal": v} for d, v in jours.items() if v is not None})

    def historique(self, v, avant, n=None):
        """``n`` jours (la fenêtre de référence par défaut) avant ``avant``, à ``v`` kcal d'énergie active."""
        n = calcul.FENETRE_REF if n is None else n
        self.sante({avant - timedelta(days=k): v for k in range(1, n + 1)})

    def reception_il_y_a(self, heures):
        quand = (datetime.now(timezone.utc) - timedelta(hours=heures)).isoformat(timespec="seconds")
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("UPDATE sante_reception SET le = ? WHERE user_id = 1", (quand,))
            cx.execute("UPDATE sante_jour SET maj = ? WHERE user_id = 1", (quand,))

    def objectif_base(self):
        return round(self.db.lire_profil(1)["cible_kcal"])

    def mange(self, jour, kcal, repas="soir"):
        """Un repas de ``kcal`` kcal tout rond (1 000 g d'un saumon à kcal/10 pour 100 g)."""
        return self.note(jour, repas, (SAUMON, 1000), valeurs={"energie_kcal": kcal / 10})


class BonusDuJour(AvecSante):
    """Le bonus d'activité dans l'état de l'appli (règle de Fable, t_a6f5023b)."""

    def test_1_jour_actif_budget_objectif_et_bonus(self):
        a = auj()
        self.historique(500, a)
        self.sante({a: 720})
        self.note(a, "midi", (SAUMON, 200))
        j = self.db.jour(1, a, a)
        self.assertEqual((j["bonus_kcal"], j["bonus"]["cause"], j["bonus"]["reference"]), (110, "bonus", 500))
        self.assertAlmostEqual(j["objectif_kcal"], j["cible_base_kcal"])
        self.assertAlmostEqual(j["budget_kcal"], j["objectif_kcal"] + 110)
        self.assertAlmostEqual(j["cible_kcal"], j["budget_kcal"])
        self.assertAlmostEqual(j["reste_kcal"], j["budget_kcal"] - j["mange_kcal"])
        t = j["activite_textes"]
        self.assertEqual(t["puce"], "+110 activité")
        o = round(j["objectif_kcal"])
        self.assertEqual(t["ligne"], f"Objectif {calcul._entier_fr(o)} + 110 activité = {calcul._entier_fr(o + 110)} kcal")

    def test_2_sans_apple_sante_rien_a_l_ecran(self):
        a = auj()
        j = self.db.jour(1, a, a)
        self.assertEqual((j["bonus_kcal"], j["bonus"]["cause"]), (0, "sans_sante"))
        self.assertEqual(j["cible_kcal"], j["cible_base_kcal"])
        self.assertEqual((j["activite_textes"]["puce"], j["activite_textes"]["etat"]), (None, None))

    def test_3_perimees_ou_en_attente(self):
        a = auj()
        self.historique(500, a)
        self.sante({a: 900})
        self.reception_il_y_a(49)
        j = self.db.jour(1, a, a)
        self.assertEqual((j["bonus_kcal"], j["bonus"]["cause"]), (0, "donnees_perimees"))  # J8c
        self.assertEqual(j["activite_textes"]["etat"], "Pas de données Santé depuis 2 jours : bonus d'activité en pause.")
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("DELETE FROM sante_jour WHERE jour = ?", (a.isoformat(),))
        self.reception_il_y_a(5)
        j = self.db.jour(1, a, a)
        self.assertEqual((j["bonus_kcal"], j["bonus"]["cause"]), (0, "pas_de_donnee_du_jour"))  # J8a
        self.assertEqual(j["activite_textes"]["etat"], "Activité : en attente de ta montre.")

    def test_4_jour_a_venir_sans_bonus(self):
        a = auj()
        self.historique(500, a)
        self.sante({a: 900, a + timedelta(days=1): 900})
        j = self.db.jour(1, a + timedelta(days=1), a)
        self.assertEqual((j["bonus_kcal"], j["bonus"]["cause"]), (0, "futur"))
        self.assertAlmostEqual(j["cible_kcal"], j["objectif_kcal"])

    def test_5_jour_passe_avec_son_propre_bonus_meme_si_la_reception_est_ancienne(self):
        a = auj()
        d = a - timedelta(days=3)
        self.historique(500, d)
        self.sante({d: 1450, d + timedelta(days=1): 500})
        self.reception_il_y_a(70)
        self.assertEqual(self.db.jour(1, d, a)["bonus_kcal"], 300)  # un jour passé : heures depuis réception = 0
        self.assertEqual(self.db.jour(1, d + timedelta(days=1), a)["bonus_kcal"], 0)
        self.assertEqual(self.db.jour(1, a, a)["bonus"]["cause"], "donnees_perimees")

    def test_6_historique_court_et_aberrant(self):
        a = auj()
        self.historique(500, a, n=8)
        self.sante({a: 900})
        j = self.db.jour(1, a, a)
        self.assertEqual((j["bonus"]["cause"], j["bonus"]["jours_manquants"]), ("historique_court", 6))
        self.assertEqual(j["activite_textes"]["etat"], "Bonus d'activité : Merlin apprend ton rythme, encore 6 jours.")
        self.historique(500, a)
        self.sante({a: 7000})
        self.assertEqual(self.db.jour(1, a, a)["bonus"]["cause"], "valeur_aberrante")

    def test_7_meme_chiffre_jour_semaine_journal_api(self):
        a = auj()
        self.historique(500, a - timedelta(days=4), n=calcul.FENETRE_REF + 4)
        self.sante({a - timedelta(days=k): v for k, v in ((4, 900), (3, 300), (2, 1450), (1, 650), (0, 720))})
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
                            "cible_glucides_g", "cible_lipides_g", "activite_textes"):
                    self.assertEqual(j[cle], x[cle], cle)
                    self.assertEqual(y[cle], x[cle], cle)
                self.assertEqual(x["bonus"]["cause"], j["bonus"]["cause"])
                self.assertEqual(semaine[x["date"]]["cible_kcal"], x["cible_kcal"])

    def test_8_le_bonus_va_aux_glucides_jamais_aux_proteines(self):
        a = auj()
        self.historique(500, a)
        sans = self.db.jour(1, a, a)
        self.sante({a: 900})
        avec = self.db.jour(1, a, a)
        self.assertEqual(avec["bonus_kcal"], 200)
        self.assertEqual(avec["cible_proteines_g"], sans["cible_proteines_g"])
        self.assertAlmostEqual(avec["cible_glucides_g"] - sans["cible_glucides_g"], 50)

    def test_9_export_des_jours(self):
        from merlin_web import export
        for col in ("Objectif de base (kcal)", "Rattrapage (kcal)", "Bonus activité (kcal)", "Coefficient d'activité"):
            self.assertIn(col, export.COLONNES_JOURS)
        a = auj()
        self.historique(500, a)
        self.sante({a: 720})
        self.note(a, "midi", (SAUMON, 100))
        with self.le(a):
            code, h, brut = self.appel("GET", f"/api/export?format=csv&quoi=jours&du={a.isoformat()}&au={a.isoformat()}")
        self.assertEqual(code, 200)
        lignes = brut.decode("utf-8-sig").splitlines()
        tete, val = lignes[0].split(";"), lignes[1].split(";")
        self.assertEqual(val[tete.index("Bonus activité (kcal)")], "110")
        self.assertEqual(val[tete.index("Coefficient d'activité")], "1,375")

    def test_10_interrupteur(self):
        """« Bonus d'activité », allumé par défaut ; coupé, plus de bonus à partir d'aujourd'hui ; les jours passés
        gardent le leur."""
        a = auj()
        d = a - timedelta(days=2)
        self.historique(500, d, n=calcul.FENETRE_REF + 2)
        self.sante({d: 1450, a - timedelta(days=1): 500, a: 1450})
        self.assertTrue(self.db.lire_profil(1)["bonus_actif"])
        with self.le(a):
            code, r = self.json("PUT", "/api/bonus", {"actif": False})
            self.assertEqual(code, 200, r)
            self.assertFalse(r["profil"]["bonus_actif"])
            self.assertEqual((r["jour"]["bonus_kcal"], r["jour"]["bonus"]["cause"]), (0, "desactive"))
            self.assertEqual(self.json("PUT", "/api/bonus", {"actif": "non"})[0], 400)
        self.assertEqual(self.db.jour(1, d, a)["bonus_kcal"], 300)
        self.assertEqual(self.db.jour(1, a, a)["activite_textes"]["etat"], None)
        with self.le(a):
            self.json("PUT", "/api/bonus", {"actif": True})
        self.assertEqual(self.db.jour(1, a, a)["bonus_kcal"], 300)


class RattrapageBonusCompris(AvecSante):
    """Fable : l'excès d'un jour se mesure bonus d'activité compris ; une journée exceptionnelle (bonus plafonné,
    activité qui couvre l'écart) ne propose rien ; le plan et sa marge restent calculés sur les objectifs de base."""

    def hier_actif(self, actif):
        a = auj()
        hier = a - timedelta(days=1)
        self.historique(500, hier)
        self.sante({hier: actif})
        return a, hier

    def test_R1_bonus_mange_pas_de_proposition(self):
        a, hier = self.hier_actif(1100)  # bonus 300
        self.mange(hier, self.objectif_base() + 300)
        self.assertIsNone(self.db.proposition_rattrapage(1, a))
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("DELETE FROM sante_jour WHERE 1 = 1")
        self.assertIsNotNone(self.db.proposition_rattrapage(1, a))  # sans le bonus, la v6 proposait

    def test_R2_exces_au_dela_du_bonus(self):
        a, hier = self.hier_actif(720)  # bonus 110
        self.mange(hier, self.objectif_base() + 110 + 340)
        p = self.db.proposition_rattrapage(1, a)
        self.assertEqual((p["type"], p["exces_kcal"], p["bonus_kcal"]), ("plan", 340, 110))
        self.assertTrue(all(x["objectif_base"] == self.objectif_base() for x in p["jours"]))  # le plan, sur l'objectif de base

    def test_R2b_sous_le_seuil(self):
        a, hier = self.hier_actif(720)
        self.mange(hier, self.objectif_base() + 110 + 290)
        self.assertIsNone(self.db.proposition_rattrapage(1, a))

    def test_R4_marathon(self):
        a, hier = self.hier_actif(3300)  # bonus 300, crédit plein 1 400
        self.mange(hier, self.objectif_base() + 1600)
        self.assertIsNone(self.db.proposition_rattrapage(1, a))
        j = self.db.jour(1, hier, a)
        self.assertTrue(j["journee_exceptionnelle"])
        self.assertIn("Journée très active : pas de rattrapage proposé.", j["activite_textes"]["detail"])

    def test_R3_jour_de_plan_avec_bonus(self):
        a, hier = self.hier_actif(500)
        self.mange(hier, self.objectif_base() + 545)
        self.db.decider_rattrapage(1, hier, "accepte", a)
        self.sante({a: 720})
        j = self.db.jour(1, a, a)
        retrait = -j["ajustement_kcal"]
        self.assertGreater(retrait, 0)
        self.assertEqual(j["bonus_kcal"], 110)
        self.assertAlmostEqual(j["objectif_kcal"], j["cible_base_kcal"] - retrait)
        self.assertAlmostEqual(j["budget_kcal"], j["objectif_kcal"] + 110)

    def test_R6_bonus_arrive_apres_coup_jour_j_modifie(self):
        """Un bonus qui change pour le jour J se traite comme un « jour J modifié » (v6) : le plan est recalculé."""
        a, hier = self.hier_actif(500)
        self.mange(hier, self.objectif_base() + 545)
        self.db.decider_rattrapage(1, hier, "accepte", a)
        self.assertEqual(self.db.rattrapages_actifs(1, a)[0]["rattrape"], 545)
        self.sante({hier: 900})  # la montre envoie la fin de journée : bonus 200, excès 345 au lieu de 545
        self.assertEqual(self.db.rattrapages_actifs(1, a)[0]["rattrape"], 345)
        self.assertIn({"type": "mis_a_jour", "jour_exces": hier.isoformat()}, self.db.notes_rattrapage(1, a))

    def test_R7_garde_des_trois_exces_compte_les_memes_exces(self):
        a = auj()
        self.historique(500, a - timedelta(days=10), n=calcul.FENETRE_REF)
        for k, actif in ((10, 1100), (6, 1100)):  # deux jours à bonus 300, mangés : pas des excès
            d = a - timedelta(days=k)
            self.sante({d: actif})
            self.mange(d, self.objectif_base() + 300)
        hier = a - timedelta(days=1)
        self.mange(hier, self.objectif_base() + 545)
        p = self.db.proposition_rattrapage(1, a)
        self.assertEqual(p["type"], "plan")  # pas « garde » : les deux jours à bonus ne comptent pas


class RecalageLundi(AvecSante):
    """Chaque lundi, le bilan observé des 28 jours d'avant (repas saisis + pente du poids) juge le palier (Fable) ; une
    proposition du palier voisin, une fois, sur accord ; « Annuler » juste après défait ; « Revenir à … » pendant 4
    semaines annule (et vaut un refus)."""

    def setUp(self):
        super().setUp()
        with self.db.reserve.connexion() as cx, cx:  # la pesée du réglage, loin avant les fenêtres de bilan
            cx.execute("UPDATE pesee SET jour = ? WHERE user_id = 1", ((auj() - timedelta(days=200)).isoformat(),))
        # et un premier repas le même jour : le suivi part du premier repas saisi (relecture t_8494e6fb, I2)
        self.mange(auj() - timedelta(days=200), 2000, "midi")

    def lundi(self, semaines_avant=2):
        return lundi_de(auj()) - timedelta(days=7 * semaines_avant)

    def bilan(self, debut, jours=28, mange=2000, perte_28j=2.9, pesees=None, bruit=0.3, depart=87.0):
        """Des repas et des pesées de ``debut`` sur ``jours`` jours : ``mange`` kcal par jour, une pesée par jour sur
        une droite (``perte_28j`` kg en 28 jours) + le bruit alterné de Fable."""
        motif = [1, -1, 0.5, -0.5]
        for t in range(jours):
            self.mange(debut + timedelta(days=t), mange, "midi")
        for i, t in enumerate(range(jours) if pesees is None else pesees):
            self.db.ajouter_pesee(1, round(depart - perte_28j * t / 28 + bruit * motif[i % 4], 4),
                                  debut + timedelta(days=t))

    def get(self, jour, lundi=None):
        with self.le(jour):
            code, r = self.json("GET", "/api/recalage" + (f"?lundi={lundi.isoformat()}" if lundi else ""))
        self.assertEqual(code, 200, r)
        return r

    def post(self, jour, chemin, corps):
        with self.le(jour):
            return self.json("POST", chemin, corps)

    def test_1_proposition_hausse_visible_la_semaine(self):
        L = self.lundi()
        self.bilan(L - timedelta(days=28))
        r = self.get(L)
        # « d'au moins {215} kcal, ou … en dessous d'au moins {177} kcal » de l'infobulle (révision de Fable du 04/12)
        self.assertEqual((r["seuil_hausse_kcal"], r["seuil_baisse_kcal"]), (215, 177))
        self.assertNotIn("seuil_palier_kcal", r)
        p = r["proposition"]
        self.assertEqual((p["lundi"], p["de"], p["vers"], p["sens"]), (L.isoformat(), "leger", "modere", 1))
        self.assertEqual((p["bilan"]["mange_moyen"], p["bilan"]["perte_kg"]), (2000, 2.9))
        self.assertEqual(p["bilan"]["fenetre"], 28)  # 28 jours de données : la fenêtre de 28 jours
        self.assertEqual(p["depense_comptee"], 2530)
        t = p["textes"]
        self.assertEqual(t["puce"], "Bilan des 4 semaines")
        self.assertEqual(t["titre"], "Tu dépenses plus que prévu")
        self.assertEqual((t["accepter"], t["refuser"]), ("Passer à « Modérément actif »", "Garder « Légèrement actif »"))
        self.assertEqual(t["sans_reponse"], "Sans réponse, rien ne change.")
        self.assertTrue(t["texte"].startswith("Sur 4 semaines, tu as mangé 2\u202f000 kcal par jour en moyenne et perdu 2,9 kg."))
        self.assertEqual(self.get(L + timedelta(days=4))["proposition"]["lundi"], L.isoformat())
        # la semaine d'après, la carte est remplacée ou retirée : plus celle de ce lundi
        suivant = self.get(L + timedelta(days=7))["proposition"]
        self.assertTrue(suivant is None or suivant["lundi"] == (L + timedelta(days=7)).isoformat())

    def test_2_accepter_change_le_coefficient_a_partir_d_aujourd_hui(self):
        L = self.lundi()
        self.bilan(L - timedelta(days=28))
        jour = L + timedelta(days=2)
        avant = {k: self.db.jour(1, L + timedelta(days=k), jour)["cible_base_kcal"] for k in range(-5, 2)}
        code, r = self.post(jour, "/api/recalage", {"lundi": L.isoformat(), "decision": "accepte"})
        self.assertEqual(code, 200, r)
        self.assertEqual(r["profil"]["reglage"]["activite"], "modere")
        self.assertEqual(r["jour"]["activite"], "modere")
        self.assertTrue(r["texte"].startswith("C'est fait : niveau « Modérément actif », objectif "))
        self.assertTrue(r["texte"].endswith("kcal. Tu peux revenir en arrière pendant 4 semaines."))
        e = self.get(jour)
        self.assertIsNone(e["proposition"])  # une fois
        self.assertEqual((e["annulable"]["de"], e["annulable"]["texte"]), ("leger", "Revenir à « Légèrement actif »"))
        for k, v in avant.items():  # un jour passé ne change pas d'objectif après coup
            self.assertEqual(self.db.jour(1, L + timedelta(days=k), jour)["cible_base_kcal"], v)
        self.assertEqual(self.db.jour(1, jour, jour)["coefficient"], 1.55)
        self.assertEqual(self.db.jour(1, jour - timedelta(days=1), jour)["coefficient"], 1.375)
        # gel de 28 jours après un changement
        self.assertIsNone(self.get(L + timedelta(days=7))["proposition"])

    def test_3_annuler_juste_apres_defait(self):
        L = self.lundi()
        self.bilan(L - timedelta(days=28))
        self.post(L, "/api/recalage", {"lundi": L.isoformat(), "decision": "accepte"})
        code, r = self.post(L, "/api/recalage/annuler", {"lundi": L.isoformat(), "defaire": True})
        self.assertEqual(code, 200, r)
        self.assertEqual(r["profil"]["reglage"]["activite"], "leger")
        self.assertEqual(self.db.jour(1, L, L)["activite"], "leger")
        self.assertEqual(self.get(L)["proposition"]["vers"], "modere")  # elle revient, comme si rien n'avait changé
        self.assertEqual(self.post(L, "/api/recalage/annuler", {"lundi": L.isoformat(), "defaire": True})[0], 404)

    def test_4_refuser_gele_ce_sens_quatre_semaines(self):
        L = self.lundi()
        self.bilan(L - timedelta(days=28), jours=28 + 14)
        code, r = self.post(L, "/api/recalage", {"lundi": L.isoformat(), "decision": "refuse"})
        self.assertEqual(code, 200, r)
        self.assertEqual(r["texte"], "C'est noté : on garde « Légèrement actif ». Merlin n'en reparle pas avant 4 semaines.")
        self.assertEqual(self.db.lire_profil(1)["reglage"]["activite"], "leger")
        self.assertIsNone(self.get(L)["proposition"])
        r7 = self.get(L + timedelta(days=7))
        self.assertIsNone(r7["proposition"])
        self.assertEqual(r7["bilan"]["motif"], "gel_apres_refus")
        # Fable (révision du 04/12, § 4.3) : un gel dit la dépense réelle et la dépense comptée, au lieu de rien ;
        # données de L − 28 à L + 6 : la fenêtre de 35 jours
        self.assertEqual(r7["bilan"]["fenetre"], 35)
        self.assertRegex(r7["bilan"]["texte"], r"^Sur 5 semaines : dépense réelle d'environ 2\u202f\d{3} kcal par "
                                               r"jour\. Merlin compte 2\u202f530\.$")
        code, _ = self.post(L, "/api/recalage/annuler", {"lundi": L.isoformat(), "defaire": True})  # « Annuler » du refus
        self.assertEqual(code, 200)
        self.assertIsNotNone(self.get(L)["proposition"])

    def test_5_revenir_en_arriere_pendant_quatre_semaines(self):
        L = self.lundi()
        self.bilan(L - timedelta(days=28), jours=28 + 14)
        self.post(L, "/api/recalage", {"lundi": L.isoformat(), "decision": "accepte"})
        jour = L + timedelta(days=10)
        code, r = self.post(jour, "/api/recalage/annuler", {"lundi": L.isoformat()})
        self.assertEqual(code, 200, r)
        o = calcul._entier_fr(round(self.db.lire_profil(1)["cible_kcal"]))
        self.assertEqual(r["texte"], f"Revenu à « Légèrement actif ». Objectif : {o} kcal.")
        self.assertEqual(self.db.jour(1, jour, jour)["activite"], "leger")
        self.assertEqual(self.db.jour(1, jour - timedelta(days=1), jour)["activite"], "modere")  # les jours passés
        self.assertEqual(self.db.jour(1, L, jour)["activite"], "modere")
        e = self.get(jour)
        self.assertIsNone(e["annulable"])
        self.assertEqual(self.post(jour, "/api/recalage/annuler", {"lundi": L.isoformat()})[0], 404)
        self.assertIsNone(self.get(L + timedelta(days=14))["proposition"])  # vaut un refus, et un changement

    def test_6_erreurs(self):
        L = self.lundi()
        self.assertEqual(self.post(L, "/api/recalage", {"lundi": L.isoformat(), "decision": "accepte"})[0], 409)
        self.bilan(L - timedelta(days=28))
        for corps in ({"lundi": L.isoformat(), "decision": "peut-etre"}, {"decision": "accepte"},
                      {"lundi": (L + timedelta(days=1)).isoformat(), "decision": "accepte"}):
            with self.subTest(corps=corps):
                self.assertEqual(self.post(L, "/api/recalage", corps)[0], 400)
        self.assertEqual(self.post(L, "/api/recalage", {"lundi": (L - timedelta(days=7)).isoformat(),
                                                        "decision": "accepte"})[0], 409)
        self.assertEqual(self.post(L, "/api/recalage/annuler", {"lundi": L.isoformat(), "defaire": "oui"})[0], 400)
        with self.le(L):
            self.assertEqual(self.json("GET", f"/api/recalage?lundi={(L + timedelta(days=2)).isoformat()}")[0], 400)

    def test_7_reglage_refait_gele(self):
        L = self.lundi()
        self.bilan(L - timedelta(days=28))
        self.refait("leger", L - timedelta(days=3))  # même palier : pas un changement
        self.assertIsNotNone(self.get(L)["proposition"])
        self.refait("modere", L - timedelta(days=3))
        self.refait("leger", L - timedelta(days=2))
        r = self.get(L)
        self.assertIsNone(r["proposition"])
        self.assertEqual(r["bilan"]["motif"], "gel_apres_changement")
        self.assertRegex(r["bilan"]["texte"], r"^Sur 4 semaines : dépense réelle d'environ 2\u202f8\d\d kcal par jour\. "
                                              r"Merlin compte 2\u202f530\.$")

    def test_8_sans_profil_ni_donnees(self):
        r = self.get(self.lundi())
        self.assertIsNone(r["proposition"])
        self.assertEqual((r["seuil_hausse_kcal"], r["seuil_baisse_kcal"]), (215, 177))
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("DELETE FROM profil WHERE 1 = 1")
        r = self.get(self.lundi())
        self.assertEqual((r["proposition"], r["bilan"], r["seuil_hausse_kcal"], r["seuil_baisse_kcal"]),
                         (None, None, None, None))

    def test_9_bilan_de_la_semaine_et_ses_textes(self):
        L = self.lundi()
        self.bilan(L - timedelta(days=28), pesees=[0, 4, 8, 12, 16])
        b = self.get(L, L)["bilan"]
        self.assertEqual(b["motif"], "pesees_insuffisantes")
        self.assertEqual(b["texte"], "Bilan des 4 semaines : il manque des pesées (5 sur 8, étalées sur 3 semaines).")
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("DELETE FROM journal WHERE jour >= ?", ((L - timedelta(days=8)).isoformat(),))
        b = self.get(L, L)["bilan"]
        self.assertEqual(b["texte"], "Bilan des 4 semaines : il manque des journées saisies (20 sur 24).")

    def test_10_palier_adapte_et_amorce(self):
        L = self.lundi()
        self.bilan(L - timedelta(days=28), mange=1800, perte_28j=2.65)
        b = self.get(L, L)["bilan"]
        self.assertEqual(b["motif"], "palier_adapte")
        self.assertRegex(b["texte"], r"^Sur 4 semaines : dépense réelle d'environ 2\u202f5\d\d kcal par jour\. "
                                     r"Ton niveau « Légèrement actif » colle\.$")
        # le suivi commence au début de la fenêtre : amorce ; c'est le premier repas qui le dit, la vieille pesée du
        # réglage reste (relecture t_8494e6fb, I2)
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("DELETE FROM journal WHERE jour < ?", ((L - timedelta(days=28)).isoformat(),))
        b = self.get(L, L)["bilan"]
        self.assertEqual(b["motif"], "amorce")
        dispo = L - timedelta(days=28) + timedelta(days=calcul.JOURS_AMORCE + calcul.FENETRE_BILAN)
        dispo += timedelta(days=(7 - dispo.weekday()) % 7)
        self.assertEqual(b["texte"], f"Bilan des 4 semaines : disponible à partir du {dispo.strftime('%d/%m')}.")

    def test_11_bonus_de_la_semaine(self):
        L = lundi_de(auj())
        self.historique(500, L, n=calcul.FENETRE_REF)
        self.sante({L: 720} if L == auj() else {L: 720, L + timedelta(days=1): 1450})
        r = self.get(auj(), L)
        total = sum(self.db.jour(1, L + timedelta(days=k), auj())["bonus_kcal"] for k in range(7))
        n = sum(1 for k in range(7) if self.db.jour(1, L + timedelta(days=k), auj())["bonus_kcal"] > 0)
        self.assertEqual(r["semaine_bonus"]["kcal"], total)
        self.assertEqual(r["semaine_bonus"]["texte"], f"Bonus d'activité cette semaine : +{total} kcal sur {n} jour"
                                                      + ("s" if n > 1 else ""))

    # --- révision de Fable du 04/12 (t_e3d4d2c9) : la plus longue fenêtre complète, de 28 à 56 jours, selon
    # l'ancienneté du suivi (du premier jour suivi au dimanche de la veille) ; seuil de baisse à 0,55 du pas (177 kcal)
    def sans_donnees(self):
        """Plus aucun repas ni aucune pesée (celle du réglage comprise) : le suivi commencera au premier ajout."""
        vider_v7(self.db)
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("DELETE FROM journal WHERE user_id = 1")
            cx.execute("DELETE FROM pesee WHERE user_id = 1")

    def test_12_fenetre_de_28_jours_a_6_semaines_de_suivi_56_a_10(self):
        L = self.lundi()
        for semaines, fenetre in ((6, 28), (7, 35), (10, 56), (12, 56)):
            with self.subTest(semaines=semaines):
                self.sans_donnees()
                debut = L - timedelta(days=7 * semaines)  # premier jour suivi
                self.bilan(debut, jours=7 * semaines, perte_28j=2.9)
                r = self.get(L, L)
                self.assertEqual(r["bilan"]["fenetre"], fenetre)
                p = r["proposition"]
                self.assertEqual((p["sens"], p["vers"]), (1, "modere"))
                n = fenetre // 7
                self.assertEqual(p["textes"]["puce"], f"Bilan des {n} semaines")
                self.assertTrue(p["textes"]["texte"].startswith(f"Sur {n} semaines, tu as mangé 2\u202f000 kcal par jour "
                                                                f"en moyenne et perdu "), p["textes"]["texte"])
        # 41 jours de suivi : encore l'amorce
        self.sans_donnees()
        self.bilan(L - timedelta(days=41), jours=41)
        self.assertEqual(self.get(L, L)["bilan"]["motif"], "amorce")

    def test_13_fenetre_non_remise_a_zero_apres_un_changement_de_niveau(self):
        # 10 semaines de repas à 2 000 et de pesées (−2,9 kg par 28 jours : dépense d'environ 2 811 kcal) ; à 6
        # semaines, la hausse est proposée et acceptée ; 4 semaines plus tard, le bilan prend toujours 8 semaines
        L = self.lundi()
        self.sans_donnees()
        self.bilan(L - timedelta(days=70), jours=70)
        avant = L - timedelta(days=28)
        r = self.get(avant)
        self.assertEqual((r["bilan"]["fenetre"], r["proposition"]["vers"]), (28, "modere"))
        code, x = self.post(avant, "/api/recalage", {"lundi": avant.isoformat(), "decision": "accepte"})
        self.assertEqual(code, 200, x)
        b = self.get(L, L)["bilan"]
        self.assertEqual(b["fenetre"], 56)  # la fenêtre court par-dessus le changement de niveau
        self.assertEqual(b["motif"], "palier_adapte")  # 2 811 observés contre 2 852 comptés à « Modérément actif »
        mb = self.db.lire_profil(1)["calcul"]["mb"]
        self.assertEqual(b["depense_comptee"], round(mb * 1.55))
        self.assertRegex(b["texte"], r"^Sur 8 semaines : dépense réelle d'environ 2\u202f8\d\d kcal par jour\. Ton niveau "
                                     r"« Modérément actif » colle\.$")

    def test_14_seuil_de_baisse_a_177_kcal(self):
        # Fable B1 dans l'état de l'appli : 8 semaines, mangé 1 800, dépense réelle 2 340 (écart d'environ −190)
        L = self.lundi()
        self.bilan(L - timedelta(days=56), jours=56, mange=1800, perte_28j=(2340 - 1800) * 28 / 7700)
        r = self.get(L)
        p = r["proposition"]
        self.assertIsNotNone(p, r["bilan"])
        self.assertEqual((p["sens"], p["vers"], p["seuil_kcal"]), (-1, "sedentaire", 177))
        self.assertTrue(-215 < p["ecart_kcal"] <= -177, p["ecart_kcal"])
        self.assertEqual(p["textes"]["titre"], "Tu dépenses moins que prévu")
        self.assertTrue(p["textes"]["texte"].startswith("Sur 8 semaines, tu as mangé 1\u202f800 kcal par jour en "
                                                        "moyenne et perdu "), p["textes"]["texte"])
        self.assertEqual(p["textes"]["puce"], "Bilan des 8 semaines")

    def test_15_bonus_moyen_sur_toute_la_fenetre(self):
        # Fable F7 : 8 semaines à 1 950, dépense observée d'environ 2 764 ; sans bonus, la hausse est proposée ;
        # 5 jours à +300 au début de la fenêtre (hors des 28 derniers jours) : 1 500 ÷ 56 = 27 kcal par jour comptés,
        # l'écart passe sous 215 : plus de hausse (moyenné sur les 28 derniers jours seulement : 0, hausse)
        L = self.lundi()
        self.bilan(L - timedelta(days=56), jours=56, mange=1950, perte_28j=811 * 28 / 7700)
        r = self.get(L, L)
        self.assertEqual((r["bilan"]["fenetre"], r["proposition"]["sens"]), (56, 1))
        self.sante({L - timedelta(days=k): 500 for k in range(1, 100)})
        self.sante({L - timedelta(days=k): 1450 for k in (47, 48, 49, 50, 51)})
        bonus = [self.db.jour(1, L - timedelta(days=k), L)["bonus_kcal"] for k in range(1, 57)]
        self.assertEqual(sorted(b for b in bonus if b), [300] * 5)
        r = self.get(L, L)
        self.assertAlmostEqual(r["bilan"]["bonus_moyen_kcal"], 1500 / 56)
        self.assertEqual(r["bilan"]["motif"], "palier_adapte")
        self.assertIsNone(r["proposition"])

    def test_16_dernier_niveau_dit_la_depense(self):
        # « Sédentaire » depuis 9 semaines, dépense réelle d'environ 2 000 pour 2 208 comptés : rien plus bas
        L = self.lundi()
        self.refait("sedentaire", L - timedelta(days=63))
        self.bilan(L - timedelta(days=56), jours=56, mange=1800, perte_28j=(2000 - 1800) * 28 / 7700)
        r = self.get(L, L)
        self.assertIsNone(r["proposition"])
        b = r["bilan"]
        self.assertEqual(b["motif"], "dernier_palier")
        self.assertRegex(b["texte"], r"^Sur 8 semaines : dépense réelle d'environ 2\u202f0\d\d kcal par jour\. Merlin "
                                     r"compte 2\u202f2\d\d\. Il n'y a pas de niveau plus bas\.$")


class InvariantsParJour(AvecSante):
    """L'état de l'appli, jour par jour, sur six semaines : un historique Santé irrégulier (jours sans donnée compris),
    des repas, un rattrapage accepté, puis un réglage refait (coefficient changé). Pour chaque jour : budget = objectif +
    bonus ; objectif = objectif de base − rattrapage ; bonus de 0 ou de 50 à 300, jamais de pénalité ; le bonus ne
    creuse jamais le déficit (plafond de 1 % du poids sur 7 jours, plancher d'un jour de plan) ; le jour, la semaine et
    le journal disent les mêmes chiffres ; un jour passé garde son objectif de base quand le coefficient change."""

    def etat(self, du, au, a):
        return {x["date"]: x for x in service.journal(self.db, 1, du, au, aujourdhui=a)["jours"]}

    def test_1_six_semaines(self):
        a = auj()
        du = a - timedelta(days=41)
        valeurs = [None if k % 9 == 4 else 250 + (k * 137) % 1300 for k in range(70)]
        self.sante({du - timedelta(days=28) + timedelta(days=k): v for k, v in enumerate(valeurs)})
        for k in range(0, 42, 3):  # sous l'objectif : aucun excès, sauf hier
            self.mange(du + timedelta(days=k), 1300 + (k * 53) % 500, "midi")
        hier = a - timedelta(days=1)
        self.mange(hier, self.objectif_base() + 1300, "soir")
        self.assertEqual(self.db.proposition_rattrapage(1, a)["type"], "plan")
        self.db.decider_rattrapage(1, hier, "accepte", a)
        avant = self.etat(du, a + timedelta(days=6), a)
        self.refait("modere", a - timedelta(days=10))
        apres = self.etat(du, a + timedelta(days=6), a)
        semaine = {x["date"]: x for x in self.db.semaine(1, a + timedelta(days=6), n=49, aujourdhui=a)}
        plafond_7j = calcul.PLAFOND_PCT * 87 * calcul.KCAL_PAR_KG
        dates = sorted(apres)
        for i, d in enumerate(dates):
            x = apres[d]
            with self.subTest(jour=d):
                self.assertTrue(x["bonus_kcal"] == 0 or calcul.BONUS_MIN <= x["bonus_kcal"] <= calcul.BONUS_MAX)
                self.assertEqual(x["bonus_kcal"] % calcul.ARRONDI, 0)
                self.assertAlmostEqual(x["budget_kcal"], x["objectif_kcal"] + x["bonus_kcal"])
                self.assertAlmostEqual(x["objectif_kcal"], x["cible_base_kcal"] + x["ajustement_kcal"])
                self.assertEqual(x["cible_kcal"], x["budget_kcal"])
                self.assertGreaterEqual(x["budget_kcal"], x["objectif_kcal"])
                self.assertLessEqual(x["depense_kcal"] - x["budget_kcal"], x["depense_kcal"] - x["objectif_kcal"])
                if x["ajustement_kcal"]:
                    self.assertGreaterEqual(x["budget_kcal"] + 1e-9, max(calcul.PLANCHER_ABS,
                                                                         x["depense_kcal"] - calcul.DEFICIT_JOUR_MAX) - 1)
                if i >= 6:
                    sept = [apres[e] for e in dates[i - 6:i + 1]]
                    self.assertLessEqual(sum(y["depense_kcal"] - y["budget_kcal"] for y in sept), plafond_7j + 7)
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
        self.assertGreater(sum(x["bonus_kcal"] for x in apres.values()), 0)
        self.assertTrue(any(x["ajustement_kcal"] for x in apres.values()))


if __name__ == "__main__":
    unittest.main()
