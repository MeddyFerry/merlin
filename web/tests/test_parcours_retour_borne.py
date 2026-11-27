"""Parcours navigateur : borne de l'historique et brouillon d'un réglage fini (relecture t_b8039a3d de retour-v3).

I1 : chaque onglet s'empile (retour partout, demande de Meddy du 27/11) ; Chromium garde 50 entrées par onglet et
élague les plus vieilles, la garde d'abord. Au-delà, sur 89cb2e9 : rechargement sur une page vide, passage de minuit
sans effet, « ‹ » affiché sans effet au fond de la pile. Attendu, après 60 changements d'onglet : rechargement et
minuit ramènent au jour, chaque « ‹ » affiché mène quelque part, le retour ne sort pas de l'appli, et « ‹ » sur Semaine
et Moi ramène à l'écran d'avant. Borne retenue : 40 écrans empilés au-dessus du premier ; au-delà, la pile repart d'une
nouvelle garde avec le premier écran et les 20 derniers.
m1 : un réglage fini qu'on retraverse par le retour n'écrit pas de brouillon ; une valeur changée en chemin, si.

Un seul format (430 × 932) : l'historique ne dépend pas de la taille de l'écran.

  cd web && PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_parcours_retour_borne -v
"""
import re
import unittest

from .test_parcours_retour import FORMATS, Retour
from .test_parcours_v2 import SANS_NAVIGATEUR, sync_playwright

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None

FMT = FORMATS[0]
PROFONDEUR = 40  # écrans empilés au plus au-dessus du premier (borne retenue)
ECRAN_DE = {"Jour": "jour", "Semaine": "semaine", "Moi": "moi"}
# écran affiché, position dans l'historique, « ‹ » visible
ETAT_JS = """() => { const s = document.querySelectorAll('.screen.on');
  const b = s.length === 1 ? s[0].querySelector(':scope > .retour') : null;
  return { ecrans: [...s].map((e) => e.dataset.id), pos: history.state ? history.state.pos : null,
           garde: !!(history.state && history.state.garde), retour: !!b && !b.hidden && b.getBoundingClientRect().height > 0,
           url: location.href }; }"""
