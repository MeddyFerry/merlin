"""Relecture en aveugle du lot web v4 (carte t_578495a7), points vus dans l'appli, aux formats de l'iPhone de Meddy
(430 × 932) et du plus petit iPhone visé (375 × 812). Un test rouge d'abord pour chaque point.

- I1 : un double toucher copiait le repas deux fois (« Ajouter au midi » d'un repas repris, second toucher de sa
  carte, « Compléter », « Copier sur 4 jours ») ; sur plusieurs jours, deux retours ramenaient au jour et le bandeau
  « Annuler » disparaissait. Attendu : un geste = une copie.
- I2 : réponse perdue (la requête arrive, la réponse se perd) : « rien n'est copié » était faux, et le nouvel essai
  tirait une clé de lot neuve, donc doublait. Attendu : même lot au nouvel essai (le serveur rend les lignes déjà
  copiées) et un message qui n'affirme pas ce que l'appli ignore.
- I3 : le bandeau d'une copie couvrait « ‹ Retour » (et le titre) pendant 8 s ; le toucher était refusé. Attendu :
  ni le « ‹ » ni le titre couverts ; « ‹ Retour » se touche pendant que le bandeau est là.
- m1 : hub à 375 × 812, trois chiffres de chaque côté (« 201 / 139 g ») : unité remplacée par « … », coche des
  protéines coupée.
- m2 : « C'est noté », « Comme d'habitude ? » dépliée : deux actions principales.
- m6 : jour passé : la pastille du poids disait « touche pour peser » et la pesée partait sur aujourd'hui.
- m7 : résumé d'une copie au-delà de 3 jours « du … au … » avec des jours non cochés entre les deux ; « Demain »,
  coché par défaut, restait coché quand on cochait la semaine prochaine.
- m9 : « Annuler » de « C'est noté » retirait l'entrée à annuler avant l'appel : après un échec, le second
  « Annuler » ne retirait pas la bonne chose.

  cd web && PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_parcours_v4_relecture -v
"""
import json
import re
import time
import unittest
from datetime import date, timedelta

from . import test_parcours_v4 as v4  # module : ses classes de test ne doivent pas être rejouées ici
from .test_parcours_v2 import SANS_NAVIGATEUR, attendre, sync_playwright
from .test_parcours_v3 import aujourdhui

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None

FORMATS = v4.FORMATS
SAUMON, RIZ, SKYR, LAITUE, LAIT = v4.SAUMON, v4.RIZ, v4.SKYR, v4.LAITUE, v4.LAIT

# deux touchers du même bouton à 150 ms d'écart (un doigt qui insiste, ou un double toucher)
DOUBLE = "(sel) => { const b = document.querySelector(sel); b.click(); setTimeout(() => b.click(), 150); }"

# le bandeau d'une copie contre le « ‹ » et le titre de l'écran affiché ; ce qui est sous le doigt sur le « ‹ »
RECOUVRE = """() => { const t = document.querySelector('#toast'); if (!t || t.hidden) return null;
  const b = t.getBoundingClientRect(), s = document.querySelector('.screen.on');
  const r = s.querySelector(':scope > .retour').getBoundingClientRect(), h = s.querySelector('h1').getBoundingClientRect();
  const croise = (a, c) => a.left < c.right && c.left < a.right && a.top < c.bottom && c.top < a.bottom;
  const y = r.top + r.height / 2;
  return { texte: t.innerText, retour: croise(b, r), titre: croise(b, h),
    sousLeDoigt: [r.left + 4, r.left + r.width / 2, r.right - 4].map((x) => {
      const e = document.elementFromPoint(x, y); return !!e && !!e.closest('.screen.on > .retour'); }) }; }"""

# valeurs et coches des pastilles du hub : texte coupé (« … »), coche hors de la pastille
HUB = """() => [...document.querySelectorAll('.screen.on .pastille-hub')].map((p) => {
  const r = p.getBoundingClientRect(), v = p.querySelector('.pastille-valeur'), n = p.querySelector('.pastille-nom');
  const c = p.querySelector('.coche-hub'), cb = c && c.getBoundingClientRect();
  const bord = parseFloat(getComputedStyle(p).borderRightWidth) || 0;
  return { k: p.dataset.metrique, etat: p.dataset.etat, valeur: v ? v.textContent : '',
    valeurCoupee: !!v && v.scrollWidth > v.clientWidth + 1, nomCoupe: !!n && n.scrollWidth > n.clientWidth + 1,
    coche: c ? { dedans: cb.left >= r.left && cb.right <= r.right - bord + 0.5, droite: cb.right, bord: r.right - bord } : null }; })"""

