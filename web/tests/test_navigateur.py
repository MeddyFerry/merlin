"""Parcours complet dans Chromium sans fenêtre (Playwright), téléphone émulé :
réglage en 5 questions → cible → infobulle → recherche → quantité → ajout → jour ;
code-barres saisi ; 7 derniers jours ; Moi ; rechargement ; hors ligne ;
« réduire les animations ». Aucune erreur de console tolérée.

  cd web && PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_navigateur -v
"""
import re
import sqlite3
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # pragma: no cover - interpréteur sans Playwright
    sync_playwright = None

from merlin_web import calcul, serveur
from merlin_web.donnees import Donnees
from merlin_web.recherche import Catalogue

from .fabrique import CODE_NUTELLA, construire

TELEPHONE = dict(viewport={"width": 390, "height": 844}, device_scale_factor=3, is_mobile=True, has_touch=True,
                 locale="fr-FR", timezone_id="Europe/Paris")

CONTRASTE_JS = """(sel) => {
  const lum = (c) => { const m = c.match(/\\d+(\\.\\d+)?/g).slice(0, 3).map(Number).map(v => v / 255)
      .map(v => v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4));
    return 0.2126 * m[0] + 0.7152 * m[1] + 0.0722 * m[2]; };
  const fond = lum(getComputedStyle(document.querySelector('#infobulle')).backgroundColor);
  return [...document.querySelectorAll(sel)].map(e => {
    const t = lum(getComputedStyle(e).color);
    const [a, b] = t > fond ? [t, fond] : [fond, t];
    return (a + 0.05) / (b + 0.05);
  });
}"""



def attendre(page, expression: str, delai_s: float = 10.0):
    """Attend qu'une expression JS soit vraie. Pas de page.wait_for_function : son sondage
    réévalue l'expression par eval() dans la page, que la CSP de Merlin (sans 'unsafe-eval')
    refuse ; page.evaluate passe par le protocole du navigateur, hors CSP."""
    fin = time.monotonic() + delai_s
    while time.monotonic() < fin:
        if page.evaluate(expression):
            return
        page.wait_for_timeout(50)
    raise AssertionError(f"toujours faux après {delai_s} s : {expression}")


def chiffres(texte: str) -> str:
    return re.sub(r"\D", "", texte or "")


