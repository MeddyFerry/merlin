"""Test d'interface de Jarvis et demandes de Meddy du 26/11 (rapport /opt/data/merlin_data/qa/2026-11-26/rapport.md),
dans Chromium au format iPhone : réglage sans valeurs inventées, bouton « Effacer » dans chaque champ, interface
qui invite à toucher (état vide, lignes de repas, trois bulles de première utilisation), une seule action principale
par écran, textes d'aide, lignes fantômes pendant la recherche, phrase de la cible, portions usuelles et dernière
quantité, scan par la caméra sans BarcodeDetector (Safari iOS) avec le décodeur local.

  cd web && PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_parcours_qa -v
"""
import json
import re
import sqlite3
import tempfile
import unittest
import urllib.request
from pathlib import Path

from merlin_web.portions import Portions

from .fabrique import CODE_NUTELLA
from .test_lecteur_code import DESSINE, MARGE, modules_ean13
from .test_parcours_v2 import SANS_NAVIGATEUR, sync_playwright
from .test_parcours_v3 import V3, profil

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None

PRINCIPAUX = ".bouton.plein, .bouton.magie, .bouton.clair, .plus"
COMPTE_PRINCIPAUX = """(sel) => [...document.querySelectorAll('.screen.on ' + sel.split(', ').join(', .screen.on '))]
  .filter((e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility === 'visible' && !e.closest('[hidden]'); })
  .map((e) => e.textContent.trim() || e.getAttribute('aria-label'))"""


