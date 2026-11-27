"""Parcours navigateur : suite de la relecture des correctifs du lot web v2 (t_757f96fc, constats R1 et R2).

R1 : l'écran de connexion n'affiche jamais le bouton de Google sur une page qui bloque les styles en ligne
(page servie en session, ou sa copie gardée par le service worker). Deux chemins y menaient sans rechargement :
  D. session perdue pendant le réglage (l'écriture du brouillon reçoit 401), puis retour du système ;
  F. session expirée, lancement hors ligne (copie du service worker), réseau revenu, « Réessayer ».
Ici le bouton de Google est simulé (aucun appel extérieur) ; les mêmes chemins avec la vraie bibliothèque
sont dans test_gis_reel.py (MERLIN_GIS_REEL=1).
R2 : même poids ressaisi un autre jour depuis le pavé décimal de l'iPhone, qui n'a pas de touche Entrée :
la pesée est notée à la sortie du champ dès qu'une frappe a eu lieu.
M1 (relecture t_a59a7747) : avec un clavier qui a la touche Entrée, Entrée dans le champ du poids note la
pesée même sans frappe ; Tab ou un toucher ailleurs sans frappe, non.

Lancer avec /opt/data/venvs/scrapling/bin/python (Playwright) et PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright.
"""
import re
import time
import unittest
import urllib.parse
from datetime import timedelta
from pathlib import Path

from merlin_web import serveur

from .test_parcours_relecture import aujourdhui, profil
from .test_parcours_v2 import FAUX_GIS, SANS_NAVIGATEUR, Navigateur, attendre, sync_playwright

try:
    from playwright.sync_api import Error as ErreurPlaywright
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None
    ErreurPlaywright = Exception

GSI = "https://accounts.google.com/gsi/client"
# message de Chromium quand la sonde de l'appli essaie un style en ligne sur une page à CSP stricte (attendu,
# sur l'ancienne page seulement, juste avant son rechargement)
SONDE = "Applying inline style violates the following Content Security Policy directive"
# la page accepte-t-elle un attribut style ? (même sonde que l'appli ; à n'évaluer que sur une page qui doit
# l'accepter, sinon elle ajoute elle-même une violation)
STYLES_EN_LIGNE = "(() => { const e = document.createElement('i'); e.setAttribute('style', 'width: 7px'); " \
                  "return e.style.width === '7px'; })()"
# nom du cache lu dans le service worker (il change à chaque nouvelle coquille, lot web v3)
VERSION_SW = re.search(r'const VERSION = "([^"]+)"',
                       (Path(__file__).resolve().parents[1] / "static" / "sw.js").read_text(encoding="utf-8")).group(1)
COPIE_STRICTE = (f"caches.open('{VERSION_SW}').then(c => c.match('/')).then(r => !!r && "
                 "!(r.headers.get('content-security-policy') || '').includes('unsafe-inline'))")


def evalue(page, expression, defaut=None):
    """page.evaluate qui tolère la page en train de se recharger (contexte détruit) : rend `defaut`.
    Pas de page.wait_for_function : son sondage passe par eval(), que la CSP de Merlin refuse."""
    try:
        return page.evaluate(expression)
    except ErreurPlaywright as e:
        if "context" in str(e).lower() or "navigat" in str(e).lower():
            return defaut
        raise


def nouvelle_page(page, delai_s=5.0):
    """Vrai dès que la page marquée `window.__ancienne` a été remplacée par une nouvelle (rechargement)."""
    fin = time.monotonic() + delai_s
    while time.monotonic() < fin:
        if evalue(page, "window.__ancienne === undefined"):
            return True
        page.wait_for_timeout(50)
    return False


def perdre_session(db):
    """Session expirée ou révoquée côté serveur (toutes les sessions de la base de test)."""
    with db.reserve.connexion() as cx, cx:
        cx.execute("DELETE FROM session")


