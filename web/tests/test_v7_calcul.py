"""Lot web v7 (Meddy, Telegram du 03/12/2026 : « un double mécanisme journalier et hebdo »), fonctions pures.

Règle tranchée par Fable (carte t_a6f5023b, 03/12/2026), reprise de sa fonction de référence `depense_ref.py`
(sha256 b7d124d9…8328bd) ; ses cas de test, mot pour mot :
1. Bonus d'activité du jour (`calcul.bonus_du_jour`) : la moitié de l'énergie active au-dessus de la référence (moyenne
   des 28 jours d'avant, rognée de 10 % en haut et en bas, jamais sous l'activité que le coefficient paie déjà), de 50 à
   300 kcal, arrondie à la dizaine inférieure ; jamais de pénalité ; causes dites.
2. Excès d'un jour pour le rattrapage v6 (`calcul.exces_du_jour`) : mesuré bonus compris ; une journée exceptionnelle
   (bonus plafonné, activité qui couvre l'écart) ne propose rien.
3. Budget du jour (`calcul.budget_jour`) : objectif du jour (de base, ou réduit par un plan de rattrapage) + bonus ;
   le plafond de 1 % et le plancher ne rognent jamais le bonus : il ne fait que réduire le déficit.
4. Le lundi, le palier se juge sur le bilan observé de 28 jours (`calcul.bilan_observe`, `calcul.proposition_hebdo`) :
   repas saisis et pente du poids, pas la montre.

  cd web && python3 -m unittest tests.test_v7_calcul -v
"""
import unittest

from merlin_web import calcul
from merlin_web.calcul import (activite_implicite, bilan_observe, bonus_du_jour, budget_jour, exces_du_jour,
                               proposition_hebdo)

MB, COEF, BASE = 1840, 1.375, 1800
H500 = [500] * 28  # habitude : 500 kcal actives par jour
TOUS = list(range(28))


def _pesees(depart, perte_28j, jours, bruit):
    """Pesées sur une droite + bruit déterministe alterné (+b, −b, +b/2, −b/2…) (annexe de Fable)."""
    motif = [1, -1, 0.5, -0.5]
    return [(t, depart - perte_28j * t / 28 + bruit * motif[i % 4]) for i, t in enumerate(jours)]


def hebdo(mange, perte, jours=TOUS, bruit=0.3, coef=COEF, bonus_moy=0.0, suivi=60, **gel):
    bil = bilan_observe([mange] * 28, _pesees(87.0, perte, jours, bruit), MB, suivi)
    return bil, proposition_hebdo(bil, MB, coef, bonus_moy, **gel)


class Parametres(unittest.TestCase):
    def test_1_valeurs_de_fable(self):
        self.assertEqual((calcul.FENETRE_REF, calcul.JOURS_VALIDES_MIN, calcul.ROGNAGE, calcul.PART_TEF,
                          calcul.TAUX_CREDIT, calcul.BONUS_MIN, calcul.BONUS_MAX, calcul.ARRONDI,
                          calcul.ACTIF_MAX_PLAUSIBLE, calcul.PERIME_H),
                         (28, 14, 0.10, 0.10, 0.50, 50, 300, 10, 6000, 48))
        self.assertEqual((calcul.FENETRE_BILAN, calcul.JOURS_AMORCE, calcul.JOURS_REPAS_MIN, calcul.PART_JOUR_COMPLET,
                          calcul.PESEES_MIN, calcul.ETENDUE_PESEES_MIN, calcul.NB_ERREURS_TYPES, calcul.GEL_JOURS),
                         (28, 14, 24, 0.5, 8, 21, 2, 28))
        self.assertAlmostEqual(calcul.PART_SEUIL_PALIER, 2 / 3)
        self.assertEqual(calcul.COEFS, [1.2, 1.375, 1.55, 1.725, 1.9])
        self.assertEqual(calcul.COEFS, list(calcul.COEFFICIENTS.values()))

    def test_2_activite_implicite(self):
        self.assertEqual(round(MB * COEF), 2530)
        self.assertEqual([round(activite_implicite(MB, c)) for c in (1.2, COEF, 1.55)], [147, 437, 727])


