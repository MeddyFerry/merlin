"""Relecture en aveugle t_1a4091cb du lot web v4 (f85ad6a), mineurs n1 à n3, traités avec le report de retour-v3
(carte t_d4dd7ad8), aux formats de l'iPhone de Meddy (430 × 932) et du plus petit iPhone visé (375 × 812). Un test
rouge d'abord pour chacun.

- n1 : « Copier » redevenait touchable entre la réponse du serveur et le changement d'écran (retour au popstate,
  quelques ms plus tard) ; un second toucher à cet instant copiait une seconde fois. Attendu : après une copie
  réussie, le bouton reste coupé jusqu'au changement d'écran.
- n2 : « ‹ Retour » touché pendant qu'une copie est en route : la copie se faisait, l'appli reculait d'un écran de
  plus et le bandeau « Annuler » disparaissait. Attendu : on reste sur l'écran choisi, le bandeau s'y pose.
- n3 : quand le bandeau s'en va (8 s après une copie, 2,5 s après « Copie annulée »), les lignes du repas
  remontaient de sa hauteur ; un doigt qui visait « Retirer » d'une ligne retirait la suivante. Attendu : les lignes
  ne bougent pas tant que l'écran reste affiché, « Copie annulée » compris.

  cd web && PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_parcours_v4_report -v
"""
import unittest
from datetime import date, timedelta

from . import test_parcours_v4_relecture as rel  # module : ses classes de test ne doivent pas être rejouées ici
from .test_parcours_v2 import SANS_NAVIGATEUR, attendre, sync_playwright
from .test_parcours_v3 import aujourdhui

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None

FORMATS = rel.FORMATS
SAUMON, RIZ, SKYR, LAITUE = rel.SAUMON, rel.RIZ, rel.SKYR, rel.LAITUE

# n1 : à l'arrivée de la réponse de /api/repas/copier, le bouton est-il touchable (affiché, non coupé, et sous le
# doigt en son centre) à un moment des 400 ms qui suivent ? « fenetre » : [premier instant, dernier instant, nombre
# de relevés] où il l'était ; si « toucher », un second toucher au premier instant où il l'est (b.click() sur un
# bouton touchable, comme un doigt : un bouton coupé ou caché ne reçoit rien). Relevés entre deux tâches
# (MessageChannel), comme la sonde du relecteur (sonde_ui6).
TOUCHABLE = """(() => { const of = window.fetch;
  window.__n1 = { sel: null, toucher: false, reponses: 0, fenetre: null, clic: null };
  window.fetch = async (...a) => { const r = await of(...a);
    if (String(a[0]).includes('/api/repas/copier')) { const c = window.__n1; c.reponses += 1;
      if (c.sel && c.reponses === 1) { const t0 = performance.now(), mc = new MessageChannel();
        mc.port1.onmessage = () => { const t = performance.now() - t0, b = document.querySelector(c.sel);
          let ok = false;
          if (b && !b.disabled && b.offsetParent) { const q = b.getBoundingClientRect();
            const e = document.elementFromPoint(q.left + q.width / 2, q.top + q.height / 2); ok = !!e && (e === b || b.contains(e)); }
          if (ok) { c.fenetre = c.fenetre || [t, t, 0]; c.fenetre[1] = t; c.fenetre[2] += 1;
            if (c.toucher && !c.clic) { c.clic = { t, ecran: document.querySelector('.screen.on').dataset.id }; b.click(); } }
          if (t < 400) mc.port2.postMessage(0); };
        mc.port2.postMessage(0); } }
    return r; }; })()"""
ARME = "([sel, toucher]) => { window.__n1.sel = sel; window.__n1.toucher = toucher; }"

# n3 : centre du « Retirer » de chaque ligne du repas affiché, par aliment (« Supprimer » depuis le lot web v6)
RETIRER = """() => [...document.querySelectorAll('.screen.on #repas-lignes .ligne')].map((l) => {
  const b = l.querySelector('.retirer'), r = b.getBoundingClientRect();
  return { nom: b.getAttribute('aria-label').replace(/^(?:Retirer|Supprimer) /, ''), x: r.left + r.width / 2, y: r.top + r.height / 2 }; })"""
BANDEAU_PARTI = """(() => { const t = document.querySelector('#toast');
  return t.hidden || getComputedStyle(t).visibility === 'hidden'; })()"""
ECRAN = "document.querySelector('.screen.on').dataset.id"


