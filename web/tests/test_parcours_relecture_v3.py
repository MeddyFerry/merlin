"""Parcours navigateur : relecture en aveugle du lot web v3 (t_7c6e5b36 : I1, m1, m2, m5, m6, m7, m9) et points
versés par la relecture t_90b9cb28 sur les mêmes écouteurs de « Mes infos » (H1, H2, m1 de t_90b9cb28).

I1 : « × » dans Mes infos puis sortie du champ sans frappe laissait le champ vide (une valeur posée par script ne
     déclenche pas « change ») ; un autre champ modifié ensuite échouait (« Poids : entre 30 et 300. »).
H1 : appui sur « × » sans clic (doigt qui glisse, défilement : pointercancel) : la garde restait posée, les saisies
     suivantes du champ ne s'enregistraient plus.
H2 : poids vidé au clavier puis sortie du champ : une pesée du jour était notée à l'ancien poids.
m1 de t_90b9cb28 : « × » touché directement puis Entrée dans le poids : « Poids : entre 30 et 300. ».
Attendu pour I1, H2 et m1 de t_90b9cb28 : champ vidé puis quitté sans frappe → la valeur enregistrée revient à
l'écran, aucun envoi, aucune erreur.

  cd web && PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_parcours_relecture_v3 -v
"""
import json
import re
import unittest
from datetime import timedelta
from pathlib import Path

from .test_parcours_qa import QA
from .test_parcours_v2 import SANS_NAVIGATEUR, sync_playwright
from .test_parcours_v3 import aujourdhui

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None

STATIC = Path(__file__).resolve().parents[1] / "static"
CERCLE = re.search(r' d="([^"]+)"', (STATIC / "traits" / "cercle.svg").read_text(encoding="utf-8")).group(1)


