"""Parcours navigateur : retour en arrière partout, et ajouts de Meddy du 27/11 (carte t_2bfb73d1), au format de
l'iPhone de Meddy (430 × 932) et du plus petit iPhone visé (375 × 812).

Demande de Meddy (27/11, 00 h 20) : « j'aimerai pouvoir revenir en arrière à chaque fois ».
 1. un bouton « ‹ » sur tous les écrans, sauf le premier écran de la session (le jour ; l'ouverture avant le réglage,
    la connexion, l'écran hors ligne quand l'appli s'ouvre sans réseau : rien derrière eux) ; sur Semaine et Moi, il
    ramène à l'écran précédent ;
 2. le balayage depuis le bord gauche et history.back marchent partout, et ferment une bulle d'aide, un moment,
    la feuille « Comment Merlin calcule » ;
 3. le retour ne fait jamais sortir de l'appli ni perdre une saisie en cours (réglage, quantité, filtres d'export,
    Mes infos) ;
 4. après « C'est noté », le retour mène à l'écran d'avant l'ajout.
Ajout de Meddy (27/11, 00 h 30) : « C'est noté » invite à ajouter un autre aliment au même repas (bouton violet,
petite animation une fois), « Terminer le <repas> » ramène au jour, le résumé du repas est au-dessus ; trois
aliments d'affilée sans repasser par le jour ; « + ajouter » toujours visible en bas du détail d'un repas.
Ajout de Meddy (27/11) : repas vide = Merlin qui a faim (illustration originale dans un fichier à part, 140 px au
plus, texte alternatif), « Merlin a faim… » et « + Ajouter un aliment » ; repas non vide : pas d'illustration.

  cd web && PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_parcours_retour -v
"""
import hashlib
import re
import unittest
import urllib.request
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from .test_parcours_qa import COMPTE_PRINCIPAUX, PRINCIPAUX, QA
from . import test_parcours_v2 as v2  # module : sa classe ConnexionGoogle ne doit pas être rejouée ici
from .test_parcours_v2 import SANS_NAVIGATEUR, TELEPHONE, Navigateur, attendre, sync_playwright
from .test_parcours_v3 import LOGO_SHA256, RACINE, aujourdhui

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None

FORMATS = ((430, 932), (375, 812))
VIOLET = "rgb(113, 97, 239)"  # --violet : action principale
ILLUSTRATION = "/illustrations/merlin_faim.svg"

# « ‹ » de l'écran affiché : affiché, dans l'écran, 44 px de haut au moins
RETOUR_JS = """() => { const b = document.querySelector('.screen.on > .retour[data-retour]');
  if (!b) return null;
  const r = b.getBoundingClientRect(), s = getComputedStyle(b);
  return { visible: !b.closest('[hidden]') && s.display !== 'none' && s.visibility === 'visible' && r.width > 0 && r.height > 0,
           dedans: r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight,
           haut: r.height, texte: b.textContent.trim() }; }"""
# écrans montrés, dans l'ordre (observateur posé avant le premier script de la page)
SUIVI = """(() => { window.__ecrans = [];
  const note = () => { const s = document.querySelector('.screen.on'); const id = s && s.dataset.id;
    if (id && window.__ecrans[window.__ecrans.length - 1] !== id) window.__ecrans.push(id); };
  new MutationObserver(note).observe(document, { subtree: true, attributes: true, attributeFilter: ['class'] }); })()"""
# invitation de « C'est noté » relevée au moment où elle part (elle dure moins d'une seconde) : animations du bouton
# et grains de poussière posés pendant que « C'est noté » est affiché
INVITATION = """(() => { window.__invite = null; window.__poudre = 0;
  new MutationObserver((ms) => {
    const b = document.querySelector('#encore');
    if (b && b.classList.contains('invite') && !window.__invite) {
      window.__invite = b.getAnimations().map((a) => ({ nom: a.animationName || '', fois: a.effect.getTiming().iterations,
        duree: a.effect.getTiming().duration, delai: a.effect.getTiming().delay }));
    }
    const s = document.querySelector('.screen.on');
    if (s && s.dataset.id === 'ajoute') for (const m of ms) for (const n of m.addedNodes)
      if (n.classList && n.classList.contains('poudre')) window.__poudre += 1;
  }).observe(document, { subtree: true, childList: true, attributes: true, attributeFilter: ['class'] }); })()"""
# élément entièrement dans la fenêtre
DANS_LA_FENETRE = """(sel) => { const e = document.querySelector(sel); if (!e) return null; const r = e.getBoundingClientRect();
  return r.width > 0 && r.height > 0 && r.top >= 0 && r.left >= 0 && r.bottom <= innerHeight + 0.5 && r.right <= innerWidth + 0.5; }"""
ANIMATIONS = """(sel) => { const e = document.querySelector(sel); if (!e) return null;
  return e.getAnimations().map((a) => ({ nom: a.animationName || '', etat: a.playState,
    duree: a.effect.getTiming().duration, delai: a.effect.getTiming().delay, fois: a.effect.getTiming().iterations })); }"""


