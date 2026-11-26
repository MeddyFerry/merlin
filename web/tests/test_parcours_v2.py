"""Parcours du lot web v2 dans Chromium sans fenêtre (téléphone émulé), retours de Meddy du 26/11 :
retour arrière partout (bouton « ‹ », retour système, balayage depuis le bord gauche), réglage
repris sans perte, données relues après rechargement (Mes infos, pesées, journal), export filtré
(CSV et Excel, feuille de partage), connexion Google (bouton GIS simulé, vrai serveur, vrai jeton
signé par un faux émetteur). Aucune erreur de console tolérée.

  cd web && PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_parcours_v2 -v
"""
import io
import re
import tempfile
import threading
import time
import unittest
import urllib.parse
import zipfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

from merlin_web import calcul, serveur
from merlin_web.donnees import Donnees
from merlin_web.recherche import Catalogue

from .fabrique import construire

TELEPHONE = dict(viewport={"width": 390, "height": 844}, device_scale_factor=3, is_mobile=True, has_touch=True,
                 locale="fr-FR", timezone_id="Europe/Paris")
ONGLETS_ET_RACINES = {"ouverture", "connexion", "jour", "semaine", "moi", "horsligne"}
SANS_NAVIGATEUR = "Playwright absent : lancer avec /opt/data/venvs/scrapling/bin/python"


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


