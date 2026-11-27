"""Parcours navigateur : constats de la relecture du lot web (t_0ec388e2) et effets magiques (26/11).

I1 : passage de minuit ; M1 : poids refusé sans message ; M5 : plancher ; M6 : recherche coupée ;
M8 : réseau coupé pendant un ajout. Effets : courts, coupés si « réduire les animations », sans retard
d'action de plus de 300 ms, jamais sur le logo.
Lancer avec /opt/data/venvs/scrapling/bin/python (Playwright) et PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright.
"""
import re
import unittest
from datetime import datetime, time as heure, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from merlin_web import calcul

from .test_parcours_v2 import SANS_NAVIGATEUR, Navigateur, sync_playwright

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None

APP_CSS = Path(__file__).resolve().parents[1] / "static" / "app.css"
PARIS_TZ = ZoneInfo("Europe/Paris")


def aujourdhui():
    return datetime.now(PARIS_TZ).date()


def profil(db, uid=1, **k):
    d = dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger", objectif="perdre",
             poids_vise_kg=77)
    d.update(k)
    r = calcul.valider_reglage(d)
    c = calcul.calculer(r, aujourdhui())
    db.ecrire_profil(uid, r, c, jour=aujourdhui())
    return c


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Relecture(Navigateur):
    @classmethod
    def preparer(cls):
        profil(cls.db)

    def ajouter_par_recherche(self, page, texte, cle):
        self.ecran(page, "ajout")
        page.fill("#recherche", texte)
        page.locator(f'#resultats [data-cle="{cle}"]').tap()
        s = self.ecran(page, "portion")
        s.get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajoute")

    def lignes(self):
        return [(x["nom"], x["jour"], x["repas"]) for x in self.db.journal_periode(1, None, None)]

    def test_1_passage_de_minuit(self):
        """I1 : laissée la veille au soir sur l'écran de recherche, l'appli note le lendemain matin."""
        veille = datetime.combine(aujourdhui(), heure(23, 50), tzinfo=PARIS_TZ)
        ctx, page, erreurs = self.ouvrir()
        page.clock.install(time=veille)
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Ajouter", exact=True).tap()
        self.ajouter_par_recherche(page, "skyr", "ciqual:19024")
        page.get_by_role("button", name=re.compile(r"^Terminer ")).tap()
        self.ecran(page, "jour").get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout")
        # nuit : le téléphone dort sur l'écran de recherche, puis revient au premier plan à 8 h 30
        page.clock.fast_forward("08:40:00")
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        self.ajouter_par_recherche(page, "saumon", "ciqual:26037")
        lendemain = (aujourdhui() + timedelta(days=1)).isoformat()
        self.assertIn(("Saumon, cuit au four", lendemain, "matin"), self.lignes())
        page.get_by_role("button", name=re.compile(r"^Terminer ")).tap()
        self.ecran(page, "jour")
        expect(page.locator("#vers-aujourdhui")).to_be_hidden()  # le jour affiché est bien le lendemain
        self.assertEqual(erreurs, [])
        ctx.close()
        for x in self.db.journal_periode(1, None, None):
            self.db.retirer(1, x["id"])

    def test_2_poids_refuse_dit_pourquoi(self):
        """M1 : un poids hors bornes affiche un message sur l'écran du poids."""
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Refaire")).tap()
        s = self.ecran(page, "poids")
        page.fill("#poids", "20")
        s.get_by_role("button", name="Suivant").tap()
        expect(s.locator('[data-erreur="poids"]')).to_have_text(re.compile("30"))
        self.ecran(page, "poids")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_3_plancher_sous_la_depense(self):
        """M5 : dépense déjà sous le plancher : pas de « plancher appliqué » sous une cible plus basse."""
        ctx, page, erreurs = self.ouvrir()
        avant = self.db.lire_profil(1)
        try:
            profil(self.db, poids_kg=45, taille_cm=150, age=80, sexe="femme", activite="sedentaire",
                   poids_vise_kg=43)
            page.goto(self.base + "/")
            self.ecran(page, "jour")
            page.evaluate("history.pushState({merlin: 1, pos: 1, ecran: 'calculdetail'}, '')")
            page.evaluate("dispatchEvent(new PopStateEvent('popstate', {state: history.state}))")
            s = self.ecran(page, "calculdetail")
            texte = s.locator("#detail-calcul").inner_text()
            self.assertNotIn("appliqué", texte)
            self.assertIn("déjà sous", texte)
            self.assertEqual(erreurs, [])
        finally:
            ctx.close()
            r = calcul.valider_reglage(avant["reglage"])
            self.db.ecrire_profil(1, r, calcul.calculer(r, aujourdhui()), jour=aujourdhui())

    def test_4_recherche_coupee_le_dit(self):
        """M6 : recherche coupée par le budget et aucun résultat : pas « Aucun aliment trouvé »."""
        ctx, page, erreurs = self.ouvrir()
        page.route("**/api/chercher?*", lambda r: r.fulfill(status=200, content_type="application/json",
                                                           body='{"resultats": [], "partiel": true}'))
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout")
        page.fill("#recherche", "cho")
        expect(page.locator("#etat-recherche")).to_have_text(re.compile("trop longue|précise"))
        self.assertNotIn("Aucun aliment", page.locator("#etat-recherche").inner_text())
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_5_reseau_coupe_pendant_un_ajout(self):
        """M8 : la saisie reste ; réessayer ne crée pas de doublon même si seule la réponse s'est perdue."""
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout")
        page.fill("#recherche", "skyr")
        page.locator('#resultats [data-cle="ciqual:19024"]').tap()
        s = self.ecran(page, "portion")
        page.fill("#quantite", "175")
        # 1) la requête part, le serveur l'enregistre, mais la réponse se perd
        def reponse_perdue(route):
            route.fetch()
            route.abort("internetdisconnected")
        page.route("**/api/journal", reponse_perdue)
        s.get_by_role("button", name="Ajouter", exact=True).tap()
        expect(s.locator('[data-erreur="portion"]')).to_have_text(re.compile("réseau|connexion", re.I))
        self.ecran(page, "portion")
        self.assertEqual(page.input_value("#quantite"), "175")
        # 2) le réseau revient, on réessaie : une seule ligne
        page.unroute("**/api/journal")
        s.get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajoute")
        skyr = [x for x in self.db.journal_periode(1, None, None) if x["cle"] == "ciqual:19024"]
        self.assertEqual(len(skyr), 1, skyr)
        self.assertEqual(skyr[0]["quantite"], 175)
        self.assertEqual([e for e in erreurs if "ERR_INTERNET_DISCONNECTED" not in e], [])
        ctx.close()
        for x in self.db.journal_periode(1, None, None):
            self.db.retirer(1, x["id"])


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Effets(Navigateur):
    @classmethod
    def preparer(cls):
        c = profil(cls.db)
        # journée remplie à la cible (± 5 %) : l'anneau scintille
        a = cls.cat.aliment("ciqual:26037")
        cls.db.ajouter(1, a, round(c["cible_kcal"] / a["energie_kcal"] * 100, 1), "midi", aujourdhui())

    def effets(self, page):
        return page.evaluate("document.querySelectorAll('.effet').length")

    def test_1_anneau_scintille_a_la_cible(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "jour")
        expect(page.locator("#anneau")).to_have_class(re.compile(r"\bscintille\b"), timeout=1500)
        expect(page.locator("#anneau")).not_to_have_class(re.compile(r"\bscintille\b"), timeout=2500)
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_2_poudre_du_plus_et_ajout_sans_retard(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        s = self.ecran(page, "jour")
        page.evaluate("""() => {
          window.__t = {};
          addEventListener('pointerdown', () => { window.__t.down = performance.now(); }, true);
          for (const id of ['ajout', 'ajoute']) {
            const e = document.querySelector(`.screen[data-id="${id}"]`);
            new MutationObserver(() => { if (e.classList.contains('on')) window.__t[id] = performance.now(); })
              .observe(e, { attributes: true, attributeFilter: ['class'] });
          }
        }""")
        s.get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout")
        self.assertGreater(page.evaluate("document.querySelectorAll('.effet.poudre').length"), 0)  # du « + »
        t = page.evaluate("window.__t")
        self.assertLess(t["ajout"] - t["down"], 300)
        page.fill("#recherche", "skyr")
        page.locator('#resultats [data-cle="ciqual:19024"]').tap()
        p = self.ecran(page, "portion")
        # traînée d'étoiles sur le curseur des grammes
        page.locator("#quantite-curseur").evaluate("""async (c) => {
          for (const v of [120, 160, 200, 240, 280]) {
            c.value = String(v);
            c.dispatchEvent(new Event('input', { bubbles: true }));
            await new Promise((ok) => setTimeout(ok, 70));
          }
        }""")
        self.assertGreater(page.evaluate("document.querySelectorAll('.effet.trainee').length"), 0)
        page.evaluate("window.__t.down = undefined")
        p.get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajoute")
        t = page.evaluate("window.__t")
        self.assertLess(t["ajoute"] - t["down"], 300)  # étincelles comprises : l'action n'attend pas plus
        page.wait_for_timeout(1100)
        self.assertEqual(self.effets(page), 0)  # tout est parti en moins d'une seconde
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_3_pluie_a_la_pesee_et_a_la_fin_du_reglage(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Mes infos")).tap()
        self.ecran(page, "infos")
        expect(page.locator("#infos-poids")).to_have_value("87")  # profil relu avant de saisir
        page.fill("#infos-poids", "86,4")
        page.locator("#infos-poids").press("Enter")
        expect(page.locator("#infos-etat")).to_have_text("Enregistré")
        self.assertGreater(page.evaluate("document.querySelectorAll('.effet.pluie').length"), 0)
        page.get_by_role("button", name="‹ Retour").tap()
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Refaire")).tap()
        for _ in range(2):
            page.locator(".screen.on").get_by_role("button", name="Suivant").tap()
        self.ecran(page, "activite").get_by_role("button", name=re.compile("Légèrement actif")).tap()
        self.ecran(page, "objectif").get_by_role("button", name="Garder mon poids").tap()
        self.ecran(page, "calcul")
        self.assertGreater(page.evaluate("document.querySelectorAll('.effet.pluie').length"), 0)
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_4_reduire_les_animations_coupe_tout(self):
        ctx, page, erreurs = self.ouvrir(reduced_motion="reduce")
        page.goto(self.base + "/")
        s = self.ecran(page, "jour")
        page.evaluate("""() => { window.__vus = 0;
          new MutationObserver((ms) => { for (const m of ms) for (const n of m.addedNodes)
            if (n.classList && n.classList.contains('effet')) window.__vus++; })
            .observe(document.body, { childList: true, subtree: true }); }""")
        self.assertNotRegex(page.locator("#anneau").get_attribute("class"), r"\bscintille\b")
        s.get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout")
        page.fill("#recherche", "skyr")
        page.locator('#resultats [data-cle="ciqual:19024"]').tap()
        self.ecran(page, "portion").get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajoute")
        self.assertEqual(page.evaluate("window.__vus"), 0)
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_5_logo_jamais_anime_ni_recouvert(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        page.evaluate("""() => { window.__sur_logo = 0;
          new MutationObserver(() => {
            const logo = document.querySelector('.screen.on .medaillon img');
            if (!logo) return;
            const l = logo.getBoundingClientRect();
            for (const e of document.querySelectorAll('.effet')) {
              const r = e.getBoundingClientRect();
              if (r.right > l.left && r.left < l.right && r.bottom > l.top && r.top < l.bottom) window.__sur_logo++;
            }
          }).observe(document.body, { childList: true, subtree: true, attributes: true }); }""")
        for img in page.locator(".medaillon img").all():
            self.assertEqual(img.evaluate("e => getComputedStyle(e).animationName"), "none")
            self.assertEqual(img.evaluate("e => getComputedStyle(e.parentElement).animationName"), "none")
        self.assertEqual(page.evaluate("window.__sur_logo"), 0)
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_6_effets_courts_et_sans_saccade(self):
        """Effets : animations de moins d'une seconde, transform et opacity seulement (composées par le GPU)."""
        css = APP_CSS.read_text(encoding="utf-8")
        for nom in ("poudre", "trainee", "pluie", "scintille-anneau", "lueur"):
            with self.subTest(keyframes=nom):
                m = re.search(r"@keyframes\s+" + nom + r"\s*\{(.*?)\}\s*\}", css, re.S)
                self.assertIsNotNone(m, f"@keyframes {nom} absent")
                proprietes = set(re.findall(r"([a-z-]+)\s*:", m.group(1)))
                self.assertLessEqual(proprietes, {"transform", "opacity"}, proprietes)
        for duree in re.findall(r"\.effet[^{]*\{[^}]*animation:[^;}]*?(\d*\.?\d+)(m?s)", css):
            valeur = float(duree[0]) / (1000 if duree[1] == "ms" else 1)
            self.assertLess(valeur, 1.0)


if __name__ == "__main__":
    unittest.main()
