"""Lot web v7, correctifs de la relecture en aveugle t_8494e6fb (expert), côté serveur : les sondes du relecteur
reprises comme tests (`relecture_expert_t_8494e6fb/essais/sonde3_cas.py` § P5, P6, P7, P11, `sonde4_base_v6.py`,
`sonde8b_annuler_plan_entame.py`), écrits avant le code.

- I2 : l'amorce de 14 jours se compte depuis le premier repas saisi, pas depuis la plus ancienne pesée (Apple Santé
  envoie des pesées d'avant Merlin) ; § P6.
- m1 : « Annuler » juste après un niveau accepté rend le plan de rattrapage entamé tel qu'il était (objectifs et plan
  identiques) ; sonde 8b, dans les deux sens.
- m3 : « Revenir à … » se défait (« Annuler » du bandeau, le jour même) : le niveau accepté, la décision, le gel et le
  plan de rattrapage reviennent tels qu'ils étaient.
- m4 : une donnée Santé tardive qui rend la journée J « très active » retire le plan (comme un jour J modifié) ; § P5.
- m5 : un plan écrit par la v6 (entrées sans bonus) ne se recalcule pas à la première lecture en v7 ; sonde 4.
- m6 : un plan vidé par un niveau accepté (objectif au plancher) est dit dans le bandeau ; § P7.
- m7 : des pesées assez nombreuses mais groupées disent ce qui manque : l'étalement ; § P11.

  cd web && python3 -m unittest tests.test_v7_correctifs -v
"""
import json
import tempfile
import threading
import unittest
import urllib.request
from datetime import date, timedelta
from pathlib import Path

from merlin_web import calcul, serveur
from merlin_web.donnees import Donnees
from merlin_web.recherche import Catalogue

from .fabrique import construire

D = date(2026, 12, 7)  # un lundi
HIER = D - timedelta(days=1)
SAUMON = "ciqual:26037"
MOTIF = [1, -1, 0.5, -0.5]
TABLES = ("journal", "pesee", "profil", "brouillon", "journal_corbeille", "rattrapage", "sante_jour", "sante_reception",
          "activite_jour", "recalage", "bonus_jour")
L = calcul.LIBELLES_V7


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.cat = Catalogue(construire(d))
        cls.db = Donnees(d / "merlin.db")

    @classmethod
    def tearDownClass(cls):
        cls.cat.fermer()
        cls.db.fermer()
        cls.tmp.cleanup()

    def remise(self, activite="leger", poids=87, jour=None):
        """Profil écrit le jour ``jour`` (200 jours avant D par défaut) ; le suivi commence ce jour-là, par un premier
        repas (I2 : c'est le premier repas saisi qui ouvre le suivi, plus la pesée du réglage)."""
        with self.db.reserve.connexion() as cx, cx:
            for t in TABLES:
                cx.execute(f"DELETE FROM {t} WHERE 1 = 1")
        r = calcul.valider_reglage(dict(poids_kg=poids, taille_cm=180, age=32, sexe="homme", activite=activite,
                                        objectif="perdre", poids_vise_kg=77))
        jour = jour or D - timedelta(days=200)
        self.db.ecrire_profil(1, r, calcul.calculer(r, D), jour=jour)
        self.mange(jour, 2000)

    def base(self):
        return round(self.db.lire_profil(1)["cible_kcal"])

    def mange(self, jour, kcal, auj=None):
        """Un repas de ``kcal`` kcal tout rond (saumon à 100 kcal pour 100 g)."""
        return self.db.ajouter(1, dict(self.cat.aliment(SAUMON), energie_kcal=100), kcal, "soir", jour,
                               aujourdhui=auj or D)

    def sante(self, jours):
        self.db.ecrire_sante(1, {k: {"energie_active_kcal": v} for k, v in jours.items()})

    def historique(self, v, avant, n=28):
        self.sante({avant - timedelta(days=k): v for k in range(1, n + 1)})

    def bilan(self, lundi, jours=28, mange_kcal=2000, perte_28j=2.9, pesees=None, bruit=0.3, depart=87.0):
        debut = lundi - timedelta(days=jours)
        for t in range(jours):
            self.mange(debut + timedelta(days=t), mange_kcal)
        for i, t in enumerate(range(jours) if pesees is None else pesees):
            self.db.ajouter_pesee(1, round(depart - perte_28j * t / 28 + bruit * MOTIF[i % 4], 4),
                                  debut + timedelta(days=t))

    def plans(self):
        with self.db.reserve.connexion() as cx:
            return [(r["jour_exces"], r["decision"], r["plan"], r["entrees"], r["note"], r["note_le"]) for r in
                    cx.execute("SELECT * FROM rattrapage WHERE user_id = 1 ORDER BY jour_exces")]

    def objectifs(self, du, au, auj):
        return [(k, round(v["cible_base_kcal"]), round(v["ajustement_kcal"]), round(v["objectif_kcal"]),
                 v["coefficient"]) for k, v in self.db.objectifs_jours(1, du, au, auj).items()]


