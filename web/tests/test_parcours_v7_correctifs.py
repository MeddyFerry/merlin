"""Parcours navigateur, correctifs du lot web v7 après la relecture en aveugle t_8494e6fb (expert) : les sondes de
l'écran du relecteur (`relecture_expert_t_8494e6fb/essais/sonde5_ecran.py`, sections B1, B2, B4) reprises comme tests,
écrites avant le code, aux formats 430 × 932 et 375 × 812.

- I1 : un double toucher ne valide jamais une décision non voulue.
  - Carte de rattrapage et proposition du lundi en attente le même jour : la carte du lundi ne prend pas la place de
    la carte de rattrapage sous le doigt ; elle revient au prochain affichage du jour, et ses boutons ne répondent à
    rien pendant 600 ms après son arrivée. 32 doubles touchers (2 formats, 2 boutons, écarts de 150 à 800 ms, latence
    0 et 150 ms) : aucune décision du lundi.
  - Moi → Objectif, « Revenir à … » : le bandeau ne décale pas l'interrupteur « Bonus d'activité » ; un second toucher
    ne le coupe pas.
- m2 : à 600 ms de latence, un double toucher sur « Passer à … » ou « Garder … » n'envoie qu'une décision ; aucun
  message d'erreur sous « C'est fait ».
- m3 : « Revenir à … » se défait par « Annuler », comme partout ailleurs (Semaine et Moi → Objectif).

  cd web && PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_parcours_v7_correctifs -v
"""
import re
import unittest
from datetime import timedelta

from . import test_parcours_v7 as v7  # module : ses classes de test ne doivent pas être rejouées ici
from .test_parcours_v2 import SANS_NAVIGATEUR, sync_playwright
from .test_parcours_v3 import aujourdhui

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None

FORMATS = v7.FORMATS
lundi_de = v7.lundi_de
espaces = v7.espaces
num = v7.num

# ce qui est sous le doigt (sonde 5 du relecteur)
SOUS_JS = """([x, y]) => {
  const e = document.elementFromPoint(x, y);
  if (!e) return null;
  const b = e.closest('button, a, [role=switch], [data-go], .ligne');
  const d = b || e;
  return {quoi: d.id ? '#' + d.id : d.tagName.toLowerCase(), texte: (d.textContent || '').trim().slice(0, 60),
          inactif: !!(d.disabled || d.closest('[inert]'))};
}"""


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Correctifs(v7.V7):
    def bilan(self, jours=56):
        """``jours`` jours de repas à 2 000 kcal et une pesée par jour (−2,9 kg par 28 jours) avant le lundi ; le suivi
        commence 200 jours avant par un repas (I2 : c'est le premier repas qui ouvre le suivi)."""
        auj = aujourdhui()
        debut = lundi_de(auj) - timedelta(days=jours)
        motif = [1, -1, 0.5, -0.5]
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("UPDATE pesee SET jour = ? WHERE user_id = 1", ((auj - timedelta(days=200)).isoformat(),))
        self.mange_kcal(auj - timedelta(days=200), 2000, "midi")
        for t in range(jours):
            self.mange_kcal(debut + timedelta(days=t), 2000, "midi")
            self.db.ajouter_pesee(1, round(87.0 - 2.9 * t / 28 + 0.3 * motif[t % 4], 4), debut + timedelta(days=t))

    def pose(self, exces_hier=None):
        self.remise()
        self.bilan()
        if exces_hier:
            self.mange_kcal(aujourdhui() - timedelta(days=1), round(self.db.lire_profil(1)["cible_kcal"]) + exces_hier)

    def ouvre(self, fmt, latence=0):
        ctx, page, erreurs = self.ouvrir_v4(fmt)
        envois = []
        page.on("request", lambda r: envois.append(f"{r.method} {r.url.split('/api/')[1]}")
                if "/api/" in r.url and r.method != "GET" else None)
        if latence:
            cdp = ctx.new_cdp_session(page)
            cdp.send("Network.enable")
            cdp.send("Network.emulateNetworkConditions", {"offline": False, "latency": latence,
                                                          "downloadThroughput": -1, "uploadThroughput": -1})
        page.goto(self.base + "/")
        self.jour_affiche(page, aujourdhui(), 20.0)
        return ctx, page, erreurs, envois

    @staticmethod
    def centre(loc):
        loc.scroll_into_view_if_needed()
        b = loc.bounding_box()
        return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2

    def double(self, page, loc, ecart):
        """Deux touchers au même point, à ``ecart`` ms (sonde 5) ; rend ce qui était sous le doigt au second."""
        page.wait_for_timeout(900)  # l'écran et ses cartes sont posés, plus rien ne glisse
        x, y = self.centre(loc)
        page.wait_for_timeout(200)
        x, y = self.centre(loc)
        page.touchscreen.tap(x, y)
        page.wait_for_timeout(ecart)
        sous = page.evaluate(SOUS_JS, [x, y])
        page.touchscreen.tap(x, y)
        page.wait_for_timeout(1500)
        return sous

    def rattrapages(self):
        with self.db.reserve.connexion() as cx:
            return [(r["jour_exces"], r["decision"]) for r in cx.execute("SELECT * FROM rattrapage WHERE user_id = 1")]

    def erreur_jour(self, page):
        return espaces(page.locator('.screen.on [data-erreur]').first.text_content())

    def vers_objectif(self, page):
        page.locator('.screen.on [data-onglet="moi"]').tap()
        self.ecran(page, "moi")
        page.locator('.screen.on [data-go="calculdetail"]').tap()
        return self.ecran(page, "calculdetail")


