"""N3 (relecture t_df0e01a1) : la vraie bibliothèque Google Identity Services sous la CSP de Merlin.

Les autres tests remplacent https://accounts.google.com/gsi/client par un faux : ils ne voient pas que le
vrai script injecte une balise <style> et des attributs style. Ici, Chromium charge le vrai script sur la
page servie hors session, avec l'identifiant client factice des tests : aucun compte, aucune connexion,
seulement le script public et le cadre du bouton (que Google refuse pour cet identifiant, d'où le bouton
de repli). Attendu : aucune violation de la CSP, un bouton à la taille d'un bouton.

Appel extérieur (accounts.google.com) : lancé seulement à la demande, avec MERLIN_GIS_REEL=1 :
  cd web && MERLIN_GIS_REEL=1 PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_gis_reel -v
"""
import os
import re
import unittest

from .test_parcours_relecture import profil
from .test_parcours_v2 import SANS_NAVIGATEUR, Navigateur, sync_playwright

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None

DEMANDE = os.environ.get("MERLIN_GIS_REEL") == "1"
CSP_ESPION = ("window.__csp = []; document.addEventListener('securitypolicyviolation', e => window.__csp.push("
              "e.effectiveDirective + ' | ' + (e.blockedURI || 'inline') + ' | ' + (e.sourceFile || '') + ':' "
              "+ e.lineNumber));")
BOITE = "(s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); " \
        "return [Math.round(r.width), Math.round(r.height)]; })"


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
@unittest.skipUnless(DEMANDE, "appel à accounts.google.com : MERLIN_GIS_REEL=1 pour le lancer")
class BibliothequeReelle(Navigateur):
    @classmethod
    def setUpClass(cls):
        try:
            from merlin_web.comptes import VerificateurGoogle

            from .emetteur import CLIENT_ID, EmetteurFactice
        except ImportError as e:  # pragma: no cover
            raise unittest.SkipTest(f"dépendances absentes : {e}")
        cls.em = EmetteurFactice()
        cls.google = VerificateurGoogle(CLIENT_ID, certs_url=cls.em.url, proprietaire="meddy@example.com")
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.em.fermer()

    @classmethod
    def preparer(cls):
        profil(cls.db)

    def test_bouton_google_sous_la_csp(self):
        ctx, page, erreurs = self.ouvrir()
        page.add_init_script(CSP_ESPION)
        script = []
        page.on("response", lambda r: script.append(r.status) if r.url == "https://accounts.google.com/gsi/client"
                else None)
        page.goto(self.base + "/")
        self.ecran(page, "connexion")
        # pas de page.wait_for_function : son sondage passe par eval(), que la CSP de Merlin refuse
        for _ in range(100):  # le script, puis son cadre ou son bouton de repli (5 s au plus)
            if page.evaluate("!!(window.google && window.google.accounts && document.querySelector("
                             "'#bouton-google').children.length)"):
                break
            page.wait_for_timeout(50)
        page.wait_for_timeout(1500)
        self.assertEqual(script, [200], "le script de Google ne s'est pas chargé (réseau ?)")
        self.assertEqual(page.evaluate("window.__csp"), [])
        zone = page.evaluate(BOITE + "('#bouton-google')")
        self.assertIsNotNone(zone)
        self.assertLessEqual(zone[1], 80, f"zone du bouton {zone}")
        g = page.evaluate(BOITE + "('#bouton-google svg')")
        if g is not None:  # bouton de repli : le G de Google, pas une image de 334 px
            self.assertLessEqual(max(g), 32, f"image du G {g}")
        expect(page.locator('[data-erreur="connexion"]')).to_have_text(re.compile(r"^$"))
        # Google refuse l'identifiant factice (attendu, voir l'en-tête) : seul ce message-là est toléré
        factice = "[GSI_LOGGER]: The given client ID is not found."
        self.assertEqual([e for e in erreurs if "accounts.google.com" not in e and "403" not in e
                          and factice not in e], [])
        ctx.close()


if __name__ == "__main__":
    unittest.main()
