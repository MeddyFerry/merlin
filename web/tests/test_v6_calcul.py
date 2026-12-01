"""Lot web v6, point 4 : rattraper un excès. Fonction pure `calcul.plan_rattrapage`.

Règle tranchée par Fable (carte t_09b2930e, 01/12/2026, décision finale ; ordre de Meddy du 01/12 soir, carte
t_80e4c39d) : elle remplace la règle provisoire du lot (plancher au métabolisme de base, semaine du lundi au dimanche,
plusieurs plans cumulés), dont ce fichier testait les chiffres. Seuil 300 kcal sur l'objectif de base ; au plus
300 kcal de moins par jour, sur 2 à 4 jours ; plancher max(1 500, dépense − 1 000) ; plafond de 1 % du poids sur les
7 jours qui commencent au premier jour du plan ; moins de 200 kcal rattrapables : pas de plan. Ses 14 cas sont dans
test_v6_correctifs.RegleDeFable ; ici, ses quatre invariants sur des cas tirés au hasard.

  cd web && python3 -m unittest tests.test_v6_calcul -v
"""
import random
import unittest

from merlin_web import calcul


class Proprietes(unittest.TestCase):
    def test_1_invariants_de_fable_sur_5000_cas(self):
        """Rattrapé + abandonné + déjà fait = excès ; aucun objectif sous le plancher ; aucune réduction au-dessus de
        300 ; 7 jours sous le plafond ; 2 à 4 jours (moins seulement pour un recalcul) ; au moins 200 kcal."""
        hasard = random.Random(6)
        for _ in range(5000):
            poids = hasard.randint(45, 160)
            depense = hasard.randint(1500, 3600)
            objectif = depense - hasard.randint(0, 1200)
            exces = hasard.randint(0, 4000)
            suivants = [objectif - hasard.choice((0, 0, 0, 100, 300)) for _ in range(hasard.randint(1, 7))]
            deja = hasard.choice((0, 0, hasard.randint(0, 600)))
            jours_max = hasard.choice((4, 4, hasard.randint(0, 4)))
            r = calcul.plan_rattrapage(objectif + exces, objectif, suivants, depense, poids,
                                       deja_rattrape=deja, jours_max=jours_max)
            if exces < calcul.SEUIL_EXCES:
                self.assertEqual((r["motif"], r["jours"], r["abandonne"]), ("sous_le_seuil", [], 0))
                continue
            if not r["jours"]:
                self.assertIn(r["motif"], ("pas_de_marge", "deja_rattrape"))
                continue
            self.assertIsNone(r["motif"])
            self.assertEqual(r["rattrape"] + r["abandonne"] + deja, exces)
            plancher = max(calcul.PLANCHER_ABS, depense - calcul.DEFICIT_JOUR_MAX)
            obj = list(suivants) + [suivants[-1]] * (7 - len(suivants))
            for j in r["jours"]:
                self.assertTrue(0 <= j["reduction"] <= calcul.REDUC_MAX_JOUR)
                self.assertTrue(j["objectif"] >= plancher or j["reduction"] == 0)
                self.assertEqual(j["objectif"], obj[j["jour"] - 1] - j["reduction"])
            self.assertLessEqual(sum(depense - o for o in obj[:7]) + r["rattrape"],
                                 calcul.PLAFOND_PCT * poids * calcul.KCAL_PAR_KG + 1e-6)
            self.assertLessEqual(len(r["jours"]), min(calcul.JOURS_MAX, jours_max))
            self.assertTrue(len(r["jours"]) >= calcul.JOURS_MIN or jours_max < calcul.JOURS_MIN)
            self.assertGreaterEqual(r["rattrape"], calcul.PLAN_MIN)

    def test_2_le_moins_de_jours_possible(self):
        # 600 kcal : 2 jours de 270 ne suffisent pas (plancher 1 530), 3 jours de 200 oui
        self.assertEqual([j["reduction"] for j in calcul.plan_rattrapage(2400, 1800, [1800], 2530, 87)["jours"]],
                         [200, 200, 200])


if __name__ == "__main__":
    unittest.main()