class Infos(QA):
    """Mes infos : profil 87 kg, 180 cm, 32 ans, 77 kg visés ; une pesée d'hier à 87 kg."""

    def setUp(self):
        super().setUp()
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("DELETE FROM pesee")
        self.hier = aujourdhui() - timedelta(days=1)
        self.db.ajouter_pesee(1, 87.0, self.hier)

    def ouvrir_infos(self):
        ctx, page, erreurs = self.ouvrir()
        ecritures = []
        page.on("request", lambda r: ecritures.append(f"{r.method} {r.url.split('/api/')[-1]} {r.post_data or ''}")
                if r.method != "GET" and "/api/" in r.url and "brouillon" not in r.url else None)
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Mes infos")).tap()
        self.ecran(page, "infos")
        expect(page.locator("#infos-poids")).to_be_editable()
        expect(page.locator("#infos-poids")).to_have_value("87")
        return ctx, page, erreurs, ecritures

    @staticmethod
    def ailleurs(page):
        page.locator("#t-infos").tap()  # toucher ailleurs (ou « OK » au-dessus du clavier de l'iPhone)

    @staticmethod
    def taper(page, sel, texte):
        c = page.locator(sel)
        c.tap()
        c.select_text()
        page.keyboard.type(texte)

    def pesees(self):
        return [(p["jour"], p["poids_kg"]) for p in self.db.pesees(1, None, None)]

    def valeurs(self, page):
        return {k: page.locator(f"#infos-{k}").input_value() for k in ("poids", "taille", "age", "vise")}

    def rien_de_change(self, page, ecritures, erreurs):
        page.wait_for_timeout(500)
        self.assertEqual(ecritures, [])
        self.assertEqual(self.valeurs(page), {"poids": "87", "taille": "180", "age": "32", "vise": "77"})
        self.assertEqual(page.locator('[data-erreur="infos"]').inner_text(), "")
        self.assertEqual(self.pesees(), [(self.hier.isoformat(), 87.0)])
        self.assertEqual(self.db.lire_profil(1)["reglage"]["taille_cm"], 180)
        self.assertEqual(erreurs, [])


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class EffacerDansMesInfos(Infos):
    def test_i1_a_efface_sans_focus_puis_toucher_ailleurs(self):
        ctx, page, erreurs, ecritures = self.ouvrir_infos()
        page.locator('[data-efface="infos-poids"]').tap()  # champ pas encore actif
        expect(page.locator("#infos-poids")).to_have_value("")
        self.ailleurs(page)
        expect(page.locator("#infos-poids")).to_have_value("87")  # la valeur enregistrée revient
        self.rien_de_change(page, ecritures, erreurs)
        ctx.close()

    def test_i1_b_et_c_focus_efface_autre_champ_puis_age_change(self):
        ctx, page, erreurs, ecritures = self.ouvrir_infos()
        page.locator("#infos-taille").tap()
        page.locator('[data-efface="infos-taille"]').tap()
        expect(page.locator("#infos-taille")).to_have_value("")
        page.locator("#infos-age").tap()  # (b) toucher un autre champ
        expect(page.locator("#infos-taille")).to_have_value("180")
        self.rien_de_change(page, ecritures, erreurs)
        page.keyboard.press("ControlOrMeta+a")
        page.keyboard.type("33")  # (c) l'âge changé s'enregistre
        self.ailleurs(page)
        expect(page.locator("#infos-etat")).to_have_text("Enregistré")
        self.assertEqual(page.locator('[data-erreur="infos"]').inner_text(), "")
        self.assertEqual(len(ecritures), 1, ecritures)
        self.assertTrue(ecritures[0].startswith("PUT profil"), ecritures)
        self.assertEqual(json.loads(ecritures[0].split(" ", 2)[2])["taille_cm"], 180)
        r = self.db.lire_profil(1)["reglage"]
        self.assertEqual((r["age"], r["taille_cm"], r["poids_kg"]), (33, 180, 87))
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_m1_t90b9cb28_efface_puis_entree(self):
        """« × » touché directement (champ pas actif) puis Entrée ; focus, « × », Entrée : la valeur revient, sans
        erreur ni envoi."""
        for focus_d_abord in (False, True):
            with self.subTest(focus_d_abord=focus_d_abord):
                self.setUp()
                ctx, page, erreurs, ecritures = self.ouvrir_infos()
                if focus_d_abord:
                    page.locator("#infos-poids").tap()
                page.locator('[data-efface="infos-poids"]').tap()
                expect(page.locator("#infos-poids")).to_have_value("")
                page.locator("#infos-poids").press("Enter")
                expect(page.locator("#infos-poids")).to_have_value("87")
                self.rien_de_change(page, ecritures, erreurs)
                ctx.close()

    def test_garde_efface_puis_nouvelle_valeur_un_seul_envoi(self):
        """Inchangé : « × » puis nouvelle valeur tapée → un seul envoi ; même poids retapé après « × » : une pesée
        du jour (la frappe vaut ressaisie, relecture v2 R2) ; le focus reste dans le champ après « × »."""
        for texte, poids in (("86", 86.0), ("87", 87.0)):
            with self.subTest(texte=texte):
                self.setUp()  # profil à 87 kg, une pesée d'hier
                ctx, page, erreurs, ecritures = self.ouvrir_infos()
                page.locator('[data-efface="infos-poids"]').tap()
                self.assertEqual(page.evaluate("document.activeElement.id"), "infos-poids")
                page.keyboard.type(texte)
                page.locator("#infos-poids").press("Enter")
                expect(page.locator("#pesees li")).to_have_count(2)
                page.wait_for_timeout(500)
                self.assertEqual([e.split(" ", 2)[:2] for e in ecritures], [["POST", "pesees"]])
                self.assertEqual(self.pesees(), [(self.hier.isoformat(), 87.0), (aujourdhui().isoformat(), poids)])
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class AppuiSansClic(Infos):
    """H1 : vrais événements tactiles (CDP) : le doigt se pose sur « × » puis glisse (ou défile) ; pas de clic."""

    def glisse(self, page, dx, dy):
        b = page.locator('[data-efface="infos-poids"]').bounding_box()
        x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        cdp = page.context.new_cdp_session(page)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
        for i in range(1, 7):
            cdp.send("Input.dispatchTouchEvent", {"type": "touchMove",
                                                  "touchPoints": [{"x": x + dx * i / 6, "y": y + dy * i / 6}]})
            page.wait_for_timeout(30)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        cdp.detach()
        page.wait_for_timeout(400)

    def test_h1_la_saisie_suivante_s_enregistre(self):
        for nom, dx, dy in (("doigt glissé hors du bouton", -160, 0), ("défilement commencé sur ×", 0, -220)):
            with self.subTest(nom=nom):
                self.setUp()  # profil à 87 kg, une pesée d'hier
                ctx, page, erreurs, ecritures = self.ouvrir_infos()
                page.evaluate("window.__ev = []; for (const t of ['pointerdown', 'pointercancel', 'click']) "
                              "document.querySelector('[data-efface=\"infos-poids\"]')"
                              ".addEventListener(t, () => window.__ev.push(t));")
                self.glisse(page, dx, dy)
                self.assertEqual(page.evaluate("window.__ev"), ["pointerdown", "pointercancel"])  # pas de clic
                expect(page.locator("#infos-poids")).to_have_value("87")
                self.taper(page, "#infos-poids", "86")
                self.ailleurs(page)
                expect(page.locator("#pesees li")).to_have_count(2)
                page.wait_for_timeout(300)
                self.assertEqual(len(ecritures), 1, ecritures)
                self.assertEqual(self.pesees(), [(self.hier.isoformat(), 87.0), (aujourdhui().isoformat(), 86.0)])
                self.taper(page, "#infos-poids", "85")
                page.locator("#infos-poids").press("Enter")
                expect(page.locator("#infos-etat")).to_have_text("Enregistré")
                page.wait_for_timeout(500)
                self.assertEqual(len(ecritures), 2, ecritures)
                # un autre poids le même jour : une pesée de plus (seul le même poids le même jour ne double pas)
                self.assertEqual(self.pesees(), [(self.hier.isoformat(), 87.0), (aujourdhui().isoformat(), 86.0),
                                                 (aujourdhui().isoformat(), 85.0)])
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class ChampVideAuClavier(Infos):
    """H2 : tout sélectionner, Retour arrière, puis Entrée, Tab ou toucher ailleurs."""

    def test_h2_poids_vide_au_clavier_rien_n_est_note(self):
        for sortie in ("Enter", "Tab", "ailleurs"):
            with self.subTest(sortie=sortie):
                self.setUp()
                ctx, page, erreurs, ecritures = self.ouvrir_infos()
                c = page.locator("#infos-poids")
                c.tap()
                c.select_text()
                page.keyboard.press("Backspace")
                expect(c).to_have_value("")
                if sortie == "ailleurs":
                    self.ailleurs(page)
                else:
                    page.keyboard.press(sortie)
                expect(c).to_have_value("87")
                self.rien_de_change(page, ecritures, erreurs)
                ctx.close()

    def test_h2_garde_taille_videe_au_clavier(self):
        ctx, page, erreurs, ecritures = self.ouvrir_infos()
        c = page.locator("#infos-taille")
        c.tap()
        c.select_text()
        page.keyboard.press("Backspace")
        c.press("Enter")
        expect(c).to_have_value("180")
        self.rien_de_change(page, ecritures, erreurs)
        ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Mineurs(QA):
    def test_m1_exemples_lisibles_sur_les_ecrans_vides(self):
        """Relecture t_7c6e5b36, m1 : exemples en gris de #taille et #age à 3,91:1 sur crème (couleur par défaut du
        navigateur) ; le test des contrastes passe maintenant par les écrans du réglage vides."""
        self.vide_reglage()
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "ouverture").get_by_role("button", name="Commencer").tap()
        self.ecran(page, "poids")
        page.wait_for_timeout(500)
        self.contrastes(page, "poids vide")  # grand texte sur nuit : 3:1
        page.fill("#poids", "87")
        self.ecran(page, "poids").get_by_role("button", name="Suivant").tap()
        self.ecran(page, "taille")
        expect(page.locator("#taille")).to_have_value("")
        page.wait_for_timeout(500)
        self.contrastes(page, "taille vide")
        couleur = page.evaluate("getComputedStyle(document.querySelector('#taille'), '::placeholder').color")
        self.assertNotEqual(couleur, "rgb(117, 117, 117)")  # plus la couleur par défaut de Chromium
        page.fill("#taille", "180")
        page.fill("#age", "32")
        self.ecran(page, "taille").get_by_role("button", name="Suivant").tap()
        self.ecran(page, "activite").get_by_role("button", name=re.compile("Légèrement actif")).tap()
        self.ecran(page, "objectif").get_by_role("button", name="Perdre du poids").tap()
        self.ecran(page, "cible")
        page.wait_for_timeout(500)
        self.contrastes(page, "poids visé vide")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_m6_curseur_du_poids_sans_valeur_annoncee_champ_vide(self):
        self.vide_reglage()
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "ouverture").get_by_role("button", name="Commencer").tap()
        self.ecran(page, "poids")
        curseur = page.locator("#poids-curseur")
        texte = curseur.get_attribute("aria-valuetext")
        self.assertTrue(texte and not re.search(r"\d", texte), texte)  # pas « 80 » : rien n'est saisi
        page.fill("#poids", "87")
        texte = curseur.get_attribute("aria-valuetext")
        self.assertTrue(texte is None or "87" in texte, texte)
        self.effacer(page, "poids")
        texte = curseur.get_attribute("aria-valuetext")
        self.assertTrue(texte and not re.search(r"\d", texte), texte)
        curseur.focus()
        page.keyboard.press("ArrowRight")  # le curseur bougé écrit une valeur : elle est annoncée
        texte = curseur.get_attribute("aria-valuetext")
        self.assertTrue(texte is None or re.search(r"\d", texte), texte)
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_m6_bulles_au_clavier_et_annoncees(self):
        """Relecture t_7c6e5b36, m6 : Entrée, Échap ou Espace font avancer les bulles comme un toucher ; chaque
        bulle est lue dans une zone vivante polie."""
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "jour")
        annonce = page.locator("#annonce")
        self.assertEqual(annonce.get_attribute("aria-live"), "polite")
        for nom, touche in (("plus", "Escape"), ("repas", "Enter"), ("anneau", "Space")):
            b = page.locator(f'.bulle[data-bulle="{nom}"]')
            expect(b).to_be_visible()
            expect(annonce).to_contain_text(b.locator("p").inner_text())
            page.keyboard.press(touche)
            expect(b).to_have_count(0)
        page.wait_for_timeout(600)
        expect(page.locator(".bulle")).to_have_count(0)
        self.assertEqual(page.evaluate("localStorage.getItem('merlin.bulles-vues')"), "3")
        self.ecran(page, "jour")  # Entrée et Espace n'ont rien ouvert d'autre
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_m2_recherche_en_erreur_sans_lignes_fantomes(self):
        ctx, page, erreurs = self.ouvrir()
        page.route("**/api/chercher?**", lambda r: r.fulfill(status=500, content_type="application/json",
                                                             body='{"erreur": "erreur interne"}'))
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout")
        page.locator("#recherche").press_sequentially("sau")
        expect(page.locator('[data-erreur="ajout"]')).to_have_text("erreur interne")
        expect(page.locator("#resultats .fantome")).to_have_count(0)
        expect(page.locator("#etat-recherche")).to_have_text("")
        # la console note la réponse 500 (ressource en échec) : seule erreur attendue
        self.assertEqual([e for e in erreurs if "500" not in e], [])
        ctx.close()

    def test_m9_quantite_videe_compteur_a_tiret(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout")
        page.fill("#recherche", "skyr")
        page.locator('#resultats [data-cle="ciqual:19024"]').tap()
        self.ecran(page, "portion")
        expect(page.locator("#portion-kcal")).to_have_text("61")
        self.effacer(page, "quantite")
        expect(page.locator("#portion-kcal")).to_have_text("—")
        expect(page.locator("#portion-prot")).to_have_text("—")
        page.keyboard.type("50")
        expect(page.locator("#portion-kcal")).to_have_text("31")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_m5_effacer_les_dates_de_l_export(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Exporter")).tap()
        self.ecran(page, "export")
        expect(page.locator("#export-apercu")).to_contain_text("ligne")
        expect(page.locator("#export-du")).not_to_have_value("")  # 30 derniers jours par défaut
        for ident in ("export-du", "export-au"):
            self.effacer(page, ident)
        # dates vidées : plus de période choisie, l'aperçu suit (tout le journal)
        expect(page.locator('[data-periode][aria-pressed="true"]')).to_have_count(0)
        page.wait_for_timeout(500)
        expect(page.locator("#export-apercu")).to_contain_text("ligne")
        page.get_by_role("button", name="7 j", exact=True).tap()
        expect(page.locator('[data-efface="export-du"]')).to_be_visible()  # dates reposées : « × » revient
        self.assertEqual(erreurs, [])
        ctx.close()


# Le cercle dessiné autour d'un chiffre ne doit couper aucun chiffre : on échantillonne le trait de
# traits/cercle.svg étiré sur la boîte du pseudo-élément ::after, et on mesure l'encre de chaque texte (canvas,
# même police) ; le trait doit passer à distance de l'encre, et l'encre être dedans.
CERCLE_JS = r"""([sel, d]) => {
  const e = document.querySelector(sel);
  const r = e.getBoundingClientRect();
  const a = getComputedStyle(e, '::after');
  const bx = r.left + parseFloat(a.left), by = r.top + parseFloat(a.top);
  const bw = parseFloat(a.width), bh = parseFloat(a.height);
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  p.setAttribute('d', d);
  svg.append(p);
  document.body.append(svg);
  const L = p.getTotalLength(), trait = [];
  for (let i = 0; i <= 600; i++) { const q = p.getPointAtLength(L * i / 600); trait.push([bx + q.x / 200 * bw, by + q.y / 120 * bh]); }
  svg.remove();
  const demi = Math.max(3 * bw / 200, 3 * bh / 120) / 2;
  const cx = document.createElement('canvas').getContext('2d');
  const encres = [];  // une boîte d'encre par caractère (un rectangle pour tout le nombre déborderait aux coins)
  const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
  const noeuds = [];
  for (let n = w.nextNode(); n; n = w.nextNode()) noeuds.push(n);
  for (const n of noeuds) {
    if (!n.textContent.trim()) continue;
    const s = getComputedStyle(n.parentElement);
    cx.font = `${s.fontStyle} ${s.fontWeight} ${s.fontSize} ${s.fontFamily}`;
    const sonde = document.createElement('span');
    sonde.style.display = 'inline-block'; sonde.style.width = '0'; sonde.style.height = '0';
    n.after(sonde);
    const base = sonde.getBoundingClientRect().bottom;  // ligne de base du texte
    sonde.remove();
    for (let i = 0; i < n.textContent.length; i++) {
      const c = n.textContent[i];
      if (!c.trim()) continue;
      const m = cx.measureText(s.textTransform === 'uppercase' ? c.toUpperCase() : c);
      const rg = document.createRange(); rg.setStart(n, i); rg.setEnd(n, i + 1);
      const x = rg.getBoundingClientRect().left;
      encres.push({ t: c, x0: x - m.actualBoundingBoxLeft, x1: x + m.actualBoundingBoxRight,
                    y0: base - m.actualBoundingBoxAscent, y1: base + m.actualBoundingBoxDescent });
    }
  }
  const dedans = (x, y) => { let o = false; for (let i = 0, j = trait.length - 1; i < trait.length; j = i++) {
    const [xi, yi] = trait[i], [xj, yj] = trait[j];
    if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) o = !o; } return o; };
  const ecart = (b, [x, y]) => Math.hypot(Math.max(b.x0 - x, 0, x - b.x1), Math.max(b.y0 - y, 0, y - b.y1));
  // les autres textes de l'écran (lignes entières, interligne compris) : le trait ne passe sur aucun
  const voisins = [];
  const tous = document.createTreeWalker(document.querySelector('.screen.on'), NodeFilter.SHOW_TEXT);
  for (let n = tous.nextNode(); n; n = tous.nextNode()) {
    if (!n.textContent.trim() || e.contains(n) || n.parentElement.closest('[hidden], svg')) continue;
    const rg = document.createRange(); rg.selectNodeContents(n);
    for (const l of rg.getClientRects()) {
      const b = { x0: l.left, x1: l.right, y0: l.top, y1: l.bottom };
      if (Math.min(...trait.map((q) => ecart(b, q))) < demi) voisins.push(n.textContent.trim().slice(0, 40));
    }
  }
  return { voisins, encres: encres.map((b) => ({ t: b.t, marge: Math.min(...trait.map((q) => ecart(b, q))) - demi,
    dedans: [[b.x0, b.y0], [b.x1, b.y0], [b.x0, b.y1], [b.x1, b.y1]].every(([x, y]) => dedans(x, y)) })) };
}"""


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class CercleDessine(QA):
    """Relecture t_7c6e5b36, m7 : le cercle dessiné passait sur les chiffres (« 1 812 » de la cible, « 335 KCAL »
    de la semaine)."""

    def verifie(self, page, sel, etat):
        page.evaluate("document.fonts.ready.then(() => true)")
        res = page.evaluate(CERCLE_JS, [sel, CERCLE])
        self.assertTrue(res["encres"], etat)
        for b in res["encres"]:
            self.assertTrue(b["dedans"], f"{etat} : « {b['t']} » déborde du cercle")
            self.assertGreaterEqual(b["marge"], 2, f"{etat} : le trait passe à {b['marge']:.1f} px de « {b['t']} »")
        self.assertEqual(res["voisins"], [], f"{etat} : le trait passe sur un texte voisin")

    def test_m7_cible_du_jour(self):
        self.vide_reglage()
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "ouverture").get_by_role("button", name="Commencer").tap()
        page.fill("#poids", "87")
        self.ecran(page, "poids").get_by_role("button", name="Suivant").tap()
        page.fill("#taille", "180")
        page.fill("#age", "32")
        self.ecran(page, "taille").get_by_role("button", name="Suivant").tap()
        self.ecran(page, "activite").get_by_role("button", name=re.compile("Légèrement actif")).tap()
        self.ecran(page, "objectif").get_by_role("button", name="Perdre du poids").tap()
        page.fill("#vise", "77")
        self.ecran(page, "cible").get_by_role("button", name="Que Merlin calcule").tap()
        s = self.ecran(page, "calcul")
        s.locator("#t-calcul").tap()  # passe la révélation : chiffre et cercle à leur place
        expect(s).to_have_class(re.compile(r"\bfini\b"))
        expect(page.locator("#calcul-kcal")).to_have_text(re.compile(r"^\d[\d\u202f\u00a0 ]+$"))
        self.verifie(page, "#t-calcul", "cible du jour")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_m7_semaine(self):
        for grammes in (100, 550, 900):  # 61, 335 et 1 845 kcal : deux, trois et quatre chiffres
            with self.subTest(grammes=grammes):
                with self.db.reserve.connexion() as cx, cx:
                    cx.execute("DELETE FROM journal")
                self.mange("ciqual:19024" if grammes < 900 else "ciqual:26037", grammes)
                ctx, page, erreurs = self.ouvrir()
                page.goto(self.base + "/")
                self.ecran(page, "jour").get_by_role("button", name="Semaine").tap()
                self.ecran(page, "semaine")
                expect(page.locator("#moyenne")).not_to_have_text("—")
                page.wait_for_timeout(400)
                self.verifie(page, "#moyenne", f"semaine, {page.locator('#moyenne').inner_text()}")
                self.assertEqual(erreurs, [])
                ctx.close()


if __name__ == "__main__":
    unittest.main()
