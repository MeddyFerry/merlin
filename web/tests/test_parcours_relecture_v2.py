"""Parcours navigateur : constats de la relecture du lot web v2 (t_df0e01a1).

m6 : Mes infos (même poids ressaisi, champs modifiables avant l'arrivée du profil, jour de la pesée).
m8 : infobulle laissée ouverte par le retour du système. m10 : écran d'un repas laissé ouvert la nuit.
N3 : déconnexion et session perdue rechargent la page (la CSP hors session laisse passer les styles de
Google Identity Services ; celle d'une page ouverte en session ne les laisse pas passer).
Lancer avec /opt/data/venvs/scrapling/bin/python (Playwright) et PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright.
"""
import json
import re
import threading
import unittest
import urllib.parse
from datetime import datetime, time as heure, timedelta
from unittest import mock

from .test_parcours_relecture import PARIS_TZ, aujourdhui, profil
from .test_parcours_suite_v2 import SONDE, nouvelle_page
from .test_parcours_v2 import FAUX_GIS, SANS_NAVIGATEUR, Navigateur, attendre, sync_playwright

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class RelectureV2(Navigateur):
    @classmethod
    def preparer(cls):
        profil(cls.db)

    def setUp(self):
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("DELETE FROM journal")
            cx.execute("DELETE FROM pesee")
        profil(self.db)

    def vers_infos(self, page):
        self.ecran(page, "jour").get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Mes infos")).tap()
        return self.ecran(page, "infos")

    def test_m6a_meme_poids_un_autre_jour(self):
        """Ressaisir le même poids un autre jour note une pesée (Entrée valide, même sans changement)."""
        hier = aujourdhui() - timedelta(days=1)
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("DELETE FROM pesee")
        self.db.ajouter_pesee(1, 87.0, hier)
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.vers_infos(page)
        expect(page.locator("#infos-poids")).to_have_value("87")
        expect(page.locator("#pesees li")).to_have_count(1)
        page.fill("#infos-poids", "87")
        page.locator("#infos-poids").press("Enter")
        expect(page.locator("#pesees li")).to_have_count(2)
        self.assertEqual([(p["jour"], p["poids_kg"]) for p in self.db.pesees(1, None, None)],
                         [(hier.isoformat(), 87.0), (aujourdhui().isoformat(), 87.0)])
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_m6b_champs_bloques_avant_le_profil(self):
        """Réseau lent : les champs ne se modifient pas avant l'arrivée du profil (saisie perdue sinon)."""
        libere = threading.Event()
        lire = self.db.lire_profil

        def lire_lent(uid):  # réponse du serveur retenue jusqu'à ce que le test la libère
            libere.wait(5)
            return lire(uid)

        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Moi").tap()
        s = self.ecran(page, "moi")
        with mock.patch.object(self.db, "lire_profil", lire_lent):
            s.get_by_role("button", name=re.compile("Mes infos")).tap()
            self.ecran(page, "infos")
            expect(page.locator("#infos-poids")).not_to_be_editable(timeout=1000)
            expect(page.locator("#infos-etat")).to_contain_text("Chargement")
            libere.set()
            expect(page.locator("#infos-poids")).to_be_editable(timeout=5000)
        expect(page.locator("#infos-poids")).to_have_value("87")
        page.fill("#infos-poids", "85,5")
        page.locator("#infos-poids").press("Enter")
        expect(page.locator("#pesees li")).to_have_count(2)
        self.assertEqual(self.db.lire_profil(1)["reglage"]["poids_kg"], 85.5)
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_m6c_pesee_au_jour_du_telephone(self):
        """La pesée porte le jour du téléphone, comme une ligne du journal."""
        envois = []
        ctx, page, erreurs = self.ouvrir()
        page.on("request", lambda r: envois.append(json.loads(r.post_data or "{}"))
                if r.method == "POST" and r.url.endswith("/api/pesees") else None)
        page.goto(self.base + "/")
        self.vers_infos(page)
        page.fill("#infos-poids", "86")
        page.locator("#infos-poids").press("Enter")
        expect(page.locator("#pesees li")).to_have_count(2)
        jour_telephone = page.evaluate("(() => { const d = new Date(); return d.getFullYear() + '-' + "
                                       "String(d.getMonth() + 1).padStart(2, '0') + '-' + "
                                       "String(d.getDate()).padStart(2, '0'); })()")
        self.assertTrue(envois)
        self.assertEqual({e.get("jour") for e in envois}, {jour_telephone})
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_m8_retour_systeme_ferme_l_infobulle(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Objectif")).tap()
        self.ecran(page, "calculdetail").locator("[data-info]").tap()
        expect(page.locator("#infobulle")).to_have_attribute("open", "")
        # depuis la demande de Meddy du 27/11 (carte t_2bfb73d1), le retour ferme d'abord la feuille et reste sur
        # l'écran ; un second retour quitte l'écran, et la feuille ne le suit pas
        page.go_back()
        self.ecran(page, "calculdetail")
        expect(page.locator("#infobulle")).not_to_have_attribute("open", re.compile(".*"))
        page.go_back()
        self.ecran(page, "moi")
        expect(page.locator("#infobulle")).not_to_have_attribute("open", re.compile(".*"))
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_m10_ecran_d_un_repas_laisse_ouvert_la_nuit(self):
        """Laissé la veille au soir sur le détail du repas du soir : le lendemain matin, l'appli montre le
        jour qui commence ; l'ajout va au matin du lendemain, pas au soir."""
        veille = datetime.combine(aujourdhui(), heure(23, 50), tzinfo=PARIS_TZ)
        self.db.ajouter(1, self.cat.aliment("ciqual:19024"), 125, "soir", aujourdhui())
        ctx, page, erreurs = self.ouvrir()
        page.clock.install(time=veille)
        page.goto(self.base + "/")
        self.ecran(page, "jour")
        page.locator('[data-ouvre-repas="soir"]').tap()
        s = self.ecran(page, "repas")
        expect(s.locator("#repas-lignes .ligne")).to_have_count(1)
        # le serveur passe minuit avec le téléphone : depuis le lot web v5, c'est lui qui dit si un jour est à venir
        # (« + prévoir ») ; sans cela, l'horloge avancée du seul navigateur montrerait le lendemain comme à venir
        horloge = mock.patch.object(self.srv, "aujourdhui", lambda: aujourdhui() + timedelta(days=1))
        horloge.start()
        self.addCleanup(horloge.stop)
        page.clock.fast_forward("08:40:00")
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        self.ecran(page, "jour")
        expect(page.locator("#vers-aujourdhui")).to_be_hidden()
        expect(page.locator('[data-ouvre-repas="soir"]')).to_contain_text("+ ajouter")  # repas vide (26/11)
        page.locator(".screen.on").get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout")
        page.fill("#recherche", "saumon")
        page.locator('#resultats [data-cle="ciqual:26037"]').tap()
        self.ecran(page, "portion").get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajoute")
        lendemain = (aujourdhui() + timedelta(days=1)).isoformat()
        lignes = [(x["nom"], x["jour"], x["repas"]) for x in self.db.journal_periode(1, None, None)]
        self.assertIn(("Saumon, cuit au four", lendemain, "matin"), lignes)
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_m10_ajouter_a_ce_repas_apres_minuit(self):
        """Écran resté allumé après minuit (pas de retour au premier plan) : « Ajouter à ce repas » ne note
        pas sur le repas du lendemain sans le montrer ; l'appli revient au jour qui commence."""
        avant_minuit = datetime.combine(aujourdhui(), heure(23, 59), tzinfo=PARIS_TZ)
        self.db.ajouter(1, self.cat.aliment("ciqual:19024"), 125, "soir", aujourdhui())
        ctx, page, erreurs = self.ouvrir()
        page.clock.install(time=avant_minuit)
        page.goto(self.base + "/")
        self.ecran(page, "jour")
        page.locator('[data-ouvre-repas="soir"]').tap()
        s = self.ecran(page, "repas")
        # le serveur passe minuit avec le téléphone : depuis le lot web v5, c'est lui qui dit si un jour est à venir
        # (« + prévoir ») ; sans cela, l'horloge avancée du seul navigateur montrerait le lendemain comme à venir
        horloge = mock.patch.object(self.srv, "aujourdhui", lambda: aujourdhui() + timedelta(days=1))
        horloge.start()
        self.addCleanup(horloge.stop)
        page.clock.fast_forward("02:00")
        s.get_by_role("button", name="Ajouter à ce repas").tap()
        self.ecran(page, "jour")
        expect(page.locator('[data-ouvre-repas="soir"]')).to_contain_text("+ ajouter")  # repas vide (26/11)
        self.assertEqual(erreurs, [])
        ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class ConnexionGoogleV2(Navigateur):
    """N3 : la page ouverte hors session porte la CSP qui laisse passer les styles de Google ; une page
    ouverte en session ne la porte pas, d'où un rechargement complet dès que la session se termine."""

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

    def routes(self, page):
        page.route("https://accounts.google.com/gsi/client",
                   lambda route: route.fulfill(status=200, content_type="text/javascript", body=FAUX_GIS))

        def google(route):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(route.request.url).query))
            jeton = self.em.jeton(nonce=q["nonce"])
            page_google = (f'<!doctype html><form method="post" action="{q["login_uri"]}">'
                           f'<input name="credential" value="{jeton}"><input name="g_csrf_token" value="{q["csrf"]}">'
                           '</form><script>document.forms[0].submit()</script>')
            route.fulfill(status=200, content_type="text/html", body=page_google)
        page.route("https://accounts.google.com/o/oauth2/v2/auth**", google)

    def se_connecter(self):
        ctx, page, erreurs = self.ouvrir()
        self.routes(page)
        documents = []
        page.on("response", lambda r: documents.append(r.headers.get("content-security-policy", ""))
                if r.request.resource_type == "document" and r.url.startswith(self.base) else None)
        page.goto(self.base + "/")
        self.ecran(page, "connexion").get_by_role("button", name="Continuer avec Google").tap()
        self.ecran(page, "jour")
        self.assertIn("unsafe-inline", documents[0])  # page de connexion, hors session
        self.assertNotIn("unsafe-inline", documents[-1])  # page ouverte en session
        page.evaluate("window.__ancienne = true")
        return ctx, page, erreurs, documents

    def test_1_deconnexion_recharge_la_page(self):
        ctx, page, erreurs, documents = self.se_connecter()
        n = len(documents)
        page.locator(".screen.on").get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi").get_by_role("button", name="Se déconnecter").tap()
        self.ecran(page, "connexion")
        attendre(page, "window.__ancienne === undefined")  # nouveau document
        attendre(page, "window.__sortie === true")  # Google : plus de sélection automatique
        self.assertGreater(len(documents), n)
        self.assertIn("unsafe-inline", documents[-1])
        self.assertEqual(page.url, self.base + "/")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_2_session_perdue_recharge_la_page(self):
        ctx, page, erreurs, documents = self.se_connecter()
        # depuis le lot web v6, le jour lit encore la proposition de rattrapage après son affichage : la page doit
        # être au repos avant que la session se perde, sinon cette lecture (401) recharge la page avant le toucher
        page.wait_for_load_state("networkidle")
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("DELETE FROM session")
        page.locator(".screen.on").get_by_role("button", name="Semaine").tap()
        # depuis la suite R1, l'écran de connexion décide à son entrée : il peut apparaître un instant sur
        # l'ancienne page, juste avant le rechargement (attente tolérante à la navigation)
        self.assertTrue(nouvelle_page(page, 10.0), "pas de rechargement")
        self.ecran(page, "connexion")
        self.assertIn("unsafe-inline", documents[-1])
        # tolérés : les 401 de la session perdue, et la sonde de l'écran de connexion (attribut style refusé
        # par la CSP stricte de l'ancienne page, qui déclenche le rechargement)
        self.assertEqual([e for e in erreurs if "401" not in e and SONDE not in e], [])
        ctx.close()


if __name__ == "__main__":
    unittest.main()