class AmorceDepuisLePremierRepas(Base):
    """I2 : jours de suivi comptés depuis le premier repas saisi (relecture t_8494e6fb, sonde 3 § P6)."""

    def test_1_pesees_d_apple_sante_plus_anciennes_que_les_repas(self):
        self.remise(jour=D - timedelta(days=28))
        # pesées reçues d'Apple Santé pour les 60 jours d'avant, repas saisis depuis 28 jours seulement
        self.db.ecrire_sante(1, {D - timedelta(days=k): {"poids_kg": 90.0 - (60 - k) * 0.03} for k in range(60, 28, -2)})
        self.bilan(D, 28, 2000, 2.9)
        e = self.db.etat_recalage(1, D)
        self.assertEqual(e["bilan"]["motif"], "amorce")
        self.assertIsNone(e["proposition"])
        self.assertEqual(e["bilan"]["texte"], "Bilan des 4 semaines : disponible à partir du 21/12.")
        self.assertIsNone(self.db.proposition_recalage(1, D))

    def test_2_garde_sans_les_pesees_d_avant_le_meme_texte(self):
        self.remise(jour=D - timedelta(days=28))
        self.bilan(D, 28, 2000, 2.9)
        e = self.db.etat_recalage(1, D)
        self.assertEqual((e["bilan"]["motif"], e["bilan"]["texte"]),
                         ("amorce", "Bilan des 4 semaines : disponible à partir du 21/12."))

    def test_3_garde_repas_depuis_42_jours_la_proposition_vient(self):
        """Le premier repas 42 jours avant le lundi : amorce faite (Fable, H2), la proposition vient."""
        self.remise(jour=D - timedelta(days=42))  # premier repas 42 jours avant le lundi
        self.db.ecrire_sante(1, {D - timedelta(days=k): {"poids_kg": 90.0} for k in range(90, 60, -3)})
        self.bilan(D, 28, 2000, 2.9)
        e = self.db.etat_recalage(1, D)
        self.assertEqual(e["bilan"]["motif"], "proposition")
        self.assertEqual((e["proposition"]["de"], e["proposition"]["vers"]), ("leger", "modere"))


class AnnulerRendLePlanEntame(Base):
    """m1 : sonde 8b du relecteur. Plan accepté dimanche (jour 1 sur 2 passé), niveau voisin accepté lundi, puis
    « Annuler » : objectifs et plan identiques à ceux d'avant le niveau accepté."""

    def scenario(self, perte):
        self.remise(activite="modere")
        debut = D - timedelta(days=56)
        sam = D - timedelta(days=2)
        for t in range(55):
            self.mange(debut + timedelta(days=t), 1850)
        for t in range(56):
            self.db.ajouter_pesee(1, round(92.0 - perte * t / 28 + 0.3 * MOTIF[t % 4], 4), debut + timedelta(days=t))
        self.mange(sam, 784, HIER)  # samedi : 2 634, 500 au-dessus de l'objectif (2 134)
        p = self.db.proposition_rattrapage(1, HIER)
        self.assertEqual((p["type"], p["exces_kcal"]), ("plan", 500))
        self.db.decider_rattrapage(1, sam, "accepte", HIER)
        self.mange(HIER, 1884, HIER)
        avant = (self.objectifs(HIER, D + timedelta(days=3), D), self.plans())
        pr = self.db.etat_recalage(1, D)["proposition"]
        self.assertIsNotNone(pr)
        self.db.decider_recalage(1, D, "accepte", D)
        self.assertNotEqual(self.objectifs(HIER, D + timedelta(days=3), D), avant[0])  # le niveau a changé
        r = self.db.annuler_recalage(1, D, D, defaire=True)
        self.assertIsNotNone(r)
        self.assertEqual(self.db.lire_profil(1)["reglage"]["activite"], "modere")
        self.assertEqual(self.objectifs(HIER, D + timedelta(days=3), D), avant[0])
        self.assertEqual(self.plans(), avant[1])
        # le lendemain, rien ne bouge non plus (le plan n'est pas recalculé après coup)
        self.assertEqual(self.objectifs(HIER, D + timedelta(days=3), D + timedelta(days=1)), avant[0])
        self.assertEqual(self.db.notes_rattrapage(1, D), [])

    def test_1_niveau_du_dessous_puis_annuler(self):
        self.scenario(0.9)

    def test_2_niveau_du_dessus_puis_annuler(self):
        self.scenario(4.6)


