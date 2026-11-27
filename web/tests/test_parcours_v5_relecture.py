"""Relecture en aveugle du lot web v5 (carte t_465fa83e), points vus dans l'appli, aux formats de l'iPhone de Meddy
(430 × 932) et du plus petit iPhone visé (375 × 812). Un test rouge d'abord pour chaque point.

- I1 : un balayage commencé pendant que les données du jour (de la semaine, du mois) arrivaient était perdu, et le
  contenu restait décalé : le rendu remplaçait l'élément sous le doigt, qui, sorti de la page, ne faisait plus
  remonter la suite du toucher jusqu'à la zone balayée. Attendu : un geste commencé va au bout quel que soit le
  rendu, et le contenu revient à sa place.
- I2 : double toucher sur la confirmation du jeton Apple Santé : le second toucher tombait sur le bouton venu à sa
  place (« Révoquer le jeton » cachait le nouveau jeton, montré une seule fois ; « Créer un jeton » en recréait un
  après « Révoquer »). Attendu : un geste = une action ; rien d'actif sous le doigt juste après.
- I3 : tête du jour à 375 × 812 : « Aujourd'hui » recouvrait le chevron de la date (le toucher ramenait à
  aujourd'hui au lieu d'ouvrir le calendrier) et la date passait sur deux lignes. Attendu : une ligne, chevron
  visible et touchable, aucun recouvrement, avec et sans « ‹ Retour », pour la plus longue date de l'année.
- I4 : cibles des macros : une valeur tapée juste après le choix du mode (avant le retour de son écriture) était lue
  dans l'ancien mode et refusée. Attendu : le mode affiché est celui que la saisie utilise.
- m1 : « Oui » de « Tu as bien mangé ça ? » en panne : le bouton restait coupé, le message hors de vue.
- m2 : lecture d'un jour en panne : la date changeait, le contenu restait celui du jour d'avant, sans état d'erreur
  visible.
- m3 : carte « Tu as bien mangé ça ? » : le résumé était coupé et les calories masquées.
- m6 : le bandeau « Oui … [Annuler] » restait affiché sur un autre jour, et « Annuler » défaisait la confirmation
  d'aujourd'hui.

  cd web && PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_parcours_v5_relecture -v
"""
import json
import re
import time
import unittest
import urllib.error
import urllib.request
from datetime import date, timedelta

from . import test_parcours_v5 as v5  # module : ses classes de test ne doivent pas être rejouées ici
from .test_parcours_v2 import SANS_NAVIGATEUR, attendre, sync_playwright
from .test_parcours_v3 import aujourdhui

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None

FORMATS = v5.FORMATS
SAUMON, RIZ, SKYR = v5.SAUMON, v5.RIZ, v5.SKYR
iso, lundi_de = v5.iso, v5.lundi_de

# l'élément sous le doigt est noté (window.__touche) : le test vérifie ensuite que le rendu l'a bien remplacé
SOUS_LE_DOIGT = """([x, y]) => { const e = document.elementFromPoint(x, y); window.__touche = e;
  return e ? { id: e.id, classe: (e.className && e.className.baseVal !== undefined ? e.className.baseVal : e.className) || '',
               balise: e.tagName } : null; }"""
# ce qu'un toucher ferait à ce point : un bouton actif (ni coupé, ni dans une partie inerte) agirait
ACTIF_AU_POINT = """([x, y]) => { const e = document.elementFromPoint(x, y); if (!e) return null;
  const b = e.closest('button, a[href], input, [role="button"]');
  return { id: (b || e).id || (b || e).tagName, actif: !!b && !b.disabled && !b.closest('[inert]') && !b.closest('[hidden]') }; }"""
