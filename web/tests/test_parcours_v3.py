"""Parcours du lot web v3 (direction artistique de Meddy du 26/11) dans Chromium sans fenêtre, téléphone émulé :
les huit moments se déclenchent au bon passage, se passent d'un toucher, durent moins de 2 s et sont coupés
par « réduire les animations » ; contraste mesuré sur chaque texte réellement affiché ; une illustration au plus
par écran ; logo intact. Aucune erreur de console tolérée.

  cd web && PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_parcours_v3 -v

MERLIN_PAIRES=<fichier.json> : écrit les paires (texte, fond) relevées, pour la doc.
"""
import hashlib
import json
import os
import re
import unittest
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from merlin_web import calcul

from .test_parcours_v2 import SANS_NAVIGATEUR, Navigateur, attendre, sync_playwright

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None

PARIS = ZoneInfo("Europe/Paris")
RACINE = Path(__file__).resolve().parents[2]
LOGO_SHA256 = "f138c2e59f84140729a1a7eb0fac56cb9282df9e4f630858d2660dbe0005e0e6"
MENTHE, DORE, CORAIL, NUIT = "rgb(126, 232, 196)", "rgb(242, 193, 78)", "rgb(255, 122, 107)", "rgb(3, 4, 94)"
ILLUSTRATIONS = {"poids": "balance", "taille": "metre", "activite": "chaussure", "objectif": "cible", "cible": "chapeau"}
PAIRES = {}

# Contraste de chaque texte visible contre son fond réel (couleurs composées des ancêtres, alpha compris).
# Grand texte (≥ 24 px, ou ≥ 18,66 px gras) : 3:1 ; sinon 4,5:1 (WCAG 2.2, 1.4.3). Les commandes désactivées
# sont exemptées par la norme. Rend aussi les aplats de signal sans mot (1.4.1) et les aplats corail géants.
MESURE_JS = r"""() => {
  const lire = (c) => { const m = (c.match(/[\d.]+/g) || [0, 0, 0, 0]).map(Number);
    return { r: m[0], g: m[1], b: m[2], a: m.length > 3 ? m[3] : 1 }; };
  const lin = (v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
  const lum = (c) => 0.2126 * lin(c.r) + 0.7152 * lin(c.g) + 0.0722 * lin(c.b);
  const sur = (h, b) => ({ r: h.r * h.a + b.r * (1 - h.a), g: h.g * h.a + b.g * (1 - h.a), b: h.b * h.a + b.b * (1 - h.a), a: 1 });
  const hex = (c) => '#' + [c.r, c.g, c.b].map((v) => Math.round(v).toString(16).padStart(2, '0')).join('');
  const fond = (el) => {
    const chaine = []; for (let e = el; e; e = e.parentElement) chaine.unshift(e);
    let c = { r: 255, g: 255, b: 255, a: 1 };
    for (const e of chaine) { const b = lire(getComputedStyle(e).backgroundColor); if (b.a > 0) c = sur(b, c); }
    return c;
  };
  const visible = (e) => {
    if (e.closest('[hidden], .sr')) return false;  // une carte décorative (aria-hidden) se lit quand même : mesurée
    const s = getComputedStyle(e);
    if (s.visibility !== 'visible' || s.display === 'none') return false;
    const r = e.getBoundingClientRect();
    if (r.width < 1 || r.height < 1 || r.bottom < 0 || r.top > innerHeight) return false;
    for (let x = e; x; x = x.parentElement) if (parseFloat(getComputedStyle(x).opacity) < 0.99) return false;
    return true;
  };
  const mesures = [], signaux = [], geants = [];
  const note = (e, couleur, quoi) => {
    const s = getComputedStyle(e);
    const t = sur(lire(couleur), fond(e)), f = fond(e);
    const [a, b] = [lum(t), lum(f)].sort((x, y) => y - x);
    const taille = parseFloat(s.fontSize), gras = parseInt(s.fontWeight, 10) >= 700;
    const grand = taille >= 24 || (taille >= 18.66 && gras);
    mesures.push({ quoi, texte: hex(t), fond: hex(f), ratio: (a + 0.05) / (b + 0.05), mini: grand ? 3 : 4.5,
      ou: (e.id ? '#' + e.id : e.tagName.toLowerCase() + '.' + [...e.classList].join('.')) + ' « ' + quoi.slice(0, 30) + ' »' });
  };
  for (const e of document.querySelectorAll('body *')) {
    if (!visible(e) || e.disabled || e.closest('svg')) continue;
    const propre = [...e.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join('').trim();
    if (propre) note(e, getComputedStyle(e).color, propre);
    if ((e.tagName === 'INPUT' && !['range', 'checkbox', 'hidden'].includes(e.type)) || e.tagName === 'SELECT') {
      if (e.value) note(e, getComputedStyle(e).color, 'valeur ' + e.value);
      else if (e.placeholder) note(e, getComputedStyle(e, '::placeholder').color, 'indication ' + e.placeholder);
    }
    const bg = getComputedStyle(e).backgroundColor;
    if (['rgb(126, 232, 196)', 'rgb(242, 193, 78)', 'rgb(255, 122, 107)', 'rgb(144, 224, 239)'].includes(bg)) {
      // un mot ou un pictogramme avec la couleur (1.4.1) : texte, ou dessin dans l'aplat à côté d'un titre
      if (!e.textContent.trim() && !e.querySelector('svg')) signaux.push(e.outerHTML.slice(0, 80));
      const r = e.getBoundingClientRect();
      if (bg === 'rgb(255, 122, 107)' && r.width * r.height > 0.25 * innerWidth * innerHeight) geants.push(e.outerHTML.slice(0, 80));
    }
  }
  return { mesures, signaux, geants };
}"""