class BonusDuJour(unittest.TestCase):
    def cas(self, r, **attendu):
        for k, v in attendu.items():
            self.assertEqual(r[k], v, k)

    def test_J1_ordinaire(self):
        self.cas(bonus_du_jour(540, H500, MB, COEF), bonus=0, cause="jour_ordinaire", reference=500)

    def test_J2_actif(self):
        self.cas(bonus_du_jour(720, H500, MB, COEF), bonus=110, cause="bonus")

    def test_J3_minimum(self):
        self.cas(bonus_du_jour(599, H500, MB, COEF), bonus=0, cause="jour_ordinaire")
        self.cas(bonus_du_jour(600, H500, MB, COEF), bonus=50, cause="bonus")

    def test_J4_arrondi_vers_le_bas(self):
        self.cas(bonus_du_jour(735, H500, MB, COEF), bonus=110, cause="bonus")

    def test_J5_plafond(self):
        self.cas(bonus_du_jour(1450, H500, MB, COEF), bonus=300, cause="bonus_plafonne")
        self.cas(bonus_du_jour(1099, H500, MB, COEF), bonus=290, cause="bonus")

    def test_J6_jour_calme_sans_penalite(self):
        self.cas(bonus_du_jour(180, H500, MB, COEF), bonus=0, cause="jour_ordinaire")

    def test_J7_historique_court(self):
        self.cas(bonus_du_jour(900, [None] * 15 + [500] * 13, MB, COEF), bonus=0, cause="historique_court",
                 jours_manquants=1)
        self.cas(bonus_du_jour(900, [None] * 14 + [500] * 14, MB, COEF), bonus=200, cause="bonus")

    def test_J8_donnees_absentes_ou_perimees(self):
        self.cas(bonus_du_jour(None, H500, MB, COEF, 5), bonus=0, cause="pas_de_donnee_du_jour")
        self.cas(bonus_du_jour(None, H500, MB, COEF, 60), bonus=0, cause="donnees_perimees")
        self.cas(bonus_du_jour(900, H500, MB, COEF, 49), bonus=0, cause="donnees_perimees")
        self.cas(bonus_du_jour(900, H500, MB, COEF, None), bonus=0, cause="donnees_perimees")

    def test_J9_reference_au_plancher_du_coefficient(self):
        self.cas(bonus_du_jour(600, [300] * 28, MB, COEF), bonus=80, cause="bonus", reference=437)

    def test_J10_marathon_dans_l_historique(self):
        self.cas(bonus_du_jour(720, [500] * 27 + [3300], MB, COEF), bonus=110, reference=500)

    def test_J11_jours_sans_donnees(self):
        h = [500, None, 480, 520, None, None, 500, 450, 550, None] * 2 + [500, 500, 520, 480, None, 500, 500, 500]
        self.cas(bonus_du_jour(720, h, MB, COEF), bonus=110, reference=500)

    def test_J12_aberrant(self):
        self.cas(bonus_du_jour(7000, H500, MB, COEF), bonus=0, cause="valeur_aberrante")

    def test_J13_desactive(self):
        self.cas(bonus_du_jour(1450, H500, MB, COEF, actif=False), bonus=0, cause="desactive")

    def test_J14_seance_habituelle(self):
        routine = [350, 750, 350, 750, 350, 750, 350] * 4  # 3 séances par semaine
        self.cas(bonus_du_jour(750, routine, MB, COEF), bonus=110, reference=517)
        self.cas(bonus_du_jour(350, routine, MB, COEF), bonus=0, cause="jour_ordinaire")