class RevenirSeDefait(Base):
    """m3 : « Revenir à … » a son « Annuler » (même règle que partout ailleurs) ; défait, tout revient."""

    def accepte(self):
        self.remise()
        self.bilan(D, 28, 2000, 2.9)
        self.db.decider_recalage(1, D, "accepte", D)
        self.assertEqual(self.db.lire_profil(1)["reglage"]["activite"], "modere")

    def test_1_revenir_puis_annuler(self):
        self.accepte()
        j = D + timedelta(days=2)
        avant = (self.objectifs(D, D + timedelta(days=5), j), self.db.decision_recalage(1, D),
                 self.db.recalage_annulable(1, j))
        r = self.db.annuler_recalage(1, D, j)
        self.assertEqual(r["decision"], "annule")
        self.assertEqual(self.db.lire_profil(1)["reglage"]["activite"], "leger")
        x = self.db.annuler_recalage(1, D, j, defaire=True)
        self.assertIsNotNone(x)
        self.assertEqual(x["decision"], "accepte")
        self.assertEqual(x["texte"], L["revenir_annule"].format(
            libelle_vers="Modérément actif", objectif_vers=calcul._entier_fr(self.base())))
        self.assertEqual(self.db.lire_profil(1)["reglage"]["activite"], "modere")
        self.assertEqual(self.db.decision_recalage(1, D), avant[1])  # décision et gel d'avant
        self.assertEqual(self.db.recalage_annulable(1, j), avant[2])  # « Revenir à … » de nouveau possible
        self.assertEqual(self.objectifs(D, D + timedelta(days=5), j), avant[0])

    def test_2_revenir_puis_annuler_rend_le_plan_en_cours(self):
        self.accepte()
        mardi, mercredi = D + timedelta(days=1), D + timedelta(days=2)
        self.mange(mardi, self.base() + 900, mercredi)
        self.db.decider_rattrapage(1, mardi, "accepte", mercredi)
        jeudi = D + timedelta(days=3)
        self.mange(mercredi, 1500, jeudi)
        avant = (self.objectifs(mercredi, D + timedelta(days=6), jeudi), self.plans())
        self.assertTrue(any(a for _, _, a, _, _ in avant[0][:2]))  # un plan entamé
        self.db.annuler_recalage(1, D, jeudi)
        self.assertNotEqual(self.objectifs(mercredi, D + timedelta(days=6), jeudi), avant[0])
        self.assertIsNotNone(self.db.annuler_recalage(1, D, jeudi, defaire=True))
        self.assertEqual(self.objectifs(mercredi, D + timedelta(days=6), jeudi), avant[0])
        self.assertEqual(self.plans(), avant[1])

    def test_3_pas_le_lendemain(self):
        self.accepte()
        j = D + timedelta(days=2)
        self.db.annuler_recalage(1, D, j)
        self.assertIsNone(self.db.annuler_recalage(1, D, j + timedelta(days=1), defaire=True))
        self.assertEqual(self.db.decision_recalage(1, D)["decision"], "annule")