def aujourdhui():
    return datetime.now(PARIS).date()


def profil(db, uid=1, **k):
    d = dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger", objectif="perdre", poids_vise_kg=77)
    d.update(k)
    r = calcul.valider_reglage(d)
    c = calcul.calculer(r, aujourdhui())
    db.ecrire_profil(uid, r, c, jour=aujourdhui())
    return c


class V3(Navigateur):
    def setUp(self):
        with self.db.reserve.connexion() as cx, cx:
            for t in ("journal", "pesee", "profil", "brouillon"):
                cx.execute(f"DELETE FROM {t}")
        self.cible = profil(self.db)["cible_kcal"]  # 1 812,25 kcal ; protéines 1,8 g × 77 kg visés = 138,6 g

    def mange(self, cle, grammes, jour=None, repas="midi"):
        self.db.ajouter(1, self.cat.aliment(cle), grammes, repas, jour or aujourdhui())

    def ajoute_ui(self, page, texte, cle, quantite):
        """Depuis le jour : « + », recherche, quantité, Ajouter → écran « C'est noté »."""
        self.ecran(page, "jour").get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout")
        page.fill("#recherche", texte)
        page.locator(f'#resultats [data-cle="{cle}"]').tap()
        s = self.ecran(page, "portion")
        page.fill("#quantite", str(quantite).replace(".", ","))
        s.get_by_role("button", name="Ajouter", exact=True).tap()
        return self.ecran(page, "ajoute")

    def moment(self, page, type_):
        m = page.locator(f'.moment[data-moment="{type_}"]')
        expect(m).to_be_visible(timeout=3000)
        return m

    def contrastes(self, page, etat):
        """Chaque texte affiché, contre son fond réel : ≥ 4,5:1 (≥ 3:1 pour un grand texte)."""
        r = page.evaluate(MESURE_JS)
        self.assertTrue(r["mesures"], etat)
        faibles = [f'{m["ou"]} : {m["texte"]} sur {m["fond"]} = {m["ratio"]:.2f}' for m in r["mesures"]
                   if m["ratio"] < m["mini"] - 1e-6]
        self.assertEqual(faibles, [], f"contraste insuffisant ({etat})")
        self.assertEqual(r["signaux"], [], f"aplat de signal sans mot ni pictogramme ({etat})")
        self.assertEqual(r["geants"], [], f"corail en fond plein écran ({etat})")
        for m in r["mesures"]:
            cle = (m["texte"], m["fond"])
            PAIRES[cle] = min(PAIRES.get(cle, 99), m["ratio"])

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        sortie = os.environ.get("MERLIN_PAIRES")
        if sortie and PAIRES:
            Path(sortie).write_text(json.dumps(sorted([[t, f, round(r, 2)] for (t, f), r in PAIRES.items()],
                                                      key=lambda x: x[2]), indent=1), encoding="utf-8")


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Moments(V3):
    def test_1_premier_aliment_bien_commence(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ajoute_ui(page, "skyr", "ciqual:19024", 100)
        m = self.moment(page, "premier")
        expect(m).to_contain_text("Bien commencé")
        self.assertGreater(page.locator(".effet.etincelle").count(), 0)  # étincelles
        self.assertEqual(m.locator("svg.picto").count(), 1)  # un pictogramme avec le mot
        page.wait_for_timeout(600)
        self.contrastes(page, "moment premier")
        page.wait_for_timeout(1500)  # < 2 s en tout : parti tout seul
        self.assertEqual(page.locator(".moment").count(), 0)
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_2_proteines_badge_menthe(self):
        self.mange("ciqual:26037", 560)  # 1 148 kcal, 126 g de protéines
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        expect(page.locator("#badge-proteines")).to_be_hidden()
        self.ajoute_ui(page, "skyr", "ciqual:19024", 150)  # + 15,75 g ≥ 138,6 g
        m = self.moment(page, "proteines")
        expect(m).to_contain_text("Protéines atteintes")
        self.assertEqual(m.get_attribute("data-ton"), "succes")
        self.assertEqual(page.locator(".moment").count(), 1)  # pas de « Bien commencé » : la journée avait déjà commencé
        page.wait_for_timeout(600)
        self.contrastes(page, "moment protéines")
        page.get_by_role("button", name=re.compile(r"^Terminer ")).tap()
        self.ecran(page, "jour")
        b = page.locator("#badge-proteines")
        expect(b).to_be_visible()
        expect(b).to_contain_text("Protéines atteintes")
        self.assertEqual(b.evaluate("e => getComputedStyle(e).backgroundColor"), MENTHE)
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_3_cible_atteinte_anneau_menthe(self):
        self.mange("ciqual:26037", 800)  # 1 640 kcal
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "jour")
        self.assertNotRegex(page.locator("#anneau").get_attribute("class") or "", r"\batteinte\b")
        self.ajoute_ui(page, "skyr", "ciqual:19024", 150)  # 1 731,5 kcal : dans ± 5 % de 1 812
        expect(self.moment(page, "cible")).to_contain_text("Cible du jour atteinte")
        page.get_by_role("button", name=re.compile(r"^Terminer ")).tap()
        self.ecran(page, "jour")
        anneau = page.locator("#anneau")
        expect(anneau).to_have_class(re.compile(r"\batteinte\b"))
        expect(anneau).to_have_class(re.compile(r"\bscintille\b"), timeout=2500)  # il scintille
        attendre(page, f"getComputedStyle(document.querySelector('#arc')).stroke === '{MENTHE}'", 3)
        expect(page.locator("#etat-anneau")).to_have_text(re.compile("Cible atteinte"))
        page.wait_for_timeout(1500)
        self.contrastes(page, "jour, cible atteinte")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_4_depassement_bandeau_corail_sans_reproche(self):
        self.mange("ciqual:26037", 900)  # 1 845 kcal : dans la bande
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        s = self.ajoute_ui(page, "saumon", "ciqual:26037", 100)  # 2 050 kcal : 238 au-dessus de 1 812
        m = self.moment(page, "depassement")
        expect(m).to_contain_text("238 kcal au-dessus de ta cible")
        bandeau = s.locator(".bandeau")
        expect(bandeau).to_be_visible()
        expect(bandeau).to_contain_text("238")
        for mot in ("trop", "dépassé", "attention"):
            self.assertNotIn(mot, (s.inner_text() + m.inner_text()).lower())
        self.assertEqual(s.evaluate("e => getComputedStyle(e).backgroundColor"), NUIT)  # pas de fond corail
        page.wait_for_timeout(600)
        self.contrastes(page, "dépassement, C'est noté")
        page.get_by_role("button", name=re.compile(r"^Terminer ")).tap()
        self.ecran(page, "jour")
        b = page.locator("#bandeau-depassement")
        expect(b).to_be_visible()
        expect(b).to_contain_text("238 kcal au-dessus de ta cible")
        expect(page.locator("#anneau")).to_have_class(re.compile(r"\bdepasse\b"))
        expect(page.locator("#reste-libelle")).to_have_text("au-dessus")
        page.wait_for_timeout(1300)
        self.contrastes(page, "jour, dépassement")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_5_pesee_et_jalon_dores(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Mes infos")).tap()
        self.ecran(page, "infos")
        expect(page.locator("#infos-poids")).to_have_value("87")
        page.fill("#infos-poids", "86,4")
        page.locator("#infos-poids").press("Enter")
        expect(page.locator("#infos-etat")).to_have_text("Enregistré")
        m = self.moment(page, "pesee")
        self.assertEqual(m.get_attribute("data-ton"), "attention")
        expect(page.locator(".moment")).to_have_count(0, timeout=2500)
        page.fill("#infos-poids", "85,9")
        page.locator("#infos-poids").press("Enter")
        m = self.moment(page, "jalon")
        expect(m).to_contain_text("1 kg")
        couleurs = page.evaluate("[...document.querySelectorAll('.effet.pluie')].map(e => getComputedStyle(e).backgroundColor)")
        self.assertGreater(len(couleurs), 0)  # pluie d'étoiles
        self.assertIn(DORE, couleurs)  # dorée
        page.wait_for_timeout(600)
        self.contrastes(page, "jalon de poids")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_6_serie_de_trois_jours(self):
        for k in (1, 2):
            self.mange("ciqual:19024", 100, aujourdhui() - timedelta(days=k))
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ajoute_ui(page, "skyr", "ciqual:19024", 100)
        m = self.moment(page, "serie")
        expect(m).to_contain_text("3 jours")
        self.assertEqual(m.get_attribute("data-ton"), "attention")
        self.assertEqual(page.locator('.moment[data-moment="premier"]').count(), 0)
        self.assertGreater(page.locator(".effet.pluie").count(), 0)
        page.wait_for_timeout(600)
        self.contrastes(page, "série")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_7_toucher_pour_passer(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ajoute_ui(page, "skyr", "ciqual:19024", 100)
        m = self.moment(page, "premier")
        page.wait_for_timeout(200)
        m.tap()
        expect(page.locator(".moment")).to_have_count(0, timeout=400)
        self.ecran(page, "ajoute").get_by_role("button", name=re.compile(r"^Terminer ")).tap()  # la carte ne bloquait rien
        self.ecran(page, "jour")
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_8_bilan_du_lundi(self):
        auj = aujourdhui()
        lundi = auj + timedelta(days=7 - auj.weekday())  # lundi qui vient
        debut = lundi - timedelta(days=7)
        self.mange("ciqual:26037", 900, debut)  # 1 845 kcal : dans la bande
        self.mange("ciqual:26037", 300, debut + timedelta(days=2))
        ctx, page, erreurs = self.ouvrir()
        page.clock.set_fixed_time(datetime(lundi.year, lundi.month, lundi.day, 9, 30, tzinfo=PARIS))
        page.goto(self.base + "/")
        self.ecran(page, "jour")
        b = page.locator("#bilan")
        expect(b).to_be_visible()
        expect(b).to_contain_text("Ta semaine")
        expect(b).to_contain_text("2 jours notés")
        expect(b).to_contain_text("1 jour dans la cible")
        page.wait_for_timeout(900)
        self.contrastes(page, "bilan du lundi")
        b.get_by_role("button", name="Fermer").tap()
        expect(b).to_be_hidden()
        page.reload()
        self.ecran(page, "jour")
        page.wait_for_timeout(400)
        expect(b).to_be_hidden()  # vu une fois, ne revient pas ce lundi
        ctx.close()
        # un autre jour que le lundi : pas de carte
        ctx, page, _ = self.ouvrir()
        mardi = lundi + timedelta(days=1)
        page.clock.set_fixed_time(datetime(mardi.year, mardi.month, mardi.day, 9, 30, tzinfo=PARIS))
        page.goto(self.base + "/")
        self.ecran(page, "jour")
        page.wait_for_timeout(400)
        expect(page.locator("#bilan")).to_be_hidden()
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_9_reduire_les_animations_coupe_les_moments(self):
        self.mange("ciqual:26037", 900, aujourdhui() - timedelta(days=1))
        ctx, page, erreurs = self.ouvrir(reduced_motion="reduce")
        page.goto(self.base + "/")
        page.evaluate("""() => { window.__vus = 0;
          new MutationObserver((ms) => { for (const m of ms) for (const n of m.addedNodes)
            if (n.classList && (n.classList.contains('effet') || n.classList.contains('moment'))) window.__vus++; })
            .observe(document.body, { childList: true, subtree: true }); }""")
        self.ajoute_ui(page, "saumon", "ciqual:26037", 1000)  # premier aliment ET dépassement
        expect(page.locator("#annonce")).to_contain_text("au-dessus de ta cible")  # lu par VoiceOver
        page.wait_for_timeout(300)
        self.assertEqual(page.evaluate("window.__vus"), 0)  # ni carte animée ni particule
        bandeau = page.locator('.screen[data-id="ajoute"] .bandeau')
        expect(bandeau).to_be_visible()  # l'information reste, sans animation
        self.assertEqual(bandeau.evaluate("e => getComputedStyle(e).animationName"), "none")
        page.get_by_role("button", name=re.compile(r"^Terminer ")).tap()
        self.ecran(page, "jour")
        expect(page.locator("#bandeau-depassement")).to_be_visible()
        self.assertEqual(page.evaluate("window.__vus"), 0)
        self.assertEqual(erreurs, [])
        ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Reglage(V3):
    def setUp(self):
        super().setUp()
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("DELETE FROM profil")
            cx.execute("DELETE FROM pesee")

    def test_1_illustrations_chapeau_et_contrastes(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        s = self.ecran(page, "ouverture")
        self.assertEqual(s.locator(".illustration").count(), 0)  # le logo est le seul dessin de l'ouverture
        self.contrastes(page, "ouverture")
        s.get_by_role("button", name="Commencer").tap()
        etapes = [("poids", lambda: page.fill("#poids", "87")),
                  ("taille", lambda: (page.fill("#taille", "180"), page.fill("#age", "32"))),
                  ("activite", None), ("objectif", None), ("cible", lambda: page.fill("#vise", "77"))]
        for nom, remplir in etapes:
            s = self.ecran(page, nom)
            ill = s.locator(".illustration")
            self.assertEqual(ill.count(), 1, nom)  # une seule illustration par écran
            self.assertEqual(ill.get_attribute("data-illustration"), ILLUSTRATIONS[nom])
            expect(ill).to_be_visible()
            if remplir:
                remplir()
            page.wait_for_timeout(450)
            self.contrastes(page, nom)
            if nom in ("poids", "taille"):
                s.get_by_role("button", name="Suivant").tap()
            elif nom == "activite":
                s.get_by_role("button", name=re.compile("Légèrement actif")).tap()
            elif nom == "objectif":
                s.get_by_role("button", name="Perdre du poids").tap()
        expect(page.locator("#vise-date")).to_contain_text("vers le")
        page.locator('.screen[data-id="cible"] [data-info]').tap()
        expect(page.locator("#infobulle")).to_be_visible()
        page.wait_for_timeout(300)
        self.contrastes(page, "infobulle")
        page.get_by_role("button", name="Fermer").tap()
        page.get_by_role("button", name="Que Merlin calcule").tap()

        # moment 1 : le chiffre sort du chapeau, poussière violette, moins de 2 s, toucher pour passer
        s = self.ecran(page, "calcul")
        chapeau = s.locator('.illustration[data-illustration="chapeau"]')
        expect(chapeau).to_be_visible()
        self.assertEqual(s.locator(".illustration").count(), 1)
        sortie = s.locator(".sort-du-chapeau")
        self.assertEqual(sortie.evaluate("e => getComputedStyle(e).animationName"), "sort-du-chapeau")
        total = sortie.evaluate("""e => { const s = getComputedStyle(e);
          const t = (v) => v.split(',').map((x) => parseFloat(x) * (x.trim().endsWith('ms') ? 0.001 : 1));
          return Math.max(...t(s.animationDuration).map((d, i) => d + t(s.animationDelay)[i])); }""")
        self.assertLess(total, 2.0)
        self.assertGreater(page.locator(".effet.poudre").count(), 0)  # poussière violette
        s.tap(position={"x": 195, "y": 300})
        expect(s).to_have_class(re.compile(r"\bfini\b"))
        self.assertEqual(re.sub(r"\D", "", page.text_content("#calcul-kcal")), "1812")
        page.wait_for_timeout(300)
        self.contrastes(page, "calcul")
        s.get_by_role("button", name="Voir le calcul").tap()
        self.ecran(page, "calculdetail")
        page.wait_for_timeout(400)  # fondu d'arrivée de l'écran (0,32 s) : mesurer après, comme partout ailleurs
        self.contrastes(page, "détail du calcul")
        self.assertEqual(erreurs, [])
        ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Ecrans(V3):
    def test_1_contrastes_de_tous_les_ecrans(self):
        self.mange("ciqual:26037", 150, aujourdhui() - timedelta(days=1))
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        s = self.ecran(page, "jour")
        page.wait_for_timeout(1400)
        self.contrastes(page, "jour vide")
        s.get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajout")
        page.wait_for_timeout(400)
        self.contrastes(page, "ajout, récents")
        page.fill("#recherche", "saumon")
        expect(page.locator("#resultats .ligne").first).to_be_visible()
        self.contrastes(page, "ajout, résultats")
        page.locator('#resultats [data-cle="ciqual:26037"]').tap()
        self.ecran(page, "portion")
        page.wait_for_timeout(400)
        self.contrastes(page, "quantité")
        page.locator('.screen.on').get_by_role("button", name="Ajouter", exact=True).tap()
        self.ecran(page, "ajoute")
        page.wait_for_timeout(2200)
        self.contrastes(page, "C'est noté")
        page.get_by_role("button", name=re.compile(r"^Terminer ")).tap()
        self.ecran(page, "jour")
        page.locator('[data-ouvre-repas="midi"]').tap()
        self.ecran(page, "repas")
        page.wait_for_timeout(400)
        self.contrastes(page, "repas")
        # midi vide ou non selon l'heure de l'ajout : « + Ajouter un aliment » sous Merlin qui a faim, ou le bouton du
        # bas (carte t_2bfb73d1)
        page.get_by_role("button", name=re.compile(r"^\+ Ajouter (à ce repas|un aliment)$")).tap()
        self.ecran(page, "ajout").get_by_role("button", name="Scanner un code-barres").tap()
        self.ecran(page, "scan")
        page.wait_for_timeout(400)
        self.contrastes(page, "code-barres")
        page.fill("#code", "123")
        page.locator('.screen.on').get_by_role("button", name="Chercher le code").tap()
        expect(page.locator('[data-erreur="scan"]')).not_to_be_empty()
        self.contrastes(page, "code-barres, erreur")
        page.goto(self.base + "/")
        self.ecran(page, "jour").get_by_role("button", name="Semaine").tap()
        self.ecran(page, "semaine")
        page.wait_for_timeout(400)
        self.contrastes(page, "semaine")
        page.locator(".screen.on").get_by_role("button", name="Moi").tap()
        self.ecran(page, "moi")
        page.wait_for_timeout(400)
        self.contrastes(page, "moi")
        page.get_by_role("button", name=re.compile("Mes infos")).tap()
        self.ecran(page, "infos")
        page.wait_for_timeout(400)
        self.contrastes(page, "mes infos")
        page.get_by_role("button", name="‹ Retour").tap()
        self.ecran(page, "moi").get_by_role("button", name=re.compile("Exporter")).tap()
        self.ecran(page, "export")
        page.wait_for_timeout(400)
        self.contrastes(page, "export")
        page.evaluate("navigator.serviceWorker.ready.then(() => true)")
        attendre(page, "navigator.serviceWorker.controller !== null")
        ctx.set_offline(True)
        page.reload()
        self.ecran(page, "horsligne")
        page.wait_for_timeout(400)
        self.contrastes(page, "hors ligne")
        ctx.set_offline(False)
        self.assertEqual([e for e in erreurs if "ERR_INTERNET_DISCONNECTED" not in e], [])
        ctx.close()

    def test_2_une_illustration_au_plus_par_ecran_et_logo_intact(self):
        ctx, page, erreurs = self.ouvrir()
        page.goto(self.base + "/")
        self.ecran(page, "jour")
        par_ecran = page.evaluate("""() => [...document.querySelectorAll('.screen')].map(
          (s) => [s.dataset.id, s.querySelectorAll('.illustration').length, s.querySelectorAll('.medaillon').length])""")
        for nom, n, medaillon in par_ecran:
            self.assertLessEqual(n + medaillon, 1, nom)
        noms = {s.get_attribute("data-illustration") for s in page.locator(".illustration").all()}
        self.assertEqual(noms, set(ILLUSTRATIONS.values()))
        # dessins originaux au trait : SVG en ligne, sans image importée ni texte d'un tiers
        for ill in page.locator(".illustration").all():
            self.assertEqual(ill.evaluate("e => e.tagName.toLowerCase()"), "svg")
            self.assertEqual(ill.locator("image, use[href^='http'], text").count(), 0)
            self.assertEqual(ill.get_attribute("aria-hidden"), "true")
        self.assertEqual(hashlib.sha256((RACINE / "design" / "Merlin_Logo.svg").read_bytes()).hexdigest(), LOGO_SHA256)
        with urllib.request.urlopen(self.base + "/logo.svg", timeout=5) as r:
            self.assertEqual(hashlib.sha256(r.read()).hexdigest(), LOGO_SHA256)
        self.assertEqual(erreurs, [])
        ctx.close()


if __name__ == "__main__":
    unittest.main()