@unittest.skipIf(sync_playwright is None, "Playwright absent : lancer avec /opt/data/venvs/scrapling/bin/python")
class Parcours(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.cat = Catalogue(construire(d))
        cls.chemin_db = d / "merlin.db"
        cls.db = Donnees(cls.chemin_db)
        cls.srv = serveur.creer_serveur("127.0.0.1", 0, cls.cat, cls.db, journal=False)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.pw = sync_playwright().start()
        cls.nav = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.nav.close()
        cls.pw.stop()
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.cat.fermer()
        cls.db.fermer()
        cls.tmp.cleanup()

    def ouvrir(self, **options):
        ctx = self.nav.new_context(**TELEPHONE, **options)
        page = ctx.new_page()
        erreurs = []
        page.on("console", lambda m: erreurs.append(f"console {m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: erreurs.append(f"page: {e}"))
        return ctx, page, erreurs

    def ecran(self, page, nom):
        expect(page.locator(f'.screen[data-id="{nom}"]')).to_have_class(re.compile(r"\bon\b"))
        return page.locator(f'.screen[data-id="{nom}"]')

    def test_1_parcours_complet(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        s = self.ecran(page, "ouverture")
        self.assertTrue(page.evaluate("document.querySelector('.medaillon img').complete "
                                      "&& document.querySelector('.medaillon img').naturalWidth > 0"))
        s.get_by_role("button", name="Commencer").tap()

        # 1 poids, 2 taille/âge/sexe, 3 activité, 4 objectif, 5 poids visé
        s = self.ecran(page, "poids")
        page.fill("#poids", "87")
        s.get_by_role("button", name="Suivant").tap()
        s = self.ecran(page, "taille")
        page.fill("#taille", "180")
        page.fill("#age", "32")
        s.get_by_role("button", name="Homme").tap()
        s.get_by_role("button", name="Suivant").tap()
        s = self.ecran(page, "activite")
        s.get_by_role("button", name=re.compile("Légèrement actif")).tap()
        s = self.ecran(page, "objectif")
        s.get_by_role("button", name="Perdre du poids").tap()
        s = self.ecran(page, "cible")
        page.fill("#vise", "77")
        expect(page.locator("#vise-date")).to_contain_text("vers le")

        # infobulle : fermée par défaut, s'ouvre et se ferme au toucher et au clavier
        dlg = page.locator("#infobulle")
        expect(dlg).to_be_hidden()
        info = s.locator("[data-info]")
        info.tap()
        expect(dlg).to_be_visible()
        expect(dlg).to_contain_text("Mifflin-St Jeor")
        expect(dlg).to_contain_text("7 700")
        expect(dlg).to_contain_text("pas un avis médical")
        for doi in ("10.1093/ajcn/51.2.241", "10.1016/j.jada.2005.02.005", "10.1038/sj.ijo.0803720"):
            expect(dlg.locator(f'a[href="https://doi.org/{doi}"]')).to_have_count(1)
        ratios = page.evaluate(CONTRASTE_JS, "#infobulle li, #infobulle a, #infobulle h2, #infobulle h3")
        self.assertGreaterEqual(min(ratios), 4.5, f"contraste AA : {ratios}")
        page.get_by_role("button", name="Fermer").tap()
        expect(dlg).to_be_hidden()
        info.tap()
        expect(dlg).to_be_visible()
        page.touchscreen.tap(195, 20)  # toucher le voile, hors de la feuille
        expect(dlg).to_be_hidden()
        info.focus()
        page.keyboard.press("Enter")
        expect(dlg).to_be_visible()
        page.keyboard.press("Escape")
        expect(dlg).to_be_hidden()
        self.assertTrue(page.evaluate("document.activeElement.matches('[data-id=cible] [data-info]')"))

        s.get_by_role("button", name="Que Merlin calcule").tap()
        self.ecran(page, "calcul")
        self.assertEqual(chiffres(page.text_content("#calcul-kcal")), "1812")
        page.get_by_role("button", name="Voir le calcul").tap()
        s = self.ecran(page, "calculdetail")
        texte = s.inner_text()
        for attendu in ("1\u202f840", "× 1,375", "2\u202f530", "− 718", "1\u202f812"):
            self.assertIn(attendu, texte)
        s.get_by_role("button", name="‹ Retour").tap()
        self.ecran(page, "calcul").get_by_role("button", name="C'est parti").tap()

        # aujourd'hui
        s = self.ecran(page, "jour")
        expect(page.locator("#reste")).to_have_text(re.compile(r"1\s?812"))

        # ajouter : chercher, choisir, quantité, repas
        s.get_by_role("button", name="Ajouter", exact=True).tap()
        s = self.ecran(page, "ajout")
        page.fill("#recherche", "saumon")
        premier = page.locator("#resultats .ligne").first
        expect(premier).to_contain_text("Saumon, cuit au four")  # cuit avant fumé (test d'interface du 26/11)
        expect(premier).to_contain_text("Ciqual (Anses)")
        page.locator('#resultats [data-cle="ciqual:26037"]').tap()
        s = self.ecran(page, "portion")
        expect(page.locator("#t-portion")).to_have_text("Saumon, cuit au four")
        page.fill("#quantite", "150")
        expect(page.locator("#portion-kcal")).to_have_text("308")
        s.get_by_role("button", name="Midi").tap()
        s.get_by_role("button", name="Ajouter", exact=True).tap()
        self.assertGreater(page.locator(".etincelle").count(), 0)  # gerbe d'étincelles
        s = self.ecran(page, "ajoute")
        expect(page.locator("#ajoute-texte")).to_contain_text("1\u202f505")
        s.get_by_role("button", name=re.compile(r"^Terminer ")).tap()
        self.ecran(page, "jour")
        expect(page.locator("#reste")).to_have_text(re.compile(r"1\s?505"))  # le chiffre redescend
        expect(page.locator('[data-ouvre-repas="midi"]')).to_contain_text("308")

        # la ligne du journal a copié les valeurs de l'aliment
        cx = sqlite3.connect(self.chemin_db)
        ligne = cx.execute("SELECT nom, source, licence, energie_kcal_100g, quantite, repas FROM journal").fetchone()
        cx.close()
        self.assertEqual(ligne, ("Saumon, cuit au four", "ciqual", "Etalab 2.0", 205.0, 150.0, "midi"))

        # code-barres : sans BarcodeDetector (Chromium Linux), saisie du code
        page.locator('[data-ouvre-repas="midi"]').tap()
        s = self.ecran(page, "repas")
        expect(s).to_contain_text("Saumon, cuit au four")
        s.get_by_role("button", name="Ajouter à ce repas").tap()
        self.ecran(page, "ajout").get_by_role("button", name="Scanner un code-barres").tap()
        s = self.ecran(page, "scan")
        page.fill("#code", CODE_NUTELLA)
        s.get_by_role("button", name="Chercher le code").tap()
        s = self.ecran(page, "portion")
        expect(page.locator("#t-portion")).to_have_text("Nutella pâte à tartiner")
        expect(page.locator('[data-repas="midi"]')).to_have_attribute("aria-pressed", "true")
        page.fill("#quantite", "15")
        s.get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajoute").get_by_role("button", name=re.compile(r"^Terminer ")).tap()
        self.ecran(page, "jour")
        expect(page.locator("#reste")).to_have_text(re.compile(r"1\s?424"))  # 1 504,75 − 80,85

        # récents
        page.locator('.screen.on').get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout")
        expect(page.locator("#recents .pastille")).to_have_count(2)

        # 7 derniers jours, Moi
        page.locator('.screen.on').get_by_role("button", name="‹ Retour").tap()
        self.ecran(page, "jour").get_by_role("button", name="Semaine").tap()
        s = self.ecran(page, "semaine")
        expect(page.locator("#barres rect")).to_have_count(7)
        expect(page.locator("#semaine-liste .ligne")).to_have_count(7)
        s.get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi")
        expect(page.locator("#moi-objectif")).to_have_text(re.compile(r"1\s?812 kcal"))

        # rechargement : la cible est côté serveur, on arrive sur le jour
        page.evaluate("navigator.serviceWorker.ready.then(() => true)")
        page.reload()
        self.ecran(page, "jour")
        expect(page.locator("#reste")).to_have_text(re.compile(r"1\s?424"))
        self.assertEqual(erreurs, [])

        # hors ligne : la coquille vient du service worker, l'écran hors ligne s'affiche
        attendre(page, "navigator.serviceWorker.controller !== null")
        ctx.set_offline(True)
        page.reload()
        self.ecran(page, "horsligne")
        ctx.set_offline(False)
        page.get_by_role("button", name="Réessayer").tap()
        self.ecran(page, "jour")
        autres = [e for e in erreurs if "ERR_INTERNET_DISCONNECTED" not in e]
        self.assertEqual(autres, [])
        ctx.close()

    def test_2_reduire_les_animations(self):
        # indépendant de test_1 (relecture M9) : pose son propre réglage s'il manque
        if self.db.lire_profil(1) is None:
            auj = datetime.now(ZoneInfo("Europe/Paris")).date()
            r = calcul.valider_reglage(dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger",
                                            objectif="perdre", poids_vise_kg=77))
            self.db.ecrire_profil(1, r, calcul.calculer(r, auj), jour=auj)
        ctx, page, erreurs = self.ouvrir(reduced_motion="reduce")
        page.goto(self.base + "/")
        s = self.ecran(page, "jour")
        expect(page.locator("#reste")).to_have_text(re.compile(r"\d"))  # jour chargé
        avant = int(chiffres(page.text_content("#reste")))
        s.get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout")
        page.fill("#recherche", "skyr")
        page.locator('#resultats [data-cle="ciqual:19024"]').tap()
        s = self.ecran(page, "portion")
        page.fill("#quantite", "100")
        s.get_by_role("button", name="Ajouter", exact=True).tap()
        s = self.ecran(page, "ajoute")
        self.assertEqual(page.locator(".etincelle").count(), 0)  # pas d'étincelles
        s.get_by_role("button", name=re.compile(r"^Terminer ")).tap()
        self.ecran(page, "jour")
        # chiffre posé d'un coup, sans compte à rebours ni transition
        page.wait_for_timeout(300)
        self.assertEqual(int(chiffres(page.text_content("#reste"))), avant - 61)
        self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('#arc')).transitionDuration"), "0s")
        self.assertEqual(erreurs, [])
        ctx.close()


if __name__ == "__main__":
    unittest.main()