# tête du jour : date (une ligne ?), chevron (visible, sous le doigt ?), recouvrements avec « Aujourd'hui » et « ‹ »
TETE = """() => { const s = document.querySelector('.screen[data-id="jour"]');
  const t = document.querySelector('#t-jour-texte'), b = document.querySelector('#ouvre-calendrier'), p = b.querySelector('.date-picto');
  const a = document.querySelector('#vers-aujourdhui'), r = s.querySelector(':scope > .retour');
  const R = (e) => { const x = e.getBoundingClientRect(); return { l: x.left, r: x.right, t: x.top, b: x.bottom, w: x.width, h: x.height }; };
  const visible = (e) => !!e && !e.hidden && e.getBoundingClientRect().width > 0;
  const croise = (x, y) => Math.max(0, Math.min(x.r, y.r) - Math.max(x.l, y.l)) * (Math.min(x.b, y.b) - Math.max(x.t, y.t) > 0 ? 1 : 0);
  const tb = R(t), bb = R(b), pb = R(p), lh = parseFloat(getComputedStyle(t).lineHeight) || 17.5;
  const sous = [[pb.l + 1, (pb.t + pb.b) / 2], [(pb.l + pb.r) / 2, (pb.t + pb.b) / 2], [pb.r - 1, (pb.t + pb.b) / 2]].map(([x, y]) => {
    const e = document.elementFromPoint(x, y); return !!e && b.contains(e); });
  const out = { texte: t.textContent, nom: b.getAttribute('aria-label') || b.textContent, lignes: Math.round(tb.h / lh), hauteur: tb.h, ligne: lh,
    chevron_dans_la_fenetre: pb.l >= 0 && pb.r <= innerWidth && pb.t >= 0 && pb.w > 0, chevron_sous_le_doigt: sous.every(Boolean),
    texte_deborde: t.scrollWidth > t.clientWidth + 0.5 || b.scrollWidth > b.clientWidth + 0.5,
    aujourdhui: visible(a), retour: visible(r) };
  out.sur_aujourdhui = visible(a) ? croise(bb, R(a)) : 0;
  out.sur_retour = visible(r) ? croise(bb, R(r)) : 0;
  return out; }"""
# largeur de la forme longue de chaque date de l'année (police du titre) : la plus large d'abord
PLUS_LARGES = """([du, au]) => { const t = document.querySelector('#t-jour-texte'), c = document.createElement('canvas').getContext('2d');
  const st = getComputedStyle(t); c.font = `${st.fontStyle} ${st.fontWeight} ${st.fontSize} ${st.fontFamily}`;
  const out = []; for (let d = new Date(du + 'T12:00:00'); d <= new Date(au + 'T12:00:00'); d.setDate(d.getDate() + 1)) {
    const s = d.toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long' });
    const y = d.getFullYear(), m = String(d.getMonth() + 1).padStart(2, '0'), j = String(d.getDate()).padStart(2, '0');
    out.push([c.measureText(s.charAt(0).toUpperCase() + s.slice(1)).width, `${y}-${m}-${j}`, s]); }
  return out.sort((a, b) => b[0] - a[0]).slice(0, 3); }"""
# message d'erreur de l'écran : affiché, dans la fenêtre, au-dessus du bas collé (ce qui est sous son centre, c'est lui)
MESSAGE_EN_VUE = """(sel) => { const e = document.querySelector(sel); if (!e || !e.textContent.trim()) return null;
  const r = e.getBoundingClientRect(), x = r.left + Math.min(r.width / 2, 40), y = r.top + r.height / 2;
  const sous = document.elementFromPoint(x, y);
  return { texte: e.textContent.trim(), haut: r.top, bas: r.bottom, fenetre: innerHeight, en_vue: r.top >= 0 && r.bottom <= innerHeight && !!sous && e.contains(sous) }; }"""


def touche(cdp, type_, x=None, y=None):
    if type_ == "touchEnd":
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    else:
        cdp.send("Input.dispatchTouchEvent", {"type": type_, "touchPoints": [{"x": x, "y": y}]})