class Navigateur(unittest.TestCase):
    google = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.cat = Catalogue(construire(d))
        cls.db = Donnees(d / "merlin.db")
        cls.preparer()
        options = {"google": cls.google} if cls.google else {}
        cls.srv = serveur.creer_serveur("127.0.0.1", 0, cls.cat, cls.db, journal=False, **options)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.pw = sync_playwright().start()
        cls.nav = cls.pw.chromium.launch()

    @classmethod
    def preparer(cls):
        pass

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

    @staticmethod
    def retour(ecran):
        return ecran.get_by_role("button", name="‹ Retour")

    @staticmethod
    def balayer(page, depart=6):
        """Balayage du doigt depuis le bord gauche (événements tactiles réels, par CDP)."""
        cdp = page.context.new_cdp_session(page)
        for i, x in enumerate((depart, depart + 30, depart + 80, depart + 150)):
            cdp.send("Input.dispatchTouchEvent", {"type": "touchStart" if i == 0 else "touchMove",
                                                  "touchPoints": [{"x": x, "y": 420 + i}]})
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        cdp.detach()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class RetourEtDonnees(Navigateur):
    def test_1_retour_pendant_le_reglage(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "ouverture").get_by_role("button", name="Commencer").tap()
        s = self.ecran(page, "poids")
        expect(self.retour(s)).to_be_visible()
        page.fill("#poids", "90")
        s.get_by_role("button", name="Suivant").tap()
        s = self.ecran(page, "taille")
        self.assertGreaterEqual(page.evaluate("history.length"), 3)  # ouverture, poids, taille
        page.fill("#taille", "181")
        page.fill("#age", "40")
        s.get_by_role("button", name="Femme").tap()
        # bouton « ‹ » : question précédente, rien de perdu
        self.retour(s).tap()
        self.ecran(page, "poids")
        expect(page.locator("#poids")).to_have_value("90")
        page.locator('.screen.on').get_by_role("button", name="Suivant").tap()
        self.ecran(page, "taille")
        expect(page.locator("#taille")).to_have_value("181")
        expect(page.locator("#age")).to_have_value("40")
        expect(page.locator('[data-sexe="femme"]')).to_have_attribute("aria-pressed", "true")
        page.locator('.screen.on').get_by_role("button", name="Suivant").tap()
        self.ecran(page, "activite")
        # retour du système (bouton du navigateur, geste d'Android)
        page.go_back()
        self.ecran(page, "taille")
        page.go_back()
        self.ecran(page, "poids")
        page.go_forward()
        self.ecran(page, "taille")
        page.locator('.screen.on').get_by_role("button", name="Suivant").tap()
        s = self.ecran(page, "activite")
        s.get_by_role("button", name=re.compile("Modérément actif")).tap()
        self.ecran(page, "objectif")
        # balayage depuis le bord gauche
        self.balayer(page)
        self.ecran(page, "activite")
        expect(page.locator('[data-activite="modere"]')).to_have_class(re.compile(r"\bon\b"))
        # rechargement au milieu du réglage : le brouillon est relu côté serveur
        page.wait_for_timeout(700)  # écriture différée du brouillon
        page.reload()
        self.ecran(page, "activite")
        expect(page.locator('[data-activite="modere"]')).to_have_class(re.compile(r"\bon\b"))
        page.go_back()
        self.ecran(page, "taille")
        expect(page.locator("#taille")).to_have_value("181")
        page.locator('.screen.on').get_by_role("button", name="Suivant").tap()
        self.ecran(page, "activite").get_by_role("button", name=re.compile("Modérément actif")).tap()
        self.ecran(page, "objectif").get_by_role("button", name="Perdre du poids").tap()
        s = self.ecran(page, "cible")
        expect(self.retour(s)).to_be_visible()
        page.fill("#vise", "85")
        expect(page.locator("#vise-date")).to_contain_text("vers le")
        s.get_by_role("button", name="Que Merlin calcule").tap()
        s = self.ecran(page, "calcul")
        expect(self.retour(s)).to_be_visible()
        s.get_by_role("button", name="C'est parti").tap()
        self.ecran(page, "jour")
        profil = self.db.lire_profil(1)
        self.assertEqual((profil["reglage"]["poids_kg"], profil["reglage"]["taille_cm"], profil["reglage"]["sexe"]),
                         (90, 181, "femme"))
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_2_chaque_ecran_hors_onglet_a_son_retour(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "jour")
        ecrans = page.evaluate("""[...document.querySelectorAll('.screen')].map(s => [s.dataset.id,
            [...s.querySelectorAll(':scope > .retour[data-retour]')].map(b => b.textContent.trim())])""")
        for id_, boutons in ecrans:
            with self.subTest(ecran=id_):
                if id_ in ONGLETS_ET_RACINES:
                    self.assertEqual(boutons, [])
                else:
                    self.assertEqual(boutons, ["‹ Retour"])
        # ajouter → quantité → ‹ → recherche → retour système → jour
        page.locator(".screen.on").get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout")
        page.fill("#recherche", "saumon")
        page.locator('#resultats [data-cle="ciqual:26037"]').tap()
        s = self.ecran(page, "portion")
        self.retour(s).tap()
        self.ecran(page, "ajout")
        expect(page.locator("#recherche")).to_have_value("saumon")
        page.go_back()
        self.ecran(page, "jour")
        # détail d'un repas, balayage
        page.locator('[data-ouvre-repas="midi"]').tap()
        self.ecran(page, "repas")
        self.balayer(page)
        self.ecran(page, "jour")
        # un balayage qui ne part pas du bord ne fait rien
        page.locator('[data-ouvre-repas="midi"]').tap()
        self.ecran(page, "repas")
        self.balayer(page, depart=120)
        page.wait_for_timeout(300)
        self.ecran(page, "repas")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_3_mes_infos_et_pesees_relues(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Mes infos")).tap()
        s = self.ecran(page, "infos")
        expect(page.locator("#infos-poids")).to_have_value("90")
        expect(page.locator("#infos-taille")).to_have_value("181")
        expect(page.locator("#infos-age")).to_have_value("40")
        expect(page.locator("#infos-activite")).to_have_value("modere")
        expect(page.locator("#infos-objectif")).to_have_value("perdre")
        expect(page.locator("#infos-vise")).to_have_value("85")
        cible_avant = page.text_content("#infos-cible")
        # chaque changement est écrit côté serveur
        page.fill("#infos-age", "41")
        page.locator("#infos-age").blur()
        expect(page.locator("#infos-etat")).to_have_text("Enregistré")
        page.select_option("#infos-activite", "tres")
        expect(page.locator("#infos-cible")).not_to_have_text(cible_avant)
        page.fill("#infos-poids", "89,5")
        page.locator("#infos-poids").press("Enter")
        expect(page.locator("#pesees li")).to_have_count(2)
        expect(page.locator("#pesees li").first).to_contain_text("89,5 kg")
        # rechargement : tout est relu du serveur
        page.reload()
        self.ecran(page, "jour").get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Mes infos")).tap()
        self.ecran(page, "infos")
        expect(page.locator("#infos-poids")).to_have_value("89,5")
        expect(page.locator("#infos-age")).to_have_value("41")
        expect(page.locator("#infos-activite")).to_have_value("tres")
        expect(page.locator("#pesees li")).to_have_count(2)
        pesees = self.db.pesees(1, None, None)
        self.assertEqual([p["poids_kg"] for p in pesees], [90, 89.5])
        self.assertEqual(self.db.lire_profil(1)["reglage"]["age"], 41)
        # ajouter un aliment, recharger : il est au journal
        self.retour(page.locator(".screen.on")).tap()
        self.ecran(page, "moi").get_by_role("button", name="Jour").tap()
        page.locator(".screen.on").get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout")
        page.fill("#recherche", "skyr")
        page.locator('#resultats [data-cle="ciqual:19024"]').tap()
        s = self.ecran(page, "portion")
        page.fill("#quantite", "200")
        s.get_by_role("button", name="Matin").tap()
        s.get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajoute").get_by_role("button", name="Retour", exact=True).tap()
        self.ecran(page, "jour")
        page.reload()
        self.ecran(page, "jour")
        expect(page.locator('[data-ouvre-repas="matin"]')).to_contain_text("122")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_4_export_csv_et_excel(self):
        ctx, page, erreurs = self.ouvrir()
        # sans feuille de partage (Chromium Linux) : téléchargement du fichier
        page.add_init_script("delete Navigator.prototype.share; delete Navigator.prototype.canShare;")
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Exporter")).tap()
        s = self.ecran(page, "export")
        expect(self.retour(s)).to_be_visible()
        s.get_by_role("button", name="30 j").tap()
        aujourdhui = page.evaluate("(() => { const d = new Date(); return d.getFullYear() + '-' + "
                                   "String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); })()")
        expect(page.locator("#export-au")).to_have_value(aujourdhui)
        for r in ("Midi", "Soir", "Collation"):  # ne garder que le matin
            s.get_by_role("button", name=r, exact=True).tap()
        s.get_by_role("button", name="CSV").tap()
        expect(page.locator("#export-apercu")).to_contain_text("1 ligne")
        with page.expect_download() as tele:
            s.get_by_role("button", name="Exporter", exact=True).tap()
        f = tele.value
        self.assertTrue(f.suggested_filename.endswith(".csv"))
        brut = Path(f.path()).read_bytes()
        self.assertTrue(brut.startswith("\ufeffDate;Heure;Repas;".encode()))
        lignes = brut.decode("utf-8-sig").splitlines()
        self.assertEqual(len(lignes), 2)
        # identifiant en ="…" : texte pour Excel (relecture v2, m4)
        self.assertIn(';Matin;Skyr, nature;;200;122;21;8;0,4;Ciqual;"=""19024""";g', lignes[1])
        # texte et totaux, format Excel
        page.fill("#export-texte", "skyr")
        page.locator("#export-totaux").check()
        s.get_by_role("button", name="Excel").tap()
        with page.expect_download() as tele:
            s.get_by_role("button", name="Exporter", exact=True).tap()
        f = tele.value
        self.assertTrue(f.suggested_filename.endswith(".xlsx"))
        with zipfile.ZipFile(io.BytesIO(Path(f.path()).read_bytes())) as z:
            self.assertIsNone(z.testzip())
            xml = z.read("xl/worksheets/sheet1.xml").decode()
        self.assertIn("Skyr, nature", xml)
        self.assertIn("Total du jour", xml)
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_5_feuille_de_partage(self):
        ctx, page, erreurs = self.ouvrir()
        page.add_init_script("""
          navigator.canShare = (d) => !!(d && d.files && d.files.length);
          navigator.share = async (d) => { window.__partage = { nom: d.files[0].name, type: d.files[0].type,
                                                                taille: d.files[0].size, titre: d.title }; };
        """)
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Exporter")).tap()
        s = self.ecran(page, "export")
        s.get_by_role("button", name="Tout").tap()
        s.get_by_role("button", name="Excel").tap()
        s.get_by_role("button", name="Exporter", exact=True).tap()
        attendre(page, "window.__partage !== undefined")
        p = page.evaluate("window.__partage")
        self.assertTrue(p["nom"].endswith(".xlsx"))
        self.assertEqual(p["type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.assertGreater(p["taille"], 500)
        self.assertEqual(erreurs, [])
        ctx.close()


FAUX_GIS = """(() => {
  let cfg = null;
  window.google = { accounts: { id: {
    initialize(c) { cfg = c; window.__gis = c; },
    renderButton(el, opts) {
      window.__bouton = opts;
      const b = document.createElement("div");
      b.setAttribute("role", "button");
      b.tabIndex = 0;
      b.textContent = "Continuer avec Google";
      b.addEventListener("click", () => {
        const csrf = "csrf" + Math.random().toString(16).slice(2);
        document.cookie = "g_csrf_token=" + csrf + "; path=/; SameSite=None; Secure";
        const u = new URL("https://accounts.google.com/o/oauth2/v2/auth");
        for (const [k, v] of Object.entries({ nonce: cfg.nonce || "", login_uri: cfg.login_uri, csrf,
                                               client_id: cfg.client_id, ux_mode: cfg.ux_mode })) u.searchParams.set(k, v);
        location.href = u.toString();
      });
      el.append(b);
    },
    disableAutoSelect() { window.__sortie = true; },
  } } };
})();"""


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class ConnexionGoogle(Navigateur):
    """Mode Google : bouton GIS simulé, aller-retour par accounts.google.com (routes Playwright),
    POST du jeton signé sur /connexion/google comme le fait Google en mode redirect."""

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
        # données d'avant les comptes : reprises par le premier compte Google
        r = calcul.valider_reglage(dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger",
                                        objectif="perdre", poids_vise_kg=77))
        auj = datetime.now(ZoneInfo("Europe/Paris")).date()
        cls.db.ecrire_profil(1, r, calcul.calculer(r, auj), jour=auj)
        cls.db.ajouter(1, cls.cat.aliment("ciqual:26037"), 150, "midi", auj)

    def routes(self, page, **revendications):
        page.route("https://accounts.google.com/gsi/client",
                   lambda route: route.fulfill(status=200, content_type="text/javascript", body=FAUX_GIS))

        def google(route):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(route.request.url).query))
            self.assertEqual(q["client_id"], self.client_id)
            self.assertEqual(q["ux_mode"], "redirect")
            jeton = self.em.jeton(nonce=q["nonce"], **revendications)
            page_google = (f'<!doctype html><form method="post" action="{q["login_uri"]}">'
                           f'<input name="credential" value="{jeton}"><input name="g_csrf_token" value="{q["csrf"]}">'
                           '</form><script>document.forms[0].submit()</script>')
            route.fulfill(status=200, content_type="text/html", body=page_google)
        page.route("https://accounts.google.com/o/oauth2/v2/auth**", google)

    def test_1_connexion_reprend_les_donnees(self):
        ctx, page, erreurs = self.ouvrir()
        self.routes(page)
        page.goto(self.base + "/")
        s = self.ecran(page, "connexion")
        expect(s.locator(".medaillon img")).to_be_visible()
        opts = page.evaluate("window.__bouton")
        self.assertEqual((opts["type"], opts["text"], opts["locale"]), ("standard", "continue_with", "fr"))
        gis = page.evaluate("({ux: window.__gis.ux_mode, login: window.__gis.login_uri, nonce: window.__gis.nonce,"
                            " id: window.__gis.client_id})")
        self.assertEqual((gis["ux"], gis["login"], gis["id"]), ("redirect", self.base + "/connexion/google", self.client_id))
        self.assertGreaterEqual(len(gis["nonce"]), 20)
        s.get_by_role("button", name="Continuer avec Google").tap()
        self.ecran(page, "jour")
        expect(page.locator('[data-ouvre-repas="midi"]')).to_contain_text("308")  # données de l'utilisateur 1
        self.assertEqual(page.url, self.base + "/")
        cookies = {c["name"]: c for c in ctx.cookies()}
        c = cookies["__Host-merlin"]
        self.assertEqual((c["httpOnly"], c["secure"], c["sameSite"]), (True, True, "Lax"))
        self.assertFalse(page.evaluate("document.cookie.includes('__Host-merlin')"))
        # Moi : le compte, puis déconnexion
        page.locator(".screen.on").get_by_role("button", name="Moi").tap()
        s = self.ecran(page, "moi")
        expect(s).to_contain_text("meddy@example.com")
        s.get_by_role("button", name="Se déconnecter").tap()
        self.ecran(page, "connexion")
        attendre(page, "window.__sortie === true")  # Google : plus de sélection automatique
        page.reload()
        self.ecran(page, "connexion")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_2_refus_affiche(self):
        ctx, page, erreurs = self.ouvrir()
        self.routes(page, email_verified=False)
        page.goto(self.base + "/")
        self.ecran(page, "connexion").get_by_role("button", name="Continuer avec Google").tap()
        s = self.ecran(page, "connexion")
        expect(s.locator('[data-erreur="connexion"]')).to_contain_text("adresse e-mail")
        self.assertEqual(page.url, self.base + "/")  # l'adresse est nettoyée
        self.assertEqual(erreurs, [])
        ctx.close()


if __name__ == "__main__":
    unittest.main()
