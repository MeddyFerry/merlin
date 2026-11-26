"""Parcours navigateur : relecture en aveugle t_51495c29 des correctifs du lot web v3 (N1, n1).

N1 : le cercle dessiné autour de la cible du jour et de la moyenne de la semaine, agrandi par m7, sortait de l'écran
     dès 2 000 kcal sur les téléphones de 375 à 393 px de large, et la page devenait plus large que l'écran (à
     390 px, moyenne « 2 050 kcal » : cercle de -5 à 395 px). Attendu, de 375 à 430 px, sur les deux écrans, pour 2 à
     4 chiffres : le cercle dans [0, largeur de l'écran], la page jamais plus large que l'écran, et toujours le trait
     loin des chiffres et des textes voisins (m7). Valeurs tirées d'un vrai réglage et d'un vrai journal.
n1 : dates de l'export : à 375 et 390 px, il ne restait que 99 et 106 px à la date, l'année était coupée
     (« 10/28/202 »). Attendu : les deux dates entières, le « × » de 44 px gardé, rien hors de l'écran. La place
     prise par la date se lit dans l'arbre interne du champ (racine fantôme de Chromium, par CDP) : le champ de
     l'année doit tenir dans la zone de texte, qui coupe ce qui dépasse.

  cd web && PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_parcours_relecture_v3_suite -v
"""
import re
import unittest

from .test_parcours_qa import QA
from .test_parcours_relecture_v3 import CERCLE, CERCLE_JS
from .test_parcours_v2 import SANS_NAVIGATEUR, TELEPHONE, sync_playwright

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None

LARGEURS = (375, 390, 430)
# bords du cercle (pseudo-élément ::after) et largeur de la page, en px de l'écran
BORDS = """(sel) => { const e = document.querySelector(sel), r = e.getBoundingClientRect(), a = getComputedStyle(e, '::after');
  const g = r.left + parseFloat(a.left);
  return { gauche: g, droite: g + parseFloat(a.width), client: document.documentElement.clientWidth,
           page: document.documentElement.scrollWidth, texte: e.innerText.replace(/\\s+/g, ' ') }; }"""