# horloge de la page avancée d'un jour (passage de minuit), sans toucher aux minuteries
DEMAIN_JS = """() => { const D = Date, decal = 24 * 3600 * 1000;
  class F extends D { constructor(...a) { if (a.length) super(...a); else super(D.now() + decal); }
    static now() { return D.now() + decal; } }
  window.Date = F; }"""


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class BorneDeLHistorique(Retour):
    def etat(self, page):
        return page.evaluate(ETAT_JS)

    def onglets(self, page, n, cycle=("Semaine", "Jour"), depart=0):
        """n changements d'onglet, dans l'ordre du cycle (à partir de son rang depart) ; rend les écrans visités."""
        vus = []
        for i in range(depart, depart + n):
            nom = cycle[i % len(cycle)]
            self.onglet(page, nom)
            self.ecran(page, ECRAN_DE[nom])
            vus.append(ECRAN_DE[nom])
        return vus

    def ouvre(self, page):
        page.goto(self.base + "/")
        self.ecran(page, "jour")

    def borne(self, page):
        e = self.etat(page)
        self.assertLessEqual(e["pos"], PROFONDEUR, f"pile au-delà de la borne : {e}")

    def descend_par_le_retour(self, page, limite=PROFONDEUR + 5):
        """« ‹ » touché tant qu'il est affiché : chaque toucher change d'écran ou de position ; rend les écrans."""
        vus = []
        for _ in range(limite):
            avant = self.etat(page)
            if not avant["retour"]:
                return vus
            page.locator(".screen.on > .retour").tap()
            page.wait_for_timeout(150)
            apres = self.etat(page)
            self.assertNotEqual((apres["ecrans"], apres["pos"]), (avant["ecrans"], avant["pos"]),
                                f"« ‹ » affiché sans effet : {avant}")
            self.assertEqual(apres["url"], self.base + "/", "sorti de l'appli")
            vus.append(apres["ecrans"][0] if apres["ecrans"] else None)
        self.fail(f"« ‹ » encore affiché après {limite} retours : {self.etat(page)}")

    def test_1_rechargement_apres_60_onglets(self):
        """60 changements d'onglet puis rechargement : le jour s'affiche, deux fois de suite, et le retour du
        système ne sort pas de l'appli."""
        self.remise()
        ctx, page, erreurs = self.ouvrir_f(FMT)
        self.ouvre(page)
        self.onglets(page, 60)
        for _ in range(2):
            page.reload()
            self.ecran(page, "jour")
            e = self.etat(page)
            self.assertEqual(e["ecrans"], ["jour"], e)
            self.assertFalse(e["retour"], f"« ‹ » sur le premier écran après rechargement : {e}")
        for _ in range(3):
            self.retour_js(page)
            page.wait_for_timeout(250)
        self.dans_l_appli(page, "jour")
        self.onglet(page, "Moi")
        self.toucher_retour(page, "moi")
        self.sans_retour(page, "jour")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_2_minuit_depuis_un_repas_apres_60_onglets(self):
        """60 changements d'onglet, détail d'un repas, minuit passé : « + Ajouter un aliment » ramène au jour qui
        commence, puis « ‹ » répond ; même chose au retour sur l'appli (visibilitychange)."""
        for chemin in ("+ Ajouter un aliment", "retour sur l'appli"):
            with self.subTest(chemin=chemin):
                self.remise()
                ctx, page, erreurs = self.ouvrir_f(FMT)
                self.ouvre(page)
                self.onglets(page, 60)
                self.ouvre_repas(page, "midi")
                page.evaluate(DEMAIN_JS)
                if chemin == "+ Ajouter un aliment":
                    page.locator("#faim-ajouter").tap()
                else:
                    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
                self.ecran(page, "jour")
                self.sans_retour(page, "jour")  # le jour qui commence, au fond de la pile
                self.onglet(page, "Semaine")
                self.toucher_retour(page, "semaine")
                self.sans_retour(page, "jour")
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_3_chaque_retour_affiche_mene_quelque_part(self):
        """55 changements d'onglet, puis « ‹ » touché tant qu'il est affiché : chaque toucher change d'écran, et on
        finit sur le jour, sans « ‹ », dans l'appli ; history.back au fond de la pile n'en sort pas."""
        self.remise()
        ctx, page, erreurs = self.ouvrir_f(FMT)
        self.ouvre(page)
        self.onglets(page, 55)
        self.descend_par_le_retour(page, limite=60)  # plus que les 55 écrans empilés : la borne n'est pas supposée
        self.sans_retour(page, "jour")
        for _ in range(5):
            self.retour_js(page)
            page.wait_for_timeout(200)
        self.dans_l_appli(page, "jour")
        self.sans_retour(page, "jour")
        self.onglet(page, "Semaine")
        self.toucher_retour(page, "semaine")
        self.sans_retour(page, "jour")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_4_semaine_et_moi_apres_la_borne(self):
        """Au-delà de la borne, la pile reste bornée et l'écran d'avant reste derrière chaque écran : depuis le
        dernier, « ‹ » mène à Moi, puis à la semaine d'avant, et ainsi de suite sur les 20 derniers écrans au moins,
        puis au premier écran (le jour)."""
        self.remise()
        ctx, page, erreurs = self.ouvrir_f(FMT)
        self.ouvre(page)
        vus = ["jour"]
        for k in range(3):
            vus += self.onglets(page, 20, cycle=("Semaine", "Moi", "Jour"), depart=20 * k)
            self.borne(page)
        self.assertEqual(vus[-3:], ["semaine", "moi", "jour"])
        retours = self.descend_par_le_retour(page)
        self.assertEqual(retours[:2], ["moi", "semaine"], retours)  # Moi puis Semaine : chacun vers l'écran d'avant
        self.assertEqual(retours[:20], list(reversed(vus[-21:-1])), retours)
        self.assertEqual(retours[-1], "jour")
        self.sans_retour(page, "jour")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_5_un_ajout_a_cheval_sur_la_borne(self):
        """Un ajout commencé juste sous la borne et fini au-dessus : « C'est noté », puis le retour mène au jour d'où
        l'ajout est parti, puis à l'écran d'avant ce jour (Moi)."""
        for maniere in ("‹", "Terminer"):
            with self.subTest(maniere=maniere):
                self.remise()
                ctx, page, erreurs = self.ouvrir_f(FMT)
                self.ouvre(page)
                self.onglets(page, PROFONDEUR - 1, cycle=("Semaine", "Moi", "Jour"))  # le jour, juste sous la borne
                self.ecran(page, "jour").get_by_role("button", name="Ajouter", exact=True).tap()
                self.ecran(page, "ajout")
                self.choisit(page, "skyr", "ciqual:19024")
                page.fill("#quantite", "100")
                page.locator(".screen.on").get_by_role("button", name="Ajouter", exact=True).tap()
                s = self.ecran(page, "ajoute")
                page.wait_for_timeout(300)  # l'historique reprend au-dessus du jour de départ
                self.borne(page)
                if maniere == "‹":
                    self.toucher_retour(page, "ajoute")
                else:
                    s.get_by_role("button", name=re.compile(r"^Terminer ")).tap()
                self.ecran(page, "jour")
                self.toucher_retour(page, "jour")
                self.toucher_retour(page, "moi")
                self.ecran(page, "semaine")
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_6_feuille_ouverte_a_la_borne(self):
        """La feuille « Comment Merlin calcule » ouverte à la borne : le retour la ferme sans quitter l'écran, puis
        mène à l'écran d'avant."""
        self.remise()
        ctx, page, erreurs = self.ouvrir_f(FMT)
        self.ouvre(page)
        self.onglets(page, PROFONDEUR, cycle=("Semaine", "Moi", "Jour", "Moi"))  # Moi, à la borne
        s = self.ecran(page, "moi")
        feuille = page.locator("#infobulle")
        s.get_by_role("button", name="Comment Merlin calcule").tap()
        expect(feuille).to_be_visible()
        self.retour_js(page)
        expect(feuille).to_be_hidden()
        self.dans_l_appli(page, "moi")
        self.toucher_retour(page, "moi")
        self.ecran(page, "jour")
        self.assertEqual(erreurs, [])
        ctx.close()

    # Gardes ajoutées après le correctif (commit à part), pour ses deux chemins neufs.
    def test_7_entree_hors_de_l_historique_au_rechargement(self):
        """Une entrée qui annonce une profondeur que l'historique n'a pas (version d'avant, sans ancre) :
        le rechargement affiche le jour, sans « ‹ », et le retour reste dans l'appli."""
        self.remise()
        ctx, page, erreurs = self.ouvrir_f(FMT)
        self.ouvre(page)
        page.evaluate("history.replaceState({merlin: 1, pos: 30, ecran: 'semaine', date: null, repas: null}, '')")
        page.reload()
        self.ecran(page, "jour")
        self.sans_retour(page, "jour")
        for _ in range(3):
            self.retour_js(page)
            page.wait_for_timeout(250)
        self.dans_l_appli(page, "jour")
        self.onglet(page, "Moi")
        self.toucher_retour(page, "moi")
        self.sans_retour(page, "jour")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_8_entree_laissee_derriere_par_la_liste_de_l_historique(self):
        """Pile refaite à la borne, puis une vieille entrée choisie dans la liste de l'historique du navigateur
        (sous la nouvelle garde) : un écran s'affiche, chaque « ‹ » affiché mène quelque part jusqu'au jour, le
        retour reste dans l'appli et un rechargement affiche le jour."""
        self.remise()
        ctx, page, erreurs = self.ouvrir_f(FMT)
        self.ouvre(page)
        self.onglets(page, 45)
        cdp = page.context.new_cdp_session(page)
        h = cdp.send("Page.getNavigationHistory")
        vieille = h["entries"][h["currentIndex"] - 30]  # sous la garde de la pile vivante (25 écrans)
        cdp.send("Page.navigateToHistoryEntry", {"entryId": vieille["id"]})
        cdp.detach()
        page.wait_for_timeout(500)
        e = self.etat(page)
        self.assertEqual(len(e["ecrans"]), 1, e)
        self.assertEqual(e["pos"], 0, f"la vieille entrée n'est pas repartie comme une page neuve : {e}")
        self.descend_par_le_retour(page)
        self.sans_retour(page, "jour")
        for _ in range(3):
            self.retour_js(page)
            page.wait_for_timeout(250)
        self.dans_l_appli(page, "jour")
        page.reload()
        self.ecran(page, "jour")
        self.sans_retour(page, "jour")
        self.assertEqual(erreurs, [])
        ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class ReglageFiniRetraverse(Retour):
    def brouillon(self, page):
        page.wait_for_timeout(700)  # écriture différée du brouillon (250 ms)
        return self.db.lire_brouillon(1)

    def premier_reglage(self, page):
        self.ecran(page, "ouverture").get_by_role("button", name="Commencer").tap()
        self.ecran(page, "poids")
        page.fill("#poids", "87")
        page.locator(".screen.on").get_by_role("button", name="Suivant").tap()
        self.ecran(page, "taille")
        page.fill("#taille", "180")
        page.fill("#age", "32")
        page.locator('[data-sexe="homme"]').tap()
        page.locator(".screen.on").get_by_role("button", name="Suivant").tap()
        self.ecran(page, "activite").get_by_role("button", name=re.compile("Légèrement actif")).tap()
        self.ecran(page, "objectif").get_by_role("button", name="Perdre du poids").tap()
        self.ecran(page, "cible")
        page.fill("#vise", "77")
        expect(page.locator("#calculer")).to_be_enabled()
        page.locator("#calculer").tap()
        self.ecran(page, "calcul").get_by_role("button", name="C'est parti").tap()
        self.ecran(page, "jour")

    def test_1_retraverser_n_ecrit_pas_de_brouillon(self):
        """Premier réglage fait de bout en bout, puis retours depuis le jour jusqu'à la première question : pas de
        brouillon en base ; une valeur changée en chemin est gardée (brouillon écrit)."""
        self.vide_reglage()
        ctx, page, erreurs = self.ouvrir_f(FMT)
        page.goto(self.base + "/")
        self.premier_reglage(page)
        self.assertIsNone(self.brouillon(page), "brouillon laissé par le réglage fini")
        for nom in ("jour", "calcul", "cible", "objectif", "activite", "taille"):
            self.toucher_retour(page, nom)
        self.ecran(page, "poids")
        self.assertIsNone(self.brouillon(page), "brouillon écrit en retraversant un réglage fini")
        page.fill("#poids", "86")  # une vraie saisie : elle se garde
        b = self.brouillon(page)
        self.assertIsNotNone(b, "valeur changée en chemin perdue")
        self.assertEqual(b["reglage"]["poids_kg"], 86)
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_2_reglage_refait_garde_son_brouillon(self):
        """Garde : « Refaire le réglage » est un réglage en cours ; chaque question atteinte s'écrit au brouillon
        (l'appli relancée la reprend), même sans rien changer."""
        self.remise()
        ctx, page, erreurs = self.ouvrir_f(FMT)
        page.goto(self.base + "/")
        self.onglet(page, "Moi")
        self.ecran(page, "moi").get_by_role("button", name="Refaire le réglage").tap()
        self.ecran(page, "poids")
        page.locator(".screen.on").get_by_role("button", name="Suivant").tap()
        self.ecran(page, "taille")
        b = self.brouillon(page)
        self.assertIsNotNone(b, "réglage refait sans brouillon")
        self.assertEqual(b["etape"], "taille")
        page.reload()
        self.ecran(page, "taille")
        page.locator(".screen.on").get_by_role("button", name="Suivant").tap()
        self.ecran(page, "activite")
        self.assertEqual(self.brouillon(page)["etape"], "activite")
        self.assertEqual(erreurs, [])
        ctx.close()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