class AvecGoogle(Navigateur):
    """Mode Google : jetons signés par le faux émetteur des tests ; connexion par le faux bouton (routes)."""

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

    @classmethod
    def preparer(cls):
        profil(cls.db)

    def faux_bouton(self, page):
        page.route(GSI, lambda route: route.fulfill(status=200, content_type="text/javascript", body=FAUX_GIS))

    def routes(self, page):
        self.faux_bouton(page)

        def google(route):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(route.request.url).query))
            jeton = self.em.jeton(nonce=q["nonce"])
            page_google = (f'<!doctype html><form method="post" action="{q["login_uri"]}">'
                           f'<input name="credential" value="{jeton}"><input name="g_csrf_token" value="{q["csrf"]}">'
                           '</form><script>document.forms[0].submit()</script>')
            route.fulfill(status=200, content_type="text/html", body=page_google)
        page.route("https://accounts.google.com/o/oauth2/v2/auth**", google)

    def documents(self, page):
        """CSP de chaque page de Merlin chargée dans l'onglet, dans l'ordre."""
        csp = []
        page.on("response", lambda r: csp.append(r.headers.get("content-security-policy", ""))
                if r.request.resource_type == "document" and r.url.startswith(self.base) else None)
        return csp

    def se_connecter(self, ctx_page=None):
        ctx, page, erreurs = ctx_page or self.ouvrir()
        self.routes(page)
        documents = self.documents(page)
        page.goto(self.base + "/")
        self.ecran(page, "connexion").get_by_role("button", name="Continuer avec Google").tap()
        self.ecran(page, "jour")
        self.assertNotIn("unsafe-inline", documents[-1])  # page ouverte en session : CSP stricte
        page.evaluate("window.__ancienne = true")
        return ctx, page, erreurs, documents

    def vers_le_reglage(self, page):
        """Moi → « Refaire le réglage » → poids → taille."""
        page.locator(".screen.on").get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Refaire le réglage")).tap()
        self.ecran(page, "poids").get_by_role("button", name="Suivant").tap()
        return self.ecran(page, "taille")

    def perdre_session_pendant_le_reglage(self, page):
        """D : la session tombe ; l'écriture du brouillon qui suit la saisie reçoit 401 (avalé par l'appli)."""
        perdre_session(self.db)
        with page.expect_response(lambda r: r.url.endswith("/api/brouillon") and r.request.method == "PUT") as rep:
            page.fill("#taille", "181")
        self.assertEqual(rep.value.status, 401)

    def mettre_en_cache_la_page_en_session(self, page):
        """F : sans route posée (elles empêchent le service worker de recopier la page), deux chargements en
        session ; la copie de « / » gardée par le service worker porte alors la CSP stricte."""
        page.unroute_all()
        page.reload()
        self.ecran(page, "jour")
        attendre(page, "navigator.serviceWorker.ready.then(() => !!navigator.serviceWorker.controller)")
        page.reload()
        self.ecran(page, "jour")
        attendre(page, COPIE_STRICTE)

    def lancer_hors_ligne_puis_reessayer(self, ctx, page, avant_reessai=None):
        """F : session expirée, lancement sans réseau (copie du service worker), réseau revenu, « Réessayer »."""
        perdre_session(self.db)
        ctx.set_offline(True)
        page.reload()
        self.ecran(page, "horsligne")
        page.evaluate("window.__ancienne = true")
        ctx.set_offline(False)
        if avant_reessai:
            avant_reessai()
        self.ecran(page, "horsligne").get_by_role("button", name="Réessayer").tap()
        self.ecran(page, "connexion")


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class ConnexionSurPageRechargee(AvecGoogle):
    """R1 avec le bouton simulé : l'écran de connexion n'apparaît que sur une page servie hors session."""

    def connexion_rechargee(self, page, documents, erreurs):
        # nouvelle page (l'écran de connexion peut apparaître un instant sur l'ancienne, juste avant son rechargement)
        self.assertTrue(nouvelle_page(page, 10.0), "écran de connexion sans rechargement de la page")
        self.ecran(page, "connexion")
        self.assertIn("unsafe-inline", documents[-1])  # servie hors session
        self.assertTrue(page.evaluate(STYLES_EN_LIGNE))
        attendre(page, "!!(window.__gis && window.__gis.nonce)")  # nonce de la nouvelle session remis à Google
        self.assertEqual(page.url, self.base + "/")  # adresse nettoyée
        expect(page.locator("#connexion-recharger")).to_be_hidden()
        expect(page.locator('[data-erreur="connexion"]')).to_have_text(re.compile(r"^$"))
        self.assertEqual([e for e in erreurs if "401" not in e and SONDE not in e], [])

    def test_r1_d_session_perdue_pendant_le_reglage(self):
        ctx, page, erreurs, documents = self.se_connecter()
        self.vers_le_reglage(page)
        self.perdre_session_pendant_le_reglage(page)
        page.go_back()  # retour du système
        self.connexion_rechargee(page, documents, erreurs)
        # la connexion repart et aboutit (le nonce n'est plus celui d'une session close)
        self.ecran(page, "connexion").get_by_role("button", name="Continuer avec Google").tap()
        self.ecran(page, "jour")
        ctx.close()

    def test_r1_f_session_expiree_lancement_hors_ligne(self):
        ctx, page, erreurs, documents = self.se_connecter()
        self.mettre_en_cache_la_page_en_session(page)
        # faux bouton remis avant « Réessayer » : aucun appel à Google ; la page, elle, vient du service worker
        self.lancer_hors_ligne_puis_reessayer(ctx, page, avant_reessai=lambda: self.faux_bouton(page))
        self.connexion_rechargee(page, documents, [e for e in erreurs if "ERR_INTERNET_DISCONNECTED" not in e])
        ctx.close()

    def test_r1_un_seul_rechargement(self):
        """Page qui bloque encore les styles en ligne après le rechargement (copie du service worker quand le
        réseau flanche) : pas de boucle ; ni bouton de Google déformé, ni appel à sa bibliothèque ; un message
        et un bouton pour recharger à la main."""
        ctx, page, erreurs = self.ouvrir(service_workers="block")  # chaque page passe par la route ci-dessous
        self.routes(page)
        strict = serveur.construire_csp(True)  # CSP d'une page servie en session

        def page_stricte(route):
            r = route.fetch()
            route.fulfill(response=r, headers={**r.headers, "content-security-policy": strict})
        page.route(re.compile(re.escape(self.base) + r"/(\?[^/]*)?$"), page_stricte)
        documents = self.documents(page)
        gis = []
        page.on("request", lambda r: gis.append(r.url) if r.url == GSI else None)
        page.goto(self.base + "/")
        self.ecran(page, "connexion")
        expect(page.locator("#connexion-recharger")).to_be_visible()
        page.wait_for_timeout(1500)  # une boucle de rechargements se verrait ici
        self.assertEqual(len(documents), 2, documents)  # la page, puis un seul rechargement
        self.assertEqual(gis, [])
        self.assertEqual(page.evaluate("document.querySelector('#bouton-google').children.length"), 0)
        self.assertEqual(page.url, self.base + "/")
        # recharger à la main : une page de plus, toujours pas de boucle
        page.locator("#connexion-recharger").get_by_role("button", name="Recharger").tap()
        self.ecran(page, "connexion")
        expect(page.locator("#connexion-recharger")).to_be_visible()
        page.wait_for_timeout(1500)
        self.assertEqual(len(documents), 3, documents)
        self.assertEqual(gis, [])
        self.assertEqual([e for e in erreurs if SONDE not in e], [])
        ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class PeseeSansToucheEntree(Navigateur):
    """R2 : le pavé décimal de l'iPhone (inputmode="decimal") n'a pas de touche Entrée ; « OK » au-dessus du
    clavier, ou un toucher ailleurs, fait seulement quitter le champ."""

    @classmethod
    def preparer(cls):
        profil(cls.db)

    def setUp(self):
        profil(self.db)  # écrit aussi une pesée du jour (relecture v2, m6) : effacée juste après
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("DELETE FROM pesee")
        self.hier = aujourdhui() - timedelta(days=1)
        self.db.ajouter_pesee(1, 87.0, self.hier)

    def ouvrir_infos(self):
        ctx, page, erreurs = self.ouvrir()
        envois = []
        page.on("request", lambda r: envois.append(r.post_data)
                if r.method == "POST" and r.url.endswith("/api/pesees") else None)
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Mes infos")).tap()
        self.ecran(page, "infos")
        champ = page.locator("#infos-poids")
        expect(champ).to_be_editable()
        expect(champ).to_have_value("87")
        expect(page.locator("#pesees li")).to_have_count(1)
        return ctx, page, erreurs, envois, champ

    @staticmethod
    def taper(page, champ, texte):
        champ.tap()
        champ.select_text()
        page.keyboard.type(texte)  # vraies frappes : événements input

    @staticmethod
    def quitter_le_champ(page):
        page.locator("#t-infos").tap()  # toucher ailleurs (ou « OK » au-dessus du clavier) : le champ perd le focus

    def pesees(self):
        return [(p["jour"], p["poids_kg"]) for p in self.db.pesees(1, None, None)]

    def test_r2_meme_poids_un_autre_jour_sans_entree(self):
        ctx, page, erreurs, envois, champ = self.ouvrir_infos()
        self.taper(page, champ, "87")
        self.quitter_le_champ(page)
        expect(page.locator("#pesees li")).to_have_count(2)
        self.assertEqual(self.pesees(), [(self.hier.isoformat(), 87.0), (aujourdhui().isoformat(), 87.0)])
        self.assertEqual(len(envois), 1)
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_r2_focus_sans_frappe_n_enregistre_rien(self):
        ctx, page, erreurs, envois, champ = self.ouvrir_infos()
        champ.tap()
        self.quitter_le_champ(page)
        page.wait_for_timeout(800)
        self.assertEqual(envois, [])
        self.assertEqual(self.pesees(), [(self.hier.isoformat(), 87.0)])
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_r2_un_seul_envoi_par_sortie(self):
        """Poids changé puis sortie du champ (événement change) : un envoi, pas deux. Même poids et Entrée
        (clavier physique) : un envoi aussi."""
        ctx, page, erreurs, envois, champ = self.ouvrir_infos()
        self.taper(page, champ, "86,5")
        self.quitter_le_champ(page)
        expect(page.locator("#pesees li")).to_have_count(2)
        page.wait_for_timeout(500)
        self.assertEqual(len(envois), 1, envois)
        self.taper(page, champ, "86,5")
        champ.press("Enter")
        page.wait_for_timeout(800)
        self.assertEqual(len(envois), 2, envois)
        self.assertEqual(self.pesees(), [(self.hier.isoformat(), 87.0), (aujourdhui().isoformat(), 86.5)])
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_m1_entree_sans_frappe_note_la_pesee(self):
        """Relecture t_a59a7747, M1 : clavier avec touche Entrée, Entrée dans le champ du poids vaut validation,
        même sans frappe (pas d'événement input : ni fill ni type ici). Une seconde fois le même jour : un
        envoi de plus, mais pas de doublon en base."""
        ctx, page, erreurs, envois, champ = self.ouvrir_infos()
        champ.tap()
        champ.press("Enter")
        expect(page.locator("#pesees li")).to_have_count(2)
        page.wait_for_timeout(500)
        self.assertEqual(len(envois), 1, envois)
        self.assertEqual(self.pesees(), [(self.hier.isoformat(), 87.0), (aujourdhui().isoformat(), 87.0)])
        champ.tap()
        champ.press("Enter")
        page.wait_for_timeout(800)
        self.assertEqual(len(envois), 2, envois)
        self.assertEqual(self.pesees(), [(self.hier.isoformat(), 87.0), (aujourdhui().isoformat(), 87.0)])
        expect(page.locator("#pesees li")).to_have_count(2)
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_m1_poids_change_puis_entree_un_seul_envoi(self):
        """Garde de M1 : poids changé puis Entrée, « change » et la sortie du champ ne font qu'un envoi."""
        ctx, page, erreurs, envois, champ = self.ouvrir_infos()
        self.taper(page, champ, "86")
        champ.press("Enter")
        expect(page.locator("#pesees li")).to_have_count(2)
        page.wait_for_timeout(800)
        self.assertEqual(len(envois), 1, envois)
        self.assertEqual(self.pesees(), [(self.hier.isoformat(), 87.0), (aujourdhui().isoformat(), 86.0)])
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_m1_sortie_par_tab_sans_frappe_n_enregistre_rien(self):
        """Garde de M1 : seule Entrée valide sans frappe ; Tab fait seulement quitter le champ."""
        ctx, page, erreurs, envois, champ = self.ouvrir_infos()
        champ.tap()
        page.keyboard.press("Tab")
        page.wait_for_timeout(800)
        self.assertNotEqual(page.evaluate("document.activeElement && document.activeElement.id"), "infos-poids")
        self.assertEqual(envois, [])
        self.assertEqual(self.pesees(), [(self.hier.isoformat(), 87.0)])
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_m1_entree_sans_frappe_sur_les_autres_champs_n_envoie_rien(self):
        """Garde de M1 : taille, âge et poids visé à valeur égale n'écrivent rien, même avec Entrée."""
        ctx, page, erreurs, _, _ = self.ouvrir_infos()
        ecritures = []
        page.on("request", lambda r: ecritures.append(f"{r.method} {r.url}")
                if r.method != "GET" and "/api/" in r.url else None)
        for sel in ("#infos-taille", "#infos-age", "#infos-vise"):
            c = page.locator(sel)
            expect(c).to_be_editable()
            c.tap()
            c.press("Enter")
            self.assertNotEqual(page.evaluate("document.activeElement && document.activeElement.id"), sel[1:])
        page.wait_for_timeout(800)
        self.assertEqual(ecritures, [])
        self.assertEqual(self.pesees(), [(self.hier.isoformat(), 87.0)])
        self.assertEqual(erreurs, [])
        ctx.close()


if __name__ == "__main__":
    unittest.main()