class DoubleToucherRattrapagePuisLundi(Correctifs):
    def test_1_aucune_decision_du_lundi(self):
        """Sonde 5, B1 : 32 doubles touchers sur la carte de rattrapage, la proposition du lundi en attente."""
        auj = aujourdhui()
        hier = auj - timedelta(days=1)
        for fmt in FORMATS:
            for latence in (0, 150):
                for bouton in ("accepte", "refuse"):
                    for ecart in (150, 300, 500, 800):
                        with self.subTest(format=fmt, latence=latence, bouton=bouton, ecart=ecart):
                            self.pose(exces_hier=900)
                            self.assertIsNotNone(self.db.proposition_recalage(1, auj))
                            ctx, page, erreurs, envois = self.ouvre(fmt, latence)
                            expect(page.locator("#rattrapage")).to_be_visible(timeout=10000)
                            expect(page.locator("#recalage")).to_be_hidden()
                            sous = self.double(page, page.locator(f'#rattrapage [data-rattrapage="{bouton}"]'), ecart)
                            self.assertIsNone(self.db.decision_recalage(1, lundi_de(auj)), f"sous le doigt : {sous}")
                            self.assertEqual([e for e in envois if e.startswith("POST recalage")], [])
                            self.assertEqual(self.rattrapages(), [(hier.isoformat(), bouton)])
                            # la carte du lundi ne prend pas la place de celle qu'on vient de toucher
                            expect(page.locator("#recalage")).to_be_hidden()
                            self.assertEqual(erreurs, [])
                            ctx.close()

    def test_2_la_carte_du_lundi_revient_ensuite_et_attend_600_ms(self):
        """Au prochain affichage du jour, la carte du lundi est là ; arrivée sous le doigt, elle ne répond à rien
        pendant 600 ms, puis répond."""
        auj = aujourdhui()
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.pose(exces_hier=900)
                ctx, page, erreurs, envois = self.ouvre(fmt)
                carte = page.locator("#recalage")
                page.locator('#rattrapage [data-rattrapage="refuse"]').tap()
                expect(page.locator("#rattrapage")).to_be_hidden()
                page.wait_for_timeout(1000)
                expect(carte).to_be_hidden()
                page.locator('.screen.on [data-onglet="semaine"]').tap()
                self.ecran(page, "semaine")
                # la lecture de la proposition est retenue, puis rendue : la carte arrive pendant qu'on touche
                retenues = []

                def retiens(route):
                    retenues.append(route)

                page.route("**/api/recalage", retiens)
                page.locator('.screen.on [data-onglet="jour"]').tap()
                self.ecran(page, "jour")
                for _ in range(100):
                    if retenues:
                        break
                    page.wait_for_timeout(50)
                self.assertTrue(retenues, "GET /api/recalage jamais parti")
                for r in retenues:
                    r.continue_()
                page.unroute("**/api/recalage", retiens)
                expect(carte).to_be_visible()
                bouton = carte.locator('[data-recalage="accepte"]')
                x, y = self.centre(bouton)
                page.touchscreen.tap(x, y)
                page.wait_for_timeout(300)
                self.assertEqual([e for e in envois if e.startswith("POST recalage")], [])
                self.assertIsNone(self.db.decision_recalage(1, lundi_de(auj)))
                page.wait_for_timeout(500)
                page.touchscreen.tap(x, y)
                expect(carte).to_be_hidden()
                self.assertEqual([e for e in envois if e.startswith("POST recalage")], ["POST recalage"])
                self.assertEqual(self.db.decision_recalage(1, lundi_de(auj))["decision"], "accepte")
                self.assertEqual(erreurs, [])
                ctx.close()


class DoubleToucherLundiReseauLent(Correctifs):
    def test_1_une_seule_decision_a_600_ms(self):
        """Sonde 5, B2 à 600 ms de latence (m2) : un seul envoi, pas de « pas de proposition » sous « C'est fait »."""
        auj = aujourdhui()
        for fmt in FORMATS:
            for bouton in ("accepte", "refuse"):
                for ecart in (150, 300, 500):
                    with self.subTest(format=fmt, bouton=bouton, ecart=ecart):
                        self.pose()
                        ctx, page, erreurs, envois = self.ouvre(fmt, 600)
                        expect(page.locator("#recalage")).to_be_visible(timeout=20000)
                        self.double(page, page.locator(f'#recalage [data-recalage="{bouton}"]'), ecart)
                        page.wait_for_timeout(1200)
                        self.assertEqual([e for e in envois if e.startswith("POST recalage")], ["POST recalage"])
                        self.assertEqual(self.db.decision_recalage(1, lundi_de(auj))["decision"], bouton)
                        self.assertEqual(self.erreur_jour(page), "")
                        expect(page.locator("#toast-texte")).to_contain_text(
                            "C'est fait" if bouton == "accepte" else "C'est noté")
                        self.assertEqual(erreurs, [])
                        ctx.close()


