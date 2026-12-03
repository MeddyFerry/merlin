"""Lot web v7 (Meddy, Telegram du 03/12/2026 : « un double mécanisme journalier et hebdo »), fonctions pures.

1. Bonus d'activité du jour (`calcul.bonus_activite`) : une part de l'écart entre l'énergie active du jour (Apple
   Santé) et sa moyenne des jours d'avant, jamais négatif, plafonné ; zéro, avec sa cause, quand les données manquent,
   sont périmées, ou quand l'historique est trop court.
2. Budget du jour (`calcul.budget_jour`) : objectif de base − rattrapage + bonus ; les garde-fous (plancher, plafond
   de 1 % du poids par semaine) se lisent sur la dépense réelle, bonus compris.
3. Recalage hebdomadaire du coefficient (`calcul.proposition_recalage`) : le palier voisin, seulement si l'écart est
   net, au plus un palier toutes les deux semaines, sans aller-retour.

Les valeurs (part, plafond, fenêtre…) sont des paramètres nommés de `calcul.py` : les tests les lisent, ils ne les
recopient pas.

  cd web && python3 -m unittest tests.test_v7_calcul -v
"""
import unittest
from datetime import date, timedelta

from merlin_web import calcul

MB = calcul.metabolisme_base(87, 180, 32, "homme")  # 1 840 kcal
LUNDI = date(2026, 12, 7)
J = date(2026, 12, 3)


def hist(v, n=None):
    """Historique de ``n`` jours (fenêtre de référence par défaut) à la valeur ``v`` (None : pas de donnée)."""
    return [v] * (calcul.REFERENCE_JOURS if n is None else n)


def bonus(active, historique, **k):
    k.setdefault("jour", J)
    k.setdefault("aujourd_hui", J)
    k.setdefault("derniere_donnee", J if active is not None else J - timedelta(days=1))
    k.setdefault("sante_reliee", True)
    return calcul.bonus_activite(active, historique, **k)