class RattrapageEtPlafond(unittest.TestCase):
    def setUp(self):
        self.b110 = bonus_du_jour(720, H500, MB, COEF)
        self.b300 = bonus_du_jour(1100, H500, MB, COEF)

    def test_R1_bonus_mange_pas_d_exces(self):
        self.assertEqual((self.b300["bonus"], self.b300["cause"]), (300, "bonus_plafonne"))
        self.assertEqual(exces_du_jour(2100, BASE, self.b300), (0, False))

    def test_R2_exces_au_dela_du_bonus(self):
        self.assertEqual(exces_du_jour(2250, BASE, self.b110), (340, True))
        self.assertEqual(exces_du_jour(2200, BASE, self.b110), (290, False))

    def test_R3_jour_de_plan(self):
        b = budget_jour(BASE, 270, self.b110["bonus"], MB * COEF, 87)
        self.assertEqual((b["objectif_kcal"], b["budget_kcal"]), (1530, 1640))

    def test_R4_marathon_journee_exceptionnelle(self):
        m = bonus_du_jour(3300, H500, MB, COEF)
        self.assertEqual((m["bonus"], m["credit_plein"]), (300, 1400))
        self.assertEqual(exces_du_jour(3400, BASE, m), (1300, False))

    def test_R5_sortie_de_10_km(self):
        m = bonus_du_jour(1280, H500, MB, COEF)
        self.assertEqual(m["credit_plein"], 390)
        self.assertEqual(exces_du_jour(2900, BASE, m), (800, True))

    def test_P1_le_bonus_ne_creuse_jamais_le_deficit(self):
        plafond_j = 0.01 * 87 * calcul.KCAL_PAR_KG / 7
        self.assertEqual(round(plafond_j), 957)
        b = budget_jour(1573, 0, 300, 2530, 87)
        self.assertEqual(b["budget_kcal"], 1873)
        self.assertLess(2530 - b["budget_kcal"], plafond_j)
        for bonus in (0, 50, 300):  # jamais sous l'objectif du jour
            self.assertGreaterEqual(budget_jour(1573, 0, bonus, 2530, 87)["budget_kcal"], 1573)


class Hebdomadaire(unittest.TestCase):
    def cas(self, p, **attendu):
        for k, v in attendu.items():
            self.assertEqual(p[k], v, k)

    def test_H1_palier_adapte(self):
        self.cas(hebdo(1800, 2.65)[1], sens=0, motif="palier_adapte")

    def test_H2_hausse(self):
        bil, p = hebdo(2000, 2.9)
        self.cas(p, sens=1, coef_propose=1.55, motif="proposition")
        self.assertEqual((bil["mange_moyen"], bil["perte_kg"]), (2000, 2.9))

    def test_H3_baisse(self):
        self.cas(hebdo(1850, 0.9)[1], sens=-1, coef_propose=1.2, motif="proposition")

    def test_H4_ecart_incertain(self):
        self.cas(hebdo(2000, 2.9, jours=[0, 3, 7, 10, 14, 17, 21, 24], bruit=1.0)[1], sens=0, motif="ecart_incertain")

    def test_H5_donnees_insuffisantes(self):
        self.cas(hebdo(2000, 2.9, jours=[0, 4, 8, 12, 16, 20, 24])[1], sens=0, motif="pesees_insuffisantes")
        self.cas(hebdo(2000, 2.9, jours=list(range(10)))[1], sens=0, motif="pesees_insuffisantes")
        bil = bilan_observe([2000] * 23 + [None] * 3 + [400] * 2, _pesees(87, 2.9, TOUS, 0.3), MB, 60)
        self.cas(proposition_hebdo(bil, MB, COEF), sens=0, motif="repas_incomplets")
        self.cas(hebdo(2000, 2.9, suivi=13)[1], sens=0, motif="amorce")

    def test_H7_refus(self):
        self.cas(hebdo(2000, 2.9, jours_depuis_refus_hausse=21)[1], sens=0, motif="gel_apres_refus")
        self.cas(hebdo(2000, 2.9, jours_depuis_refus_hausse=28)[1], sens=1, coef_propose=1.55)
        self.cas(hebdo(1850, 0.9, jours_depuis_refus_hausse=7)[1], sens=-1, coef_propose=1.2)

    def test_H8_oscillation_et_gel(self):
        self.cas(hebdo(1900, 2.9, coef=1.55, jours_depuis_changement=28)[1], sens=0, motif="palier_adapte")
        self.cas(hebdo(1900, 2.5, coef=1.55, jours_depuis_changement=14)[1], sens=0, motif="gel_apres_changement")
        self.cas(hebdo(1891, 2.91)[1], sens=0, motif="palier_adapte")

    def test_H9_derniers_paliers(self):
        self.cas(hebdo(3000, 3.0, coef=1.9)[1], sens=0, motif="dernier_palier")
        self.cas(hebdo(1500, 0.5, coef=1.2)[1], sens=0, motif="dernier_palier")

    def test_H10_bonus_moyen_compte(self):
        self.cas(hebdo(1950, 2.9, bonus_moy=0)[1], sens=1)
        self.cas(hebdo(1950, 2.9, bonus_moy=60)[1], sens=0, motif="palier_adapte")


