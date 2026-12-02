"""Correctifs v6, second tour (carte t_a5591a2e, relecture en aveugle t_c8ab9189), parcours navigateur aux formats de
l'iPhone de Meddy (430 × 932) et du plus petit iPhone visé (375 × 812). Écrits avant le code : rouges sur `6b9d580`.

- I4 à l'écran (R4 de la relecture) : A, excès de 300 il y a 3 jours, accepté il y a 2 jours (plan de 2 jours, fini
  hier) ; B, excès de 2 260 hier, accepté par « Rattraper en douceur » ; puis le jour J de A corrigé à 4 060. L'écran
  montre 1 530 à manger (le plancher), la puce ne nomme que B (n5 : un seul plan par jour), pas de « plan mis à jour ».
- n3 : menu de l'appui long → « Supprimer » touché deux fois (150, 300, 500, 700 ms) : une seule ligne part, on reste
  sur le repas (« + Ajouter à ce repas » ne s'ouvre pas) et « Annuler » reste offert.
- n4 : « Rattrapage annulé. Objectifs revenus à la normale. » se voit dans « Comment Merlin calcule », pas seulement
  pour le lecteur d'écran.

  cd web && PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright MERLIN_GIS_REEL=1 \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_parcours_v6_correctifs2 -v
"""
import re
import unittest
from datetime import timedelta

from merlin_web import calcul

from . import test_parcours_v6 as v6  # module : ses classes de test ne doivent pas être rejouées ici
from .test_parcours_v2 import SANS_NAVIGATEUR, sync_playwright
from .test_parcours_v3 import aujourdhui

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None

FORMATS = v6.FORMATS
SAUMON, RIZ, SKYR = v6.SAUMON, v6.RIZ, v6.SKYR
PERDRE, num = v6.PERDRE, v6.num
ANNULE = "Rattrapage annulé. Objectifs revenus à la normale."