class Report(rel.Relecture):
    def vers_copie(self, fmt, *init):
        """Midi d'aujourd'hui rempli (saumon, riz) : écran « Copier le midi », scripts `init` posés avant la page."""
        self.note(aujourdhui(), "midi", (SAUMON, 150), (RIZ, 200))
        ctx, page, erreurs = self.ouvrir_v4(fmt)
        for s in init:
            page.add_init_script(s)
        page.goto(self.base + "/")
        self.ouvre_repas(page, "midi").get_by_role("button", name="Copier ce repas vers…").tap()
        self.ecran(page, "copie")
        return ctx, page, erreurs

    def quatre_jours(self, page):
        """Quatre jours de la semaine prochaine cochés (« Demain » retiré)."""
        page.locator('[data-copie-rapide="demain"]').tap()
        jours = self.semaine_prochaine(page)[:4]
        for d in jours:
            page.locator(f'[data-copie-jour="{d}"]').tap()
        expect(page.locator("#copier")).to_have_text("Copier sur 4 jours")
        return [date.fromisoformat(d) for d in jours]

    def ecrans_depuis(self, page, nom):
        """Écrans montrés depuis le dernier passage par `nom` (relevé SUIVI de test_parcours_retour)."""
        vus = page.evaluate("window.__ecrans")
        return vus[len(vus) - 1 - vus[::-1].index(nom):] if nom in vus else vus


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class CopierCoupeJusquAuDepart(Report):
    """n1 : après la réponse, « Copier » n'est plus touchable avant que l'écran change ; un second toucher dès qu'il
    le serait ne copie rien de plus."""

    def verifie(self, page, jours, attendu_ecran="repas"):
        page.wait_for_timeout(1300)
        n1 = page.evaluate("window.__n1")
        self.assertEqual(n1["reponses"], 1, "un second envoi est parti")
        self.assertIsNone(n1["fenetre"], f"« Copier » touchable après la réponse : {n1['fenetre']} (ms), toucher {n1['clic']}")
        for d in jours:
            self.assertEqual(len(self.lignes(d, "midi")), 2, d)
        self.assertEqual(page.evaluate(ECRAN), attendu_ecran)
        expect(page.locator("#toast")).to_be_visible()
        expect(page.locator("#toast-annuler")).to_be_visible()

    def test_1_vers_demain(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.vers_copie(fmt, TOUCHABLE)
                rel.Lent(page)
                page.evaluate(ARME, ["#copier", True])
                page.locator("#copier").tap()
                self.verifie(page, [aujourdhui() + timedelta(days=1)])
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_sur_quatre_jours(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.vers_copie(fmt, TOUCHABLE)
                jours = self.quatre_jours(page)
                rel.Lent(page)
                page.evaluate(ARME, ["#copier", True])
                page.locator("#copier").tap()
                self.verifie(page, jours)
                page.locator("#toast-annuler").tap()  # le bandeau est resté : « Annuler » retire tout
                expect(page.locator("#toast")).to_contain_text("Copie annulée")
                for d in jours:
                    self.assertEqual(self.lignes(d, "midi"), [], d)
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class RetourPendantLaCopie(Report):
    """n2 : « ‹ Retour » touché pendant qu'une copie est en route : on reste où l'on est allé, le bandeau s'y pose,
    « Annuler » retire tout."""

    def parcours(self, fmt, retours):
        self.remise()
        ctx, page, erreurs = self.vers_copie(fmt)
        jours = self.quatre_jours(page)
        retenue = rel.Retenue(page, "**/api/repas/copier")
        page.locator("#copier").tap()
        for _ in range(60):
            if retenue.routes:
                break
            page.wait_for_timeout(50)
        self.assertTrue(retenue.routes, "la copie n'est pas partie")
        for depuis, vers in retours:  # pendant que la copie est en route
            self.retour_affiche(page, depuis).tap()
            self.ecran(page, vers)
            page.wait_for_timeout(200)
        retenue.lache()
        attendu = retours[-1][1]
        attendre(page, "!document.querySelector('#toast').hidden")
        page.wait_for_timeout(900)  # un retour de trop aurait eu le temps de se faire
        self.assertEqual(page.evaluate(ECRAN), attendu)
        self.assertEqual(self.ecrans_depuis(page, "copie"), ["copie"] + [v for _, v in retours])
        for d in jours:
            self.assertEqual(len(self.lignes(d, "midi")), 2, d)
        toast = page.locator("#toast")
        expect(toast).to_be_visible()
        expect(toast).to_contain_text("Midi copié sur 4 jours")
        self.assertEqual(page.evaluate("document.querySelector('#toast').closest('.screen').dataset.id"), attendu)
        toast.get_by_role("button", name="Annuler").tap()
        expect(toast).to_contain_text("Copie annulée")
        for d in jours:
            self.assertEqual(self.lignes(d, "midi"), [], d)
        self.assertEqual(page.evaluate(ECRAN), attendu)
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_1_retour_au_repas(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.parcours(fmt, [("copie", "repas")])

    def test_2_retour_jusqu_au_jour(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.parcours(fmt, [("copie", "repas"), ("repas", "jour")])


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class LeBandeauPartSansBougerLesLignes(Report):
    """n3 : le départ du bandeau (et « Copie annulée » à sa place) ne déplace pas les lignes du repas ; un doigt qui
    vise « Retirer » d'une ligne la retire, elle."""

    def ouvre(self, fmt):
        self.remise()
        self.note(aujourdhui(), "midi", (SAUMON, 150), (RIZ, 200), (SKYR, 100), (LAITUE, 50))
        ctx, page, erreurs = self.ouvrir_v4(fmt)
        page.goto(self.base + "/")
        self.ouvre_repas(page, "midi").get_by_role("button", name="Copier ce repas vers…").tap()
        self.ecran(page, "copie")
        page.locator("#copier").tap()  # demain, même repas
        self.ecran(page, "repas")
        expect(page.locator("#toast")).to_contain_text("Midi copié")
        page.wait_for_timeout(600)  # bandeau posé
        return ctx, page, erreurs

    def memes_places(self, avant, apres, quand):
        self.assertEqual([a["nom"] for a in apres], [a["nom"] for a in avant], quand)
        for a, b in zip(avant, apres):
            self.assertLess(abs(a["y"] - b["y"]), 1, f"{quand} : « Retirer » de {a['nom']} passe de {a['y']:.0f} à {b['y']:.0f} px")

    def vise_et_touche(self, page, vise):
        page.touchscreen.tap(vise["x"], vise["y"])
        page.wait_for_timeout(700)
        noms = [x["nom"] for x in self.db.journal_periode(1, aujourdhui(), aujourdhui()) if x["repas"] == "midi"]
        self.assertEqual(len(noms), 3, noms)
        self.assertNotIn(vise["nom"], noms, f"le doigt visait « Retirer » de {vise['nom']}")

    def plus_de_bandeau_ailleurs(self, page):
        """Changer d'écran retire le bandeau et sa place : le repas rouvert n'en garde rien."""
        self.retour_affiche(page, "repas").tap()
        self.ecran(page, "jour")
        self.assertTrue(page.evaluate("document.querySelector('#toast').hidden"))
        self.ouvre_repas(page, "midi")
        page.wait_for_timeout(400)
        self.assertTrue(page.evaluate("document.querySelector('#toast').hidden"))

    def test_1_copie_faite_8_s(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                ctx, page, erreurs = self.ouvre(fmt)
                avant = page.evaluate(RETIRER)
                self.assertEqual(len(avant), 4)
                attendre(page, BANDEAU_PARTI, 12)
                self.memes_places(avant, page.evaluate(RETIRER), "bandeau parti")
                self.vise_et_touche(page, avant[0])
                self.plus_de_bandeau_ailleurs(page)
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_copie_annulee(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                ctx, page, erreurs = self.ouvre(fmt)
                avant = page.evaluate(RETIRER)
                page.locator("#toast-annuler").tap()
                expect(page.locator("#toast")).to_contain_text("Copie annulée")
                page.wait_for_timeout(600)
                self.memes_places(avant, page.evaluate(RETIRER), "« Copie annulée » posé")
                attendre(page, BANDEAU_PARTI, 6)
                self.memes_places(avant, page.evaluate(RETIRER), "« Copie annulée » parti")
                self.vise_et_touche(page, avant[0])
                self.plus_de_bandeau_ailleurs(page)
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class LectureDuPoidsEnRetard(Report):
    """Vu en jouant la suite sur le correctif (PoidsUnJourPasse rouge une fois à 375 × 812, verte seule) : la lecture
    de l'écran Poids partie à l'arrivée, si sa réponse arrive après celle de la relecture qui suit « Noter »,
    remettait l'ancien poids à l'écran (la pesée notée disparaissait de « poids actuel »)."""

    def test_1_la_pesee_notee_reste_affichee(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour")
                premiere = []

                def retient_la_premiere(route):
                    if not premiere:  # la lecture de l'arrivée : servie tout de suite (sans la pesée), livrée en retard
                        premiere.append((route, route.fetch()))
                    else:
                        route.continue_()
                page.route("**/api/poids*", retient_la_premiere)
                page.locator('.pastille-hub[data-metrique="poids"]').tap()
                self.ecran(page, "balance")
                for _ in range(60):
                    if premiere:
                        break
                    page.wait_for_timeout(50)
                self.assertTrue(premiere, "l'écran Poids n'a pas demandé ses données")
                page.fill("#pesee-jour", "86,5")
                page.locator("#pesee-noter").tap()
                attendre(page, "document.querySelector('#poids-actuel').textContent.includes('86,5')")
                route, reponse = premiere[0]
                route.fulfill(response=reponse)  # la réponse de l'arrivée arrive en dernier
                page.wait_for_timeout(800)
                page.unroute("**/api/poids*")
                expect(page.locator("#poids-actuel")).to_contain_text("86,5")
                expect(page.locator("#pesee-jour")).to_have_value("86,5")
                self.assertEqual(self.db.derniere_pesee(1)["poids_kg"], 86.5)
                self.assertEqual(erreurs, [])
                ctx.close()


if __name__ == "__main__":
    unittest.main()