class RevenirA(Correctifs):
    def accepte(self):
        self.pose()
        self.db.decider_recalage(1, lundi_de(aujourdhui()), "accepte", aujourdhui())
        self.assertEqual(self.db.lire_profil(1)["reglage"]["activite"], "modere")

    def test_1_moi_double_toucher_l_interrupteur_ne_bouge_pas(self):
        """Sonde 5, B4 (I1) : « Revenir à … » puis un second toucher au même point ; le bonus reste allumé,
        l'interrupteur n'a pas bougé, un seul envoi."""
        for fmt in FORMATS:
            for ecart in (300, 600, 800):
                with self.subTest(format=fmt, ecart=ecart):
                    self.accepte()
                    ctx, page, erreurs, envois = self.ouvre(fmt)
                    s = self.vers_objectif(page)
                    b = s.locator("#reglage-revenir")
                    expect(b).to_be_visible(timeout=10000)
                    inter = s.locator("#bonus-actif")
                    page.wait_for_timeout(900)
                    avant = inter.bounding_box()
                    sous = self.double(page, b, ecart)
                    self.assertTrue(self.db.lire_profil(1)["bonus_actif"], f"sous le doigt : {sous}")
                    self.assertEqual(envois, ["POST recalage/annuler"])
                    expect(inter).to_have_attribute("aria-checked", "true")
                    self.assertEqual(inter.bounding_box()["y"], avant["y"])  # le bandeau ne décale pas la carte
                    expect(page.locator("#toast-texte")).to_contain_text("Revenu à « Légèrement actif ».")
                    expect(page.locator("#toast-annuler")).to_be_visible()
                    self.assertEqual(erreurs, [])
                    ctx.close()

    def test_2_moi_annuler_rend_le_niveau(self):
        """m3 : « Revenir à … » a son « Annuler » ; défait, le niveau accepté revient et « Revenir à … » aussi."""
        auj = aujourdhui()
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.accepte()
                modere = round(self.db.lire_profil(1)["cible_kcal"])
                ctx, page, erreurs, envois = self.ouvre(fmt)
                s = self.vers_objectif(page)
                b = s.get_by_role("button", name="Revenir à « Légèrement actif »")
                expect(b).to_be_visible(timeout=10000)
                b.tap()
                expect(page.locator("#toast-texte")).to_have_text(re.compile(
                    r"^Revenu à « Légèrement actif »\. Objectif : " + num(1812) + r" kcal\.$"))
                self.assertEqual(self.db.lire_profil(1)["reglage"]["activite"], "leger")
                expect(b).to_be_hidden()
                page.wait_for_timeout(700)
                page.locator("#toast-annuler").tap()
                expect(page.locator("#toast-texte")).to_have_text(re.compile(
                    r"^Niveau « Modérément actif » gardé\. Objectif : " + num(modere) + r" kcal\.$"))
                expect(page.locator("#toast-annuler")).to_be_hidden()
                self.assertEqual(self.db.lire_profil(1)["reglage"]["activite"], "modere")
                self.assertEqual(self.db.decision_recalage(1, lundi_de(auj))["decision"], "accepte")
                expect(b).to_be_visible()
                self.assertTrue(self.db.lire_profil(1)["bonus_actif"])
                self.assertEqual(envois, ["POST recalage/annuler", "POST recalage/annuler"])
                page.wait_for_timeout(500)
                self.contrastes(page, f"Annuler de « Revenir à » {fmt}")
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_3_semaine_annuler_rend_le_niveau(self):
        auj = aujourdhui()
        fmt = FORMATS[1]
        self.accepte()
        ctx, page, erreurs, envois = self.ouvre(fmt)
        page.locator('.screen.on [data-onglet="semaine"]').tap()
        s = self.ecran(page, "semaine")
        b = s.get_by_role("button", name="Revenir à « Légèrement actif »")
        expect(b).to_be_visible(timeout=10000)
        b.tap()
        expect(page.locator("#toast-texte")).to_contain_text("Revenu à « Légèrement actif ».")
        self.assertEqual(self.db.lire_profil(1)["reglage"]["activite"], "leger")
        page.wait_for_timeout(700)
        page.locator("#toast-annuler").tap()
        expect(page.locator("#toast-texte")).to_contain_text("Niveau « Modérément actif » gardé.")
        self.assertEqual(self.db.lire_profil(1)["reglage"]["activite"], "modere")
        self.assertEqual(self.db.decision_recalage(1, lundi_de(auj))["decision"], "accepte")
        expect(b).to_be_visible()
        self.assertEqual(erreurs, [])
        ctx.close()


if __name__ == "__main__":
    unittest.main()
