"""Cible du jour : valeurs de référence calculées à la main (consigne de Meddy du 26/11/2026).

Homme, 87 kg, 180 cm, 32 ans : MB = 10×87 + 6,25×180 − 5×32 + 5 = 1 840 kcal ;
légèrement actif : DEJ = 1 840 × 1,375 = 2 530 kcal.
"""
import unittest
from datetime import date

from merlin_web import calcul
from merlin_web.calcul import ReglageInvalide

AUJ = date(2026, 11, 26)


def reglage(**k):
    base = dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger",
                objectif="perdre", poids_vise_kg=77)
    base.update(k)
    return calcul.valider_reglage(base)


class Metabolisme(unittest.TestCase):
    def test_homme_reference_meddy(self):
        self.assertEqual(calcul.metabolisme_base(87, 180, 32, "homme"), 1840.0)

    def test_femme(self):
        # 10×60 + 6,25×165 − 5×40 − 161 = 1 270,25
        self.assertAlmostEqual(calcul.metabolisme_base(60, 165, 40, "femme"), 1270.25)

    def test_coefficients_activite(self):
        self.assertEqual(calcul.COEFFICIENTS, {"sedentaire": 1.2, "leger": 1.375, "modere": 1.55,
                                               "tres": 1.725, "extreme": 1.9})
        self.assertAlmostEqual(calcul.depense_journaliere(1840, "leger"), 2530.0)
        self.assertAlmostEqual(calcul.depense_journaliere(1840, "sedentaire"), 2208.0)
        self.assertAlmostEqual(calcul.depense_journaliere(1840, "extreme"), 3496.0)


class Cible(unittest.TestCase):
    def test_perte_rythme_par_defaut(self):
        r = calcul.calculer(reglage(), AUJ)
        self.assertEqual(r["mb"], 1840.0)
        self.assertEqual(r["coefficient"], 1.375)
        self.assertAlmostEqual(r["dej"], 2530.0)
        # 0,75 % de 87 kg = 0,6525 kg/sem × 7 700 / 7 = 717,75 kcal/j
        self.assertAlmostEqual(r["ajustement"], -717.75)
        self.assertAlmostEqual(r["cible_kcal"], 1812.25)
        self.assertFalse(r["plancher_applique"])
        self.assertAlmostEqual(r["variation_kg_semaine"], -0.6525)

    def test_pas_d_arrondi_dans_le_calcul(self):
        r = calcul.calculer(reglage(), AUJ)
        self.assertNotEqual(r["cible_kcal"], round(r["cible_kcal"]))

    def test_deficit_borne_a_1_pourcent(self):
        r = calcul.calculer(reglage(rythme_pct=3.0), AUJ)
        self.assertEqual(r["rythme_pct"], 1.0)
        # 1 % de 87 kg = 0,87 kg/sem × 7 700 / 7 = 957 kcal/j
        self.assertAlmostEqual(r["ajustement"], -957.0)
        self.assertAlmostEqual(r["cible_kcal"], 1573.0)

    def test_plancher(self):
        # femme 60 kg, 165 cm, 40 ans, sédentaire : DEJ 1 524,3 ; 0,75 % → −495 → 1 029,3 < 1 200
        r = calcul.calculer(reglage(poids_kg=60, taille_cm=165, age=40, sexe="femme", activite="sedentaire",
                                    poids_vise_kg=55), AUJ)
        self.assertAlmostEqual(r["dej"], 1524.3)
        self.assertTrue(r["plancher_applique"])
        self.assertEqual(r["cible_kcal"], 1200.0)
        self.assertAlmostEqual(r["ajustement"], -324.3)

    def test_garder(self):
        r = calcul.calculer(reglage(objectif="garder", poids_vise_kg=None), AUJ)
        self.assertAlmostEqual(r["cible_kcal"], 2530.0)
        self.assertEqual(r["ajustement"], 0.0)
        self.assertIsNone(r["date_visee"])
        self.assertEqual(r["poids_vise_kg"], 87)

    def test_prise_de_muscle(self):
        r = calcul.calculer(reglage(objectif="muscle", poids_vise_kg=90), AUJ)
        # 0,25 % de 87 kg = 0,2175 kg/sem × 1 100 = 239,25 kcal/j
        self.assertAlmostEqual(r["ajustement"], 239.25)
        self.assertAlmostEqual(r["cible_kcal"], 2769.25)

    def test_date_visee(self):
        r = calcul.calculer(reglage(), AUJ)
        # 10 kg à 0,6525 kg/sem = 15,33 sem = 107,3 j → 108 j après le 26/11/2026
        self.assertEqual(r["date_visee"], "2027-03-14")

    def test_proteines(self):
        self.assertAlmostEqual(calcul.calculer(reglage(), AUJ)["proteines_g"], 1.8 * 77)
        self.assertAlmostEqual(calcul.calculer(reglage(objectif="garder", poids_vise_kg=None), AUJ)["proteines_g"],
                               1.8 * 87)


class Validation(unittest.TestCase):
    def test_refus(self):
        for k in (dict(poids_kg=10), dict(taille_cm=300), dict(age=12), dict(sexe="autre"),
                  dict(activite="beaucoup"), dict(objectif="voler"), dict(poids_vise_kg=90),
                  dict(objectif="muscle", poids_vise_kg=80), dict(poids_vise_kg=50),
                  dict(poids_kg="abc"), dict(poids_kg=True), dict(poids_kg=float("nan"))):
            with self.subTest(k=k), self.assertRaises(ReglageInvalide):
                reglage(**k)

    def test_poids_vise_sous_imc_18_5_refuse(self):
        # 180 cm : IMC 18,5 = 59,9 kg
        with self.assertRaises(ReglageInvalide):
            reglage(poids_vise_kg=59)
        self.assertEqual(reglage(poids_vise_kg=60).poids_vise_kg, 60)

    def test_champ_manquant(self):
        with self.assertRaises(ReglageInvalide):
            calcul.valider_reglage({"poids_kg": 80})


if __name__ == "__main__":
    unittest.main()