class BonusActivite(unittest.TestCase):
    def test_1_parametres_nommes_et_bornes(self):
        self.assertTrue(0 < calcul.BONUS_PART <= 1)
        self.assertGreater(calcul.BONUS_PLAFOND, 0)
        self.assertGreaterEqual(calcul.REFERENCE_JOURS, 7)
        self.assertTrue(1 <= calcul.REFERENCE_MIN_JOURS <= calcul.REFERENCE_JOURS)
        self.assertGreaterEqual(calcul.SANTE_PERIMEE_JOURS, 1)

    def test_2_jour_ordinaire_egal_a_la_moyenne(self):
        b = bonus(400, hist(400))
        self.assertEqual(b["kcal"], 0)
        self.assertEqual(b["cause"], "sous_la_reference")
        self.assertAlmostEqual(b["reference_kcal"], 400)

    def test_3_jour_tres_actif(self):
        b = bonus(400 + 300, hist(400))
        self.assertEqual(b["kcal"], round(calcul.BONUS_PART * 300))
        self.assertEqual(b["cause"], "bonus")
        self.assertFalse(b["plafonne"])
        self.assertEqual((b["active_kcal"], b["jours_reference"]), (700, calcul.REFERENCE_JOURS))

    def test_4_bonus_plafonne(self):
        b = bonus(400 + 5000, hist(400))
        self.assertEqual(b["kcal"], calcul.BONUS_PLAFOND)
        self.assertEqual(b["cause"], "plafonne")
        self.assertTrue(b["plafonne"])

    def test_5_jour_calme_jamais_de_penalite(self):
        b = bonus(50, hist(600))
        self.assertEqual(b["kcal"], 0)
        self.assertEqual(b["cause"], "sous_la_reference")

    def test_6_historique_court(self):
        court = [None] * (calcul.REFERENCE_JOURS - calcul.REFERENCE_MIN_JOURS + 1) + [400] * (calcul.REFERENCE_MIN_JOURS - 1)
        b = bonus(2000, court)
        self.assertEqual((b["kcal"], b["cause"]), (0, "historique_court"))
        assez = [None] * (calcul.REFERENCE_JOURS - calcul.REFERENCE_MIN_JOURS) + [400] * calcul.REFERENCE_MIN_JOURS
        self.assertGreater(bonus(800, assez)["kcal"], 0)

    def test_7_jours_sans_donnee_hors_de_la_moyenne(self):
        """Un jour sans donnée n'est pas un jour à zéro : il sort de la moyenne."""
        h = [None, 400] * (calcul.REFERENCE_JOURS // 2)
        if len(h) < calcul.REFERENCE_MIN_JOURS * 2:
            self.skipTest("fenêtre trop courte pour ce cas")
        b = bonus(400, h)
        self.assertAlmostEqual(b["reference_kcal"], 400)
        self.assertEqual(b["kcal"], 0)

    def test_8_donnees_absentes_perimees_ou_jamais_reliees(self):
        b = bonus(None, hist(400), derniere_donnee=J - timedelta(days=1))
        self.assertEqual((b["kcal"], b["cause"]), (0, "pas_de_donnees"))
        b = bonus(None, hist(400), derniere_donnee=J - timedelta(days=calcul.SANTE_PERIMEE_JOURS + 1))
        self.assertEqual((b["kcal"], b["cause"]), (0, "perimees"))
        b = bonus(None, hist(None), derniere_donnee=None, sante_reliee=False)
        self.assertEqual((b["kcal"], b["cause"]), (0, "sans_sante"))

    def test_9_jour_a_venir(self):
        b = bonus(900, hist(400), jour=J + timedelta(days=1))
        self.assertEqual((b["kcal"], b["cause"]), (0, "futur"))

    def test_10_valeur_illisible_ou_negative(self):
        for v in (float("nan"), float("inf"), -5):
            with self.subTest(v=v):
                b = bonus(v, hist(400))
                self.assertEqual(b["kcal"], 0)


class BudgetJour(unittest.TestCase):
    """budget_jour(objectif_base, retrait, bonus, depense, poids) : le budget et ce qui l'a borné."""

    def test_1_sans_bonus_ni_rattrapage(self):
        b = calcul.budget_jour(2080, 0, 0, 2530, 87)
        self.assertEqual((b["budget_kcal"], b["objectif_kcal"], b["bonus_kcal"]), (2080, 2080, 0))

    def test_2_bonus_ajoute_a_l_objectif(self):
        b = calcul.budget_jour(2080, 0, 200, 2530, 87)
        self.assertEqual((b["budget_kcal"], b["objectif_kcal"], b["bonus_kcal"]), (2280, 2080, 200))

    def test_3_le_rattrapage_se_prend_sur_l_objectif_de_base_jamais_sur_le_bonus(self):
        b = calcul.budget_jour(2530, 270, 200, 2530, 87)
        self.assertEqual(b["objectif_kcal"], 2530 - 270)
        self.assertEqual(b["bonus_kcal"], 200)
        self.assertEqual(b["budget_kcal"], 2530 - 270 + 200)


def proposition(moyenne, activite="leger", **k):
    k.setdefault("lundi", LUNDI)
    k.setdefault("dernier_changement", LUNDI - timedelta(days=60))
    return calcul.proposition_recalage(hist(moyenne, calcul.RECALAGE_JOURS), MB, activite, **k)


class Recalage(unittest.TestCase):
    def test_1_activite_implicite_croissante(self):
        valeurs = [calcul.activite_implicite(MB, a) for a in calcul.COEFFICIENTS]
        self.assertEqual(valeurs, sorted(valeurs))
        self.assertTrue(all(v >= 0 for v in valeurs))

    def test_2_ecart_net_vers_le_haut_palier_voisin(self):
        p = proposition(calcul.activite_implicite(MB, "tres") + 400)  # bien au-dessus : un seul palier quand même
        self.assertIsNotNone(p)
        self.assertEqual((p["de"], p["vers"], p["sens"]), ("leger", "modere", "plus"))

    def test_3_ecart_net_vers_le_bas(self):
        p = proposition(0)
        self.assertEqual((p["de"], p["vers"], p["sens"]), ("leger", "sedentaire", "moins"))

    def test_4_ecart_faible_rien(self):
        self.assertIsNone(proposition(calcul.activite_implicite(MB, "leger")))
        milieu = (calcul.activite_implicite(MB, "leger") + calcul.activite_implicite(MB, "modere")) / 2
        self.assertIsNone(proposition(milieu))  # à mi-chemin : pas net

    def test_5_bornes_des_paliers(self):
        self.assertIsNone(proposition(5000, "extreme"))
        self.assertIsNone(proposition(0, "sedentaire"))

    def test_6_un_palier_au_plus_toutes_les_deux_semaines(self):
        haut = calcul.activite_implicite(MB, "tres")
        recent = LUNDI - timedelta(days=calcul.RECALAGE_DELAI_JOURS - 1)
        self.assertIsNone(proposition(haut, dernier_changement=recent))
        assez = LUNDI - timedelta(days=calcul.RECALAGE_DELAI_JOURS)
        self.assertIsNotNone(proposition(haut, dernier_changement=assez))

    def test_7_pas_assez_de_jours(self):
        h = [None] * (calcul.RECALAGE_JOURS - calcul.RECALAGE_MIN_JOURS + 1) + [2000] * (calcul.RECALAGE_MIN_JOURS - 1)
        self.assertIsNone(calcul.proposition_recalage(h, MB, "leger", lundi=LUNDI, dernier_changement=None))

    def test_8_pas_d_aller_retour(self):
        """Revenir au palier qu'on vient de quitter demande un écart plus net encore (hystérésis) : un cas juste
        au-dessus du seuil normal vers le bas ne propose pas le retour."""
        seuil_bas = calcul.seuil_recalage(MB, "modere", "leger")
        p = proposition(seuil_bas - 1, "modere", precedent="leger",
                        dernier_changement=LUNDI - timedelta(days=calcul.RECALAGE_DELAI_JOURS))
        self.assertIsNone(p)
        loin = proposition(0, "modere", precedent="leger",
                           dernier_changement=LUNDI - timedelta(days=calcul.RECALAGE_DELAI_JOURS))
        self.assertEqual(loin["vers"], "leger")

    def test_9_seulement_un_lundi(self):
        with self.assertRaises(ValueError):
            proposition(2000, lundi=LUNDI + timedelta(days=1))

    def test_10_libelles_regroupes(self):
        for cle in ("puce", "infobulle", "recalage_titre_plus", "recalage_titre_moins", "accepter", "refuser",
                    "accepte", "refuse", "annule", "sans_sante", "pas_de_donnees", "perimees", "historique_court"):
            self.assertIn(cle, calcul.LIBELLES_V7, cle)


if __name__ == "__main__":
    unittest.main()