class JourneeDevenueTresActive(Base):
    """m4 : sonde 3 § P5. Plan accepté sur un jour à bonus plafonné ; la montre envoie ensuite une valeur bien plus
    haute : la journée devient « exceptionnelle » (Fable : pas de rattrapage), le plan est retiré et le bandeau le dit."""

    def test_1_plan_retire(self):
        self.remise()
        self.historique(500, HIER)
        self.sante({HIER: 1100})
        self.mange(HIER, self.base() + 300 + 600)
        p = self.db.proposition_rattrapage(1, D)
        self.assertEqual((p["type"], p["exces_kcal"], p["bonus_kcal"]), ("plan", 600, 300))
        self.db.decider_rattrapage(1, HIER, "accepte", D)
        self.assertEqual([a["rattrape"] for a in self.db.rattrapages_actifs(1, D)], [600])
        self.sante({HIER: 3300})
        j = self.db.jour(1, HIER, D)
        self.assertTrue(j["journee_exceptionnelle"])
        self.assertEqual(self.db.rattrapages_actifs(1, D), [])
        self.assertEqual(self.db.notes_rattrapage(1, D), [{"type": "retire", "jour_exces": HIER.isoformat()}])
        self.assertEqual(round(self.db.jour(1, D, D)["objectif_kcal"]), self.base())

    def test_2_garde_bonus_plafonne_ordinaire_plan_garde(self):
        """Une autre valeur plafonnée qui ne rend pas la journée exceptionnelle : le plan ne bouge pas."""
        self.remise()
        self.historique(500, HIER)
        self.sante({HIER: 1100})
        self.mange(HIER, self.base() + 300 + 600)
        self.db.decider_rattrapage(1, HIER, "accepte", D)
        avant = self.plans()
        self.sante({HIER: 1200})  # crédit plein 350 : toujours plafonné à 300, excès hors bonus 900 − 350 ≥ 300
        self.db.jour(1, D, D)
        self.assertEqual(self.plans(), avant)
        self.assertEqual(self.db.notes_rattrapage(1, D), [])


class PlanEcritParLaV6(Base):
    """m5 : sonde 4 du relecteur. Un plan accepté sous la v6 (entrées sans bonus : consommé, base, dépense, poids)
    garde ses chiffres à la première lecture en v7, même si Apple Santé donne un bonus au jour J ; il ne se recalcule
    que si ses propres entrées changent. Le plan v6 est écrit ici tel que la v6 l'écrivait (même table, schéma 7 → 8 :
    colonnes inchangées) ; la sonde du relecteur, rejouée dans les preuves, passe par une vraie base v6."""

    def plan_v6(self):
        self.remise()
        self.sante({HIER - timedelta(days=k): 500 for k in range(1, 29)})
        self.sante({HIER: 1100})  # sous la v7 : bonus 300
        base = self.db._base_rattrapage(self.db.lire_profil(1))
        self.mange(HIER, base["base"] + 700)
        p = calcul.plan_rattrapage(base["base"] + 700, base["base"], [base["base"]], base["depense"], base["poids"])
        plan = [{"date": (D + timedelta(days=x["jour"] - 1)).isoformat(), "reduction": x["reduction"],
                 "objectif_base": x["objectif_base"]} for x in p["jours"]]
        self.assertEqual(sum(x["reduction"] for x in plan), 700)
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("INSERT INTO rattrapage(user_id, jour_exces, decision, debut, le, plan, entrees, remplace) "
                       "VALUES (1, ?, 'accepte', ?, '2026-12-07T08:00:00+00:00', ?, ?, NULL)",
                       (HIER.isoformat(), D.isoformat(), json.dumps(plan),
                        json.dumps({"consomme": base["base"] + 700, **base})))
        return base, plan

    def test_1_premiere_lecture_rien_ne_change(self):
        base, plan = self.plan_v6()
        avant = self.plans()
        j = self.db.jour(1, D, D)
        self.assertEqual(self.db.jour(1, HIER, D)["bonus_kcal"], 300)
        self.assertEqual(round(j["ajustement_kcal"]), -plan[0]["reduction"])
        self.assertEqual(self.plans(), avant)
        self.assertEqual(self.db.notes_rattrapage(1, D), [])
        a = self.db.rattrapages_actifs(1, D)
        self.assertEqual((a[0]["rattrape"], a[0]["jours_total"]), (700, len(plan)))

    def test_2_garde_jour_j_corrige_le_plan_se_recalcule(self):
        """Ses propres entrées changent (J corrigé) : recalcul, avec la règle v7 (bonus compris)."""
        base, plan = self.plan_v6()
        self.mange(HIER, 100)
        self.db.jour(1, D, D)
        a = self.db.rattrapages_actifs(1, D)
        self.assertEqual(a[0]["rattrape"], 500)  # 800 − bonus 300
        self.assertEqual(self.db.notes_rattrapage(1, D), [{"type": "mis_a_jour", "jour_exces": HIER.isoformat()}])