class Relecture5(v5.V5):
    def glisse_xy(self, page, x0, x1, y, pendant=None, pas=8):
        """Balayage horizontal du doigt de (x0, y) à (x1, y), événements tactiles réels (CDP), 16 ms entre deux
        points. ``pendant`` est appelé après le début du geste (le toucher et deux points), doigt posé : les données
        arrivent et le rendu remplace ce qui est sous le doigt ; puis la suite et la fin du même geste."""
        cdp = page.context.new_cdp_session(page)
        for i in range(pas + 1):
            if pendant and i == 3:
                pendant()
            x = x0 + (x1 - x0) * i / pas
            touche(cdp, "touchStart" if i == 0 else "touchMove", x, y + i * 0.4)
            page.wait_for_timeout(16)
        touche(cdp, "touchEnd")
        cdp.detach()

    def retient_la_premiere(self, page, motif, filtre=lambda r: True):
        """Retient la première requête qui passe le filtre (sa réponse n'arrive qu'au ``continue_()``) ; les autres
        passent. Rend la liste des requêtes retenues."""
        retenues = []

        def retient(route):
            if not retenues and filtre(route.request):
                retenues.append(route)
            else:
                route.continue_()
        page.route(motif, retient)
        return retenues

    @staticmethod
    def attend_py(page, cond, delai_s=10.0, quoi=""):
        fin = time.monotonic() + delai_s
        while time.monotonic() < fin:
            if cond():
                return
            page.wait_for_timeout(30)
        raise AssertionError(f"toujours faux après {delai_s} s : {quoi}")

    def point_dans(self, page, sel, cote):
        """Point de départ d'un balayage sur le premier enfant visible de ``sel`` : côté droit (cote −1, le doigt va
        vers la gauche) ou gauche (cote +1), à mi-hauteur de cet enfant, loin du bord gauche (geste du retour)."""
        b = page.evaluate("""(sel) => { const z = document.querySelector(sel);
          const e = [...z.querySelectorAll('*')].find((x) => { const r = x.getBoundingClientRect(); return r.width > 30 && r.height > 20 && r.top >= 0 && r.bottom <= innerHeight - 140; }) || z;
          const r = e.getBoundingClientRect(); return { y: r.top + Math.min(r.height / 2, 30), l: Math.max(r.left, 0), r: Math.min(r.right, innerWidth) }; }""", sel)
        w = page.viewport_size["width"]
        x0, x1 = (w * 0.75, w * 0.25) if cote < 0 else (w * 0.3, w * 0.8)
        return x0, x1, b["y"]

    def envoie_sante(self, jeton):
        req = urllib.request.Request(self.base + "/api/sante", data=json.dumps({"date": iso(aujourdhui()), "pas": 4321}).encode(),
                                     method="POST", headers={"Content-Type": "application/json", "Authorization": f"Bearer {jeton}"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class BalayageSousLeDoigt(Relecture5):
    """I1 : un geste commencé va au bout quel que soit le rendu ; le contenu revient toujours à sa place."""

    def test_1_jour_deux_balayages_pendant_la_lecture(self):
        for fmt in FORMATS:
            for zone in ("#hub", "#repas-liste"):
                with self.subTest(format=fmt, zone=zone):
                    self.remise()
                    auj = aujourdhui()
                    d = auj - timedelta(days=3)
                    for n in range(4):
                        self.note5(d + timedelta(days=n), "matin", (SKYR, 100 + 10 * n))
                    ctx, page, erreurs = self.ouvrir_v4(fmt)
                    page.goto(self.base + "/")
                    self.jour_affiche(page, auj)
                    for n in (1, 2, 3):
                        page.locator("#jour-precedent").tap()
                        self.jour_affiche(page, auj - timedelta(days=n))
                    page.wait_for_timeout(700)  # mise en place : le glissement du contenu est fini
                    lendemain, surlendemain = d + timedelta(days=1), d + timedelta(days=2)
                    retenues = self.retient_la_premiere(page, "**/api/jour?*", lambda r: f"date={iso(lendemain)}" in r.url)
                    # premier balayage : vers le lendemain ; la date suit le doigt, les données sont retenues
                    x0, x1, y = self.point_dans(page, zone, -1)
                    self.glisse_xy(page, x0, x1, y)
                    self.attend_py(page, lambda: retenues, quoi="lecture du lendemain")
                    expect(page.locator("#t-jour-texte")).to_have_text(re.compile(str(lendemain.day)))

                    # second balayage, commencé sur le contenu encore affiché ; les données arrivent sous le doigt
                    def arrivent():
                        retenues[0].continue_()
                        self.jour_affiche(page, lendemain)
                        self.assertTrue(page.evaluate("!!window.__touche && !window.__touche.isConnected"),
                                        "le rendu n'a pas remplacé l'élément touché : le test ne prouve rien")
                    x0, x1, y = self.point_dans(page, zone, -1)
                    dessous = page.evaluate(SOUS_LE_DOIGT, [x0, y])
                    self.assertTrue(page.evaluate(f"!!window.__touche && !!window.__touche.closest('{zone}')"), f"{zone} pas sous le doigt : {dessous}")
                    self.glisse_xy(page, x0, x1, y, pendant=arrivent)
                    self.jour_affiche(page, surlendemain, 5.0)
                    attendre(page, "document.querySelector('#jour-contenu').style.transform === ''", 2.0)
                    page.unroute("**/api/jour?*")
                    self.assertEqual(erreurs, [])
                    ctx.close()

    def test_2_semaine_deux_balayages_pendant_la_lecture(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                lundi = lundi_de(auj)
                for n in (1, 2):
                    self.note5(lundi - timedelta(days=7 * n), "midi", (SKYR, 100 * n))
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                self.onglet(page, "Semaine")
                self.ecran(page, "semaine")
                page.locator(f'[data-jour-carte="{iso(lundi)}"]').wait_for()
                page.wait_for_timeout(700)
                avant, avant2 = lundi - timedelta(days=7), lundi - timedelta(days=14)
                retenues = self.retient_la_premiere(page, "**/api/semaine?*", lambda r: f"lundi={iso(avant)}" in r.url)
                x0, x1, y = self.point_dans(page, "#semaine-liste", +1)
                self.glisse_xy(page, x0, x1, y)  # vers la droite : la semaine d'avant
                self.attend_py(page, lambda: retenues, quoi="lecture de la semaine d'avant")

                def arrivent():
                    retenues[0].continue_()
                    page.locator(f'[data-jour-carte="{iso(avant)}"]').wait_for()
                    self.assertTrue(page.evaluate("!!window.__touche && !window.__touche.isConnected"),
                                    "le rendu n'a pas remplacé l'élément touché : le test ne prouve rien")
                x0, x1, y = self.point_dans(page, "#semaine-liste", +1)
                page.evaluate(SOUS_LE_DOIGT, [x0, y])
                self.assertTrue(page.evaluate("!!window.__touche && !!window.__touche.closest('#semaine-liste')"))
                self.glisse_xy(page, x0, x1, y, pendant=arrivent)
                page.locator(f'[data-jour-carte="{iso(avant2)}"]').wait_for(timeout=5000)
                attendre(page, "document.querySelector('#semaine-contenu').style.transform === ''", 2.0)
                page.unroute("**/api/semaine?*")
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_3_calendrier_deux_balayages_pendant_la_lecture(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                m1 = (auj.replace(day=1) - timedelta(days=1)).replace(day=1)
                m2 = (m1 - timedelta(days=1)).replace(day=1)
                self.note5(m1 + timedelta(days=3), "midi", (SKYR, 100))
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                page.locator("#ouvre-calendrier").tap()
                self.ecran(page, "calendrier")
                attendre(page, "!document.querySelector('#calendrier').classList.contains('charge')")
                page.wait_for_timeout(700)
                retenues = self.retient_la_premiere(page, "**/api/journal?*", lambda r: f"du={iso(m1)}" in r.url)
                x0, x1, y = self.point_dans(page, "#calendrier", +1)
                self.glisse_xy(page, x0, x1, y)  # vers la droite : le mois d'avant
                self.attend_py(page, lambda: retenues, quoi="lecture du mois d'avant")
                page.locator(f'[data-jour-calendrier="{iso(m1)}"]').wait_for()

                def arrivent():
                    retenues[0].continue_()
                    attendre(page, f"document.querySelector('[data-jour-calendrier=\"{iso(m1 + timedelta(days=3))}\"]').dataset.point === 'rempli'")
                    self.assertTrue(page.evaluate("!!window.__touche && !window.__touche.isConnected"),
                                    "le rendu n'a pas remplacé l'élément touché : le test ne prouve rien")
                x0, x1, y = self.point_dans(page, "#calendrier", +1)
                page.evaluate(SOUS_LE_DOIGT, [x0, y])
                self.assertTrue(page.evaluate("!!window.__touche && !!window.__touche.closest('#calendrier')"))
                self.glisse_xy(page, x0, x1, y, pendant=arrivent)
                page.locator(f'[data-jour-calendrier="{iso(m2)}"]').wait_for(timeout=5000)
                attendre(page, "document.querySelector('#calendrier').style.transform === ''", 2.0)
                page.unroute("**/api/journal?*")
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class JetonUnGesteUneAction(Relecture5):
    """I2 : deux touchers rapprochés au même point (50, 150, 300 ms) : une seule action, rien d'actif sous le doigt
    juste après, le nouveau jeton reste affiché."""
    ECARTS = (50, 150, 300)

    def sante(self, fmt):
        ctx, page, erreurs = self.ouvrir_v4(fmt)
        page.goto(self.base + "/")
        self.ecran(page, "jour")
        self.onglet(page, "Moi")
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Apple Santé")).tap()
        self.ecran(page, "sante")
        page.wait_for_timeout(500)
        return ctx, page, erreurs

    def double_toucher(self, page, sel, ecart_ms):
        b = page.locator(sel).bounding_box()
        x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        page.touchscreen.tap(x, y)
        page.wait_for_timeout(ecart_ms)
        dessous = page.evaluate(ACTIF_AU_POINT, [x, y])
        page.touchscreen.tap(x, y)
        page.wait_for_timeout(1000)
        return dessous

    def test_1_remplacer_touche_deux_fois(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ancien = self.db.creer_jeton_sante(1)
                ctx, page, erreurs = self.sante(fmt)
                for ecart in self.ECARTS:
                    page.locator("#sante-remplacer").tap()
                    expect(page.locator("#sante-confirmation")).to_be_visible()
                    page.wait_for_timeout(400)
                    dessous = self.double_toucher(page, "#sante-confirmer", ecart)
                    self.assertFalse(dessous and dessous["actif"], f"{fmt}, {ecart} ms : {dessous} actif sous le doigt")
                    expect(page.locator("#sante-confirmation")).to_be_hidden()
                    expect(page.locator("#sante-jeton-bloc")).to_be_visible()  # le nouveau jeton reste affiché
                    nouveau = page.locator("#sante-jeton").inner_text().strip()
                    self.assertTrue(nouveau and nouveau != ancien)
                    self.assertEqual((self.envoie_sante(ancien), self.envoie_sante(nouveau)), (401, 200), f"{fmt}, {ecart} ms")
                    ancien = nouveau
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_revoquer_touche_deux_fois(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                self.db.creer_jeton_sante(1)
                ctx, page, erreurs = self.sante(fmt)
                for ecart in self.ECARTS:
                    if page.locator("#sante-creer").is_visible():
                        page.locator("#sante-creer").tap()
                        expect(page.locator("#sante-jeton-bloc")).to_be_visible()
                        page.wait_for_timeout(1000)
                    self.assertIsNotNone(self.db.etat_sante(1)["jeton"])
                    page.locator("#sante-revoquer").tap()
                    expect(page.locator("#sante-confirmation")).to_be_visible()
                    page.wait_for_timeout(400)
                    dessous = self.double_toucher(page, "#sante-confirmer", ecart)
                    self.assertFalse(dessous and dessous["actif"], f"{fmt}, {ecart} ms : {dessous} actif sous le doigt")
                    self.assertIsNone(self.db.etat_sante(1)["jeton"], f"{fmt}, {ecart} ms : un jeton est de nouveau actif")
                    expect(page.locator("#sante-creer")).to_be_visible()
                    expect(page.locator("#sante-jeton-bloc")).to_be_hidden()
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_3_creer_touche_deux_fois(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.sante(fmt)
                for ecart in self.ECARTS:
                    if not page.locator("#sante-creer").is_visible():
                        page.locator("#sante-revoquer").tap()
                        page.locator("#sante-confirmer").tap()
                        expect(page.locator("#sante-creer")).to_be_visible()
                        page.wait_for_timeout(1000)
                    dessous = self.double_toucher(page, "#sante-creer", ecart)
                    self.assertFalse(dessous and dessous["actif"], f"{fmt}, {ecart} ms : {dessous} actif sous le doigt")
                    expect(page.locator("#sante-confirmation")).to_be_hidden()  # pas de question « Remplacer ? »
                    expect(page.locator("#sante-jeton-bloc")).to_be_visible()
                    jeton = page.locator("#sante-jeton").inner_text().strip()
                    self.assertEqual(self.envoie_sante(jeton), 200)
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class TeteDuJour(Relecture5):
    """I3 : la date sur une ligne, le chevron visible et touchable, rien ne le recouvre ; avec et sans « ‹ Retour »,
    avec et sans « Aujourd'hui », pour la plus longue date de l'année (forme longue mesurée dans la police du titre)."""
    FORMATS_TETE = ((430, 932), (390, 844), (375, 812))

    def verifie_tete(self, page, quoi, d):
        page.wait_for_timeout(450)
        m = page.evaluate(TETE)
        self.assertEqual(m["lignes"], 1, f"{quoi} : date sur {m['lignes']} lignes ({m})")
        self.assertFalse(m["texte_deborde"], f"{quoi} : date coupée ({m})")
        self.assertTrue(m["chevron_dans_la_fenetre"], f"{quoi} : chevron hors de l'écran ({m})")
        self.assertTrue(m["chevron_sous_le_doigt"], f"{quoi} : chevron couvert ({m})")
        self.assertEqual(m["sur_aujourdhui"], 0, f"{quoi} : « Aujourd'hui » recouvre la date ({m})")
        self.assertEqual(m["sur_retour"], 0, f"{quoi} : « ‹ Retour » recouvre la date ({m})")
        # la date entière reste dite (VoiceOver), même si l'écran en montre une forme courte
        long = page.evaluate(f"new Date('{iso(d)}T12:00:00').toLocaleDateString('fr-FR', {{ weekday: 'long', day: 'numeric', month: 'long' }})")
        self.assertEqual(re.sub(r"\s", "", m["nom"]).lower(), re.sub(r"\s", "", long).lower(), quoi)
        return m

    def touche_chevron(self, page, quoi):
        b = page.locator("#ouvre-calendrier .date-picto").bounding_box()
        page.touchscreen.tap(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
        self.ecran(page, "calendrier")
        self.toucher_retour(page, "calendrier")
        self.ecran(page, "jour")

    def va_au_jour(self, page, cible):
        """Par le calendrier (le jour choisi remplace celui affiché ; le « ‹ Retour » d'avant reste)."""
        page.locator("#ouvre-calendrier").tap()
        self.ecran(page, "calendrier")
        # le calendrier s'ouvre sur le mois du jour affiché : on part du mois montré
        mois = date.fromisoformat(page.locator("[data-jour-calendrier]").first.get_attribute("data-jour-calendrier"))
        ecart = (mois.year - cible.year) * 12 + mois.month - cible.month
        for _ in range(abs(ecart)):
            page.locator("#calendrier-precedent" if ecart > 0 else "#calendrier-suivant").tap()
        page.locator(f'[data-jour-calendrier="{iso(cible)}"]').tap()
        self.jour_affiche(page, cible)

    def test_1_une_ligne_sans_recouvrement(self):
        auj = aujourdhui()
        for fmt in self.FORMATS_TETE:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                larges = page.evaluate(PLUS_LARGES, [iso(date(auj.year, 1, 1)), iso(auj + timedelta(days=13))])
                long_ = date.fromisoformat(larges[0][1])
                # aujourd'hui, sans « ‹ Retour » ni « Aujourd'hui »
                self.verifie_tete(page, f"{fmt} aujourd'hui", auj)
                # un autre jour : « Aujourd'hui » ; la plus longue date de l'année, puis avant-hier
                for d in (long_, auj - timedelta(days=2)):
                    self.va_au_jour(page, d)
                    m = self.verifie_tete(page, f"{fmt} {d}, sans « ‹ Retour »", d)
                    self.assertTrue(m["aujourdhui"] and not m["retour"], m)
                self.touche_chevron(page, f"{fmt} sans « ‹ Retour »")
                # avec « ‹ Retour » : le jour ouvert depuis la Semaine (aujourd'hui, puis la plus longue date)
                page.locator("#vers-aujourdhui").tap()
                self.jour_affiche(page, auj)
                self.onglet(page, "Semaine")
                self.ecran(page, "semaine")
                page.locator(f'[data-jour="{iso(auj)}"]').tap()
                self.jour_affiche(page, auj)
                m = self.verifie_tete(page, f"{fmt} aujourd'hui, avec « ‹ Retour »", auj)
                self.assertTrue(m["retour"] and not m["aujourdhui"], m)
                for d in (long_, auj - timedelta(days=2)):
                    self.va_au_jour(page, d)
                    m = self.verifie_tete(page, f"{fmt} {d}, avec « ‹ Retour »", d)
                    self.assertTrue(m["retour"] and m["aujourdhui"], m)
                self.touche_chevron(page, f"{fmt} avec « ‹ Retour »")
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class CiblesTapeesTot(Relecture5):
    """I4 : « En % », 30, Entrée avant le retour de l'écriture du mode : 30 % est pris, sans message d'erreur."""

    def test_1_valeur_tapee_avant_le_retour_du_mode(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour")
                self.onglet(page, "Moi")
                self.ecran(page, "moi").get_by_role("button", name=re.compile("Objectif")).tap()
                self.ecran(page, "calculdetail")
                expect(page.locator("#macro-lipides-g")).to_have_text(re.compile(r"77\s*g"))
                retenues = self.retient_la_premiere(page, "**/api/macros", lambda r: r.method == "PUT")
                page.locator('[data-macro-mode="lipides:pct"]').tap()
                self.attend_py(page, lambda: retenues, quoi="écriture du mode")
                expect(page.locator('[data-macro-mode="lipides:pct"]')).to_have_attribute("aria-pressed", "true")
                page.fill("#macro-lipides", "30")
                page.locator("#macro-lipides").press("Enter")
                page.wait_for_timeout(300)
                self.assertEqual(page.locator('[data-erreur="calculdetail"]').inner_text().strip(), "",
                                 f"{fmt} : 30 % lu dans l'ancien mode")
                retenues[0].continue_()
                page.unroute("**/api/macros")
                expect(page.locator("#macro-lipides-g")).to_have_text(re.compile(r"60\s*g"))
                self.attend_py(page, lambda: self.db.lire_profil(1)["macros"]["lipides"] == {"mode": "pct", "valeur": 30},
                               quoi="30 % enregistrés")
                page.wait_for_timeout(500)  # plus rien en route : ni l'ancien mode ni l'ancienne valeur ne reviennent
                self.assertEqual(self.db.lire_profil(1)["macros"]["lipides"], {"mode": "pct", "valeur": 30})
                expect(page.locator('[data-macro-mode="lipides:pct"]')).to_have_attribute("aria-pressed", "true")
                expect(page.locator("#macro-lipides")).to_have_value("30")
                expect(page.locator("#macro-lipides-g")).to_have_text(re.compile(r"60\s*g"))
                self.assertEqual(page.locator('[data-erreur="calculdetail"]').inner_text().strip(), "")
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_enregistre_seulement_quand_la_derniere_ecriture_est_revenue(self):
        """I4, suite (seconde passe entière de t_62705c22) : l'écran montre la valeur tapée avant son écriture ; il dit
        « Enregistrement… » tant qu'une écriture est en route, et « Enregistré » quand la dernière est revenue : la
        base a alors la valeur affichée."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour")
                self.onglet(page, "Moi")
                self.ecran(page, "moi").get_by_role("button", name=re.compile("Objectif")).tap()
                self.ecran(page, "calculdetail")
                expect(page.locator("#macro-lipides-g")).to_have_text(re.compile(r"77\s*g"))
                retenues = []

                def retient(route):
                    if route.request.method == "PUT":
                        retenues.append(route)
                    else:
                        route.continue_()
                page.route("**/api/macros", retient)
                etat = page.locator("#macros-etat")
                page.locator('[data-macro-mode="lipides:pct"]').tap()
                self.attend_py(page, lambda: len(retenues) == 1, quoi="écriture du mode")
                expect(etat).to_contain_text("Enregistrement")
                page.fill("#macro-lipides", "30")
                page.locator("#macro-lipides").press("Enter")
                expect(page.locator("#macro-lipides-g")).to_have_text(re.compile(r"60\s*g"))  # tout de suite
                expect(etat).to_contain_text("Enregistrement")
                retenues[0].continue_()  # le mode revient ; la valeur est encore en route
                self.attend_py(page, lambda: self.db.lire_profil(1)["macros"]["lipides"]["mode"] == "pct", quoi="mode écrit")
                self.attend_py(page, lambda: len(retenues) >= 2 or page.locator("#macros-etat").inner_text().startswith("Enregistré"),
                               quoi="seconde écriture ou fin")
                page.wait_for_timeout(200)
                self.assertNotIn("Enregistré.", etat.inner_text(), f"{fmt} : « Enregistré » avant le retour de la dernière écriture")
                for r in retenues[1:]:
                    r.continue_()
                page.unroute("**/api/macros")
                expect(etat).to_contain_text("Enregistré")
                self.assertEqual(self.db.lire_profil(1)["macros"]["lipides"], {"mode": "pct", "valeur": 30})
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class EtatsEnPanne(Relecture5):
    def test_1_oui_en_panne_puis_oui(self):
        """m1 : « Oui » en panne : le message est en vue, le bouton se touche de nouveau et confirme."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                self.note5(auj, "midi", (SAUMON, 150), prevu=True)
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                pannes = []

                def panne(route):
                    if not pannes:
                        pannes.append(route)
                        route.fulfill(status=503, content_type="application/json", body='{"erreur": "service indisponible"}')
                    else:
                        route.continue_()
                page.route("**/api/journal/confirmer", panne)
                page.locator('[data-confirmer="midi"]').tap()
                attendre(page, "!!document.querySelector('[data-erreur=\"jour\"]').textContent.trim()")
                page.wait_for_timeout(400)
                m = page.evaluate(MESSAGE_EN_VUE, '[data-erreur="jour"]')
                self.assertTrue(m and m["en_vue"], f"{fmt} : message hors de vue ({m})")
                expect(page.locator('[data-confirmer="midi"]')).to_be_enabled()
                page.locator('[data-confirmer="midi"]').tap()
                expect(page.locator('[data-confirmer="midi"]')).to_have_count(0)
                self.assertEqual([x[3] for x in self.ligne_prevue(auj)], [False])
                self.assertEqual(page.locator('[data-erreur="jour"]').inner_text().strip(), "")
                page.unroute("**/api/journal/confirmer")
                self.assertEqual([e for e in erreurs if "503" not in e], [])
                ctx.close()

    def test_2_jour_en_panne(self):
        """m2 : lecture d'un jour en panne : la date dit le jour demandé, le contenu d'un autre jour ne reste pas
        dessous, le message est en vue ; toucher le jour dans le bandeau le relit."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                hier = auj - timedelta(days=1)
                self.note5(auj, "midi", (SAUMON, 150))
                self.note5(hier, "soir", (SKYR, 100))
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                expect(page.locator('[data-ouvre-repas="midi"]')).to_contain_text("308")
                pannes = []

                def panne(route):
                    if not pannes and f"date={iso(hier)}" in route.request.url:
                        pannes.append(route)
                        route.fulfill(status=503, content_type="application/json", body='{"erreur": "service indisponible"}')
                    else:
                        route.continue_()
                page.route("**/api/jour?*", panne)
                page.locator("#jour-precedent").tap()
                attendre(page, "!!document.querySelector('[data-erreur=\"jour\"]').textContent.trim()")
                page.wait_for_timeout(600)
                m = page.evaluate(MESSAGE_EN_VUE, '[data-erreur="jour"]')
                self.assertTrue(m and m["en_vue"], f"{fmt} : message hors de vue ({m})")
                titre = page.evaluate(f"new Date('{iso(hier)}T12:00:00').toLocaleDateString('fr-FR', {{ weekday: 'long', day: 'numeric', month: 'long' }})")
                self.assertEqual(page.locator("#t-jour-texte").inner_text().strip().lower(), titre.lower())
                # rien d'aujourd'hui sous la date d'hier
                self.assertNotEqual(page.evaluate("document.querySelector('.screen[data-id=\"jour\"]').dataset.date"), iso(auj))
                expect(page.locator('[data-ouvre-repas="midi"]')).not_to_be_visible()
                expect(page.locator("#hub")).not_to_be_visible()
                expect(page.locator("#reste")).to_have_text("—")
                # toucher le jour dans le bandeau le relit
                page.locator(f'[data-jour-bandeau="{iso(hier)}"]').tap()
                self.jour_affiche(page, hier)
                expect(page.locator('[data-ouvre-repas="soir"]')).to_contain_text("61")
                expect(page.locator("#hub")).to_be_visible()
                self.assertEqual(page.locator('[data-erreur="jour"]').inner_text().strip(), "")
                page.unroute("**/api/jour?*")
                self.assertEqual([e for e in erreurs if "503" not in e], [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class AConfirmer(Relecture5):
    def test_1_resume_et_calories_lisibles(self):
        """m3 : « Tu as bien mangé ça ? » : le résumé d'un repas de deux aliments se lit en entier, les calories
        aussi."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                self.note5(auj, "midi", (SAUMON, 150), (RIZ, 200), prevu=True)
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                page.wait_for_timeout(600)
                m = page.evaluate("""() => { const li = document.querySelector('#a-confirmer-liste li'); const out = [];
                  for (const e of li.querySelectorAll('.nom *')) { if (!e.textContent.trim() || e.children.length) continue;
                    const r = e.getBoundingClientRect(), l = li.getBoundingClientRect();
                    out.push({ texte: e.textContent.trim(), coupe: e.scrollWidth > e.clientWidth + 0.5 || e.scrollHeight > e.clientHeight + 1,
                               dedans: r.left >= l.left - 0.5 && r.right <= l.right + 0.5 && r.width > 0 }); }
                  return out; }""")
                textes = " ".join(x["texte"] for x in m)
                self.assertIn("Saumon", textes)
                self.assertIn("Riz basmati", textes)
                self.assertRegex(textes, r"kcal")
                for x in m:
                    self.assertFalse(x["coupe"], f"{fmt} : « {x['texte']} » coupé")
                    self.assertTrue(x["dedans"], f"{fmt} : « {x['texte']} » hors de la carte")
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_bandeau_oui_ne_suit_pas_un_autre_jour(self):
        """m6 : après « Oui » sur aujourd'hui, changer de jour retire le bandeau « Annuler » : rien sur hier ne défait
        la confirmation d'aujourd'hui."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                self.note5(auj, "midi", (SAUMON, 150), prevu=True)
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                page.locator('[data-confirmer="midi"]').tap()
                expect(page.locator("#toast")).to_be_visible()
                expect(page.locator("#toast-annuler")).to_be_visible()
                page.locator("#jour-precedent").tap()
                self.jour_affiche(page, auj - timedelta(days=1))
                expect(page.locator("#toast-annuler")).not_to_be_visible()
                self.assertEqual([x[3] for x in self.ligne_prevue(auj)], [False])
                self.assertEqual(erreurs, [])
                ctx.close()


if __name__ == "__main__":
    unittest.main()