DATE_COURTE = """(iso) => new Date(`${iso}T12:00:00`).toLocaleDateString('fr-FR', { weekday: 'short', day: 'numeric', month: 'short' })"""


class Lent:
    """Le serveur répond en 300 ms ; compte les envois et garde la clé de lot de chacun."""

    def __init__(self, page, chemin="**/api/repas/copier"):
        self.lots = []
        page.route(chemin, self)

    def __call__(self, route):
        self.lots.append(json.loads(route.request.post_data or "{}").get("lot"))
        time.sleep(0.3)
        route.continue_()


class ReponsePerdue:
    """La première requête arrive au serveur, mais sa réponse se perd (réseau coupé au retour)."""

    def __init__(self, page, chemin="**/api/repas/copier"):
        self.lots = []
        page.route(chemin, self)

    def __call__(self, route):
        self.lots.append(json.loads(route.request.post_data or "{}").get("lot"))
        if len(self.lots) == 1:
            route.fetch()
            route.abort("connectionreset")
        else:
            route.continue_()


class Retenue:
    """Les réponses restent en route jusqu'à `lache()` : le test agit pendant le chargement."""

    def __init__(self, page, chemin):
        self.routes, self.page, self.chemin = [], page, chemin
        page.route(chemin, self.retient)

    def retient(self, route):
        self.routes.append(route)

    def lache(self):
        """Relâche les réponses retenues ; les suivantes passent sans attendre."""
        while self.routes:
            self.routes.pop(0).continue_()
        self.page.unroute(self.chemin)