class PlanVideParUnNiveau(Base):
    """m6 : sonde 3 § P7. Plan de rattrapage en cours, niveau du dessous accepté : l'objectif tombe au plancher, le plan
    n'a plus de marge ; le bandeau dit pourquoi il s'arrête."""

    def test_1_le_bandeau_le_dit(self):
        self.remise()
        self.bilan(D, 28, 1850, 0.9)
        self.mange(HIER, 900)  # dimanche : 2 750
        p = self.db.proposition_rattrapage(1, D)
        self.assertEqual(p["type"], "plan")
        self.db.decider_rattrapage(1, HIER, "accepte", D)
        pr = self.db.etat_recalage(1, D)["proposition"]
        self.assertEqual((pr["de"], pr["vers"]), ("leger", "sedentaire"))
        r = self.db.decider_recalage(1, D, "accepte", D)
        self.assertEqual(self.db.rattrapages_actifs(1, D), [])
        self.assertEqual(r["texte"], pr["textes"]["accepte"] + L["rattrapage_arrete"].format(jour="06/12"))
        self.assertNotIn(L["rattrapage_recalcule"].format(jour="06/12"), r["texte"])

    def test_2_garde_plan_recalcule_dit_recalcule(self):
        """Le niveau du dessus : le plan continue, recalculé (texte d'avant)."""
        self.remise()
        self.bilan(D, 28, 2000, 2.9)
        self.mange(HIER, 900)
        self.db.decider_rattrapage(1, HIER, "accepte", D)
        pr = self.db.etat_recalage(1, D)["proposition"]
        r = self.db.decider_recalage(1, D, "accepte", D)
        self.assertTrue(self.db.rattrapages_actifs(1, D))
        self.assertEqual(r["texte"], pr["textes"]["accepte"] + L["rattrapage_recalcule"].format(jour="06/12"))


class PeseesGroupees(Base):
    """m7 : sonde 3 § P11. Assez de pesées mais groupées : c'est l'étalement qui manque, le texte le dit."""

    def test_1_dix_pesees_sur_dix_jours(self):
        self.remise()
        self.bilan(D, 28, 2000, 2.9, pesees=list(range(10)))
        b = self.db.etat_recalage(1, D)["bilan"]
        self.assertEqual(b["motif"], "pesees_insuffisantes")
        self.assertEqual(b["texte"], L["pesees_groupees"])
        self.assertNotIn("10 sur 8", b["texte"])

    def test_2_garde_sept_pesees_le_texte_de_fable(self):
        self.remise()
        self.bilan(D, 28, 2000, 2.9, pesees=[0, 4, 8, 12, 16, 20, 24])
        self.assertEqual(self.db.etat_recalage(1, D)["bilan"]["texte"],
                         "Bilan des 4 semaines : il manque des pesées (7 sur 8, étalées sur 3 semaines).")

    def test_3_libelle(self):
        self.assertEqual(L["pesees_groupees"], "Bilan des 4 semaines : tes pesées doivent s'étaler sur au moins 3 "
                                               "semaines.")


class RevenirSeDefaitParLAPI(Base):
    """m3 par l'API : POST /api/recalage/annuler {defaire: true} après « Revenir à … » rend 200 et le texte."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.srv = serveur.creer_serveur("127.0.0.1", 0, cls.cat, cls.db, journal=False)
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        super().tearDownClass()

    def post(self, chemin, corps):
        req = urllib.request.Request(self.url + chemin, data=json.dumps(corps).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())

    def test_1_revenir_puis_annuler(self):
        from unittest import mock
        self.remise()
        self.bilan(D, 28, 2000, 2.9)
        self.db.decider_recalage(1, D, "accepte", D)
        j = D + timedelta(days=1)
        with mock.patch.object(self.srv, "aujourdhui", lambda: j):
            s, r = self.post("/api/recalage/annuler", {"lundi": D.isoformat()})
            self.assertEqual((s, r["annule"]["decision"]), (200, "annule"))
            self.assertIsNone(r["annulable"])
            s, r = self.post("/api/recalage/annuler", {"lundi": D.isoformat(), "defaire": True})
            self.assertEqual((s, r["annule"]["decision"]), (200, "accepte"))
            self.assertTrue(r["texte"].startswith("Niveau « Modérément actif » gardé."))
            self.assertEqual(r["profil"]["reglage"]["activite"], "modere")
            self.assertEqual(r["annulable"]["texte"], "Revenir à « Légèrement actif »")


if __name__ == "__main__":
    unittest.main()
