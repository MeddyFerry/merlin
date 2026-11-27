"""Parcours navigateur du lot web v4 (demandes de Meddy du 27/11), aux formats de l'iPhone de Meddy (430 × 932) et
du plus petit iPhone visé (375 × 812).

A. Dupliquer un repas : sur un repas vide, en tête de la recherche, « Reprendre le midi d'hier », « Repas
   récents », « Tes habituels » ; un toucher = aperçu (quantités modifiables ligne par ligne), un second = tout le
   repas ajouté ; « Comme d'habitude ? » après le premier aliment ; « Copier ce repas vers… » (autre repas,
   demain, plusieurs jours d'un coup : meal prep sur 5 jours) ; valeurs enregistrées recopiées ; annulation juste
   après ; cartes qui se dédoublent et poussière violette.
B. Hub du jour : sous l'anneau, six pastilles dessinées (protéines, lipides, glucides, dépense, pas, poids), vides
   et discrètes (« — ») tant qu'il n'y a rien, doré-orangé pour la dépense et les pas, menthe à l'atteinte ;
   chiffres qui montent, pastille qui se remplit, scintillement, < 1 s, une fois, coupés si « réduire les
   animations ». Écran Poids : actuel, moyenne 7 jours, courbe 30/90 jours, progression, pesée en un geste.
C. Apple Santé : « relier Apple Santé » tant que rien n'arrive ; jeton montré une fois, révocable.

  cd web && PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_parcours_v4 -v
"""
import json
import re
import unittest
import urllib.error
import urllib.request
from datetime import timedelta

from . import test_parcours_retour as retour  # module : ses classes de test ne doivent pas être rejouées ici
from .test_couleurs import contraste
from .test_parcours_qa import COMPTE_PRINCIPAUX, PRINCIPAUX
from .test_parcours_v2 import SANS_NAVIGATEUR, attendre, sync_playwright
from .test_parcours_v3 import aujourdhui

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None

FORMATS = retour.FORMATS
SAUMON, RIZ, SKYR, LAITUE, LAIT = "ciqual:26037", "ciqual:9125", "ciqual:19024", "ciqual:20031", "ciqual:19024b"
MENTHE, DORE, ORANGE = "rgb(126, 232, 196)", "rgb(242, 193, 78)", "rgb(244, 162, 89)"
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F]")

# Effets relevés au moment où ils partent (ils durent moins d'une seconde) : textes successifs de la valeur de chaque
# pastille, pastilles qui scintillent, cartes dédoublées, grains de poussière ; avec l'heure de chaque relevé.
OBSERVE = """(() => { window.__v4 = { valeurs: {}, scintille: [], dedouble: [], poudre: 0, debut: performance.now() };
  new MutationObserver((ms) => {
    const t = performance.now();
    for (const m of ms) {
      const p = m.target.closest && m.target.closest('.pastille-hub');
      if (p && m.type !== 'attributes') {
        const v = p.querySelector('.pastille-valeur');
        const k = p.dataset.metrique;
        (window.__v4.valeurs[k] = window.__v4.valeurs[k] || []).push([t, v ? v.textContent : '']);
      }
      if (m.type === 'attributes' && m.target.classList && m.target.classList.contains('scintille')
          && m.target.classList.contains('pastille-hub')) {
        window.__v4.scintille.push({ k: m.target.dataset.metrique, t,
          anims: m.target.getAnimations({ subtree: true }).map((a) => ({ nom: a.animationName || '',
            fois: a.effect.getTiming().iterations, duree: a.effect.getTiming().duration,
            delai: a.effect.getTiming().delay })) });
      }
      for (const n of m.addedNodes || []) {
        if (!n.classList) continue;
        if (n.classList.contains('dedouble')) window.__v4.dedouble.push({ t, anims: n.getAnimations().map((a) =>
          ({ fois: a.effect.getTiming().iterations, duree: a.effect.getTiming().duration })) });
        if (n.classList.contains('poudre')) window.__v4.poudre += 1;
      }
    }
  }).observe(document, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['class'] });
})()"""

