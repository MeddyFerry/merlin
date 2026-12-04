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
4. Le lundi, le palier se juge sur le bilan observé (`calcul.bilan_observe`, `calcul.proposition_hebdo`) : repas saisis
   et pente du poids, pas la montre. Révision de Fable du 04/12 (carte t_e3d4d2c9, critère de Meddy « atteindre
   l'objectif », référence `depense_ref_v2.py`, sha256 8ce864fc…5d) : la plus longue fenêtre complète, de 28 à 56 jours
   (au lieu de 28 fixes), et un seuil par sens (hausse : 2/3 du pas, 215 kcal pour Meddy ; baisse : 0,55 du pas, 177).
   Ses cas F0 à F8 et B1 à B5, mot pour mot.

  cd web && python3 -m unittest tests.test_v7_calcul -v
"""
import unittest

from merlin_web import calcul
from merlin_web.calcul import (activite_implicite, bilan_observe, bonus_du_jour, budget_jour, exces_du_jour,
                               proposition_hebdo)

MB, COEF, BASE = 1840, 1.375, 1800
H500 = [500] * 28  # habitude : 500 kcal actives par jour
TOUS = list(range(28))
J56 = list(range(56))


def _pesees(depart, perte_28j, jours, bruit):
    """Pesées sur une droite + bruit déterministe alterné (+b, −b, +b/2, −b/2…) (annexe de Fable)."""
    motif = [1, -1, 0.5, -0.5]
    return [(t, depart - perte_28j * t / 28 + bruit * motif[i % 4]) for i, t in enumerate(jours)]


def _droite(depart, perte_par_jour, jours, bruit=0.3):
    """Même bruit, pente donnée par jour (révision de Fable, `depense_ref_v2._droite`)."""
    motif = [1, -1, 0.5, -0.5]
    return [(t, depart - perte_par_jour * t + bruit * motif[i % 4]) for i, t in enumerate(jours)]


def hebdo(mange, perte, jours=TOUS, bruit=0.3, coef=COEF, bonus_moy=0.0, suivi=42, **gel):
    """28 jours de données ; 42 jours de suivi (fenêtre de 28 jours, Fable : « leur donner 42 à 48 jours de suivi »)."""
    bil = bilan_observe([mange] * 28, _pesees(87.0, perte, jours, bruit), MB, suivi)
    return bil, proposition_hebdo(bil, MB, coef, bonus_moy, **gel)


def lundi56(mange, observee, coef=COEF, jours=J56, bruit=0.3, **gel):
    """56 jours de repas et de pesées, 120 jours de suivi (Fable, cas B)."""
    bil = bilan_observe([mange] * 56, _droite(87.0, (observee - mange) / 7700, jours, bruit), MB, 120)
    return bil, proposition_hebdo(bil, MB, coef, **gel)


class Parametres(unittest.TestCase):
    def test_1_valeurs_de_fable(self):
        self.assertEqual((calcul.FENETRE_REF, calcul.JOURS_VALIDES_MIN, calcul.ROGNAGE, calcul.PART_TEF,
                          calcul.TAUX_CREDIT, calcul.BONUS_MIN, calcul.BONUS_MAX, calcul.ARRONDI,
                          calcul.ACTIF_MAX_PLAUSIBLE, calcul.PERIME_H),
                         (28, 14, 0.10, 0.10, 0.50, 50, 300, 10, 6000, 48))
        # révision de Fable du 04/12 (t_e3d4d2c9) : fenêtre de 28 à 56 jours, minimums proportionnels, seuil par sens
        self.assertEqual((calcul.FENETRE_BILAN, calcul.FENETRE_BILAN_MAX, calcul.JOURS_AMORCE, calcul.PART_JOUR_COMPLET,
                          calcul.PESEES_PAR_SEMAINE_MIN, calcul.MARGE_ETENDUE_PESEES, calcul.NB_ERREURS_TYPES,
                          calcul.GEL_JOURS),
                         (28, 56, 14, 0.5, 2, 7, 2, 28))
        self.assertAlmostEqual(calcul.PART_JOURS_REPAS, 6 / 7)
        self.assertAlmostEqual(calcul.PART_SEUIL_HAUSSE, 2 / 3)
        self.assertAlmostEqual(calcul.PART_SEUIL_BAISSE, 0.55)
        for ancien in ("JOURS_REPAS_MIN", "PESEES_MIN", "ETENDUE_PESEES_MIN", "PART_SEUIL_PALIER"):  # remplacés
            self.assertFalse(hasattr(calcul, ancien), ancien)
        # pour Meddy (métabolisme 1 840) : 215 kcal vers le haut, 177 vers le bas ; 24 jours et 8 pesées sur 28
        self.assertEqual(round(calcul.PART_SEUIL_HAUSSE * calcul.PAS_COEF * MB), 215)
        self.assertEqual(round(calcul.PART_SEUIL_BAISSE * calcul.PAS_COEF * MB), 177)
        self.assertEqual((round(calcul.PART_JOURS_REPAS * 28), calcul.PESEES_PAR_SEMAINE_MIN * 28 // 7), (24, 8))
        self.assertEqual((round(calcul.PART_JOURS_REPAS * 56), calcul.PESEES_PAR_SEMAINE_MIN * 56 // 7), (48, 16))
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
        bil = bilan_observe([2000] * 23 + [None] * 3 + [400] * 2, _pesees(87, 2.9, TOUS, 0.3), MB, 42)
        self.cas(proposition_hebdo(bil, MB, COEF), sens=0, motif="repas_incomplets")
        self.assertEqual((bil["jours_complets"], bil["jours_requis"], bil["fenetre"]), (23, 24, 28))
        self.cas(hebdo(2000, 2.9, suivi=41)[1], sens=0, motif="amorce")  # H5d (révision : 41 jours de suivi)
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


class FenetreDuBilan(unittest.TestCase):
    """Révision de Fable du 04/12 (t_e3d4d2c9) : la plus longue fenêtre complète, de 56 à 28 jours, selon l'ancienneté
    du suivi (du premier jour suivi au dimanche de la veille, compris) ; minimums proportionnels (6 journées saisies et
    2 pesées par semaine, pesées étalées sur la fenêtre moins 7 jours) ; repli sur une fenêtre plus courte, sinon le
    motif des 28 jours."""

    def test_F1_fenetre_selon_le_suivi(self):
        attendu = {0: 0, 13: 0, 41: 0, 42: 28, 48: 28, 49: 35, 56: 42, 63: 49, 70: 56, 77: 56, 400: 56}
        for jours, f in attendu.items():
            with self.subTest(jours=jours):
                self.assertEqual(calcul.fenetre_max(jours), f)

    def test_F0_fenetre_de_28_jours_identique_a_la_regle_du_03_12(self):
        # H1 à H5b à 42 jours de suivi : les sorties de la règle du 03/12 (depense_ref.py, suivi 60), relevées
        attendu = {  # nom : (mange, perte, jours, bruit, motif, dépense observée, erreur type, mangé, perte en kg)
            "H1": (1800, 2.65, TOUS, 0.3, None, 2542, 44, 1800, 2.7),
            "H2": (2000, 2.9, TOUS, 0.3, None, 2811, 44, 2000, 2.9),
            "H3": (1850, 0.9, TOUS, 0.3, None, 2111, 44, 1850, 0.9),
            "H4": (2000, 2.9, [0, 3, 7, 10, 14, 17, 21, 24], 1.0, None, 2934, 307, 2000, 3.4),
            "H5a": (2000, 2.9, [0, 4, 8, 12, 16, 20, 24], 0.3, "pesees_insuffisantes", None, None, None, None),
            "H5b": (2000, 2.9, list(range(10)), 0.3, "pesees_insuffisantes", None, None, None, None)}
        for nom, (mange, perte, jours, bruit, motif, obs, et, mm, pk) in attendu.items():
            with self.subTest(cas=nom):
                b = bilan_observe([mange] * 28, _pesees(87.0, perte, jours, bruit), MB, 42)
                self.assertEqual(b["fenetre"], 28)
                self.assertEqual((b["motif"], b.get("depense_observee"), b.get("erreur_type"), b.get("mange_moyen"),
                                  b.get("perte_kg")), (motif, obs, et, mm, pk))
        self.assertEqual(bilan_observe([2000] * 28, _pesees(87, 2.9, TOUS, 0.3), MB, 41)["motif"], "amorce")

    def test_F2_56_jours_niveau_bon(self):
        b = bilan_observe([1800] * 56, _droite(87.0, 730 / 7700, J56), MB, 120)
        self.assertEqual((b["motif"], b["fenetre"], b["depense_observee"], b["perte_kg"]), (None, 56, 2533, 5.3))
        self.assertEqual(proposition_hebdo(b, MB, COEF)["motif"], "palier_adapte")

    def test_F3_un_cran_trop_haut_vu_a_28_comme_a_56_jours(self):
        perte = (2208 - 1800) / 7700  # dépense réelle 2 208 (× 1,2), mangé 1 800
        b28 = bilan_observe([1800] * 28, _droite(87.0, perte, TOUS), MB, 42)
        p28 = proposition_hebdo(b28, MB, COEF)
        self.assertEqual((b28["fenetre"], p28["sens"], p28["coef_propose"], p28["ecart"]), (28, -1, 1.2, -309))
        b56 = bilan_observe([1800] * 56, _droite(87.0, perte, J56), MB, 120)
        p56 = proposition_hebdo(b56, MB, COEF)
        self.assertEqual((b56["fenetre"], p56["sens"], p56["coef_propose"], p56["ecart"]), (56, -1, 1.2, -319))

    def test_F4_bosse_et_chute_d_eau(self):
        for signe, sens28 in ((1.0, -1), (-1.0, 1)):  # +1 kg (bosse), −1 kg (chute) les 5 derniers jours
            with self.subTest(eau=signe):
                eau = [(t, 87.0 - 730 / 7700 * t + (signe if t >= 51 else 0.0)) for t in J56]
                p28 = proposition_hebdo(bilan_observe([1800] * 28, [(t - 28, p) for t, p in eau if t >= 28], MB, 42),
                                        MB, COEF)
                self.assertEqual((p28["sens"], p28["motif"], p28["ecart"]), (sens28, "proposition", -242 * signe))
                b56 = bilan_observe([1800] * 56, eau, MB, 120)
                p56 = proposition_hebdo(b56, MB, COEF)
                self.assertEqual((b56["fenetre"], p56["sens"], p56["motif"], p56["ecart"]),
                                 (56, 0, "palier_adapte", -67 * signe))

    def test_F5_minimums_a_56_jours(self):
        pes = _droite(87.0, 730 / 7700, J56)
        self.assertEqual(bilan_observe([1800] * 48 + [None] * 8, pes, MB, 120)["fenetre"], 56)  # 48 jours saisis
        # 9 premiers jours vides : 47 saisis sur 56 (48 requis), 47 sur 49 (42 requis) : 49 jours
        self.assertEqual(bilan_observe([None] * 9 + [1800] * 47, pes, MB, 120)["fenetre"], 49)
        # 9 derniers jours vides : aucune fenêtre ne tient, motif des 28 jours (19 sur 24)
        b = bilan_observe([1800] * 47 + [None] * 9, pes, MB, 120)
        self.assertEqual((b["motif"], b["fenetre"], b["jours_complets"]), ("repas_incomplets", 28, 19))
        p16 = _droite(87.0, 730 / 7700, [0, 3, 7, 10, 14, 17, 21, 24, 28, 31, 35, 38, 42, 45, 49, 52])
        self.assertEqual(bilan_observe([1800] * 56, p16, MB, 120)["fenetre"], 56)  # 16 pesées, étendue 52 ≥ 49
        self.assertEqual(bilan_observe([1800] * 56, p16[1:], MB, 120)["fenetre"], 49)  # sans le jour 0 : 15 pesées
        b = bilan_observe([1800] * 56, p16[:-1], MB, 120)  # sans le jour 52 : 7 pesées sur les 28 derniers jours
        self.assertEqual((b["motif"], b["fenetre"], b["pesees"]), ("pesees_insuffisantes", 28, 7))
        # valeurs relevées dans depense_ref_v2.py de Fable (cas ajoutés, même fonction)

    def test_F6_repli_sur_une_fenetre_plus_courte(self):
        pes = _droite(87.0, 730 / 7700, J56)
        b = bilan_observe([1800] * 14 + [None] * 14 + [1800] * 28, pes, MB, 120)
        self.assertEqual((b["motif"], b["fenetre"]), (None, 28))
        b = bilan_observe([1800] * 36 + [None] * 14 + [1800] * 6, pes, MB, 120)  # trou récent : motif des 28 jours
        self.assertEqual((b["motif"], b["fenetre"], b["jours_complets"], b["jours_requis"]),
                         ("repas_incomplets", 28, 14, 24))
        b = bilan_observe([1800] * 56, [(t, p) for t, p in pes if t >= 21], MB, 120)  # pas de pesée 3 semaines
        self.assertEqual((b["motif"], b["fenetre"]), (None, 35))
        b = bilan_observe([1800] * 56, [(t, p) for t, p in pes if t in (40, 45, 50, 55)], MB, 120)
        self.assertEqual((b["motif"], b["fenetre"], b["pesees"], b["pesees_requises"]),
                         ("pesees_insuffisantes", 28, 4, 8))

    def test_F7_bonus_moyen_sur_la_meme_fenetre(self):
        b = bilan_observe([1950] * 56, _droite(87.0, 811 / 7700, J56), MB, 120)
        self.assertEqual((b["fenetre"], b["depense_observee"]), (56, 2764))
        self.assertEqual(proposition_hebdo(b, MB, COEF, 0)["sens"], 1)
        self.assertEqual(proposition_hebdo(b, MB, COEF, 60)["sens"], 0)

    def test_F8_liste_plus_courte_que_le_suivi(self):
        b = bilan_observe([1800] * 35, _droite(87.0, 730 / 7700, list(range(35))), MB, 120)
        self.assertEqual(b["fenetre"], 35)
        b = bilan_observe([1800] * 38, _droite(87.0, 730 / 7700, list(range(38))), MB, 120)  # semaines entières
        self.assertEqual(b["fenetre"], 35)
        self.assertEqual(bilan_observe([1800] * 27, _droite(87.0, 0.1, list(range(27))), MB, 120)["motif"], "amorce")


class SeuilParSens(unittest.TestCase):
    """Révision de Fable du 04/12 : hausse à 2/3 du pas (215 kcal pour Meddy, inchangé), baisse à 0,55 du pas (177) ;
    les deux erreurs types restent ; « écart incertain » au seuil du sens."""

    def cas(self, p, **attendu):
        for k, v in attendu.items():
            self.assertEqual(p[k], v, k)

    def test_B1_ecart_moins_187_baisse(self):
        _, p = lundi56(1800, 2340)
        self.cas(p, sens=-1, coef_propose=1.2, motif="proposition", ecart=-187, seuil=177)

    def test_B2_ecart_moins_167_rien(self):
        self.cas(lundi56(1800, 2360)[1], sens=0, motif="palier_adapte", ecart=-167)

    def test_B3_hausse_reste_a_215(self):
        self.cas(lundi56(1900, 2720)[1], sens=0, motif="palier_adapte", ecart=193, seuil=215)
        self.cas(lundi56(1900, 2750)[1], sens=1, coef_propose=1.55, ecart=223)

    def test_B4_pas_de_retour(self):
        self.cas(lundi56(1500, 2350, coef=1.2, jours_depuis_changement=28)[1], sens=0, motif="palier_adapte", ecart=145)
        self.cas(lundi56(2100, 2745, coef=1.55, jours_depuis_changement=28)[1], sens=0, motif="palier_adapte",
                 ecart=-104)

    def test_B5_ecart_incertain_au_seuil_de_baisse(self):
        rares = [0, 3, 7, 10, 14, 17, 21, 24, 28, 31, 35, 38, 42, 45, 49, 52]
        self.cas(lundi56(1800, 2290, jours=rares, bruit=1.3)[1], sens=0, motif="ecart_incertain", ecart=-197,
                 seuil=262)


class Libelles(unittest.TestCase):
    def test_1_regroupes_et_sans_mots_interdits(self):
        for cle in ("puce", "puce_max", "ligne_objectif", "detail_bonus", "detail_plafonne", "detail_ordinaire",
                    "historique_court", "pas_de_donnee_du_jour", "donnees_perimees", "valeur_aberrante", "plan_bonus",
                    "journee_exceptionnelle", "semaine_bonus", "palier_adapte", "ecart_incertain",
                    "pesees_insuffisantes", "repas_incomplets", "amorce", "titre_hausse", "titre_baisse",
                    "texte_hausse", "texte_baisse", "accepter", "refuser", "sans_reponse", "accepte", "refuse",
                    "revenir", "annule", "interrupteur", "interrupteur_aide", "exces_bonus",
                    "bilan_compte", "dernier_palier_bas", "dernier_palier_haut", "puce_bilan"):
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

    def test_3_libelles_de_la_revision_du_04_12(self):
        """Fable, t_e3d4d2c9, § 4 : 1. « Si tu as faim, mange. » retiré ; 2. « Sur {n} semaines » (4 à 8) pour le bilan
        réussi et les deux propositions, « 4 semaines » gardé pour l'amorce et les données qui manquent."""
        L = calcul.LIBELLES_V7
        self.assertEqual(L["detail_plafonne"], "Grosse journée : {actif} kcal d'activité pour une référence de "
                                               "{reference}. Le bonus s'arrête à 300 kcal, parce que la montre peut se "
                                               "tromper.")
        self.assertNotIn("faim", " ".join(L.values()))
        m = calcul.textes_activite(bonus_du_jour(1450, H500, MB, COEF), 1800, 2100, actif=1450)
        self.assertEqual(m["detail"], "Grosse journée : 1\u202f450 kcal d'activité pour une référence de 500. Le bonus "
                                      "s'arrête à 300 kcal, parce que la montre peut se tromper.")
        for cle in ("palier_adapte", "ecart_incertain", "texte_hausse", "texte_baisse", "bilan_compte"):
            self.assertTrue(L[cle].startswith("Sur {n} semaines"), cle)
            self.assertNotIn("4 semaines", L[cle], cle)
        for cle in ("amorce", "pesees_insuffisantes", "repas_incomplets"):
            self.assertIn("Bilan des 4 semaines", L[cle], cle)
        self.assertEqual(L["bilan_compte"], "Sur {n} semaines : dépense réelle d'environ {depense} kcal par jour. "
                                            "Merlin compte {comptee}.")
        self.assertEqual((L["dernier_palier_bas"], L["dernier_palier_haut"]),
                         ("Il n'y a pas de niveau plus bas.", "Il n'y a pas de niveau plus haut."))
        self.assertEqual(L["puce_bilan"], "Bilan des {n} semaines")

    def test_4_texte_du_bilan_selon_le_motif(self):
        """`calcul.texte_bilan` : la ligne du bilan sur l'écran Semaine (Fable, § 4.3 : dernier niveau et gels disent
        la dépense réelle et la dépense comptée, au lieu de rien)."""
        e = calcul._entier_fr
        lib = calcul.LIBELLES_ACTIVITE["leger"]
        b, h = lundi56(1800, 2530)
        self.assertEqual(h["motif"], "palier_adapte")
        self.assertEqual(calcul.texte_bilan(h, b, lib), f"Sur 8 semaines : dépense réelle d'environ "
                                                        f"{e(b['depense_observee'])} kcal par jour. Ton niveau "
                                                        f"« Légèrement actif » colle.")
        b, h = hebdo(1800, 2.65)
        self.assertTrue(calcul.texte_bilan(h, b, lib).startswith("Sur 4 semaines : dépense réelle d'environ 2\u202f542"))
        b, h = lundi56(1800, 2290, jours=[0, 3, 7, 10, 14, 17, 21, 24, 28, 31, 35, 38, 42, 45, 49, 52], bruit=1.3)
        self.assertEqual(calcul.texte_bilan(h, b, lib), "Sur 8 semaines : dépense réelle d'environ 2\u202f333 kcal par "
                                                        "jour, mais tes pesées varient trop pour trancher. Merlin attend.")
        b, h = lundi56(1500, 1700, coef=1.2)
        self.assertEqual(h["motif"], "dernier_palier")
        self.assertEqual(calcul.texte_bilan(h, b, "Sédentaire"),
                         f"Sur 8 semaines : dépense réelle d'environ {e(b['depense_observee'])} kcal par jour. Merlin "
                         f"compte 2\u202f208. Il n'y a pas de niveau plus bas.")
        b, h = lundi56(3000, 4000, coef=1.9)
        self.assertEqual(h["motif"], "dernier_palier")
        self.assertTrue(calcul.texte_bilan(h, b, "Extrêmement actif").endswith(
            "Merlin compte 3\u202f496. Il n'y a pas de niveau plus haut."))
        for gel in ({"jours_depuis_refus_hausse": 7}, {"jours_depuis_changement": 14}):
            b, h = lundi56(1950, 2764, **gel)
            self.assertTrue(h["motif"].startswith("gel_apres_"), h)
            self.assertEqual(calcul.texte_bilan(h, b, lib), f"Sur 8 semaines : dépense réelle d'environ "
                                                            f"{e(b['depense_observee'])} kcal par jour. Merlin compte "
                                                            f"2\u202f530.")
        pes = _droite(87.0, 730 / 7700, J56)
        b = bilan_observe([1800] * 56, [(t, p) for t, p in pes if t in (40, 45, 50, 55)], MB, 120)
        self.assertEqual(calcul.texte_bilan(proposition_hebdo(b, MB, COEF), b, lib),
                         "Bilan des 4 semaines : il manque des pesées (4 sur 8, étalées sur 3 semaines).")
        b = bilan_observe([1800] * 47 + [None] * 9, pes, MB, 120)
        self.assertEqual(calcul.texte_bilan(proposition_hebdo(b, MB, COEF), b, lib),
                         "Bilan des 4 semaines : il manque des journées saisies (19 sur 24).")
        b = bilan_observe([1800] * 28, pes[:28], MB, 30)
        self.assertEqual(calcul.texte_bilan(proposition_hebdo(b, MB, COEF), b, lib, dispo="07/12"),
                         "Bilan des 4 semaines : disponible à partir du 07/12.")
        b, h = lundi56(1800, 2340)  # une proposition : la carte du jour la dit, pas la ligne
        self.assertIsNone(calcul.texte_bilan(h, b, lib))

    def test_5_infobulle_de_la_revision(self):
        """« Comment Merlin calcule » (Fable, t_e3d4d2c9, § 4.4 et 4.5) : le coût du bonus en jours ; le lundi en trois
        phrases (4 à 8 semaines, deux seuils, 2 pesées et 6 journées par semaine)."""
        from pathlib import Path
        import html as html_mod
        import re
        brut = (Path(__file__).resolve().parents[1] / "static" / "index.html").read_text(encoding="utf-8")
        texte = re.sub(r"\s+", " ", html_mod.unescape(re.sub(r"<[^>]+>", "", brut))).replace("\u00a0", " ")
        for phrase in (
                "Ce bonus ralentit un peu la perte s'il est mangé à chaque fois : 25 à 55 kcal par jour en moyenne, "
                "soit 4 à 9 jours de plus pour perdre 10 kg. Tu peux le couper dans les réglages.",
                "Merlin calcule ta dépense réelle sur les 4 à 8 dernières semaines : calories mangées en moyenne, plus "
                "le poids perdu × 7 700 kcal par kg, divisé par le nombre de jours. Plus la période est longue, moins "
                "l'eau fait bouger le résultat.",
                "et que l'écart dépasse les variations de la balance, Merlin propose le niveau voisin. Le seuil est "
                "plus bas vers le bas : une dépense comptée trop haut retarde ton objectif.",
                "Il faut 2 pesées et 6 journées saisies par semaine."):
            self.assertIn(phrase, texte)
        self.assertRegex(texte, r"Si elle dépasse la dépense comptée d'au moins .+?, ou si elle est en dessous d'au "
                                r"moins .+?, et que l'écart")
        for ancien in ("25 à 45", "divisé par 28 jours", "Il faut 8 pesées", "Si elle s'écarte d'au moins"):
            self.assertNotIn(ancien, texte)
        self.assertIn('id="info-seuil-hausse"', brut)
        self.assertIn('id="info-seuil-baisse"', brut)


if __name__ == "__main__":
    unittest.main()