class Base2(v6.V6):
    def profil_base(self, cible=1800.0):
        r = calcul.valider_reglage(PERDRE)
        c = calcul.calculer(r, aujourdhui())
        c["cible_kcal"] = cible
        self.db.ecrire_profil(1, r, c, jour=aujourdhui() - timedelta(days=40))

    def mange_kcal(self, jour, kcal, repas="soir"):
        return self.db.ajouter(1, dict(self.cat.aliment(SAUMON), energie_kcal=100), kcal, repas, jour)


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Empilement(Base2):
    def test_1_R4_plan_fini_corrige_pendant_un_autre_plan(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                self.profil_base()
                auj = aujourdhui()
                ja, hier = auj - timedelta(days=3), auj - timedelta(days=1)
                la = self.mange_kcal(ja, 2100)
                self.db.decider_rattrapage(1, ja, "accepte", auj - timedelta(days=2))  # avant-hier et hier, à −150
                self.mange_kcal(hier, 4060)
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                carte = page.locator("#rattrapage")
                expect(carte).to_be_visible()
                carte.get_by_role("button", name="Rattraper en douceur").tap()
                expect(carte).to_be_hidden()
                expect(page.locator("#reste")).to_have_text(re.compile("^" + num(1530) + "$"))
                self.db.modifier(1, la["id"], auj, quantite=4060)  # le jour J de A corrigé, sa fenêtre encore ouverte
                page.wait_for_function("() => !(history.state && history.state.couche)")
                page.reload()
                self.jour_affiche(page, auj)
                page.wait_for_timeout(900)  # le jour relit le rattrapage après son affichage
                expect(page.locator("#reste")).to_have_text(re.compile("^" + num(1530) + "$"))
                expect(page.locator("#puce-ajuste")).to_have_text(re.compile(
                    r"^Objectif " + num(1530) + r" kcal · rattrapage du " + f"{hier:%d/%m}" + r" \(−270\), jour 1 sur 4$"))
                self.assertNotIn("plan mis à jour", page.locator("#toast-texte").text_content() or "")
                j = self.db.jour(1, auj, auj)
                self.assertEqual((j["cible_kcal"], j["ajustement_kcal"]), (1530, -270))
                self.assertEqual([x["jour_exces"] for x in j["rattrapages"]], [hier.isoformat()])
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class MenuDoubleToucher(Base2):
    def test_1_supprimer_du_menu_touche_deux_fois(self):
        for fmt in FORMATS:
            for ecart in (150, 300, 500, 700):
                with self.subTest(format=fmt, ecart=ecart):
                    self.remise()
                    self.note5(aujourdhui(), "midi", (SAUMON, 150), (RIZ, 100), (SKYR, 120))
                    ctx, page, erreurs = self.ouvrir_v4(fmt)
                    page.goto(self.base + "/")
                    self.ouvre_repas(page, "midi")
                    lignes = page.locator(".screen.on #repas-lignes .ligne[data-ligne]")
                    expect(lignes).to_have_count(3)
                    page.wait_for_timeout(600)
                    self.appui_long(page, lignes.nth(1), 750)
                    menu = page.locator("#menu-aliment")
                    expect(menu).to_be_visible()
                    page.wait_for_timeout(400)
                    b = menu.locator('[data-menu="supprimer"]').bounding_box()
                    x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
                    page.touchscreen.tap(x, y)
                    page.wait_for_timeout(ecart)
                    page.touchscreen.tap(x, y)
                    page.wait_for_timeout(1200)
                    self.ecran(page, "repas")  # « + Ajouter à ce repas » ne s'est pas ouvert
                    expect(lignes).to_have_count(2)
                    self.assertEqual(len(self.notees()), 2)
                    expect(page.locator("#toast-annuler")).to_be_visible()  # « Annuler » n'est pas perdu
                    page.locator("#toast-annuler").tap()
                    expect(lignes).to_have_count(3)
                    self.assertEqual(len(self.notees()), 3)
                    self.assertEqual(erreurs, [])
                    ctx.close()

    def test_2_un_toucher_ailleurs_repond_tout_de_suite(self):
        """La garde du double toucher ne vaut qu'au même endroit : « Annuler » du bandeau, touché juste après, défait
        la suppression."""
        self.remise()
        self.note5(aujourdhui(), "midi", (SAUMON, 150), (RIZ, 100), (SKYR, 120))
        ctx, page, erreurs = self.ouvrir_v4(FORMATS[1])
        page.goto(self.base + "/")
        self.ouvre_repas(page, "midi")
        lignes = page.locator(".screen.on #repas-lignes .ligne[data-ligne]")
        expect(lignes).to_have_count(3)
        page.wait_for_timeout(600)
        self.appui_long(page, lignes.nth(1), 750)
        menu = page.locator("#menu-aliment")
        expect(menu).to_be_visible()
        page.wait_for_timeout(400)
        menu.locator('[data-menu="supprimer"]').tap()
        expect(lignes).to_have_count(2)
        page.wait_for_timeout(650)  # passé la garde du bandeau (600 ms), dans la seconde du double toucher
        page.locator("#toast-annuler").tap()
        expect(lignes).to_have_count(3)
        self.assertEqual(erreurs, [])
        ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class AnnulationVisible(Base2):
    def test_1_rattrapage_annule_se_voit(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                self.profil_base()
                auj = aujourdhui()
                self.mange_kcal(auj - timedelta(days=1), 4060)
                self.db.decider_rattrapage(1, auj - timedelta(days=1), "accepte", auj)
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                page.locator("#puce-ajuste").tap()
                info = page.locator("#infobulle")
                expect(info).to_be_visible()
                info.get_by_role("button", name=re.compile("^Annuler le rattrapage")).tap()
                info.locator("#rattrapage-question").get_by_role("button", name="Annuler le rattrapage").tap()
                message = info.get_by_text(ANNULE, exact=True)
                expect(message).to_be_visible()
                expect(page.locator("#annonce")).to_have_text(ANNULE)  # et toujours dit au lecteur d'écran
                b = message.bounding_box()
                self.assertGreaterEqual(b["y"], 0)
                self.assertLessEqual(b["y"] + b["height"], fmt[1])  # visible sans défiler
                self.assertLessEqual(b["x"] + b["width"], fmt[0])
                page.wait_for_timeout(600)
                self.contrastes(page, f"rattrapage annulé {fmt}")
                page.locator("#fermer-infobulle").tap()
                expect(page.locator("#puce-ajuste")).to_be_hidden()
                expect(page.locator("#reste")).to_have_text(re.compile("^" + num(1800) + "$"))
                self.assertEqual(erreurs, [])
                ctx.close()


if __name__ == "__main__":
    unittest.main()
