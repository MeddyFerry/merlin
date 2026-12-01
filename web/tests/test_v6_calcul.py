"""Lot web v6 (Meddy, Telegram du 01/12/2026), point 4 : rattraper un excès. Fonctions pures de `calcul.py`.

« Quand un jour passé dépasse son objectif, Merlin propose (une fois, sans culpabiliser) « Rattraper sur les prochains
jours ? » avec un plan : l'excès réparti sur 2 à 4 jours suivants, au plus 300 kcal de moins par jour, jamais sous le
métabolisme de base (Mifflin-St Jeor), et le déficit total de la semaine reste plafonné à 1 % du poids (7 700 kcal/kg) ;
l'excès qui ne tient pas dans ces bornes est simplement abandonné, et l'écran le dit. »

  cd web && python3 -m unittest tests.test_v6_calcul -v
"""
import random
import unittest
from datetime import date, timedelta

from merlin_web import calcul

LUNDI = date(2026, 11, 30)  # un lundi
GENEREUX = dict(cible_kcal=2500.0, mb_kcal=1800.0, poids_kg=87.0)  # 700 kcal de marge au-dessus du métabolisme


def kcal(plan):
    return [round(j["kcal"], 6) for j in plan["jours"]]


class Repartition(unittest.TestCase):
    def test_1_deux_jours_au_moins(self):
        p = calcul.plan_rattrapage(450, LUNDI, **GENEREUX)
        self.assertEqual(kcal(p), [225, 225])
        self.assertEqual([j["date"] for j in p["jours"]], ["2026-11-30", "2026-12-01"])
        self.assertAlmostEqual(p["total_kcal"], 450)
        self.assertAlmostEqual(p["abandonne_kcal"], 0)
        self.assertEqual(p["limites"], [])

    def test_2_petit_exces_sur_deux_jours(self):
        self.assertEqual(kcal(calcul.plan_rattrapage(100, LUNDI, **GENEREUX)), [50, 50])

    def test_3_le_nombre_de_jours_suit_l_exces(self):
        self.assertEqual(kcal(calcul.plan_rattrapage(750, LUNDI, **GENEREUX)), [250, 250, 250])  # 3 jours
        self.assertEqual(kcal(calcul.plan_rattrapage(1000, LUNDI, **GENEREUX)), [250, 250, 250, 250])  # 4 jours

    def test_4_trois_cents_par_jour_au_plus_et_le_reste_abandonne(self):
        p = calcul.plan_rattrapage(1500, LUNDI, **GENEREUX)
        self.assertEqual(kcal(p), [300, 300, 300, 300])  # jamais plus de 4 jours
        self.assertAlmostEqual(p["total_kcal"], 1200)
        self.assertAlmostEqual(p["abandonne_kcal"], 300)
        self.assertEqual(p["limites"], ["jour"])

    def test_5_rien_a_rattraper(self):
        for e in (0, -50, None):
            with self.subTest(exces=e):
                p = calcul.plan_rattrapage(e, LUNDI, **GENEREUX)
                self.assertEqual((p["jours"], p["total_kcal"], p["abandonne_kcal"]), ([], 0, 0))