class Retour(QA):
    def remise(self):
        """Base remise à zéro entre deux formats (profil fait, journal vide)."""
        self.setUp()

    def ouvrir_f(self, fmt, bulles_vues=True, **options):
        ctx = self.nav.new_context(**{**TELEPHONE, "viewport": {"width": fmt[0], "height": fmt[1]}}, **options)
        page = ctx.new_page()
        erreurs = []
        page.on("console", lambda m: erreurs.append(f"console {m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: erreurs.append(f"page: {e}"))
        if bulles_vues:
            page.add_init_script("try { localStorage.setItem('merlin.bulles-vues', '3'); } catch (e) {}")
        page.add_init_script(SUIVI)
        page.add_init_script(INVITATION)
        return ctx, page, erreurs

    def retour_affiche(self, page, nom):
        s = self.ecran(page, nom)
        m = page.evaluate(RETOUR_JS)
        self.assertIsNotNone(m, f"{nom} : pas de bouton « ‹ » dans l'écran")
        self.assertTrue(m["visible"], f"{nom} : « ‹ » caché")
        self.assertTrue(m["dedans"], f"{nom} : « ‹ » hors de l'écran")
        self.assertGreaterEqual(m["haut"], 44, nom)
        self.assertEqual(m["texte"], "‹ Retour", nom)
        return s.locator(":scope > .retour[data-retour]")

    def sans_retour(self, page, nom):
        self.ecran(page, nom)
        m = page.evaluate(RETOUR_JS)
        self.assertFalse(m and m["visible"], f"{nom} : « ‹ » affiché sur le premier écran")

    def toucher_retour(self, page, nom):
        self.retour_affiche(page, nom).tap()

    def dans_l_appli(self, page, nom):
        page.wait_for_timeout(450)
        self.assertEqual(page.url, self.base + "/", "sorti de l'appli")
        return self.ecran(page, nom)

    def retour_js(self, page):
        page.evaluate("history.back()")

    def onglet(self, page, nom):
        page.locator(".screen.on .onglets").get_by_role("button", name=nom).tap()

    def ouvre_repas(self, page, repas):
        page.locator(f'.screen.on [data-ouvre-repas="{repas}"]').tap()
        return self.ecran(page, "repas")

    def choisit(self, page, texte, cle):
        page.fill("#recherche", texte)
        page.locator(f'#resultats [data-cle="{cle}"]').tap()
        return self.ecran(page, "portion")

    def lignes_du_jour(self):
        return [(x["nom"], x["quantite"], x["repas"]) for x in self.db.journal_periode(1, aujourdhui(), aujourdhui())]


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class UnRetourPartout(Retour):
    def test_1_un_retour_sur_chaque_ecran(self):
        """Point 1 : « ‹ » partout, sauf le premier écran de la session ; Semaine et Moi : l'écran précédent."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                self.mange("ciqual:19024", 100, repas="midi")
                hier = aujourdhui() - timedelta(days=1)
                self.mange("ciqual:26037", 200, jour=hier)
                ctx, page, erreurs = self.ouvrir_f(fmt)
                page.goto(self.base + "/")
                self.sans_retour(page, "jour")  # premier écran de la session
                attendre(page, "/[0-9]/.test(document.querySelector('#t-jour').textContent)")
                date_du_jour = page.locator("#t-jour").inner_text()
                # onglets : un retour, vers l'écran d'avant (le jour, ou l'onglet quitté)
                self.onglet(page, "Semaine")
                self.toucher_retour(page, "semaine")
                self.sans_retour(page, "jour")
                self.onglet(page, "Moi")
                self.toucher_retour(page, "moi")
                self.sans_retour(page, "jour")
                self.onglet(page, "Semaine")
                self.ecran(page, "semaine")
                self.onglet(page, "Moi")
                self.toucher_retour(page, "moi")
                self.toucher_retour(page, "semaine")  # la semaine était l'écran d'avant Moi
                self.sans_retour(page, "jour")
                # un jour ouvert depuis la semaine : retour vers la semaine, puis le jour d'aujourd'hui intact
                self.onglet(page, "Semaine")
                if hier.weekday() == 6:  # lundi : hier est dans la semaine d'avant (Semaine du lundi au dimanche, lot v5)
                    page.locator("#semaine-avant").tap()
                self.ecran(page, "semaine").locator(f'[data-jour="{hier.isoformat()}"]').tap()
                self.ecran(page, "jour")
                expect(page.locator("#t-jour")).not_to_have_text(date_du_jour)
                self.toucher_retour(page, "jour")  # le jour n'est pas le premier écran ici : il a son retour
                self.toucher_retour(page, "semaine")
                self.sans_retour(page, "jour")
                expect(page.locator("#t-jour")).to_have_text(date_du_jour)
                # écrans de Moi
                self.onglet(page, "Moi")
                for nom, bouton in (("infos", "Mes infos"), ("calculdetail", "Objectif"),
                                    ("export", re.compile("Exporter"))):
                    self.ecran(page, "moi").get_by_role("button", name=bouton).tap()
                    self.toucher_retour(page, nom)
                # réglage refait jusqu'au bout : « C'est parti » mène au jour, qui garde un retour vers la cible
                self.ecran(page, "moi").get_by_role("button", name="Refaire le réglage").tap()
                self.retour_affiche(page, "poids")
                page.locator(".screen.on").get_by_role("button", name="Suivant").tap()
                self.retour_affiche(page, "taille")
                page.locator(".screen.on").get_by_role("button", name="Suivant").tap()
                self.retour_affiche(page, "activite")
                page.locator(".screen.on").get_by_role("button", name=re.compile("Légèrement actif")).tap()
                self.retour_affiche(page, "objectif")
                page.locator(".screen.on").get_by_role("button", name="Perdre du poids").tap()
                self.retour_affiche(page, "cible")
                expect(page.locator("#calculer")).to_be_enabled()
                page.locator("#calculer").tap()
                self.retour_affiche(page, "calcul")
                page.locator(".screen.on").get_by_role("button", name="C'est parti").tap()
                self.toucher_retour(page, "jour")
                self.retour_affiche(page, "calcul")
                page.locator(".screen.on").get_by_role("button", name="C'est parti").tap()
                # ajout : recherche, code-barres, quantité, « C'est noté »
                self.ecran(page, "jour").get_by_role("button", name="Ajouter", exact=True).tap()
                self.retour_affiche(page, "ajout")
                page.locator(".screen.on").get_by_role("button", name="Scanner un code-barres").tap()
                self.toucher_retour(page, "scan")
                self.retour_affiche(page, "ajout")
                self.choisit(page, "skyr", "ciqual:19024")
                self.retour_affiche(page, "portion")
                page.locator(".screen.on").get_by_role("button", name="Ajouter", exact=True).tap()
                self.toucher_retour(page, "ajoute")
                # détail d'un repas
                self.ouvre_repas(page, "midi")
                self.toucher_retour(page, "repas")
                # hors ligne au milieu du parcours : retour vers l'écran d'avant, qui se recharge
                page.route("**/api/semaine?*", lambda r: r.abort("internetdisconnected"))
                self.onglet(page, "Semaine")
                self.retour_affiche(page, "horsligne")
                page.unroute("**/api/semaine?*")
                self.toucher_retour(page, "horsligne")
                expect(page.locator("#semaine-liste .ligne")).to_have_count(7)
                self.retour_affiche(page, "semaine")
                erreurs[:] = [e for e in erreurs if "ERR_INTERNET_DISCONNECTED" not in e]
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_3_le_retour_du_jour_laisse_voir_l_invitation(self):
        """Jour vide atteint par l'onglet (donc avec « ‹ ») : la flèche dessinée vers le « + » reste entière et
        visible, le « + » et les onglets aussi ; « ‹ » ne touche pas la date (vu à 375 × 812 : la flèche passait
        sous le bas de l'écran)."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_f(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour")
                self.onglet(page, "Semaine")
                self.ecran(page, "semaine")
                self.onglet(page, "Jour")
                self.retour_affiche(page, "jour")
                expect(page.locator("#invitation")).to_be_visible()
                attendre(page, "/[0-9]/.test(document.querySelector('#t-jour').textContent)")
                page.wait_for_timeout(450)  # fondu d'arrivée de l'écran
                m = page.evaluate("""() => {
                  const r = (s) => document.querySelector(s).getBoundingClientRect();
                  const f = r('#invitation .fleche-plus');
                  // points de la flèche (haut, milieu, pointe) : rien ne passe par-dessus
                  const libre = [0.1, 0.5, 0.92].every((k) => {
                    const e = document.elementFromPoint(f.left + f.width / 2, f.top + f.height * k);
                    return !!e && !!e.closest('#invitation');
                  });
                  const b = document.querySelector('.screen.on > .retour');
                  const t = document.createRange(); t.selectNodeContents(document.querySelector('#t-jour'));
                  const d = t.getBoundingClientRect(), g = b.getBoundingClientRect();
                  const plus = r('.screen.on .plus'), onglets = r('.screen.on .onglets');
                  return { libre, touche: g.right > d.left && g.left < d.right && g.bottom > d.top && g.top < d.bottom,
                           plus: plus.bottom <= innerHeight, onglets: onglets.bottom <= innerHeight + 0.5 };
                }""")
                self.assertTrue(m["libre"], f"{fmt} : la flèche vers le « + » est cachée")
                self.assertFalse(m["touche"], f"{fmt} : « ‹ » touche la date")
                self.assertTrue(m["plus"] and m["onglets"], f"{fmt} : « + » ou onglets hors de l'écran")
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_premiers_ecrans_sans_retour(self):
        """L'ouverture (avant le réglage) et l'écran hors ligne au lancement : rien derrière eux, pas de « ‹ »."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.vide_reglage()
                ctx, page, erreurs = self.ouvrir_f(fmt)
                page.goto(self.base + "/")
                self.sans_retour(page, "ouverture")
                self.ecran(page, "ouverture").get_by_role("button", name="Commencer").tap()
                self.toucher_retour(page, "poids")
                self.sans_retour(page, "ouverture")
                self.assertEqual(erreurs, [])
                ctx.close()
                ctx, page, erreurs = self.ouvrir_f(fmt)
                page.route("**/api/session", lambda r: r.abort("internetdisconnected"))
                page.goto(self.base + "/")
                self.sans_retour(page, "horsligne")
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class GesteEtRetourDuSysteme(Retour):
    def aller_retour(self, page, depuis, aller, vers):
        """Balayage depuis le bord gauche, puis history.back, puis le retour du navigateur : chaque fois, l'écran
        d'avant."""
        for maniere in ("balayage", "history.back", "go_back"):
            aller()
            self.ecran(page, vers)
            if maniere == "balayage":
                self.balayer(page)
            elif maniere == "history.back":
                self.retour_js(page)
            else:
                page.go_back()
            self.ecran(page, depuis)

    def test_1_partout(self):
        """Point 2 : le geste et history.back marchent sur tous les écrans, onglets et jour compris."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                self.mange("ciqual:19024", 100, repas="midi")
                ctx, page, erreurs = self.ouvrir_f(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour")
                self.aller_retour(page, "jour", lambda: self.onglet(page, "Semaine"), "semaine")
                self.aller_retour(page, "jour", lambda: self.onglet(page, "Moi"), "moi")
                self.aller_retour(page, "jour", lambda: self.ouvre_repas(page, "midi"), "repas")
                self.onglet(page, "Semaine")
                self.aller_retour(page, "semaine", lambda: self.onglet(page, "Jour"), "jour")
                self.aller_retour(page, "semaine", lambda: self.onglet(page, "Moi"), "moi")
                self.onglet(page, "Moi")
                for nom, bouton in (("infos", "Mes infos"), ("calculdetail", "Objectif"),
                                    ("export", re.compile("Exporter"))):
                    self.aller_retour(page, "moi", lambda b=bouton: page.locator(".screen.on").get_by_role(
                        "button", name=b).tap(), nom)
                self.onglet(page, "Jour")
                self.aller_retour(page, "jour", lambda: page.locator(".screen.on .plus").tap(), "ajout")
                page.locator(".screen.on .plus").tap()
                self.aller_retour(page, "ajout", lambda: page.locator(".screen.on").get_by_role(
                    "button", name="Scanner un code-barres").tap(), "scan")
                self.aller_retour(page, "ajout", lambda: self.choisit(page, "skyr", "ciqual:19024"), "portion")
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_le_retour_ferme_la_feuille(self):
        """La feuille « Comment Merlin calcule » se ferme par le geste, history.back, le retour du navigateur,
        « Fermer » et Échap, sans quitter l'écran ni laisser d'entrée d'historique ; une saisie dessous reste."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_f(fmt)
                page.goto(self.base + "/")
                self.onglet(page, "Moi")
                feuille = page.locator("#infobulle")
                for maniere in ("balayage", "history.back", "go_back", "Fermer", "Échap"):
                    with self.subTest(maniere=maniere):
                        self.ecran(page, "moi").get_by_role("button", name="Comment Merlin calcule").tap()
                        expect(feuille).to_be_visible()
                        if maniere == "balayage":
                            self.balayer(page)
                        elif maniere == "history.back":
                            self.retour_js(page)
                        elif maniere == "go_back":
                            page.go_back()
                        elif maniere == "Fermer":
                            feuille.get_by_role("button", name="Fermer").tap()
                        else:
                            page.keyboard.press("Escape")
                        expect(feuille).to_be_hidden()
                        self.dans_l_appli(page, "moi")
                self.toucher_retour(page, "moi")  # un seul retour : aucune entrée de feuille laissée derrière
                self.sans_retour(page, "jour")
                # saisie en cours sous la feuille (réglage refait, poids visé en train d'être tapé)
                self.onglet(page, "Moi")
                self.ecran(page, "moi").get_by_role("button", name="Refaire le réglage").tap()
                for _ in range(2):
                    page.locator(".screen.on").get_by_role("button", name="Suivant").tap()
                self.ecran(page, "activite").get_by_role("button", name=re.compile("Légèrement actif")).tap()
                self.ecran(page, "objectif").get_by_role("button", name="Perdre du poids").tap()
                s = self.ecran(page, "cible")
                page.fill("#vise", "7")  # « 7 », en route vers 79 : pas encore une valeur permise
                s.get_by_role("button", name="Comment Merlin calcule").tap()
                expect(feuille).to_be_visible()
                self.retour_js(page)
                expect(feuille).to_be_hidden()
                self.ecran(page, "cible")
                expect(page.locator("#vise")).to_have_value("7")
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_3_le_retour_ferme_bulle_et_moment(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                # bulle d'aide sur le premier écran : le retour la ferme, sans sortir de l'appli
                ctx, page, erreurs = self.ouvrir_f(fmt, bulles_vues=False)
                page.goto(self.base + "/")
                self.ecran(page, "jour")
                expect(page.locator('.bulle[data-bulle="plus"]')).to_be_visible()
                self.retour_js(page)
                expect(page.locator('.bulle[data-bulle="plus"]')).to_have_count(0)
                self.dans_l_appli(page, "jour")
                self.assertEqual(page.evaluate("localStorage.getItem('merlin.bulles-vues')"), "1")
                ctx.close()
                # moment (« Bien commencé ») : le retour le ferme et mène à l'écran d'avant l'ajout
                for maniere in ("history.back", "balayage"):
                    with self.subTest(maniere=maniere):
                        self.remise()
                        ctx, page, erreurs = self.ouvrir_f(fmt)
                        page.goto(self.base + "/")
                        self.ajoute_ui(page, "skyr", "ciqual:19024", 100)
                        self.moment(page, "premier")
                        if maniere == "balayage":
                            self.balayer(page)
                        else:
                            self.retour_js(page)
                        expect(page.locator(".moment")).to_have_count(0, timeout=600)
                        self.ecran(page, "jour")
                        self.assertEqual(erreurs, [])
                        ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class JamaisHorsDeLAppli(Retour):
    def test_1_retour_au_premier_ecran(self):
        """Point 3 : au premier écran, le retour (history.back, navigateur, balayage) reste dans l'appli."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_f(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour")
                for _ in range(2):
                    self.retour_js(page)
                    self.dans_l_appli(page, "jour")
                page.go_back()
                self.dans_l_appli(page, "jour")
                self.balayer(page)
                self.dans_l_appli(page, "jour")
                self.onglet(page, "Moi")
                self.ecran(page, "moi")
                for _ in range(3):  # un retour après l'autre, comme un doigt (pas trois dans la même milliseconde)
                    self.retour_js(page)
                    page.wait_for_timeout(200)
                self.dans_l_appli(page, "jour")
                # après « C'est noté » puis « Terminer » : toujours dans l'appli
                self.ajoute_ui(page, "skyr", "ciqual:19024", 100)
                page.locator(".screen.on").get_by_role("button", name=re.compile(r"^Terminer ")).tap()
                self.ecran(page, "jour")
                for _ in range(4):
                    self.retour_js(page)
                    page.wait_for_timeout(200)
                self.dans_l_appli(page, "jour")
                # appli rouverte (rechargement) : la garde tient encore
                page.reload()
                self.ecran(page, "jour")
                self.retour_js(page)
                self.dans_l_appli(page, "jour")
                self.assertEqual(erreurs, [])
                ctx.close()
                # avant le réglage : l'ouverture
                self.vide_reglage()
                ctx, page, erreurs = self.ouvrir_f(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "ouverture")
                self.retour_js(page)
                self.dans_l_appli(page, "ouverture")
                page.go_back()
                self.dans_l_appli(page, "ouverture")
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class SaisiesGardees(Retour):
    def test_1_quantite(self):
        """Point 3 : la quantité et le repas choisis restent quand on revient sur le même aliment."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_f(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour").get_by_role("button", name="Ajouter", exact=True).tap()
                s = self.choisit(page, "saumon", "ciqual:26037")
                page.fill("#quantite", "180")
                s.get_by_role("button", name="Soir").tap()
                for maniere in ("‹", "balayage", "history.back"):
                    with self.subTest(maniere=maniere):
                        if maniere == "‹":
                            self.toucher_retour(page, "portion")
                        elif maniere == "balayage":
                            self.balayer(page)
                        else:
                            self.retour_js(page)
                        self.ecran(page, "ajout")
                        expect(page.locator("#recherche")).to_have_value("saumon")
                        page.locator('#resultats [data-cle="ciqual:26037"]').tap()
                        self.ecran(page, "portion")
                        expect(page.locator("#quantite")).to_have_value("180")
                        expect(page.locator('[data-repas="soir"]')).to_have_attribute("aria-pressed", "true")
                        expect(page.locator("#portion-kcal")).to_have_text("369")
                # le curseur des grammes, pris tout à gauche et glissé : il règle la quantité, pas un retour
                box = page.locator("#quantite-curseur").bounding_box()
                cdp = page.context.new_cdp_session(page)
                y = box["y"] + box["height"] / 2
                for i, x in enumerate((box["x"] + 2, box["x"] + 40, box["x"] + 90, box["x"] + 150)):
                    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart" if i == 0 else "touchMove",
                                                          "touchPoints": [{"x": x, "y": y}]})
                cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
                cdp.detach()
                page.wait_for_timeout(400)
                self.ecran(page, "portion")
                page.fill("#quantite", "180")
                page.locator(".screen.on").get_by_role("button", name="Ajouter", exact=True).tap()
                self.ecran(page, "ajoute")
                self.assertEqual(self.lignes_du_jour(), [("Saumon, cuit au four", 180.0, "soir")])
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_reglage(self):
        """Point 3 : une valeur tapée dans le réglage reste après un retour, même pas encore valable."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_f(fmt)
                page.goto(self.base + "/")
                self.onglet(page, "Moi")
                self.ecran(page, "moi").get_by_role("button", name="Refaire le réglage").tap()
                self.ecran(page, "poids")
                page.fill("#poids", "91")
                page.locator(".screen.on").get_by_role("button", name="Suivant").tap()
                self.ecran(page, "taille")
                page.fill("#taille", "250")  # au-delà de 230 : refusé à « Suivant », mais c'est la saisie en cours
                page.fill("#age", "41")
                self.toucher_retour(page, "taille")
                self.ecran(page, "poids")
                expect(page.locator("#poids")).to_have_value("91")
                page.go_forward()
                self.ecran(page, "taille")
                expect(page.locator("#taille")).to_have_value("250")
                expect(page.locator("#age")).to_have_value("41")
                self.balayer(page)
                self.ecran(page, "poids")
                page.locator(".screen.on").get_by_role("button", name="Suivant").tap()
                self.ecran(page, "taille")
                expect(page.locator("#taille")).to_have_value("250")
                page.locator(".screen.on").get_by_role("button", name="Suivant").tap()
                expect(page.locator('[data-erreur="taille"]')).to_contain_text("entre 120 et 230")
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_3_filtres_d_export(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_f(fmt)
                page.goto(self.base + "/")
                self.onglet(page, "Moi")
                for maniere in (None, "‹", "balayage", "history.back"):
                    self.ecran(page, "moi").get_by_role("button", name=re.compile("Exporter")).tap()
                    s = self.ecran(page, "export")
                    if maniere is None:
                        s.get_by_role("button", name="7 j").tap()
                        s.get_by_role("button", name="Soir").tap()
                        s.get_by_role("button", name="CSV").tap()
                        page.fill("#export-texte", "saumon")
                        page.locator("#export-totaux").check()
                        du = page.locator("#export-du").input_value()
                    else:
                        with self.subTest(maniere=maniere):
                            expect(s.get_by_role("button", name="7 j")).to_have_attribute("aria-pressed", "true")
                            expect(s.get_by_role("button", name="Soir")).to_have_attribute("aria-pressed", "false")
                            expect(s.get_by_role("button", name="CSV")).to_have_attribute("aria-pressed", "true")
                            expect(page.locator("#export-texte")).to_have_value("saumon")
                            expect(page.locator("#export-totaux")).to_be_checked()
                            expect(page.locator("#export-du")).to_have_value(du)
                    if maniere in (None, "‹"):
                        self.toucher_retour(page, "export")
                    elif maniere == "balayage":
                        self.balayer(page)
                    else:
                        self.retour_js(page)
                    self.ecran(page, "moi")
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_4_mes_infos(self):
        """Une valeur tapée dans Mes infos, puis le retour sans quitter le champ : elle est enregistrée."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_f(fmt)
                page.goto(self.base + "/")
                self.onglet(page, "Moi")
                self.ecran(page, "moi").get_by_role("button", name="Mes infos").tap()
                self.ecran(page, "infos")
                expect(page.locator("#infos-taille")).to_have_value("180")
                page.locator("#infos-taille").fill("183")
                self.retour_js(page)
                self.ecran(page, "moi")
                for _ in range(40):
                    if self.db.lire_profil(1)["reglage"]["taille_cm"] == 183:
                        break
                    page.wait_for_timeout(50)
                self.assertEqual(self.db.lire_profil(1)["reglage"]["taille_cm"], 183)
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class ApresCestNote(Retour):
    def test_1_retour_vers_l_ecran_d_avant_l_ajout(self):
        """Point 4 : depuis le jour, le retour de « C'est noté » mène au jour ; depuis un repas, au repas."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                self.mange("ciqual:19024", 100, repas="midi")
                ctx, page, erreurs = self.ouvrir_f(fmt)
                # relecture t_8494e6fb, m8 : un ajout depuis le jour va au repas de l'heure (« midi » de 10 h 30 à
                # 15 h, app.js `repasParDefaut`) ; ce test compte les lignes de midi, il rougissait à ces heures-là.
                # L'horloge du navigateur est fixée à 9 h 50 du jour, heure de Paris (le comportement ne change pas)
                page.clock.set_fixed_time(datetime.combine(aujourdhui(), time(9, 50), ZoneInfo("Europe/Paris")))
                page.goto(self.base + "/")
                for maniere in ("‹", "balayage", "history.back", "go_back"):
                    with self.subTest(depuis="jour", maniere=maniere):
                        self.ajoute_ui(page, "laitue", "ciqual:20031", 50)
                        if maniere == "‹":
                            self.toucher_retour(page, "ajoute")
                        elif maniere == "balayage":
                            self.balayer(page)
                        elif maniere == "history.back":
                            self.retour_js(page)
                        else:
                            page.go_back()
                        self.sans_retour(page, "jour")  # le jour, au fond de la pile
                # depuis le détail d'un repas, par le code-barres
                s = self.ouvre_repas(page, "midi")
                s.get_by_role("button", name=re.compile("Ajouter à ce repas")).tap()
                self.ecran(page, "ajout").get_by_role("button", name="Scanner un code-barres").tap()
                page.fill("#code", "3017620422003")
                page.locator(".screen.on").get_by_role("button", name="Chercher le code").tap()
                self.ecran(page, "portion")
                page.fill("#quantite", "15")
                page.locator(".screen.on").get_by_role("button", name="Ajouter", exact=True).tap()
                self.ecran(page, "ajoute")
                self.retour_js(page)
                s = self.ecran(page, "repas")
                expect(s.locator("#repas-lignes .ligne")).to_have_count(2)
                # « Annuler » : la ligne part, retour au repas
                s.get_by_role("button", name=re.compile("Ajouter à ce repas")).tap()
                self.choisit(page, "skyr", "ciqual:19024")
                page.locator(".screen.on").get_by_role("button", name="Ajouter", exact=True).tap()
                self.ecran(page, "ajoute").get_by_role("button", name="Annuler").tap()
                s = self.ecran(page, "repas")
                expect(s.locator("#repas-lignes .ligne")).to_have_count(2)
                self.toucher_retour(page, "repas")
                self.sans_retour(page, "jour")
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class AjouterUnAutreAliment(Retour):
    def test_1_trois_aliments_d_affilee(self):
        """Ajout de Meddy : « C'est noté » invite à continuer le même repas ; trois aliments sans repasser par le
        jour ; résumé du repas au-dessus ; « Terminer le midi » ramène au jour."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_f(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour").get_by_role("button", name="Ajouter", exact=True).tap()
                s = self.choisit(page, "skyr", "ciqual:19024")
                s.get_by_role("button", name="Midi").tap()
                page.fill("#quantite", "150")
                s.get_by_role("button", name="Ajouter", exact=True).tap()
                s = self.ecran(page, "ajoute")
                encore = s.get_by_role("button", name="Ajouter un autre aliment au midi")
                expect(encore).to_be_visible()
                # bouton violet, seule action principale, avec son invitation (rebond et poussière du +, une fois)
                self.assertEqual(encore.evaluate("(b) => getComputedStyle(b).backgroundColor"), VIOLET)
                self.assertEqual(page.evaluate(COMPTE_PRINCIPAUX, PRINCIPAUX), ["+Ajouter un autre aliment au midi"])
                anim = page.evaluate("window.__invite")
                self.assertTrue(anim, "pas d'invitation sur le bouton")
                self.assertEqual([a["nom"] for a in anim], ["invite"])
                self.assertEqual(anim[0]["fois"], 1)  # une fois
                self.assertLessEqual(anim[0]["duree"] + anim[0]["delai"], 1000)
                self.assertGreater(page.evaluate("window.__poudre"), 0)  # poussière qui s'échappe du « + »
                terminer = s.get_by_role("button", name="Terminer le midi")
                expect(terminer).to_be_visible()
                self.assertTrue(page.evaluate(DANS_LA_FENETRE, "#encore"))
                self.assertTrue(page.evaluate(DANS_LA_FENETRE, "#apres-ajout"))
                resume = page.locator("#ajoute-resume")
                expect(resume).to_contain_text("Midi")
                expect(resume.locator("li")).to_have_count(1)
                expect(resume).to_contain_text("Skyr, nature")
                expect(page.locator("#resume-total")).to_have_text(re.compile(r"^92\s?kcal$"))
                page.wait_for_timeout(2100)  # les moments sont partis
                self.assertEqual(page.evaluate(ANIMATIONS, "#encore"), [])  # une seule fois, pas en boucle
                expect(encore).not_to_have_class(re.compile(r"\binvite\b"))
                self.assertEqual(page.locator(".effet").count(), 0)
                self.contrastes(page, f"C'est noté, résumé, {fmt}")
                # deuxième et troisième aliments : recherche vide, clavier ouvert, même repas
                for texte, cle, grammes, n, total in (("saumon", "ciqual:26037", "100", 2, "297"),
                                                      ("riz", "ciqual:9125", "200", 3, "557")):
                    page.locator("#encore").tap()
                    self.ecran(page, "ajout")
                    expect(page.locator("#recherche")).to_have_value("")
                    self.assertEqual(page.evaluate("document.activeElement && document.activeElement.id"), "recherche")
                    s = self.choisit(page, texte, cle)
                    expect(s.get_by_role("button", name="Midi")).to_have_attribute("aria-pressed", "true")
                    page.fill("#quantite", grammes)
                    s.get_by_role("button", name="Ajouter", exact=True).tap()
                    self.ecran(page, "ajoute")
                    expect(page.locator("#ajoute-resume li")).to_have_count(n)
                    expect(page.locator("#resume-total")).to_have_text(re.compile(rf"^{total}\s?kcal$"))
                ecrans = page.evaluate("window.__ecrans")
                premier = ecrans.index("ajoute")
                self.assertEqual(ecrans[premier:], ["ajoute", "ajout", "portion"] * 2 + ["ajoute"])
                self.assertEqual(sorted(r for _, _, r in self.lignes_du_jour()), ["midi"] * 3)
                # le retour, après trois aliments : l'écran d'avant l'ajout
                self.retour_js(page)
                self.sans_retour(page, "jour")
                page.go_forward()
                self.ecran(page, "ajoute").get_by_role("button", name="Terminer le midi").tap()
                self.sans_retour(page, "jour")
                expect(page.locator('[data-ouvre-repas="midi"]')).to_contain_text("557")
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_noms_des_repas_et_animations_reduites(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_f(fmt, reduced_motion="reduce")
                page.goto(self.base + "/")
                self.ecran(page, "jour").get_by_role("button", name="Ajouter", exact=True).tap()
                s = self.choisit(page, "skyr", "ciqual:19024")
                s.get_by_role("button", name="Collation").tap()
                s.get_by_role("button", name="Ajouter", exact=True).tap()
                s = self.ecran(page, "ajoute")
                expect(s.get_by_role("button", name="Ajouter un autre aliment à la collation")).to_be_visible()
                expect(s.get_by_role("button", name="Terminer la collation")).to_be_visible()
                page.wait_for_timeout(700)
                self.assertEqual(page.evaluate(ANIMATIONS, "#encore"), [])  # coupée
                self.assertEqual(page.evaluate("[window.__invite, window.__poudre]"), [None, 0])
                self.assertEqual(page.locator(".effet").count(), 0)
                s.get_by_role("button", name="Terminer la collation").tap()
                self.ecran(page, "jour")
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class DetailDUnRepas(Retour):
    def test_1_repas_vide_merlin_a_faim(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_f(fmt)
                page.goto(self.base + "/")
                s = self.ouvre_repas(page, "matin")
                faim = s.locator("#repas-faim")
                expect(faim).to_be_visible()
                expect(s).not_to_contain_text("Rien pour l'instant")
                dessin = faim.locator(".dessin-faim")
                expect(dessin).to_have_attribute("role", "img")
                self.assertRegex(dessin.get_attribute("aria-label") or "", r"Merlin.{10,}")
                expect(dessin.locator("svg path")).not_to_have_count(0)
                self.assertGreater(dessin.locator("svg path").count(), 10)
                boite = dessin.locator("svg").bounding_box()
                self.assertLessEqual(boite["height"], 140.5)
                self.assertGreaterEqual(boite["height"], 90)
                expect(faim).to_contain_text("Merlin a faim…")
                self.assertTrue(page.evaluate(DANS_LA_FENETRE, "#faim-ajouter"))
                expect(s.locator("#repas-lignes")).to_be_hidden()
                expect(s.get_by_role("button", name=re.compile("Ajouter à ce repas"))).to_be_hidden()
                self.assertEqual(page.evaluate(COMPTE_PRINCIPAUX, PRINCIPAUX), ["+ Ajouter un aliment"])
                # le chapeau s'affaisse, une fois, en moins d'une seconde
                anim = page.evaluate(ANIMATIONS, ".dessin-faim .chapeau")
                self.assertEqual([a["nom"] for a in anim], ["affaisse"])
                self.assertEqual(anim[0]["fois"], 1)
                self.assertLess(anim[0]["duree"], 1000)
                page.wait_for_timeout(1300)
                self.contrastes(page, f"repas vide, {fmt}")
                faim.get_by_role("button", name="+ Ajouter un aliment").tap()
                self.ecran(page, "ajout")
                self.assertEqual(page.evaluate("document.activeElement && document.activeElement.id"), "recherche")
                s = self.choisit(page, "skyr", "ciqual:19024")
                expect(s.get_by_role("button", name="Matin")).to_have_attribute("aria-pressed", "true")
                s.get_by_role("button", name="Ajouter", exact=True).tap()
                self.ecran(page, "ajoute")
                self.retour_js(page)
                s = self.ecran(page, "repas")  # repas qui n'est plus vide : plus d'illustration
                expect(s.locator("#repas-faim")).to_be_hidden()
                expect(s.locator("#repas-lignes .ligne")).to_have_count(1)
                # la dernière ligne retirée : Merlin a de nouveau faim
                s.get_by_role("button", name=re.compile("^Supprimer")).tap()  # « Retirer » jusqu'au lot web v6
                expect(s.locator("#repas-faim")).to_be_visible()
                self.assertEqual(erreurs, [])
                ctx.close()
                # « réduire les animations » : chapeau immobile
                ctx, page, erreurs = self.ouvrir_f(fmt, reduced_motion="reduce")
                page.goto(self.base + "/")
                self.ouvre_repas(page, "soir")
                expect(page.locator(".dessin-faim svg")).to_have_count(1)
                self.assertEqual(page.evaluate(ANIMATIONS, ".dessin-faim .chapeau"), [])
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_repas_plein_ajouter_toujours_visible(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                for i in range(18):
                    self.mange("ciqual:19024" if i % 2 else "ciqual:26037", 50 + i, repas="midi")
                ctx, page, erreurs = self.ouvrir_f(fmt)
                page.goto(self.base + "/")
                s = self.ouvre_repas(page, "midi")
                expect(s.locator("#repas-lignes .ligne")).to_have_count(18)
                expect(s.locator("#repas-faim")).to_be_hidden()
                bouton = s.get_by_role("button", name=re.compile(r"^\+ Ajouter à ce repas$"))
                expect(bouton).to_be_visible()
                for y in (0, 400, 100000):
                    page.evaluate(f"window.scrollTo(0, {y})")
                    page.wait_for_timeout(100)
                    self.assertTrue(page.evaluate(DANS_LA_FENETRE, "#ajouter-au-repas"), f"défilé à {y}")
                self.assertGreater(page.evaluate("document.documentElement.scrollHeight"), fmt[1])  # la liste défile
                page.wait_for_timeout(400)
                self.contrastes(page, f"repas plein, {fmt}")
                bouton.tap()
                self.ecran(page, "ajout")
                self.assertEqual(page.evaluate("document.activeElement && document.activeElement.id"), "recherche")
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_3_fichier_de_l_illustration(self):
        """Dessin original dans son propre fichier : ni le logo ni un dérivé, rien d'exécutable, rien d'extérieur."""
        with urllib.request.urlopen(self.base + ILLUSTRATION) as r:
            self.assertEqual(r.status, 200)
            self.assertEqual(r.headers.get_content_type(), "image/svg+xml")
            corps = r.read()
        fichier = RACINE / "web" / "static" / ILLUSTRATION.lstrip("/")
        self.assertEqual(corps, fichier.read_bytes())
        logo = (RACINE / "design" / "Merlin_Logo.svg").read_bytes()
        self.assertEqual(hashlib.sha256(logo).hexdigest(), LOGO_SHA256)  # logo intact
        self.assertNotEqual(corps, logo)
        texte = corps.decode("utf-8")
        for interdit in ("<script", "<image", "<foreignObject", "<style", "href=", "url(", "style="):
            self.assertNotIn(interdit, texte, interdit)
        self.assertIsNone(re.search(r"\son[a-z]+\s*=", texte))  # aucun gestionnaire d'événement
        # aucun tracé repris du logo
        traces = set(re.findall(r'\bd="([^"]+)"', logo.decode("utf-8")))
        self.assertFalse(traces & set(re.findall(r'\bd="([^"]+)"', texte)))
        self.assertIn('class="chapeau"', texte)
        sw = (RACINE / "web" / "static" / "sw.js").read_text(encoding="utf-8")
        self.assertIn(f'"{ILLUSTRATION}"', sw)  # gardée pour l'écran hors ligne


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class ConnexionSansRetour(Navigateur):
    """La connexion (compte Google) : rien derrière elle, pas de « ‹ », et le retour reste dans l'appli."""

    routes = v2.ConnexionGoogle.routes

    @classmethod
    def setUpClass(cls):
        try:
            from merlin_web.comptes import VerificateurGoogle

            from .emetteur import CLIENT_ID, EmetteurFactice
        except ImportError as e:  # pragma: no cover
            raise unittest.SkipTest(f"dépendances absentes : {e}")
        cls.em = EmetteurFactice()
        cls.client_id = CLIENT_ID
        cls.google = VerificateurGoogle(CLIENT_ID, certs_url=cls.em.url, proprietaire="meddy@example.com")
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.em.fermer()

    def test_1_connexion(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                ctx = self.nav.new_context(**{**TELEPHONE, "viewport": {"width": fmt[0], "height": fmt[1]}})
                page = ctx.new_page()
                self.routes(page)
                page.goto(self.base + "/")
                self.ecran(page, "connexion")
                m = page.evaluate(RETOUR_JS)
                self.assertFalse(m and m["visible"])
                page.evaluate("history.back()")
                page.wait_for_timeout(450)
                self.assertTrue(page.url.startswith(self.base + "/"))
                self.ecran(page, "connexion")
                ctx.close()


if __name__ == "__main__":
    unittest.main()