class QA(V3):
    def vide_reglage(self):
        with self.db.reserve.connexion() as cx, cx:
            for t in ("profil", "pesee", "brouillon"):
                cx.execute(f"DELETE FROM {t}")

    def effacer(self, page, ident):
        """Bouton × du champ : visible quand il y a du texte, 44 px, « Effacer » ; le focus reste dans le champ."""
        champ = page.locator(f"#{ident}")
        b = page.locator(f'[data-efface="{ident}"]')
        expect(b).to_have_attribute("aria-label", "Effacer")
        champ.focus()
        expect(b).to_be_visible()
        boite = b.bounding_box()
        self.assertGreaterEqual(min(boite["width"], boite["height"]), 44, ident)
        b.tap()
        expect(champ).to_have_value("")
        self.assertEqual(page.evaluate("document.activeElement && document.activeElement.id"), ident)
        expect(b).to_be_hidden()  # rien à effacer


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Reglage(QA):
    def setUp(self):
        super().setUp()
        self.vide_reglage()

    def test_1_champs_vides_suivant_desactive_aide_et_phrase_de_la_cible(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "ouverture").get_by_role("button", name="Commencer").tap()
        s = self.ecran(page, "poids")
        expect(page.locator("#poids")).to_have_value("")  # plus de 80 kg inventés
        self.assertRegex(page.get_attribute("#poids", "placeholder") or "", r"\d")  # un exemple en gris
        suivant = s.get_by_role("button", name="Suivant")
        expect(suivant).to_be_disabled()
        for ident in ("poids", "taille", "age", "vise"):
            aide = page.locator(f"#{ident}").get_attribute("aria-describedby")
            self.assertTrue(aide, f"#{ident} sans texte d'aide")
            self.assertTrue(page.locator(f"#{aide}").inner_text().strip(), ident)
        expect(page.locator(f'#{page.locator("#poids").get_attribute("aria-describedby")}')).to_be_visible()
        page.fill("#poids", "87")
        expect(suivant).to_be_enabled()
        self.effacer(page, "poids")
        expect(suivant).to_be_disabled()
        page.fill("#poids", "87")
        suivant.tap()
        s = self.ecran(page, "taille")
        expect(page.locator("#taille")).to_have_value("")
        expect(page.locator("#age")).to_have_value("")
        suivant = s.get_by_role("button", name="Suivant")
        expect(suivant).to_be_disabled()
        page.fill("#taille", "180")
        expect(suivant).to_be_disabled()
        page.fill("#age", "32")
        expect(suivant).to_be_enabled()
        page.fill("#age", "33")
        self.effacer(page, "age")
        self.effacer(page, "taille")
        page.fill("#taille", "180")
        page.fill("#age", "32")
        suivant.tap()
        self.ecran(page, "activite").get_by_role("button", name=re.compile("Légèrement actif")).tap()
        self.ecran(page, "objectif").get_by_role("button", name="Perdre du poids").tap()
        s = self.ecran(page, "cible")
        expect(page.locator("#vise")).to_have_value("")  # plus de 90 % du poids inventés
        calcule = s.get_by_role("button", name="Que Merlin calcule")
        expect(calcule).to_be_disabled()
        page.fill("#vise", "77")
        expect(page.locator("#vise-date")).to_contain_text("vers le")
        expect(calcule).to_be_enabled()
        calcule.tap()
        s = self.ecran(page, "calcul")
        phrase = page.locator("#calcul-phrase")
        expect(phrase).to_contain_text(re.compile(r"par jour pour atteindre 77 kg vers le \d+ \w+"))
        expect(page.locator("#calcul-ensuite")).to_contain_text("note ton premier repas")
        self.assertEqual(page.evaluate(COMPTE_PRINCIPAUX, PRINCIPAUX), ["C'est parti"])
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_2_poids_pre_rempli_seulement_par_une_vraie_pesee(self):
        profil(self.db)  # réglage fait : 87 kg pesés ce jour-là
        with urllib.request.urlopen(urllib.request.Request(
                self.base + "/api/pesees", data=json.dumps({"poids_kg": 86.4}).encode(), method="POST",
                headers={"Content-Type": "application/json"}), timeout=5) as r:
            self.assertEqual(r.status, 201)
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Refaire")).tap()
        self.ecran(page, "poids")
        expect(page.locator("#poids")).to_have_value("86,4")  # la dernière pesée
        expect(page.locator('.screen.on').get_by_role("button", name="Suivant")).to_be_enabled()
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_3_garder_son_poids(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "ouverture").get_by_role("button", name="Commencer").tap()
        page.fill("#poids", "70")
        self.ecran(page, "poids").get_by_role("button", name="Suivant").tap()
        page.fill("#taille", "170")
        page.fill("#age", "40")
        self.ecran(page, "taille").get_by_role("button", name="Suivant").tap()
        self.ecran(page, "activite").get_by_role("button", name=re.compile("Sédentaire")).tap()
        self.ecran(page, "objectif").get_by_role("button", name="Garder mon poids").tap()
        self.ecran(page, "calcul")
        expect(page.locator("#calcul-phrase")).to_contain_text("par jour pour garder ton poids")
        self.assertEqual(erreurs, [])
        ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Effacer(QA):
    def test_1_chaque_champ_a_son_bouton(self):
        ctx, page, erreurs = self.ouvrir()
        postes = []
        page.on("request", lambda r: postes.append(r.url) if r.method != "GET" else None)
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout")
        page.fill("#recherche", "saumon")
        expect(page.locator("#resultats [data-cle]").first).to_be_visible()
        self.effacer(page, "recherche")
        expect(page.locator("#resultats [data-cle]")).to_have_count(0)  # la liste se vide avec le champ
        page.fill("#recherche", "skyr")
        page.locator('#resultats [data-cle="ciqual:19024"]').tap()
        self.ecran(page, "portion")
        self.effacer(page, "quantite")
        page.go_back()
        self.ecran(page, "ajout").get_by_role("button", name="Scanner un code-barres").tap()
        self.ecran(page, "scan")
        page.fill("#code", "3017")
        self.effacer(page, "code")
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Mes infos")).tap()
        self.ecran(page, "infos")
        expect(page.locator("#infos-poids")).to_have_value("87")
        avant = len(postes)
        for ident in ("infos-poids", "infos-taille", "infos-age", "infos-vise"):
            self.effacer(page, ident)  # le champ vidé n'enregistre rien : on va taper la nouvelle valeur
        page.wait_for_timeout(300)
        self.assertEqual(postes[avant:], [], "un × a enregistré quelque chose")
        self.assertEqual(page.locator('[data-erreur="infos"]').inner_text(), "")
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Exporter")).tap()
        self.ecran(page, "export")
        page.fill("#export-texte", "saumon")
        self.effacer(page, "export-texte")
        self.assertEqual(erreurs, [])
        ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Invitations(QA):
    def test_1_jour_vide_invite_et_lignes_touchables(self):
        ctx, page, erreurs = self.ouvrir()
        page.add_init_script("localStorage.setItem('merlin.bulles-vues', '3')")  # bulles déjà vues (test_2)
        page.goto(self.base + "/")
        s = self.ecran(page, "jour")
        inv = page.locator("#invitation")
        expect(inv).to_be_visible()
        expect(inv).to_contain_text("premier repas")
        fleche = inv.locator("svg.fleche-plus")
        expect(fleche).to_be_visible()
        f, plus = fleche.bounding_box(), s.locator(".plus").bounding_box()
        self.assertLess(f["y"], plus["y"])  # la flèche dessinée descend vers le « + »
        self.assertLess(abs((f["x"] + f["width"] / 2) - (plus["x"] + plus["width"] / 2)), 120)
        for r in ("matin", "midi", "soir", "collation"):
            ligne = page.locator(f'[data-ouvre-repas="{r}"]')
            expect(ligne.locator(".chevron")).to_be_visible()
            expect(ligne).to_contain_text("+ ajouter")  # repas vide : on voit quoi faire
        self.ajoute_ui(page, "skyr", "ciqual:19024", 100)
        page.get_by_role("button", name=re.compile(r"^Terminer ")).tap()
        self.ecran(page, "jour")
        expect(inv).to_be_hidden()
        # le repas où l'aliment est tombé (selon l'heure) montre ses calories ; les trois autres invitent encore
        expect(page.locator("[data-ouvre-repas]", has_text="+ ajouter")).to_have_count(3)
        expect(page.locator("[data-ouvre-repas]", has_text="61")).to_have_count(1)
        page.wait_for_timeout(1400)
        self.contrastes(page, "jour, invitation")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_2_trois_bulles_une_fois(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "jour")
        for nom in ("plus", "repas", "anneau"):
            b = page.locator(f'.bulle[data-bulle="{nom}"]')
            expect(b).to_be_visible()
            if nom == "plus":  # elle dit la même chose que l'invitation : une seule des deux à la fois
                expect(page.locator("#invitation")).to_be_hidden()
            self.assertEqual(page.locator(".bulle").count(), 1)  # une à la fois
            page.wait_for_timeout(350)
            self.contrastes(page, f"bulle {nom}")
            page.touchscreen.tap(195, 120)  # un toucher, n'importe où, passe à la suivante
        expect(page.locator(".bulle")).to_have_count(0)
        page.reload()
        self.ecran(page, "jour")
        page.wait_for_timeout(600)
        expect(page.locator(".bulle")).to_have_count(0)  # ne reviennent plus
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_3_la_bulle_ne_bloque_rien(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        s = self.ecran(page, "jour")
        expect(page.locator('.bulle[data-bulle="plus"]')).to_be_visible()
        s.locator(".plus").tap()  # toucher le « + » montré par la bulle : l'action se fait
        self.ecran(page, "ajout")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_4_une_seule_action_principale_par_ecran(self):
        self.mange("ciqual:19024", 100)
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        vus = {}

        def note(nom):
            self.ecran(page, nom)
            vus[nom] = page.evaluate(COMPTE_PRINCIPAUX, PRINCIPAUX)
            self.assertLessEqual(len(vus[nom]), 1, f"{nom} : {vus[nom]}")

        note("jour")
        page.locator('[data-ouvre-repas="midi"]').tap()
        note("repas")
        page.get_by_role("button", name="Ajouter à ce repas").tap()
        note("ajout")
        page.fill("#recherche", "skyr")
        page.locator('#resultats [data-cle="ciqual:19024"]').tap()
        note("portion")
        page.locator(".screen.on").get_by_role("button", name="Ajouter", exact=True).tap()
        note("ajoute")
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Moi").tap()
        note("moi")
        page.get_by_role("button", name=re.compile("Exporter")).tap()
        note("export")
        self.assertEqual(erreurs, [])
        ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Recherche(QA):
    def test_1_lignes_fantomes_des_la_frappe(self):
        ctx, page, erreurs = self.ouvrir()
        # réseau lent simulé : chaque recherche met 900 ms
        page.add_init_script("""(() => { const f = window.fetch;
          window.fetch = (u, o) => String(u).includes('/api/chercher')
            ? new Promise((ok) => setTimeout(ok, 900)).then(() => f(u, o)) : f(u, o); })();""")
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout")
        page.locator("#recherche").press_sequentially("sau")
        fantomes = page.locator("#resultats .fantome")
        expect(fantomes.first).to_be_visible(timeout=200)  # tout de suite, avant la réponse
        self.assertGreaterEqual(fantomes.count(), 3)
        self.assertEqual(fantomes.first.get_attribute("aria-hidden"), "true")
        expect(page.locator("#resultats [data-cle]").first).to_be_visible(timeout=4000)
        expect(fantomes).to_have_count(0)
        self.assertEqual(erreurs, [])
        ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class PortionsUsuelles(QA):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tmp_portions = tempfile.TemporaryDirectory()
        chemin = Path(cls.tmp_portions.name) / "portions.db"
        cx = sqlite3.connect(chemin)
        cx.execute("CREATE TABLE portion (cle TEXT NOT NULL, libelle TEXT NOT NULL, quantite REAL NOT NULL, "
                   "unite TEXT NOT NULL, source TEXT NOT NULL, PRIMARY KEY (cle, libelle)) WITHOUT ROWID")
        cx.executemany("INSERT INTO portion VALUES (?, ?, ?, ?, ?)", [
            (f"off:{CODE_NUTELLA}", "1 c. à soupe (15 g)", 15, "g", "off"),
            (f"off:{CODE_NUTELLA}", "1 tartine (30 g)", 30, "g", "off")])
        cx.commit()
        cx.close()
        cls.portions_essai = chemin

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.tmp_portions.cleanup()

    def setUp(self):
        super().setUp()
        self.srv.portions = Portions(self.portions_essai)

    def tearDown(self):
        self.srv.portions.fermer()
        self.srv.portions = Portions(None)

    def test_1_portions_de_la_source(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout")
        page.fill("#recherche", "nutella")
        page.locator(f'#resultats [data-cle="off:{CODE_NUTELLA}"]').tap()
        s = self.ecran(page, "portion")
        b = s.locator(".portions-usuelles button", has_text="1 c. à soupe")
        expect(b).to_be_visible()
        b.tap()
        expect(page.locator("#quantite")).to_have_value("15")
        expect(b).to_have_attribute("aria-pressed", "true")
        self.assertEqual(s.locator(".portions-usuelles button").count(), 2)
        page.wait_for_timeout(300)
        self.contrastes(page, "portions usuelles")
        page.go_back()
        page.fill("#recherche", "skyr")
        page.locator('#resultats [data-cle="ciqual:19024"]').tap()
        self.ecran(page, "portion")
        expect(page.locator(".portions-usuelles")).to_be_hidden()  # Ciqual n'en donne pas
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_2_derniere_quantite_retenue(self):
        self.mange("ciqual:19024", 170)
        for cle in ("ciqual:26037", "ciqual:26036", f"off:{CODE_NUTELLA}"):
            self.mange(cle, 50)
        with urllib.request.urlopen(self.base + "/api/aliment?cle=ciqual:19024", timeout=5) as r:
            self.assertEqual(json.loads(r.read())["derniere_quantite"], 170)
        with urllib.request.urlopen(self.base + "/api/aliment?cle=ciqual:20031", timeout=5) as r:
            self.assertIsNone(json.loads(r.read())["derniere_quantite"])
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout")
        page.fill("#recherche", "skyr")
        page.locator('#resultats [data-cle="ciqual:19024"]').tap()
        self.ecran(page, "portion")
        expect(page.locator("#quantite")).to_have_value("170")
        expect(page.locator(".portions-usuelles")).to_contain_text("170 g la dernière fois")
        self.assertEqual(erreurs, [])
        ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Scan(QA):
    def camera(self, page, refus=False):
        """Safari iOS : pas de BarcodeDetector. La caméra est un canvas où est imprimé un vrai EAN-13."""
        modules = modules_ean13(CODE_NUTELLA)
        page.add_init_script(f"""(() => {{
          delete window.BarcodeDetector;
          window.__contraintes = null; window.__vibre = null; window.__lu = false;
          navigator.vibrate = (p) => {{ window.__vibre = p; return true; }};
          const dessine = {DESSINE};
          navigator.mediaDevices.getUserMedia = async (c) => {{
            window.__contraintes = c;
            {"throw new DOMException('refus', 'NotAllowedError');" if refus else ""}
            dessine([{json.dumps(modules)}, {MARGE}, 3, 160]);
            return window.__toile.captureStream(10);
          }};
          new MutationObserver(() => {{ if (document.querySelector('.camera.lu')) window.__lu = true; }})
            .observe(document, {{ subtree: true, attributes: true, attributeFilter: ['class'] }});
        }})();""")

    def test_1_camera_arriere_viseur_et_lecture(self):
        ctx, page, erreurs = self.ouvrir()
        self.camera(page)
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout").get_by_role("button", name="Scanner un code-barres").tap()
        self.ecran(page, "scan")
        expect(page.locator("#camera .viseur")).to_be_visible(timeout=5000)  # cadre de visée
        self.ecran(page, "portion")  # code lu : la quantité du produit s'ouvre
        expect(page.locator("#t-portion")).to_contain_text("Nutella")
        c = page.evaluate("window.__contraintes")
        self.assertEqual(c["video"]["facingMode"], {"ideal": "environment"})  # caméra arrière
        self.assertTrue(page.evaluate("window.__lu"), "pas de retour visuel à la lecture")
        self.assertTrue(page.evaluate("window.__vibre"), "pas de retour haptique là où il existe")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_2_camera_refusee_repli_sur_la_saisie(self):
        ctx, page, erreurs = self.ouvrir()
        self.camera(page, refus=True)
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout").get_by_role("button", name="Scanner un code-barres").tap()
        self.ecran(page, "scan")
        expect(page.locator("#scan-message")).to_contain_text("Tape le code")
        expect(page.locator("#camera")).to_be_hidden()
        page.fill("#code", CODE_NUTELLA)
        page.locator(".screen.on").get_by_role("button", name="Chercher le code").tap()
        self.ecran(page, "portion")
        self.assertEqual(erreurs, [])
        ctx.close()


if __name__ == "__main__":
    unittest.main()