class Bornes(unittest.TestCase):
    def test_1_jamais_sous_le_metabolisme_de_base(self):
        # 100 kcal de marge par jour : ce qu'un jour ne prend pas passe aux suivants, jusqu'à 4 jours
        p = calcul.plan_rattrapage(450, LUNDI, cible_kcal=1900, mb_kcal=1800, poids_kg=87)
        self.assertEqual(kcal(p), [100, 100, 100, 100])
        self.assertAlmostEqual(p["abandonne_kcal"], 50)
        self.assertEqual(p["limites"], ["metabolisme"])

    def test_2_cible_deja_sous_le_metabolisme(self):
        """Le profil de Meddy (perdre, 87 kg) : cible 1 812 kcal, métabolisme 1 840 : rien ne se rattrape."""
        r = calcul.valider_reglage(dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger",
                                        objectif="perdre", poids_vise_kg=77))
        c = calcul.calculer(r, LUNDI)
        self.assertLess(c["cible_kcal"], c["mb"])
        p = calcul.plan_rattrapage(400, LUNDI, cible_kcal=c["cible_kcal"], mb_kcal=c["mb"], poids_kg=87,
                                   deficit_jour_kcal=c["dej"] - c["cible_kcal"])
        self.assertEqual(p["jours"], [])
        self.assertAlmostEqual(p["abandonne_kcal"], 400)
        self.assertIn("metabolisme", p["limites"])

    def test_3_deficit_de_la_semaine_plafonne_a_un_pour_cent_du_poids(self):
        # 70 kg : 1 % = 0,7 kg = 5 390 kcal ; 700 kcal de déficit par jour déjà prévus = 4 900 ; reste 490 pour la semaine
        self.assertAlmostEqual(calcul.deficit_semaine_max(70), 5390)
        p = calcul.plan_rattrapage(900, LUNDI, cible_kcal=2500, mb_kcal=1500, poids_kg=70, deficit_jour_kcal=700)
        self.assertEqual(kcal(p), [122.5, 122.5, 122.5, 122.5])  # réparti à parts égales, sous le plafond
        self.assertAlmostEqual(p["abandonne_kcal"], 410)
        self.assertEqual(p["limites"], ["semaine"])

    def test_4_deux_semaines_deux_plafonds(self):
        samedi = LUNDI + timedelta(days=5)
        p = calcul.plan_rattrapage(900, samedi, cible_kcal=2500, mb_kcal=1500, poids_kg=70, deficit_jour_kcal=700)
        # samedi et dimanche : 490 au plus dans la semaine du 30/11 ; lundi et mardi : la semaine suivante a ses 490
        self.assertEqual([j["date"] for j in p["jours"]], ["2026-12-05", "2026-12-06", "2026-12-07", "2026-12-08"])
        self.assertEqual(kcal(p), [225, 225, 225, 225])
        self.assertAlmostEqual(p["total_kcal"], 900)
        p = calcul.plan_rattrapage(1100, samedi, cible_kcal=2500, mb_kcal=1500, poids_kg=70, deficit_jour_kcal=700)
        self.assertEqual(kcal(p), [245, 245, 245, 245])  # chaque semaine bute sur ses 490
        self.assertAlmostEqual(p["abandonne_kcal"], 120)
        self.assertEqual(p["limites"], ["semaine"])

    def test_5_un_autre_rattrapage_compte(self):
        autres = [(LUNDI, 200.0), (LUNDI + timedelta(days=1), 200.0)]
        p = calcul.plan_rattrapage(450, LUNDI, **GENEREUX, autres=autres)
        # 300 par jour au plus, tous rattrapages confondus : 100 le lundi et le mardi ; le moins de jours possible, donc
        # le reste mercredi
        self.assertEqual(kcal(p), [100, 100, 250])
        self.assertEqual(p["limites"], ["jour"])
        aj = calcul.ajustements([p, {"jours": [{"date": "2026-11-30", "kcal": 200.0}]}])
        self.assertAlmostEqual(aj["2026-11-30"], 300)

    def test_6_proprietes(self):
        """Sur 2 000 cas tirés au hasard : jamais plus de 4 jours ni de 300 kcal par jour, jamais sous le métabolisme,
        jamais plus que l'excès, la semaine sous 1 % du poids, rien de négatif, total + abandon = excès."""
        hasard = random.Random(6)
        for _ in range(2000):
            poids = hasard.uniform(45, 160)
            mb = hasard.uniform(1100, 2200)
            cible = mb + hasard.uniform(-300, 900)
            deficit = hasard.uniform(0, 900)
            exces = hasard.uniform(1, 3000)
            debut = LUNDI + timedelta(days=hasard.randrange(7))
            p = calcul.plan_rattrapage(exces, debut, cible_kcal=cible, mb_kcal=mb, poids_kg=poids, deficit_jour_kcal=deficit)
            self.assertLessEqual(len(p["jours"]), 4)
            self.assertAlmostEqual(p["total_kcal"] + p["abandonne_kcal"], exces, places=6)
            semaines = {}
            for j in p["jours"]:
                d = date.fromisoformat(j["date"])
                self.assertTrue(debut <= d <= debut + timedelta(days=3))
                self.assertGreater(j["kcal"], 0)
                self.assertLessEqual(j["kcal"], 300 + 1e-9)
                self.assertGreaterEqual(cible - j["kcal"], mb - 1e-9)
                lundi = d - timedelta(days=d.weekday())
                semaines[lundi] = semaines.get(lundi, 0) + j["kcal"]
            for total in semaines.values():
                self.assertLessEqual(7 * deficit + total, max(calcul.deficit_semaine_max(poids), 7 * deficit) + 1e-6)


if __name__ == "__main__":
    unittest.main()
