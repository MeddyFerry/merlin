"""N3 (relecture t_df0e01a1) et R1 (relecture t_757f96fc) : la vraie bibliothèque Google Identity Services
sous la CSP de Merlin.

Les autres tests remplacent https://accounts.google.com/gsi/client par un faux : ils ne voient pas que le
vrai script injecte une balise <style> et des attributs style. Ici, Chromium charge le vrai script avec
l'identifiant client factice des tests : aucun compte, aucune connexion, seulement le script public et le
cadre du bouton (que Google refuse pour cet identifiant, d'où le bouton de repli). Attendu, sur chaque
chemin qui mène à l'écran de connexion : aucune violation de la CSP, un bouton à la taille d'un bouton.
  A. page ouverte hors session ;
  D. session perdue pendant le réglage, puis retour du système (R1) ;
  F. session expirée, lancement hors ligne, réseau revenu, « Réessayer » (R1).

Appel extérieur (accounts.google.com) : lancé seulement à la demande, avec MERLIN_GIS_REEL=1 :
  cd web && MERLIN_GIS_REEL=1 PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_gis_reel -v
"""
import os
import re
import time
import unittest

from .test_parcours_suite_v2 import GSI, SONDE, AvecGoogle
from .test_parcours_v2 import SANS_NAVIGATEUR, sync_playwright

try:
    from playwright.sync_api import Error as ErreurPlaywright
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None
    ErreurPlaywright = Exception

DEMANDE = os.environ.get("MERLIN_GIS_REEL") == "1"
CSP_ESPION = ("window.__csp = []; document.addEventListener('securitypolicyviolation', e => window.__csp.push("
              "e.effectiveDirective + ' | ' + (e.blockedURI || 'inline') + ' | ' + (e.sourceFile || '') + ':' "
              "+ e.lineNumber));")
BOITE = "(s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); " \
        "return [Math.round(r.width), Math.round(r.height)]; })"
PRET = "!!(window.google && window.google.accounts && document.querySelector('#bouton-google').children.length)"
# Google refuse l'identifiant factice (attendu, voir l'en-tête) : seuls ces messages-là sont tolérés
TOLERE = ("accounts.google.com", "403", "[GSI_LOGGER]: The given client ID is not found.")
# chemins D et F : en plus, les 401 de la session perdue, le réseau coupé exprès (F) et la sonde de l'appli
# sur l'ancienne page, juste avant son rechargement
TOLERE_SESSION_PERDUE = TOLERE + ("401", "ERR_INTERNET_DISCONNECTED", SONDE)


def evalue(page, expression, defaut=None):
    """page.evaluate qui tolère la page en train de se recharger (contexte détruit) : rend `defaut`.
    Pas de page.wait_for_function : son sondage passe par eval(), que la CSP de Merlin refuse."""
    try:
        return page.evaluate(expression)
    except ErreurPlaywright as e:
        if "context" in str(e).lower() or "navigat" in str(e).lower():
            return defaut
        raise


class VraieBibliotheque(AvecGoogle):
    """Outils communs aux essais avec le vrai script de Google (aucun test ici)."""

    def ouvrir_espionne(self):
        ctx, page, erreurs = self.ouvrir()
        page.add_init_script(CSP_ESPION)  # chaque nouvelle page note ses violations de la CSP
        return ctx, page, erreurs

    @staticmethod
    def suivre_script(page):
        """Statut de chaque chargement du vrai script, ou la raison de son échec (réseau absent, accès bloqué)."""
        script = []
        page.on("response", lambda r: script.append(r.status) if r.url == GSI else None)
        page.on("requestfailed", lambda r: script.append(f"échec : {r.failure}") if r.url == GSI else None)
        return script

    @staticmethod
    def nouvelle_page(page, delai_s=5.0):
        fin = time.monotonic() + delai_s
        while time.monotonic() < fin:
            if evalue(page, "window.__ancienne === undefined"):
                return True
            page.wait_for_timeout(50)
        return False

    def bouton_reel(self, page, script, erreurs, tolere=TOLERE):
        """Attend le vrai script et son bouton (ou son échec), puis vérifie la CSP et la taille du bouton."""
        for _ in range(100):  # le script, puis son cadre ou son bouton de repli (5 s au plus)
            if evalue(page, PRET) or (script and script != [200]):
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
        self.assertEqual([e for e in erreurs if not any(t in e for t in tolere)], [])


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
@unittest.skipUnless(DEMANDE, "appel à accounts.google.com : MERLIN_GIS_REEL=1 pour le lancer")
class BibliothequeReelle(VraieBibliotheque):
    def test_bouton_google_sous_la_csp(self):
        """A. Page ouverte hors session."""
        ctx, page, erreurs = self.ouvrir_espionne()
        script = self.suivre_script(page)
        page.goto(self.base + "/")
        self.ecran(page, "connexion")
        self.bouton_reel(page, script, erreurs)
        ctx.close()

    def test_d_session_perdue_pendant_le_reglage(self):
        """D (R1). Connexion par le faux bouton, puis la vraie bibliothèque sur toute page suivante."""
        ctx, page, erreurs, _ = self.se_connecter(self.ouvrir_espionne())
        page.unroute(GSI)
        script = self.suivre_script(page)
        self.vers_le_reglage(page)
        self.perdre_session_pendant_le_reglage(page)
        page.go_back()
        self.ecran(page, "connexion")
        nouvelle = self.nouvelle_page(page)
        self.bouton_reel(page, script, erreurs, TOLERE_SESSION_PERDUE)
        self.assertTrue(nouvelle, "écran de connexion sur la page ouverte en session (pas de rechargement)")
        ctx.close()

    def test_f_session_expiree_lancement_hors_ligne(self):
        """F (R1). Aucune route posée après la connexion : le service worker garde la page servie en session."""
        ctx, page, erreurs, _ = self.se_connecter(self.ouvrir_espionne())
        self.mettre_en_cache_la_page_en_session(page)
        script = self.suivre_script(page)
        self.lancer_hors_ligne_puis_reessayer(ctx, page)
        nouvelle = self.nouvelle_page(page)
        self.bouton_reel(page, script, erreurs, TOLERE_SESSION_PERDUE)
        self.assertTrue(nouvelle, "écran de connexion sur la copie hors ligne (pas de rechargement)")
        ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class ScriptGoogleInjoignable(VraieBibliotheque):
    """R5 : quand le script de Google ne se charge pas (pas de réseau), l'essai se saute avec sa raison au lieu
    d'échouer. Le script est bloqué ici par une route : aucun appel extérieur, d'où un test toujours lancé."""

    def test_l_essai_se_saute_sans_le_script(self):
        ctx, page, erreurs = self.ouvrir_espionne()
        page.route(GSI, lambda route: route.abort("internetdisconnected"))
        script = self.suivre_script(page)
        page.goto(self.base + "/")
        self.ecran(page, "connexion")
        with self.assertRaises(unittest.SkipTest) as saut:
            self.bouton_reel(page, script, erreurs)
        self.assertIn("gsi/client", str(saut.exception))
        ctx.close()


if __name__ == "__main__":
    unittest.main()