class Largeur(QA):
    def ouvrir_a(self, largeur):
        ctx = self.nav.new_context(**{**TELEPHONE, "viewport": {"width": largeur, "height": 844}})
        page = ctx.new_page()
        erreurs = []
        page.on("console", lambda m: erreurs.append(f"console {m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: erreurs.append(f"page: {e}"))
        page.add_init_script("try { localStorage.setItem('merlin.bulles-vues', '3'); } catch (e) {}")
        return ctx, page, erreurs


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class CercleDansLEcran(Largeur):
    def dans_l_ecran(self, page, sel, etat):
        page.evaluate("document.fonts.ready.then(() => true)")
        m = page.evaluate(BORDS, sel)
        etat = f"{etat}, « {m['texte']} »"
        self.assertGreaterEqual(m["gauche"], 0, f"{etat} : le cercle sort à gauche ({m['gauche']:.1f} px)")
        self.assertLessEqual(m["droite"], m["client"], f"{etat} : le cercle sort à droite ({m['droite']:.1f} px "
                                                       f"pour {m['client']} px)")
        self.assertLessEqual(m["page"], m["client"], f"{etat} : page de {m['page']} px pour {m['client']} px")
        # m7 (mêmes règles que CercleDessine.verifie) : l'encre dans le cercle, le trait à 2 px au moins de chaque
        # caractère, et sur aucun texte voisin
        res = page.evaluate(CERCLE_JS, [sel, CERCLE])
        self.assertTrue(res["encres"], etat)
        for b in res["encres"]:
            self.assertTrue(b["dedans"], f"{etat} : « {b['t']} » déborde du cercle")
            self.assertGreaterEqual(b["marge"], 2, f"{etat} : le trait passe à {b['marge']:.1f} px de « {b['t']} »")
        self.assertEqual(res["voisins"], [], f"{etat} : le trait passe sur un texte voisin")

    def test_n1_semaine(self):
        # 61, 335, 1 845, 2 050 et 2 870 kcal de moyenne : deux, trois et quatre chiffres (vrai journal)
        for largeur in LARGEURS:
            for cle, grammes in (("ciqual:19024", 100), ("ciqual:19024", 550), ("ciqual:26037", 900),
                                 ("ciqual:26037", 1000), ("ciqual:26037", 1400)):
                with self.subTest(largeur=largeur, grammes=grammes):
                    with self.db.reserve.connexion() as cx, cx:
                        cx.execute("DELETE FROM journal")
                    self.mange(cle, grammes)
                    ctx, page, erreurs = self.ouvrir_a(largeur)
                    page.goto(self.base + "/")
                    self.ecran(page, "jour").get_by_role("button", name="Semaine").tap()
                    self.ecran(page, "semaine")
                    expect(page.locator("#moyenne")).not_to_have_text("—")
                    page.wait_for_timeout(400)
                    self.dans_l_ecran(page, "#moyenne", f"semaine à {largeur} px")
                    self.assertEqual(erreurs, [])
                    ctx.close()

    def test_n1_cible_du_jour(self):
        # vrais réglages ; 2 530, 2 852 et 3 895 : au-delà de 2 000, là où le cercle sortait de l'écran
        reglages = (("87", "180", "32", "Légèrement actif", "Perdre du poids", "77", "1812"),
                    ("87", "180", "32", "Légèrement actif", "Garder mon poids", None, "2530"),
                    ("87", "180", "32", "Modérément actif", "Garder mon poids", None, "2852"),
                    ("100", "195", "25", "Très actif", "Prendre du muscle", "105", "3895"))
        for largeur in LARGEURS:
            for poids, taille, age, activite, objectif, vise, attendu in reglages:
                with self.subTest(largeur=largeur, cible=attendu):
                    self.vide_reglage()
                    ctx, page, erreurs = self.ouvrir_a(largeur)
                    page.goto(self.base + "/")
                    self.ecran(page, "ouverture").get_by_role("button", name="Commencer").tap()
                    page.fill("#poids", poids)
                    self.ecran(page, "poids").get_by_role("button", name="Suivant").tap()
                    page.fill("#taille", taille)
                    page.fill("#age", age)
                    self.ecran(page, "taille").get_by_role("button", name="Suivant").tap()
                    self.ecran(page, "activite").get_by_role("button", name=re.compile(activite)).tap()
                    self.ecran(page, "objectif").get_by_role("button", name=objectif).tap()
                    if vise:
                        page.fill("#vise", vise)
                        self.ecran(page, "cible").get_by_role("button", name="Que Merlin calcule").tap()
                    s = self.ecran(page, "calcul")
                    s.locator("#t-calcul").tap()  # passe la révélation : chiffre et cercle à leur place
                    expect(s).to_have_class(re.compile(r"\bfini\b"))
                    self.assertEqual(re.sub(r"\D", "", page.locator("#calcul-kcal").inner_text()), attendu)
                    self.dans_l_ecran(page, "#t-calcul", f"cible à {largeur} px")
                    self.assertEqual(erreurs, [])
                    ctx.close()


def champ_de_date(cdp, ident):
    """Boîtes (gauche, droite) des éléments internes du champ de date (attribut « pseudo » de sa racine fantôme)."""
    racine = cdp.send("DOM.getDocument", {"depth": -1, "pierce": True})["root"]

    def attribut(n, nom):
        a = n.get("attributes") or []
        return a[a.index(nom) + 1] if nom in a[::2] else None

    def enfants(n):
        return (n.get("children") or []) + (n.get("shadowRoots") or [])

    def cherche(n):
        if n.get("nodeName") == "INPUT" and attribut(n, "id") == ident:
            return n
        for c in enfants(n):
            t = cherche(c)
            if t:
                return t
        return None

    boites = {}

    def parcours(n):
        p = attribut(n, "pseudo")
        if p:
            try:
                q = cdp.send("DOM.getBoxModel", {"nodeId": n["nodeId"]})["model"]["border"]
                boites[p] = (q[0], q[2])
            except Exception:  # noqa: BLE001 — élément interne sans boîte (caché)
                pass
        for c in enfants(n):
            parcours(c)

    for r in cherche(racine).get("shadowRoots") or []:
        parcours(r)
    return boites


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class DatesDeLExport(Largeur):
    def test_n1_dates_entieres(self):
        self.mange("ciqual:19024", 150)
        for largeur in LARGEURS:
            with self.subTest(largeur=largeur):
                ctx, page, erreurs = self.ouvrir_a(largeur)
                page.goto(self.base + "/")
                self.ecran(page, "jour").get_by_role("button", name="Moi").tap()
                self.ecran(page, "moi").get_by_role("button", name=re.compile("Exporter")).tap()
                self.ecran(page, "export")
                expect(page.locator("#export-apercu")).to_contain_text("ligne")
                expect(page.locator("#export-du")).not_to_have_value("")  # 30 derniers jours par défaut
                expect(page.locator("#export-au")).not_to_have_value("")
                page.wait_for_timeout(300)
                cdp = ctx.new_cdp_session(page)
                client = page.evaluate("document.documentElement.clientWidth")
                for ident in ("export-du", "export-au"):
                    b = champ_de_date(cdp, ident)
                    texte, annee = b["-webkit-datetime-edit"], b["-webkit-datetime-edit-year-field"]
                    # la zone de texte coupe ce qui dépasse : l'année doit y tenir
                    self.assertLessEqual(annee[1], texte[1] + .5, f"{largeur} px, {ident} : année coupée "
                                                                  f"({annee[1] - texte[1]:.1f} px cachés)")
                    champ = page.locator(f"#{ident}").bounding_box()
                    self.assertGreaterEqual(champ["x"], 0, f"{largeur} px, {ident}")
                    self.assertLessEqual(champ["x"] + champ["width"], client, f"{largeur} px, {ident} sort de l'écran")
                    x = page.locator(f'[data-efface="{ident}"]').bounding_box()
                    self.assertGreaterEqual(min(x["width"], x["height"]), 44, f"{largeur} px, {ident} : « × »")
                    self.assertLessEqual(x["x"] + x["width"], client, f"{largeur} px, {ident} : « × » hors de l'écran")
                    self.assertGreaterEqual(x["x"], texte[1] - .5, f"{largeur} px, {ident} : « × » sur la date")
                self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), client)
                self.assertEqual(erreurs, [])
                ctx.close()
        # le « × » marche toujours (m5)
        ctx, page, erreurs = self.ouvrir_a(375)
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Exporter")).tap()
        self.ecran(page, "export")
        expect(page.locator("#export-apercu")).to_contain_text("ligne")
        for ident in ("export-du", "export-au"):
            self.effacer(page, ident)
        self.assertEqual(erreurs, [])
        ctx.close()


if __name__ == "__main__":
    unittest.main()