# fonds teintés des pastilles (pseudo-élément ::before) et couleur de chaque texte posé dessus
PASTILLES = """() => [...document.querySelectorAll('.screen.on .pastille-hub')].map((p) => {
  const b = getComputedStyle(p, '::before');
  const textes = [...p.querySelectorAll('*')].filter((e) => [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())
    && getComputedStyle(e).display !== 'none' && !e.closest('[hidden]')).map((e) => getComputedStyle(e).color);
  return { k: p.dataset.metrique, etat: p.dataset.etat, tag: p.tagName.toLowerCase(), fond: b.backgroundColor,
    part: getComputedStyle(p).getPropertyValue('--part').trim(), transition: b.transitionDuration, textes,
    texte: p.innerText, svg: p.querySelectorAll('svg path').length, haut: p.getBoundingClientRect().height,
    gauche: p.getBoundingClientRect().left, droite: p.getBoundingClientRect().right }; })"""


def rvb(css):
    return tuple(int(x) / 255 for x in re.findall(r"\d+", css)[:3])


class V4(retour.Retour):
    def setUp(self):
        super().setUp()
        with self.db.reserve.connexion() as cx, cx:
            for t in ("sante_jour", "sante_jeton", "sante_reception"):
                cx.execute(f"DELETE FROM {t} WHERE 1 = 1")
            # la pesée du réglage date d'un mois : aujourd'hui, rien n'est pesé
            cx.execute("UPDATE pesee SET jour = ? WHERE 1 = 1", ((aujourdhui() - timedelta(days=30)).isoformat(),))

    def remise(self):
        self.setUp()

    def ouvrir_v4(self, fmt, **options):
        ctx, page, erreurs = self.ouvrir_f(fmt, **options)
        page.add_init_script(OBSERVE)
        return ctx, page, erreurs

    def note(self, jour, nom_repas, *aliments, valeurs=None):
        for cle, q in aliments:
            a = dict(self.cat.aliment(cle), **(valeurs or {}).get(cle, {}))
            self.db.ajouter(1, a, q, nom_repas, jour)

    def principaux(self, page):
        return page.evaluate(COMPTE_PRINCIPAUX, PRINCIPAUX)

    def lignes(self, jour, nom_repas):
        return [(x["cle"], x["quantite"], x["energie_kcal_100g"]) for x in self.db.journal_periode(1, jour, jour)
                if x["repas"] == nom_repas]

    def pastilles(self, page):
        return {p["k"]: p for p in page.evaluate(PASTILLES)}

    def teintes_lisibles(self, page, etat):
        """Texte d'une pastille pleine contre son fond teinté réel (le ::before que la mesure v3 ne voit pas)."""
        for p in page.evaluate(PASTILLES):
            if p["etat"] == "vide" or not p["fond"] or p["fond"] in ("rgba(0, 0, 0, 0)", "transparent"):
                continue
            for c in p["textes"]:
                with self.subTest(etat=etat, pastille=p["k"], couleur=c):
                    self.assertGreaterEqual(contraste(rvb(c), rvb(p["fond"])), 4.5)


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Dupliquer(V4):
    def test_1_repas_vide_hier_recents_habituels(self):
        """A1, A4, A5 : en tête de la recherche d'un repas vide ; aperçu, quantité changée, second toucher, copie des
        valeurs enregistrées, poussière violette et carte dédoublée, « Annuler »."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                j = lambda n: auj - timedelta(days=n)  # noqa: E731
                # hier midi : un saumon noté quand sa fiche valait 999 kcal (valeur enregistrée, recopiée telle quelle)
                self.note(j(1), "midi", (SAUMON, 150), (RIZ, 200), valeurs={SAUMON: {"energie_kcal": 999.0}})
                for n, cle in enumerate((LAITUE, LAIT, "ciqual:26036", "off:3017620422003", RIZ), start=1):
                    self.note(j(n), "collation", (cle, 30 + n))  # cinq repas récents distincts
                for n in (10, 13, 16):
                    self.note(j(n), "matin", (SKYR, 150), (LAIT, 200))  # un habituel, trois fois en 30 jours
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ouvre_repas(page, "midi").get_by_role("button", name="+ Ajouter un aliment").tap()
                s = self.ecran(page, "ajout")
                hier = page.locator('[data-suggestion="hier"]')
                expect(hier).to_have_count(1)
                expect(hier.locator(".suggestion-tete")).to_contain_text("Reprendre le midi d'hier")
                expect(hier).to_contain_text("Saumon, Riz basmati")
                expect(hier.locator(".suggestion-kcal")).to_have_text(re.compile(r"1\s?759\s?kcal"))  # 1,5 × 999 + 2 × 130,4
                expect(page.locator('[data-suggestion="recent"]')).to_have_count(5)
                expect(page.locator("#raccourcis")).to_contain_text("Repas récents")
                hab = page.locator('[data-suggestion="habituel"]')
                expect(hab).to_have_count(1)
                expect(hab).to_contain_text("×3 en 30 jours")
                expect(hab).to_contain_text("Skyr, Lait demi-écrémé")
                self.assertEqual(self.principaux(page), [])  # rien d'ouvert : pas d'action principale
                page.wait_for_timeout(400)
                self.contrastes(page, f"recherche, raccourcis, {fmt}")
                # écrire dans la recherche : les raccourcis s'effacent devant les résultats, et reviennent
                page.fill("#recherche", "sau")
                expect(page.locator("#raccourcis")).to_be_hidden()
                page.locator('[data-efface="recherche"]').tap()
                expect(page.locator("#raccourcis")).to_be_visible()
                # premier toucher : l'aperçu, quantités modifiables ligne par ligne
                tete = hier.locator(".suggestion-tete")
                tete.tap()
                expect(tete).to_have_attribute("aria-expanded", "true")
                q = hier.locator("input.quantite-ligne")
                expect(q).to_have_count(2)
                expect(q.nth(0)).to_have_value("150")
                expect(q.nth(1)).to_have_value("200")
                q.nth(0).fill("120")
                expect(hier.locator(".suggestion-ajouter")).to_contain_text(re.compile(r"1\s?460\s?kcal"))
                self.assertEqual(len(self.principaux(page)), 1)
                self.contrastes(page, f"aperçu d'un repas, {fmt}")
                # second toucher sur la même carte : tout le repas est ajouté
                tete.tap()
                s = self.ecran(page, "ajoute")
                expect(page.locator("#ajoute-resume li")).to_have_count(2)
                expect(page.locator("#ajoute-resume")).to_contain_text("Midi")
                self.assertEqual(sorted(self.lignes(auj, "midi")), sorted([(SAUMON, 120, 999.0), (RIZ, 200, 130.4)]))
                v = page.evaluate("window.__v4")
                self.assertEqual(len(v["dedouble"]), 1, "pas de carte qui se dédouble")
                self.assertEqual(v["dedouble"][0]["anims"][0]["fois"], 1)
                self.assertLess(v["dedouble"][0]["anims"][0]["duree"], 1000)
                self.assertGreater(v["poudre"], 0, "pas de poussière violette")
                page.wait_for_timeout(1100)
                self.assertEqual(page.locator(".effet.dedouble").count(), 0)  # parti en moins d'une seconde
                # annulation juste après : tout le repas copié repart
                s.get_by_role("button", name="Annuler").tap()
                self.ecran(page, "repas")
                expect(page.locator("#repas-faim")).to_be_visible()
                self.assertEqual(self.lignes(auj, "midi"), [])
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_comme_d_habitude(self):
        """A3 : après le premier aliment d'un repas qui ressemble à un habituel, « Comme d'habitude ? » le complète."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                for n in (3, 6):
                    self.note(auj - timedelta(days=n), "soir", (SAUMON, 150), (RIZ, 200), (LAITUE, 50))
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ouvre_repas(page, "soir").get_by_role("button", name="+ Ajouter un aliment").tap()
                self.ecran(page, "ajout")
                s = self.choisit(page, "saumon", SAUMON)
                page.fill("#quantite", "150")
                s.get_by_role("button", name="Ajouter", exact=True).tap()
                s = self.ecran(page, "ajoute")
                h = page.locator("#habitude")
                expect(h).to_be_visible()
                expect(h).to_contain_text("Comme d'habitude ?")
                expect(h).to_contain_text("Riz basmati, Laitue")
                self.assertEqual(self.principaux(page), ["+Ajouter un autre aliment au soir"])  # discrète
                h.locator(".habitude-tete").tap()
                q = h.locator("input.quantite-ligne")
                expect(q).to_have_count(2)
                expect(q.nth(0)).to_have_value("200")
                q.nth(0).fill("180")
                page.wait_for_timeout(300)
                self.contrastes(page, f"comme d'habitude, {fmt}")
                h.get_by_role("button", name=re.compile("Compléter le soir")).tap()
                expect(page.locator("#ajoute-resume li")).to_have_count(3)
                expect(h).to_be_hidden()
                self.assertEqual(sorted((c, q) for c, q, _ in self.lignes(auj, "soir")),
                                 sorted([(SAUMON, 150), (RIZ, 180), (LAITUE, 50)]))
                self.assertGreaterEqual(len(page.evaluate("window.__v4.dedouble")), 1)
                # « Annuler » retire le complément seulement, et l'écran reste
                s.get_by_role("button", name="Annuler").tap()
                expect(page.locator("#ajoute-resume li")).to_have_count(1)
                self.ecran(page, "ajoute")
                expect(h).to_be_visible()
                self.assertEqual([c for c, _, _ in self.lignes(auj, "soir")], [SAUMON])
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class MealPrep(V4):
    def test_1_copier_le_midi_sur_cinq_jours_puis_vers_le_soir(self):
        """A2, A4, A5 : « Copier ce repas vers… », cases Lun → Dim, cinq jours de la semaine prochaine d'un coup,
        quantité changée sur une ligne, valeurs enregistrées, annulation juste après ; puis vers le soir du jour."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                self.note(auj, "midi", (SAUMON, 150), (RIZ, 200), valeurs={SAUMON: {"energie_kcal": 999.0}})
                lundi = auj - timedelta(days=auj.weekday()) + timedelta(days=7)
                semaine = [lundi + timedelta(days=k) for k in range(5)]  # lundi → vendredi prochains
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                s = self.ouvre_repas(page, "midi")
                b = s.get_by_role("button", name="Copier ce repas vers…")
                expect(b).to_be_visible()
                b.tap()
                s = self.ecran(page, "copie")
                expect(page.locator("#t-copie")).to_have_text("Copier le midi")
                expect(page.locator("[data-copie-jour]")).to_have_count(7)
                noms = [x.strip()[:3] for x in page.locator("[data-copie-jour]").all_inner_texts()]
                self.assertEqual(noms, ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"])
                demain = (auj + timedelta(days=1)).isoformat()
                # par défaut : demain, au même repas
                expect(page.locator('[data-copie-repas="midi"]')).to_have_attribute("aria-pressed", "true")
                expect(page.locator('[data-copie-rapide="demain"]')).to_have_attribute("aria-pressed", "true")
                page.locator('[data-copie-rapide="demain"]').tap()  # retiré : aucun jour
                expect(page.locator("#copier")).to_be_disabled()
                if "prochaine" not in page.locator("#copie-semaine-titre").inner_text():
                    page.locator("#copie-semaine-apres").tap()
                expect(page.locator("#copie-semaine-titre")).to_contain_text("semaine prochaine")
                for d in semaine:
                    page.locator(f'[data-copie-jour="{d.isoformat()}"]').tap()
                    expect(page.locator(f'[data-copie-jour="{d.isoformat()}"]')).to_have_attribute("aria-pressed", "true")
                expect(page.locator("#copie-resume")).to_contain_text("5 jours")
                q = page.locator("#copie-lignes input.quantite-ligne")
                expect(q).to_have_count(2)
                q.nth(1).fill("180")  # riz : 180 g pour la semaine
                expect(page.locator("#copier")).to_contain_text("Copier sur 5 jours")
                self.assertEqual(self.principaux(page), ["Copier sur 5 jours"])
                page.wait_for_timeout(400)
                self.contrastes(page, f"copier vers, {fmt}")
                page.locator("#copier").tap()
                self.ecran(page, "repas")
                toast = page.locator("#toast")
                expect(toast).to_be_visible()
                expect(toast).to_contain_text("Midi copié sur 5 jours")
                for d in semaine:
                    self.assertEqual(sorted(self.lignes(d, "midi")), sorted([(SAUMON, 150, 999.0), (RIZ, 180, 130.4)]), d)
                self.assertEqual(len(self.lignes(auj, "midi")), 2)  # la source ne bouge pas
                v = page.evaluate("window.__v4")
                self.assertGreaterEqual(len(v["dedouble"]), 1)
                self.assertGreater(v["poudre"], 0)
                page.wait_for_timeout(600)  # fondu d'arrivée de l'écran et du bandeau
                self.contrastes(page, f"copie faite, bandeau, {fmt}")
                toast.get_by_role("button", name="Annuler").tap()
                expect(toast).to_contain_text("Copie annulée")
                for d in semaine:
                    self.assertEqual(self.lignes(d, "midi"), [], d)
                # autre repas du même jour : le soir d'aujourd'hui
                s = self.ecran(page, "repas")
                s.get_by_role("button", name="Copier ce repas vers…").tap()
                self.ecran(page, "copie")
                page.locator('[data-copie-repas="soir"]').tap()
                page.locator('[data-copie-rapide="demain"]').tap()
                page.locator('[data-copie-rapide="aujourdhui"]').tap()
                expect(page.locator("#copier")).to_contain_text("Copier vers le soir d'aujourd'hui")
                page.locator("#copier").tap()
                self.ecran(page, "repas")
                self.assertEqual(sorted(self.lignes(auj, "soir")), sorted([(SAUMON, 150, 999.0), (RIZ, 200, 130.4)]))
                # le midi lui-même n'est pas une destination : la case du jour se grise au même repas
                self.ecran(page, "repas").get_by_role("button", name="Copier ce repas vers…").tap()
                self.ecran(page, "copie")
                page.locator('[data-copie-rapide="demain"]').tap()
                if "prochaine" in page.locator("#copie-semaine-titre").inner_text():
                    page.locator("#copie-semaine-avant").tap()
                expect(page.locator(f'[data-copie-jour="{auj.isoformat()}"]')).to_be_disabled()
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Hub(V4):
    def test_1_sans_donnees_sante(self):
        """B1, C : six pastilles dessinées, vides et discrètes ; « relier Apple Santé » mène à la procédure ;
        poids « — », touche pour peser."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour")
                attendre(page, "/[0-9]/.test(document.querySelector('#t-jour').textContent)")
                page.wait_for_timeout(1100)
                p = self.pastilles(page)
                self.assertEqual(list(p), ["proteines", "lipides", "glucides", "energie", "pas", "poids"])
                for k, x in p.items():
                    self.assertGreater(x["svg"], 0, f"{k} : pas de pictogramme dessiné")
                    self.assertIsNone(EMOJI.search(x["texte"]), f"{k} : emoji système")
                    self.assertGreaterEqual(x["gauche"], 0)
                    self.assertLessEqual(x["droite"], fmt[0])
                self.assertRegex(p["proteines"]["texte"], r"0\s*/\s*139\s*g")
                # lot v5 (Q2) : lipides 1 g/kg de poids visé (77 g), glucides le reste (v4 : 70 et 156 g)
                self.assertRegex(p["lipides"]["texte"], r"0\s*/\s*77\s*g")
                self.assertRegex(p["glucides"]["texte"], r"0\s*/\s*141\s*g")
                for k in ("energie", "pas"):
                    self.assertEqual(p[k]["etat"], "vide")
                    self.assertIn("—", p[k]["texte"])
                    self.assertIn("relier Apple Santé", p[k]["texte"])
                    self.assertEqual(p[k]["tag"], "button")
                self.assertEqual(p["poids"]["etat"], "vide")
                self.assertIn("—", p["poids"]["texte"])
                self.assertIn("touche pour peser", p["poids"]["texte"])
                self.assertEqual(self.principaux(page), ["+"])
                self.contrastes(page, f"hub vide, {fmt}")
                page.locator('.pastille-hub[data-metrique="energie"]').tap()
                s = self.ecran(page, "sante")
                expect(s.locator("h1")).to_have_text("Apple Santé")
                expect(s).to_contain_text("Health Auto Export")
                expect(s).to_contain_text("Raccourcis")
                self.toucher_retour(page, "sante")
                self.ecran(page, "jour")
                page.locator('.pastille-hub[data-metrique="poids"]').tap()
                self.ecran(page, "balance")
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_avec_donnees_sante_animations(self):
        """B2, B4 : dépense dorée, pas orangés, poids du jour, protéines atteintes en menthe ; chiffres qui montent,
        pastilles qui se remplissent, scintillement à l'atteinte, < 1 s, une fois."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                # 750 g : protéines atteintes (≥ 138,6 g), lipides au-delà de leur cible (lot web v5 : 77 g visés, 1 g/kg
                # de poids visé ; avec 650 g, ils l'atteignaient et scintillaient aussi)
                self.note(auj, "midi", (SAUMON, 750))
                self.db.ecrire_sante(1, {auj: {"energie_active_kcal": 420.4, "pas": 7300, "energie_repos_kcal": 1700}})
                self.db.ajouter_pesee(1, 86.4, auj)
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour")
                attendre(page, "document.querySelector('.pastille-hub[data-metrique=\"pas\"]')?.dataset.etat === 'plein'")
                page.wait_for_timeout(1200)
                p = self.pastilles(page)
                self.assertRegex(p["energie"]["texte"], r"420\s?kcal")
                self.assertRegex(p["pas"]["texte"], r"7\s?300")
                self.assertRegex(p["poids"]["texte"], r"86,4\s?kg")
                self.assertEqual((p["energie"]["fond"], p["pas"]["fond"]), (DORE, ORANGE))
                self.assertEqual(p["proteines"]["etat"], "atteinte")
                self.assertEqual(p["proteines"]["fond"], MENTHE)
                self.assertNotEqual(p["lipides"]["fond"], MENTHE)
                for k, x in p.items():
                    with self.subTest(pastille=k):
                        d = x["transition"].split(",")[0].strip()  # Chromium rend les durées en secondes
                        self.assertRegex(d, r"^\d+(\.\d+)?s$")
                        self.assertLessEqual(float(d[:-1]), 1.0)
                v = page.evaluate("window.__v4")
                vals = [t for _, t in v["valeurs"].get("pas", [])]
                self.assertGreater(len(vals), 2, "le nombre de pas ne monte pas")
                self.assertRegex(vals[-1], r"7\s?300")
                temps = [t for t, _ in v["valeurs"]["pas"]]
                self.assertLess(temps[-1] - temps[0], 1000)  # moins d'une seconde
                self.assertEqual([s["k"] for s in v["scintille"]], ["proteines"])  # une fois, à l'atteinte
                for a in v["scintille"][0]["anims"]:
                    self.assertEqual(a["fois"], 1)
                    self.assertLessEqual(a["duree"] + a["delai"], 1000)
                page.wait_for_timeout(1000)
                self.assertEqual(page.locator(".pastille-hub.scintille").count(), 0)
                self.contrastes(page, f"hub plein, {fmt}")
                self.teintes_lisibles(page, f"hub plein, {fmt}")
                # revenir sur le jour : les chiffres ne remontent pas, rien ne scintille de nouveau
                self.onglet(page, "Semaine")
                self.onglet(page, "Jour")
                self.ecran(page, "jour")
                page.wait_for_timeout(1200)
                self.assertEqual(len(page.evaluate("window.__v4.scintille")), 1)
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_3_animations_reduites(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                self.note(auj, "midi", (SAUMON, 650))
                self.db.ecrire_sante(1, {auj: {"energie_active_kcal": 420, "pas": 7300}})
                ctx, page, erreurs = self.ouvrir_v4(fmt, reduced_motion="reduce")
                page.goto(self.base + "/")
                self.ecran(page, "jour")
                attendre(page, "document.querySelector('.pastille-hub[data-metrique=\"pas\"]')?.dataset.etat === 'plein'")
                page.wait_for_timeout(1200)
                v = page.evaluate("window.__v4")
                self.assertEqual(v["scintille"], [])
                pas = [t for _, t in v["valeurs"].get("pas", [])]
                self.assertTrue(all(re.search(r"7\s?300|—", t) for t in pas), pas)  # pas de chiffres qui défilent
                for k, x in self.pastilles(page).items():
                    self.assertEqual(x["transition"].split(",")[0].strip(), "0s", k)
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Poids(V4):
    def test_1_ecran_poids(self):
        """B3 : poids actuel, moyenne 7 jours, courbe dessinée 30/90 jours, progression « −3,4 kg sur −10 », pesée du
        jour en un geste, moment doré au kilo franchi (moment v3 réutilisé)."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                with self.db.reserve.connexion() as cx, cx:
                    cx.execute("DELETE FROM pesee WHERE 1 = 1")
                for n, kg in ((60, 87.0), (40, 85.9), (20, 85.0), (13, 84.6), (10, 84.5), (6, 84.2), (4, 83.9), (2, 83.9),
                              (0, 83.6)):
                    self.db.ajouter_pesee(1, kg, auj - timedelta(days=n))
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour")
                self.onglet(page, "Moi")
                self.ecran(page, "moi").get_by_role("button", name=re.compile("^Poids")).tap()
                s = self.ecran(page, "balance")
                expect(s.locator("h1")).to_have_text("Poids")
                expect(page.locator("#poids-actuel")).to_have_text(re.compile(r"83,6"))
                expect(page.locator("#poids-tendance")).to_contain_text("Moyenne 7 jours")
                expect(page.locator("#poids-tendance")).to_contain_text("83,9 kg")
                expect(page.locator("#poids-progression")).to_contain_text("−3,4 kg sur −10")
                courbe = page.locator("#courbe path.courbe-poids")
                expect(courbe).to_have_count(1)
                expect(page.locator('[data-periode-poids="30"]')).to_have_attribute("aria-pressed", "true")
                n30 = int(courbe.get_attribute("data-points"))
                self.assertEqual(n30, 7)  # pesées des 30 derniers jours
                page.locator('[data-periode-poids="90"]').tap()
                attendre(page, "document.querySelector('#courbe path.courbe-poids').dataset.points === '9'")
                self.assertEqual(self.principaux(page), ["Noter ma pesée"])
                page.wait_for_timeout(1000)
                self.contrastes(page, f"écran Poids, {fmt}")
                # la pesée du jour en un geste : le champ part de la dernière pesée, « − » sept fois, « Noter »
                expect(page.locator("#pesee-jour")).to_have_value("83,6")
                for _ in range(7):
                    page.locator("#pesee-moins").tap()
                expect(page.locator("#pesee-jour")).to_have_value("82,9")
                page.locator("#pesee-noter").tap()
                m = self.moment(page, "jalon")  # 87 → 82,9 : 4 kg de moins, franchi à l'instant
                expect(m).to_contain_text("4 kg de moins")
                self.assertEqual(m.get_attribute("data-ton"), "attention")  # doré
                expect(page.locator("#poids-actuel")).to_have_text(re.compile(r"82,9"))
                expect(page.locator("#poids-progression")).to_contain_text("−4,1 kg sur −10")
                self.assertEqual(self.db.derniere_pesee(1)["poids_kg"], 82.9)
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class AppleSante(V4):
    def envoie(self, jeton, corps):
        req = urllib.request.Request(self.base + "/api/sante", data=json.dumps(corps).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {jeton}"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_1_jeton_montre_une_fois_puis_revoque(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour")
                self.onglet(page, "Moi")
                self.ecran(page, "moi").get_by_role("button", name=re.compile("Apple Santé")).tap()
                s = self.ecran(page, "sante")
                expect(page.locator("#sante-etat")).to_contain_text("Pas encore relié")
                self.assertEqual(self.principaux(page), ["Créer un jeton"])
                page.wait_for_timeout(400)
                self.contrastes(page, f"Apple Santé, {fmt}")
                s.get_by_role("button", name="Créer un jeton").tap()
                bloc = page.locator("#sante-jeton-bloc")
                expect(bloc).to_be_visible()
                jeton = page.locator("#sante-jeton").inner_text().strip()
                self.assertGreaterEqual(len(jeton), 40)
                expect(page.locator("#sante-url")).to_have_text(self.base + "/api/sante")
                expect(bloc).to_contain_text("une seule fois")
                self.contrastes(page, f"jeton affiché, {fmt}")
                auj = aujourdhui().isoformat()
                self.assertEqual(self.envoie(jeton, {"date": auj, "pas": 5120, "energie_active_kcal": 300}), 200)
                self.toucher_retour(page, "sante")
                self.ecran(page, "moi").get_by_role("button", name=re.compile("Apple Santé")).tap()
                self.ecran(page, "sante")
                expect(bloc).to_be_hidden()
                self.assertNotIn(jeton, page.content())  # montré une fois, plus jamais dans la page
                expect(page.locator("#sante-etat")).to_contain_text("Dernière réception")
                s.get_by_role("button", name="Révoquer le jeton").tap()
                page.locator("#sante-confirmer").tap()  # lot web v5 (Q3) : la conséquence est dite, puis confirmée
                expect(page.locator("#sante-etat")).to_contain_text("Aucun jeton")
                self.assertEqual(self.envoie(jeton, {"date": auj, "pas": 6000}), 401)
                self.toucher_retour(page, "sante")
                self.toucher_retour(page, "moi")
                self.ecran(page, "jour")  # le jour se relit au retour : les pas reçus arrivent
                attendre(page, "document.querySelector('.pastille-hub[data-metrique=\"pas\"]')?.dataset.etat === 'plein'")
                p = self.pastilles(page)
                self.assertRegex(p["pas"]["texte"], r"5\s?120")
                self.assertEqual(erreurs, [])
                ctx.close()


if __name__ == "__main__":
    unittest.main()