class Libelles(unittest.TestCase):
    def test_1_regroupes_et_sans_mots_interdits(self):
        for cle in ("puce", "puce_max", "ligne_objectif", "detail_bonus", "detail_plafonne", "detail_ordinaire",
                    "historique_court", "pas_de_donnee_du_jour", "donnees_perimees", "valeur_aberrante", "plan_bonus",
                    "journee_exceptionnelle", "semaine_bonus", "palier_adapte", "ecart_incertain",
                    "pesees_insuffisantes", "repas_incomplets", "amorce", "titre_hausse", "titre_baisse",
                    "texte_hausse", "texte_baisse", "accepter", "refuser", "sans_reponse", "accepte", "refuse",
                    "revenir", "annule", "interrupteur", "interrupteur_aide", "exces_bonus"):
            self.assertIn(cle, calcul.LIBELLES_V7, cle)
        tout = " ".join(calcul.LIBELLES_V7.values()).lower()
        for mot in ("mériter", "gagner", "débloquer", "récompense", "brûler", "compenser", "il te manque", "paresseux",
                    "seulement"):
            self.assertNotIn(mot, tout, mot)

    def test_2_textes_du_jour(self):
        b = bonus_du_jour(720, H500, MB, COEF)
        t = calcul.textes_activite(b, 1800, 1910, actif=720)
        self.assertEqual(t["puce"], "+110 activité")
        self.assertEqual(t["ligne"], "Objectif 1\u202f800 + 110 activité = 1\u202f910 kcal")
        self.assertEqual(t["detail"], "Aujourd'hui : 720 kcal d'activité. Ta référence : 500. Merlin ajoute la moitié de "
                                      "l'écart : +110 kcal.")
        self.assertIsNone(t["etat"])
        m = calcul.textes_activite(bonus_du_jour(1450, H500, MB, COEF), 1800, 2100, actif=1450)
        self.assertEqual(m["puce"], "+300 activité (max)")
        self.assertTrue(m["detail"].startswith("Grosse journée : 1\u202f450 kcal d'activité pour une référence de 500."))
        o = calcul.textes_activite(bonus_du_jour(380, H500, MB, COEF), 1800, 1800, actif=380)
        self.assertEqual((o["puce"], o["ligne"], o["etat"]), (None, None, None))  # rien sur l'écran
        self.assertEqual(o["detail"], "Activité du jour : 380 kcal, dans tes habitudes.")
        c = calcul.textes_activite(bonus_du_jour(900, [None] * 22 + [500] * 6, MB, COEF), 1800, 1800, actif=900)
        self.assertEqual(c["etat"], "Bonus d'activité : Merlin apprend ton rythme, encore 8 jours.")
        un = calcul.textes_activite(bonus_du_jour(900, [None] * 15 + [500] * 13, MB, COEF), 1800, 1800,
                                    actif=900)
        self.assertEqual(un["etat"], "Bonus d'activité : Merlin apprend ton rythme, encore 1 jour.")
        a = calcul.textes_activite(bonus_du_jour(None, H500, MB, COEF, 5), 1800, 1800)
        self.assertEqual(a["etat"], "Activité : en attente de ta montre.")
        p = calcul.textes_activite(bonus_du_jour(None, H500, MB, COEF, 75), 1800, 1800, heures=75)
        self.assertEqual(p["etat"], "Pas de données Santé depuis 3 jours : bonus d'activité en pause.")
        x = calcul.textes_activite(bonus_du_jour(7000, H500, MB, COEF), 1800, 1800, actif=7000)
        self.assertEqual(x["etat"], "Donnée d'activité illisible aujourd'hui : pas de bonus.")
        d = calcul.textes_activite(bonus_du_jour(1450, H500, MB, COEF, actif=False), 1800, 1800, actif=1450)
        self.assertEqual((d["puce"], d["ligne"], d["etat"]), (None, None, None))


if __name__ == "__main__":
    unittest.main()