class Relecture(v4.V4):
    def ouvrir_ajout_midi(self, fmt):
        """Midi d'aujourd'hui vide, midi d'hier rempli : écran de recherche du midi, aperçu d'hier ouvert."""
        self.note(aujourdhui() - timedelta(days=1), "midi", (SAUMON, 150), (RIZ, 200))
        ctx, page, erreurs = self.ouvrir_v4(fmt)
        page.goto(self.base + "/")
        self.ouvre_repas(page, "midi").get_by_role("button", name="+ Ajouter un aliment").tap()
        self.ecran(page, "ajout")
        tete = page.locator('[data-suggestion="hier"] .suggestion-tete')
        tete.tap()
        expect(tete).to_have_attribute("aria-expanded", "true")
        return ctx, page, erreurs

    def ouvrir_copie(self, fmt):
        """Midi d'aujourd'hui rempli : écran « Copier le midi »."""
        self.note(aujourdhui(), "midi", (SAUMON, 150), (RIZ, 200))
        ctx, page, erreurs = self.ouvrir_v4(fmt)
        page.goto(self.base + "/")
        self.ouvre_repas(page, "midi").get_by_role("button", name="Copier ce repas vers…").tap()
        self.ecran(page, "copie")
        return ctx, page, erreurs

    def semaine_prochaine(self, page):
        if "prochaine" not in page.locator("#copie-semaine-titre").inner_text():
            page.locator("#copie-semaine-apres").tap()
        expect(page.locator("#copie-semaine-titre")).to_contain_text("semaine prochaine")
        return [b.get_attribute("data-copie-jour") for b in page.locator("[data-copie-jour]").all()]

    def premier_aliment_du_soir(self, fmt):
        """Un habituel du soir (saumon, riz, laitue, deux fois) ; le saumon noté : « Comme d'habitude ? »."""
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
        self.ecran(page, "ajoute")
        h = page.locator("#habitude")
        expect(h).to_be_visible()
        h.locator(".habitude-tete").tap()
        expect(page.locator("#completer")).to_be_visible()
        return ctx, page, erreurs


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class UnGesteUneCopie(Relecture):
    """I1 : deux touchers à 150 ms, réponse du serveur à 300 ms : une seule copie, sur les trois chemins."""

    def test_1_ajouter_au_midi(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_ajout_midi(fmt)
                Lent(page)
                page.evaluate(DOUBLE, '[data-suggestion="hier"] .suggestion-ajouter')
                self.ecran(page, "ajoute")
                page.wait_for_timeout(900)
                self.assertEqual(len(self.lignes(aujourdhui(), "midi")), 2)
                expect(page.locator("#ajoute-resume li")).to_have_count(2)
                page.locator("#annuler-ajout").tap()  # « Annuler » retire tout le repas repris
                self.ecran(page, "repas")
                self.assertEqual(self.lignes(aujourdhui(), "midi"), [])
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_second_toucher_de_la_carte(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_ajout_midi(fmt)
                Lent(page)
                page.evaluate(DOUBLE, '[data-suggestion="hier"] .suggestion-tete')
                self.ecran(page, "ajoute")
                page.wait_for_timeout(900)
                self.assertEqual(len(self.lignes(aujourdhui(), "midi")), 2)
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_3_completer(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.premier_aliment_du_soir(fmt)
                Lent(page)
                page.evaluate(DOUBLE, "#completer")
                page.wait_for_timeout(1000)
                self.assertEqual(sorted(c for c, _, _ in self.lignes(aujourdhui(), "soir")), sorted([SAUMON, RIZ, LAITUE]))
                expect(page.locator("#ajoute-resume li")).to_have_count(3)
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_4_copier_sur_quatre_jours(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_copie(fmt)
                page.locator('[data-copie-rapide="demain"]').tap()  # retiré : seuls les jours cochés comptent
                jours = self.semaine_prochaine(page)[:4]
                for d in jours:
                    page.locator(f'[data-copie-jour="{d}"]').tap()
                expect(page.locator("#copier")).to_have_text("Copier sur 4 jours")
                Lent(page)
                page.evaluate(DOUBLE, "#copier")
                self.ecran(page, "repas")
                page.wait_for_timeout(1000)
                for d in map(date.fromisoformat, jours):
                    self.assertEqual(len(self.db.journal_periode(1, d, d)), 2, d)
                self.ecran(page, "repas")  # un seul retour : on reste sur le repas copié
                toast = page.locator("#toast")
                expect(toast).to_be_visible()
                toast.get_by_role("button", name="Annuler").tap()
                expect(toast).to_contain_text("Copie annulée")
                for d in map(date.fromisoformat, jours):
                    self.assertEqual(self.db.journal_periode(1, d, d), [], d)
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class ReponsePerdueSansDoublon(Relecture):
    """I2 : la copie arrive au serveur, sa réponse se perd ; l'écran ne dit pas « rien n'est copié » ; le nouvel
    essai porte le même lot et ne double rien."""

    def test_1_copier_vers_demain(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_copie(fmt)
                demain = aujourdhui() + timedelta(days=1)
                perdue = ReponsePerdue(page)
                page.locator("#copier").tap()
                err = page.locator('[data-erreur="copie"]')
                expect(err).not_to_have_text("")
                self.ecran(page, "copie")
                self.assertEqual(len(self.lignes(demain, "midi")), 2)  # la copie est bien arrivée
                self.assertNotIn("rien n'est copié", err.inner_text())
                self.assertIn("peut-être", err.inner_text())
                page.locator("#copier").tap()  # nouvel essai
                self.ecran(page, "repas")
                expect(page.locator("#toast")).to_be_visible()
                self.assertEqual(len(self.lignes(demain, "midi")), 2)
                self.assertEqual(len(perdue.lots), 2)
                self.assertEqual(perdue.lots[0], perdue.lots[1])
                page.locator("#toast-annuler").tap()  # l'annulation retire les lignes rendues par le serveur
                expect(page.locator("#toast")).to_contain_text("Copie annulée")
                self.assertEqual(self.lignes(demain, "midi"), [])
                self.assertEqual([e for e in erreurs if "ERR_CONNECTION_RESET" not in e], [])
                ctx.close()

    def test_2_reprendre_le_midi_d_hier(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_ajout_midi(fmt)
                perdue = ReponsePerdue(page)
                page.locator('[data-suggestion="hier"] .suggestion-ajouter').tap()
                err = page.locator('[data-erreur="ajout"]')
                expect(err).not_to_have_text("")
                self.assertEqual(len(self.lignes(aujourdhui(), "midi")), 2)
                self.assertNotIn("rien n'est copié", err.inner_text())
                page.locator('[data-suggestion="hier"] .suggestion-ajouter').tap()
                self.ecran(page, "ajoute")
                expect(page.locator("#ajoute-resume li")).to_have_count(2)
                self.assertEqual(len(self.lignes(aujourdhui(), "midi")), 2)
                self.assertEqual(perdue.lots[0], perdue.lots[1])
                self.assertEqual([e for e in erreurs if "ERR_CONNECTION_RESET" not in e], [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class BandeauSousLeRetour(Relecture):
    """I3 : le bandeau d'une copie ne couvre ni le « ‹ » ni le titre ; « ‹ Retour » se touche pendant qu'il est là."""

    def libre(self, page, quoi):
        m = page.evaluate(RECOUVRE)
        self.assertIsNotNone(m, f"{quoi} : pas de bandeau")
        self.assertFalse(m["retour"], f"{quoi} : le bandeau couvre « ‹ Retour »")
        self.assertFalse(m["titre"], f"{quoi} : le bandeau couvre le titre")
        self.assertEqual(m["sousLeDoigt"], [True, True, True], f"{quoi} : « ‹ Retour » n'est pas sous le doigt")

    def test_1_copie_faite_puis_copie_annulee(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_copie(fmt)
                page.locator("#copier").tap()  # demain, même repas
                self.ecran(page, "repas")
                expect(page.locator("#toast")).to_contain_text("Midi copié")
                page.wait_for_timeout(600)  # bandeau posé
                self.libre(page, "copie faite")
                self.retour_affiche(page, "repas").tap(timeout=2500)  # pendant que le bandeau est là
                self.ecran(page, "jour")
                # « Copie annulée » (2,5 s) : même chose
                self.ouvre_repas(page, "midi").get_by_role("button", name="Copier ce repas vers…").tap()
                self.ecran(page, "copie")
                page.locator('[data-copie-repas="soir"]').tap()
                page.locator("#copier").tap()
                self.ecran(page, "repas")
                page.locator("#toast-annuler").tap()
                expect(page.locator("#toast")).to_contain_text("Copie annulée")
                page.wait_for_timeout(500)
                self.libre(page, "copie annulée")
                self.retour_affiche(page, "repas").tap(timeout=2500)
                self.ecran(page, "jour")
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_contrastes_du_bandeau(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_copie(fmt)
                page.locator("#copier").tap()
                self.ecran(page, "repas")
                expect(page.locator("#toast")).to_be_visible()
                page.wait_for_timeout(600)
                self.contrastes(page, f"bandeau d'une copie, {fmt}")
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class HubTroisChiffres(Relecture):
    """m1 : « 201 / 139 g » entier et la coche des protéines visible, à 375 × 812 comme à 430 × 932."""

    def test_1_trois_chiffres_de_chaque_cote(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                self.note(auj, "midi", (SAUMON, 400), (RIZ, 600))
                self.note(auj, "soir", (SKYR, 500), (LAIT, 800), (RIZ, 500))
                self.db.ecrire_sante(1, {auj: {"energie_active_kcal": 1234.4, "pas": 23456, "energie_repos_kcal": 1800}})
                self.db.ajouter_pesee(1, 102.4, auj)
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour")
                attendre(page, "document.querySelector('.pastille-hub[data-metrique=\"pas\"]')?.dataset.etat === 'plein'")
                page.wait_for_timeout(1300)
                hub = {p["k"]: p for p in page.evaluate(HUB)}
                self.assertRegex(hub["proteines"]["valeur"], r"^\d{3}\s*/\s*\d{3}\s*g$")
                self.assertRegex(hub["glucides"]["valeur"], r"^\d{3}\s*/\s*\d{3}\s*g$")
                for k, p in hub.items():
                    with self.subTest(pastille=k):
                        self.assertFalse(p["valeurCoupee"], f"{k} : « {p['valeur']} » coupé")
                        self.assertFalse(p["nomCoupe"], f"{k} : nom coupé")
                self.assertEqual(hub["proteines"]["etat"], "atteinte")
                self.assertIsNotNone(hub["proteines"]["coche"])
                self.assertTrue(hub["proteines"]["coche"]["dedans"], hub["proteines"]["coche"])
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class CommeDHabitudeDepliee(Relecture):
    """m2 : « Comme d'habitude ? » dépliée, une seule action principale sur « C'est noté »."""

    def test_1_une_seule_action_principale(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.premier_aliment_du_soir(fmt)
                self.assertEqual(self.principaux(page), ["+Ajouter un autre aliment au soir"])
                expect(page.locator("#completer")).to_contain_text("Compléter le soir")
                page.wait_for_timeout(400)
                self.contrastes(page, f"comme d'habitude dépliée, {fmt}")
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class PoidsUnJourPasse(Relecture):
    """m6 : sur un jour passé, la pastille du poids dit ce qu'elle fait : la pesée se note pour aujourd'hui."""

    def test_1_invitation_et_pesee(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                hier = auj - timedelta(days=1)
                self.note(hier, "soir", (SAUMON, 100))
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour")
                self.onglet(page, "Semaine")
                self.ecran(page, "semaine")
                if hier.weekday() == 6:  # lundi : hier est dans la semaine d'avant (Semaine du lundi au dimanche, lot v5)
                    page.locator("#semaine-avant").tap()
                page.locator(f'.screen.on [data-jour="{hier.isoformat()}"]').tap()
                self.ecran(page, "jour")
                # la date entière est le nom du bouton de la date ; l'écran peut en montrer une forme courte (« ‹ Retour »
                # et « Aujourd'hui » à 375 px, relecture t_465fa83e, I3)
                attendre(page, "(document.querySelector('#ouvre-calendrier').getAttribute('aria-label') || '').toLowerCase() === new Date("
                               f"'{hier.isoformat()}T12:00:00').toLocaleDateString('fr-FR', "
                               "{ weekday: 'long', day: 'numeric', month: 'long' })")
                page.wait_for_timeout(900)
                p = self.pastilles(page)["poids"]
                self.assertEqual(p["etat"], "vide")
                self.assertNotIn("touche pour peser", p["texte"])  # elle ne promet pas une pesée de ce jour-là
                self.assertIn("voir mon poids", p["texte"])
                aria = page.locator('.pastille-hub[data-metrique="poids"]').get_attribute("aria-label")
                self.assertNotIn("peser", aria)
                page.locator('.pastille-hub[data-metrique="poids"]').tap()
                self.ecran(page, "balance")
                expect(page.locator('label[for="pesee-jour"]')).to_contain_text("aujourd'hui")
                page.fill("#pesee-jour", "86,5")
                page.locator("#pesee-noter").tap()
                attendre(page, "document.querySelector('#poids-actuel').textContent.includes('86,5')")
                self.assertEqual([(p["jour"], p["poids_kg"]) for p in self.db.pesees(1, hier, auj)],
                                 [(auj.isoformat(), 86.5)])  # notée pour aujourd'hui, comme dit
                # aujourd'hui : l'invitation reste « touche pour peser » (test_parcours_v4.Hub)
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class PeseeTapeePendantLeChargement(Relecture):
    """Vu en corrigeant m6 : une pesée tapée pendant que l'écran Poids se charge était remplacée par la dernière pesée
    à l'arrivée des données (saisie perdue, règle « aucune saisie perdue » du lot retour-v3)."""

    def test_1_la_valeur_tapee_reste(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour")
                retenue = Retenue(page, "**/api/poids*")
                page.locator('.pastille-hub[data-metrique="poids"]').tap()
                self.ecran(page, "balance")
                for _ in range(50):
                    if retenue.routes:
                        break
                    page.wait_for_timeout(50)
                self.assertTrue(retenue.routes, "l'écran Poids n'a pas demandé ses données")
                page.fill("#pesee-jour", "85,2")  # avant l'arrivée des données
                retenue.lache()
                attendre(page, "document.querySelector('#poids-actuel').textContent !== '—'")
                page.wait_for_timeout(300)
                expect(page.locator("#pesee-jour")).to_have_value("85,2")
                page.locator("#pesee-noter").tap()
                attendre(page, "document.querySelector('#poids-actuel').textContent.includes('85,2')")
                self.assertEqual(self.db.derniere_pesee(1)["poids_kg"], 85.2)
                expect(page.locator("#pesee-jour")).to_have_value("85,2")  # repartie de la pesée notée
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class ResumeDeLaCopie(Relecture):
    """m7 : le résumé ne dit que les jours cochés ; « Demain », coché par défaut, cède la place au premier jour coché."""

    def test_1_jours_non_consecutifs(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_copie(fmt)
                demain = (aujourdhui() + timedelta(days=1)).isoformat()
                expect(page.locator('[data-copie-rapide="demain"]')).to_have_attribute("aria-pressed", "true")
                reste = [d for d in self.semaine_prochaine(page) if d != demain]
                choisis, sautes = [reste[0], reste[2], reste[4], reste[5]], [reste[1], reste[3]]
                for d in choisis:
                    page.locator(f'[data-copie-jour="{d}"]').tap()
                expect(page.locator('[data-copie-rapide="demain"]')).to_have_attribute("aria-pressed", "false")
                expect(page.locator("#copier")).to_have_text("Copier sur 4 jours")
                resume = page.locator("#copie-resume").inner_text()
                self.assertTrue(resume.startswith("4 jours"), resume)
                for d in choisis:
                    self.assertIn(page.evaluate(DATE_COURTE, d), resume)
                for d in sautes:
                    self.assertNotIn(page.evaluate(DATE_COURTE, d), resume)
                self.assertNotRegex(resume, rf"du {re.escape(page.evaluate(DATE_COURTE, reste[0]))} au")
                # cocher « Demain » à la main le remet, en plus des autres
                page.locator('[data-copie-rapide="demain"]').tap()
                expect(page.locator("#copier")).to_have_text("Copier sur 5 jours")
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class AnnulerApresUnEchec(Relecture):
    """m9 : un « Annuler » qui échoue garde ce qu'il reste à annuler ; le suivant retire la bonne chose."""

    def panne(self, route):
        route.fulfill(status=503, content_type="application/json", body='{"erreur": "service indisponible"}')

    def test_1_complement_de_comme_d_habitude(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.premier_aliment_du_soir(fmt)
                page.locator("#completer").tap()
                expect(page.locator("#ajoute-resume li")).to_have_count(3)
                page.route("**/api/journal/retirer", self.panne)
                page.locator("#annuler-ajout").tap()
                expect(page.locator('[data-erreur="ajoute"]')).to_contain_text("indisponible")
                self.assertEqual(len(self.lignes(aujourdhui(), "soir")), 3)
                page.unroute("**/api/journal/retirer")
                page.locator("#annuler-ajout").tap()  # le complément part, le saumon reste
                expect(page.locator("#ajoute-resume li")).to_have_count(1)
                self.ecran(page, "ajoute")
                self.assertEqual([c for c, _, _ in self.lignes(aujourdhui(), "soir")], [SAUMON])
                self.assertEqual([e for e in erreurs if "503" not in e], [])
                ctx.close()

    def test_3_aliment_deja_retire(self):
        """Garde écrite après le correctif : le premier « Annuler » arrive au serveur mais sa réponse se perd (503) ;
        le second trouve la ligne déjà retirée (404) et ramène quand même à l'écran d'avant l'ajout."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ouvre_repas(page, "soir").get_by_role("button", name="+ Ajouter un aliment").tap()
                self.ecran(page, "ajout")
                s = self.choisit(page, "saumon", SAUMON)
                page.fill("#quantite", "150")
                s.get_by_role("button", name="Ajouter", exact=True).tap()
                self.ecran(page, "ajoute")
                n = {"envois": 0}

                def arrive_puis_panne(route):
                    n["envois"] += 1
                    if n["envois"] == 1 and route.request.method == "DELETE":
                        route.fetch()  # la ligne est retirée…
                        self.panne(route)  # … mais la réponse se perd
                    else:
                        route.continue_()
                page.route("**/api/journal/*", arrive_puis_panne)
                page.locator("#annuler-ajout").tap()
                expect(page.locator('[data-erreur="ajoute"]')).to_contain_text("indisponible")
                self.assertEqual(self.lignes(aujourdhui(), "soir"), [])
                page.locator("#annuler-ajout").tap()
                self.ecran(page, "repas")
                expect(page.locator('[data-erreur="ajoute"]')).to_have_text("")
                page.unroute("**/api/journal/*")
                self.assertEqual([e for e in erreurs if "503" not in e and "404" not in e], [])
                ctx.close()

    def test_2_repas_repris(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_ajout_midi(fmt)
                page.locator('[data-suggestion="hier"] .suggestion-ajouter').tap()
                self.ecran(page, "ajoute")
                page.route("**/api/journal/retirer", self.panne)
                page.locator("#annuler-ajout").tap()
                expect(page.locator('[data-erreur="ajoute"]')).to_contain_text("indisponible")
                self.assertEqual(len(self.lignes(aujourdhui(), "midi")), 2)
                page.unroute("**/api/journal/retirer")
                page.locator("#annuler-ajout").tap()  # tout le repas repris part
                self.ecran(page, "repas")
                self.assertEqual(self.lignes(aujourdhui(), "midi"), [])
                self.assertEqual([e for e in erreurs if "503" not in e], [])
                ctx.close()


if __name__ == "__main__":
    unittest.main()
