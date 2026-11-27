"""Parcours navigateur du lot web v5 (demandes de Meddy, Telegram du 27/11), aux formats de l'iPhone de Meddy
(430 × 932) et du plus petit iPhone visé (375 × 812).

« J'aimerais bien pouvoir retourner sur les jours précédents pour voir ce que j'ai mangé, ça pour moi c'est super
important, et surtout pouvoir ajouter des repas pour le lundi, le mardi… anticiper sur la semaine, voir les repas qui
se sont succédés la semaine d'avant et voir les repas qui peuvent arriver la semaine d'après. »

1. Navigation dans le temps : bandeau semaine (L M M J V S D) qu'on fait glisser d'une semaine à l'autre, flèches
   ‹ › de part et d'autre de la date (jour d'avant, jour d'après : sept jours et deux flèches de 44 px ne tiennent
   pas sur une ligne à 375 px), balayage horizontal du jour, calendrier du mois en touchant la date ; un point par
   jour (rien, rempli, cible atteinte, prévu) ; « Aujourd'hui » à un toucher. Jours passés : consultation et
   modification ; jours à venir : planification. Règle de Meddy (27/11) : composants de la maquette v3, cibles de
   44 px au moins, retour visible en moins de 100 ms, « réduire les animations » respecté.
2. Vue Semaine : sept cartes (du lundi au dimanche) avec les repas de chaque jour, semaine d'avant et d'après ;
   « Copier vers… » depuis un repas.
3. Repas prévus : trait pointillé et « prévu » ; le jour venu, « Tu as bien mangé ça ? » (Oui, Modifier).
4. Q2 : cibles de lipides et de glucides réglables (g ou %) dans Moi → Objectif.
5. Q3 : « Remplacer » et « Révoquer » le jeton Apple Santé demandent une confirmation qui dit la conséquence.
6. Export d'une période qui mêle passé et futur : colonne « Prévu », feuille « Jours » (poids, énergie, pas).

  cd web && PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_parcours_v5 -v
"""
import io
import re
import unittest
import zipfile
from datetime import timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

from . import test_parcours_v4 as v4  # module : ses classes de test ne doivent pas être rejouées ici
from .test_parcours_v2 import SANS_NAVIGATEUR, attendre, sync_playwright
from .test_parcours_v3 import aujourdhui

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None

FORMATS = v4.FORMATS
SAUMON, RIZ, SKYR = "ciqual:26037", "ciqual:9125", "ciqual:19024"
LETTRES = ["L", "M", "M", "J", "V", "S", "D"]
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}

# boutons du bandeau semaine : jour, lettre, point, appui, taille, dans la fenêtre
BANDEAU = """() => [...document.querySelectorAll('.screen.on #semainier-jours [data-jour-bandeau]')].map((b) => {
  const r = b.getBoundingClientRect();
  return { jour: b.dataset.jourBandeau, lettre: b.querySelector('.lettre').textContent.trim(), point: b.dataset.point,
           presse: b.getAttribute('aria-pressed'), auj: b.getAttribute('aria-current'), label: b.getAttribute('aria-label'),
           l: r.width, h: r.height, dedans: r.left >= 0 && r.right <= innerWidth + 0.5 && r.top >= 0 && r.bottom <= innerHeight }; })"""


def iso(d):
    return d.isoformat()


def lundi_de(d):
    return d - timedelta(days=d.weekday())


def cellules(xml: bytes) -> list[list]:
    racine = ET.fromstring(xml)
    rangs = []
    for row in racine.find("m:sheetData", NS):
        rang = []
        for c in row:
            t = c.find("m:is/m:t", NS)
            v = c.find("m:v", NS)
            rang.append(t.text if t is not None else (v.text if v is not None else None))
        rangs.append(rang)
    return rangs


class V5(v4.V4):
    def note5(self, jour, nom_repas, *aliments, prevu=False):
        return [self.db.ajouter(1, self.cat.aliment(c), q, nom_repas, jour, prevu=prevu) for c, q in aliments]

    def jour_affiche(self, page, d, delai_s=10.0):
        """Le jour affiché est ``d`` (attribut posé par l'appli après l'arrivée des données)."""
        self.ecran(page, "jour")
        attendre(page, f"document.querySelector('.screen[data-id=\"jour\"]').dataset.date === '{iso(d)}'", delai_s)

    def bandeau(self, page):
        attendre(page, "document.querySelectorAll('.screen.on #semainier-jours [data-jour-bandeau]').length === 7")
        return page.evaluate(BANDEAU)

    def glisse(self, page, sel, sens):
        """Balayage horizontal du doigt sur l'élément (événements tactiles réels, par CDP) ; sens -1 : vers la gauche
        (jour suivant), +1 : vers la droite (jour précédent). Il part loin du bord gauche (pas le geste du retour)."""
        b = page.locator(sel).bounding_box()
        y = b["y"] + b["height"] / 2
        x0, x1 = (b["x"] + b["width"] * 0.8, b["x"] + b["width"] * 0.2) if sens < 0 else \
            (b["x"] + b["width"] * 0.2, b["x"] + b["width"] * 0.8)
        x0, x1 = max(x0, 60), max(x1, 60)
        cdp = page.context.new_cdp_session(page)
        for i in range(7):
            x = x0 + (x1 - x0) * i / 6
            cdp.send("Input.dispatchTouchEvent", {"type": "touchStart" if i == 0 else "touchMove",
                                                  "touchPoints": [{"x": x, "y": y + i * 0.5}]})
            page.wait_for_timeout(16)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        cdp.detach()

    def ligne_prevue(self, jour):
        return [(x["nom"], x["quantite"], x["repas"], x["prevu"]) for x in self.db.journal_periode(1, jour, jour)]


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Naviguer(V5):
    def test_1_bandeau_semaine_points_et_aujourd_hui(self):
        """Bandeau L M M J V S D de la semaine du jour affiché, aujourd'hui pressé ; un point par jour ; flèches."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                lundi = lundi_de(auj)
                rempli, atteint = lundi - timedelta(days=5), lundi - timedelta(days=4)  # semaine d'avant
                prevu = lundi + timedelta(days=9)  # mercredi de la semaine prochaine (≤ 13 jours devant)
                self.note5(rempli, "midi", (SKYR, 100))
                self.note5(atteint, "midi", (SAUMON, 884))  # 1 812,2 kcal : cible du jour atteinte
                self.note5(prevu, "midi", (SKYR, 200), prevu=True)
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                b = self.bandeau(page)
                self.assertEqual([x["lettre"] for x in b], LETTRES)
                self.assertEqual([x["jour"] for x in b], [iso(lundi + timedelta(days=n)) for n in range(7)])
                moi = next(x for x in b if x["jour"] == iso(auj))
                self.assertEqual((moi["presse"], moi["auj"]), ("true", "date"))
                for x in b:
                    self.assertTrue(x["dedans"], f"{fmt} : {x['jour']} hors de l'écran")
                    self.assertGreaterEqual(x["l"], 40, f"{fmt} : bouton du jour trop étroit")
                    self.assertGreaterEqual(x["h"], 44, f"{fmt} : bouton du jour trop bas")
                    self.assertTrue(x["label"], "jour sans nom lu par VoiceOver")
                expect(page.locator("#vers-aujourdhui")).to_be_hidden()
                for sel in ("#jour-precedent", "#jour-suivant", "#ouvre-calendrier"):  # cibles de 44 px, dans l'écran
                    r = page.locator(sel).bounding_box()
                    self.assertGreaterEqual(min(r["width"], r["height"]), 44, f"{fmt} : {sel}")
                    self.assertTrue(r["x"] >= 0 and r["x"] + r["width"] <= fmt[0] + 0.5, f"{fmt} : {sel} hors de l'écran")
                # semaine d'avant (bandeau glissé vers la droite) : points « rempli » et « cible atteinte » ; le jour
                # affiché recule de 7 jours
                self.glisse(page, "#semainier-jours", +1)
                self.jour_affiche(page, auj - timedelta(days=7))
                b = {x["jour"]: x for x in self.bandeau(page)}
                attendre(page, f"document.querySelector('[data-jour-bandeau=\"{iso(rempli)}\"]').dataset.point === 'rempli'")
                b = {x["jour"]: x for x in self.bandeau(page)}
                self.assertEqual(b[iso(rempli)]["point"], "rempli")
                self.assertEqual(b[iso(atteint)]["point"], "atteinte")
                self.assertIn("cible atteinte", b[iso(atteint)]["label"])
                expect(page.locator("#vers-aujourdhui")).to_be_visible()  # « Aujourd'hui » à un toucher
                # semaine prochaine (bandeau glissé deux fois vers la gauche) : point « prévu »
                self.glisse(page, "#semainier-jours", -1)
                self.jour_affiche(page, auj)
                self.glisse(page, "#semainier-jours", -1)
                self.jour_affiche(page, auj + timedelta(days=7))
                attendre(page, f"document.querySelector('[data-jour-bandeau=\"{iso(prevu)}\"]').dataset.point === 'prevu'")
                b = {x["jour"]: x for x in self.bandeau(page)}
                self.assertIn("prévu", b[iso(prevu)]["label"])
                page.wait_for_timeout(600)
                self.contrastes(page, f"bandeau semaine prochaine {fmt}")
                page.locator("#vers-aujourdhui").tap()
                self.jour_affiche(page, auj)
                # flèches de la date : jour d'avant, jour d'après
                page.locator("#jour-precedent").tap()
                self.jour_affiche(page, auj - timedelta(days=1))
                page.locator("#jour-suivant").tap()
                self.jour_affiche(page, auj)
                self.sans_retour(page, "jour")  # changer de jour ne remplit pas l'historique
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_remonter_deux_semaines_et_balayer(self):
        """Remonter 2 semaines par les flèches, voir ce qui a été mangé, balayer le jour et le bandeau."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                il_y_a_14 = auj - timedelta(days=14)
                self.note5(il_y_a_14, "midi", (SKYR, 100))
                self.note5(il_y_a_14 + timedelta(days=1), "soir", (SAUMON, 100))
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                self.glisse(page, "#semainier-jours", +1)
                self.jour_affiche(page, auj - timedelta(days=7))
                self.glisse(page, "#semainier-jours", +1)
                self.jour_affiche(page, il_y_a_14)
                attendu = re.sub(r"\s", "", page.evaluate(
                    f"new Date('{iso(il_y_a_14)}T12:00:00').toLocaleDateString('fr-FR', "
                    "{ weekday: 'long', day: 'numeric', month: 'long' })"))
                self.assertEqual(re.sub(r"\s", "", page.locator("#t-jour").inner_text()).lower(), attendu.lower())
                expect(page.locator('[data-ouvre-repas="midi"]')).to_contain_text("61")
                # consultation et modification d'un jour passé : le repas s'ouvre, une ligne se retire
                self.ouvre_repas(page, "midi")
                expect(page.locator("#repas-lignes")).to_contain_text("Skyr")
                self.toucher_retour(page, "repas")
                self.jour_affiche(page, il_y_a_14)
                # balayage du jour : vers la gauche, le lendemain ; vers la droite, la veille
                self.glisse(page, "#hub", -1)
                self.jour_affiche(page, il_y_a_14 + timedelta(days=1))
                expect(page.locator('[data-ouvre-repas="soir"]')).to_contain_text("205")
                self.glisse(page, "#anneau", +1)
                self.jour_affiche(page, il_y_a_14)
                # balayage du bandeau : une semaine plus tard
                self.glisse(page, "#semainier-jours", -1)
                self.jour_affiche(page, il_y_a_14 + timedelta(days=7))
                self.sans_retour(page, "jour")
                # retour visible en moins de 100 ms : la date et le bandeau suivent le doigt avant l'arrivée des données
                retenues = []

                def retient(route):
                    retenues.append(route)
                page.route("**/api/jour?*", retient)
                page.locator("#jour-suivant").tap()
                page.wait_for_timeout(100)
                cible = il_y_a_14 + timedelta(days=8)
                self.assertEqual(page.evaluate("document.querySelector('[data-jour-bandeau][aria-pressed=\"true\"]').dataset.jourBandeau"),
                                 iso(cible))
                self.assertEqual(page.evaluate("document.querySelector('#t-jour').textContent.trim().toLowerCase()"),
                                 page.evaluate(f"new Date('{iso(cible)}T12:00:00').toLocaleDateString('fr-FR', "
                                               "{ weekday: 'long', day: 'numeric', month: 'long' })").lower())
                for r in retenues:
                    r.continue_()
                page.unroute("**/api/jour?*")
                self.jour_affiche(page, cible)
                page.locator("#vers-aujourdhui").tap()
                self.jour_affiche(page, auj)
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_4_reduire_les_animations(self):
        """Changer de jour glisse le contenu ; rien ne bouge avec « réduire les animations »."""
        for reduit, attendu in (("no-preference", True), ("reduce", False)):
            with self.subTest(reduit=reduit):
                self.remise()
                ctx, page, erreurs = self.ouvrir_v4(FORMATS[1], reduced_motion=reduit)
                page.goto(self.base + "/")
                self.jour_affiche(page, aujourdhui())
                page.wait_for_timeout(1200)
                page.locator("#jour-precedent").tap()
                page.wait_for_timeout(60)
                n = page.evaluate("document.querySelector('.screen.on').getAnimations({ subtree: true }).length")
                self.assertEqual(n > 0, attendu, f"{reduit} : {n} animation(s)")
                self.jour_affiche(page, aujourdhui() - timedelta(days=1))
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_3_calendrier_du_mois(self):
        """Toucher la date ouvre le calendrier du mois ; un jour touché s'ouvre ; les jours trop loin sont coupés."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                vieux = auj - timedelta(days=20)
                self.note5(vieux, "matin", (SKYR, 100))
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                page.locator("#ouvre-calendrier").tap()
                s = self.retour_affiche(page, "calendrier")
                mois = page.evaluate(f"new Date('{iso(auj)}T12:00:00').toLocaleDateString('fr-FR', "
                                     "{ month: 'long', year: 'numeric' })")
                expect(page.locator("#calendrier-titre")).to_have_text(re.compile(mois, re.I))
                expect(page.locator(f'[data-jour-calendrier="{iso(auj)}"]')).to_have_attribute("aria-current", "date")
                loin = auj + timedelta(days=14)
                if loin.month == auj.month:
                    expect(page.locator(f'[data-jour-calendrier="{iso(loin)}"]')).to_be_disabled()
                if vieux.month != auj.month:
                    page.locator("#calendrier-precedent").tap()
                case = page.locator(f'[data-jour-calendrier="{iso(vieux)}"]')
                expect(case).to_have_attribute("data-point", "rempli")
                page.wait_for_timeout(600)
                self.contrastes(page, f"calendrier {fmt}")
                case.tap()
                self.jour_affiche(page, vieux)
                expect(page.locator('[data-ouvre-repas="matin"]')).to_contain_text("61")
                self.sans_retour(page, "jour")  # le calendrier ne reste pas derrière le jour choisi
                page.locator("#ouvre-calendrier").tap()
                self.ecran(page, "calendrier")
                page.locator("#calendrier-aujourdhui").tap()
                self.jour_affiche(page, auj)
                del s
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Planifier(V5):
    def test_1_un_repas_jeudi_prochain_vu_dans_semaine(self):
        """Planifier un repas jeudi prochain, le voir pointillé « prévu » dans le jour, puis dans la vue Semaine."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                jeudi = lundi_de(auj) + timedelta(days=7 + 3)
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                self.glisse(page, "#semainier-jours", -1)  # la semaine prochaine
                self.jour_affiche(page, auj + timedelta(days=7))
                page.locator(f'[data-jour-bandeau="{iso(jeudi)}"]').tap()
                self.jour_affiche(page, jeudi)
                expect(page.locator("#invitation")).to_contain_text("prévu")
                expect(page.locator("#reste-libelle")).to_have_text("à prévoir")
                expect(page.locator("#puce-prevu")).to_be_visible()
                self.ouvre_repas(page, "midi")
                page.locator("#faim-ajouter").tap()
                self.ecran(page, "ajout")
                s = self.choisit(page, "skyr", SKYR)
                expect(page.locator('[data-repas="midi"]')).to_have_attribute("aria-pressed", "true")
                page.fill("#quantite", "150")
                s.get_by_role("button", name="Ajouter", exact=True).tap()
                a = self.ecran(page, "ajoute")
                expect(page.locator("#t-ajoute")).to_have_text("C'est prévu.")
                expect(page.locator("#ajoute-texte")).to_contain_text("le jour venu")
                self.assertEqual(self.ligne_prevue(jeudi), [("Skyr, nature", 150.0, "midi", True)])
                self.assertEqual(page.locator(".moment").count(), 0)  # rien à fêter pour un jour à venir
                a.get_by_role("button", name=re.compile("^Terminer ")).tap()
                self.jour_affiche(page, jeudi)
                ligne = page.locator('[data-ouvre-repas="midi"]')
                expect(ligne).to_have_class(re.compile(r"\bprevu\b"))
                expect(ligne).to_contain_text("prévu")
                bord = page.evaluate("getComputedStyle(document.querySelector('[data-ouvre-repas=\"midi\"]')).borderTopStyle")
                self.assertEqual(bord, "dashed")  # trait pointillé
                attendre(page, f"document.querySelector('[data-jour-bandeau=\"{iso(jeudi)}\"]').dataset.point === 'prevu'")
                # vue Semaine : la semaine prochaine, le jeudi porte le repas prévu
                self.onglet(page, "Semaine")
                self.ecran(page, "semaine")
                expect(page.locator("#semaine-liste .ligne")).to_have_count(7)
                expect(page.locator("#barres rect")).to_have_count(7)
                page.locator("#semaine-apres").tap()
                carte = page.locator(f'[data-jour-carte="{iso(jeudi)}"]')
                expect(carte).to_contain_text("Skyr")
                expect(carte).to_contain_text("prévu")
                # barre du jour : data-jour-barre (data-jour est le bouton qui ouvre le jour, déjà touché par d'autres tests)
                expect(page.locator(f'#barres rect[data-jour-barre="{iso(jeudi)}"]')).to_have_class(re.compile(r"\bprevu\b"))
                page.wait_for_timeout(600)
                self.contrastes(page, f"semaine prochaine {fmt}")
                # « Copier vers… » depuis la vue Semaine
                carte.get_by_role("button", name=re.compile("Copier")).tap()
                self.ecran(page, "copie")
                expect(page.locator("#copie-source")).to_contain_text("Midi")
                self.toucher_retour(page, "copie")
                self.ecran(page, "semaine")
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_semaine_d_avant_et_copie_vers_demain(self):
        """La semaine d'avant se voit en sept cartes ; un repas s'y copie vers demain, « Annuler » sur la semaine."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                lundi_avant = lundi_de(auj) - timedelta(days=7)
                mardi_avant = lundi_avant + timedelta(days=1)
                self.note5(mardi_avant, "midi", (SAUMON, 150), (RIZ, 200))
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour")
                self.onglet(page, "Semaine")
                self.ecran(page, "semaine")
                page.locator("#semaine-avant").tap()
                expect(page.locator("#t-semaine")).to_contain_text("dernière")
                carte = page.locator(f'[data-jour-carte="{iso(mardi_avant)}"]')
                expect(carte).to_contain_text("Saumon, Riz basmati")
                expect(page.locator("#moyenne")).not_to_have_text("—")
                carte.get_by_role("button", name=re.compile("Copier")).tap()
                self.ecran(page, "copie")
                expect(page.locator('[data-copie-rapide="demain"]')).to_have_attribute("aria-pressed", "true")
                page.locator("#copier").tap()
                self.ecran(page, "semaine")
                expect(page.locator("#toast")).to_be_visible()
                demain = auj + timedelta(days=1)
                attendre(page, f"!!document.querySelector('[data-jour-carte=\"{iso(demain)}\"]')")  # la semaine de demain
                expect(page.locator(f'[data-jour-carte="{iso(demain)}"]')).to_contain_text("Saumon")
                self.assertEqual([x[3] for x in self.ligne_prevue(demain)], [True, True])  # demain : prévu
                page.locator("#toast-annuler").tap()
                expect(page.locator("#toast-texte")).to_have_text("Copie annulée")
                self.assertEqual(self.ligne_prevue(demain), [])
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_3_tu_as_bien_mange_ca(self):
        """Le jour venu, un repas prévu compte, et l'appli demande doucement : Oui, ou Modifier (quantité)."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                self.note5(auj, "midi", (SAUMON, 150), prevu=True)
                self.note5(auj, "soir", (SKYR, 200), prevu=True)
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                carte = page.locator("#a-confirmer")
                expect(carte).to_be_visible()
                expect(carte).to_contain_text("Tu as bien mangé ça ?")
                expect(carte).to_contain_text("Saumon")
                expect(page.locator("#reste")).to_have_text(re.compile(r"1\s?383"))  # 1 812 − 307,5 − 122 : ils comptent
                page.wait_for_timeout(600)
                self.contrastes(page, f"à confirmer {fmt}")
                carte.locator('[data-confirmer="midi"]').tap()
                attendre(page, "!document.querySelector('[data-confirmer=\"midi\"]')")
                self.assertEqual([x[3] for x in self.ligne_prevue(auj) if x[2] == "midi"], [False])
                # annulation possible : « Annuler » juste après « Oui », comme après une copie
                expect(page.locator("#toast")).to_be_visible()
                expect(page.locator("#toast-texte")).to_contain_text("midi")
                page.locator("#toast-annuler").tap()
                expect(page.locator('[data-confirmer="midi"]')).to_be_visible()
                expect(page.locator("#toast-texte")).to_have_text("Confirmation annulée")
                self.assertEqual([x[3] for x in self.ligne_prevue(auj) if x[2] == "midi"], [True])
                carte.locator('[data-confirmer="midi"]').tap()
                expect(page.locator('[data-confirmer="midi"]')).to_have_count(0)
                self.assertEqual([x[3] for x in self.ligne_prevue(auj) if x[2] == "midi"], [False])
                carte.locator('[data-modifier="soir"]').tap()
                self.ecran(page, "repas")
                champ = page.locator("#confirmer-lignes input").first
                expect(champ).to_have_value("200")
                champ.fill("150")
                page.locator("#confirmer-repas").tap()
                attendre(page, "document.querySelector('#repas-confirmer').hidden")
                self.assertEqual([(x[1], x[3]) for x in self.ligne_prevue(auj) if x[2] == "soir"], [(150.0, False)])
                self.toucher_retour(page, "repas")
                self.jour_affiche(page, auj)
                expect(page.locator("#a-confirmer")).to_be_hidden()
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class ExporterPasseEtFutur(V5):
    def test_1_excel_et_csv_des_jours(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                passe, futur = auj - timedelta(days=3), auj + timedelta(days=5)
                self.note5(passe, "midi", (SKYR, 100))
                self.note5(futur, "soir", (SAUMON, 150), prevu=True)
                self.db.ajouter_pesee(1, 85.2, passe)
                self.db.ecrire_sante(1, {auj - timedelta(days=2): {"pas": 9001, "energie_active_kcal": 420}})
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.add_init_script("delete Navigator.prototype.share; delete Navigator.prototype.canShare;")
                page.goto(self.base + "/")
                self.ecran(page, "jour")
                self.onglet(page, "Moi")
                self.ecran(page, "moi").get_by_role("button", name=re.compile("Exporter")).tap()
                s = self.ecran(page, "export")
                page.fill("#export-du", iso(auj - timedelta(days=7)))
                page.fill("#export-au", iso(auj + timedelta(days=7)))
                expect(page.locator("#export-apercu")).to_contain_text("dont 1 prévue")
                expect(page.locator("#export-apercu")).to_contain_text("3 jours")
                s.get_by_role("button", name="Excel").tap()
                with page.expect_download() as tele:
                    s.get_by_role("button", name="Exporter", exact=True).tap()
                with zipfile.ZipFile(io.BytesIO(Path(tele.value.path()).read_bytes())) as z:
                    journal = cellules(z.read("xl/worksheets/sheet1.xml"))
                    jours = cellules(z.read("xl/worksheets/sheet3.xml"))
                self.assertEqual(journal[0][-1], "Prévu")
                self.assertEqual([(r[3], r[-1]) for r in journal[1:]], [("Skyr, nature", None), ("Saumon, cuit au four", "oui")])
                self.assertEqual(len(jours), 1 + 3)
                self.assertIn("Pas", jours[0])
                pas = jours[0].index("Pas")
                self.assertEqual([r[pas] for r in jours[1:]], [None, "9001", None])
                # CSV : une ligne par jour
                s.get_by_role("button", name="CSV").tap()
                s.get_by_role("button", name="Jours", exact=True).tap()
                with page.expect_download() as tele:
                    s.get_by_role("button", name="Exporter", exact=True).tap()
                self.assertTrue(tele.value.suggested_filename.startswith("merlin_jours_"))
                rangs = Path(tele.value.path()).read_bytes().decode("utf-8-sig").splitlines()
                self.assertIn("Poids (kg)", rangs[0])
                self.assertEqual(len(rangs), 1 + 3)
                self.assertTrue(rangs[-1].startswith(futur.strftime("%d/%m/%Y")))
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class CiblesDesMacros(V5):
    def test_1_reglables_en_grammes_ou_en_pourcentage(self):
        """Q2 : par défaut lipides 1 g/kg de poids visé (77 g), glucides le reste ; 30 % de lipides se règlent dans
        Moi → Objectif et le hub du jour suit ; l'infobulle explique le calcul."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour")
                self.onglet(page, "Moi")
                self.ecran(page, "moi").get_by_role("button", name=re.compile("Objectif")).tap()
                s = self.ecran(page, "calculdetail")
                expect(page.locator("#macro-lipides-g")).to_have_text(re.compile(r"77\s*g"))
                expect(page.locator("#macro-glucides-g")).to_have_text(re.compile(r"141\s*g"))
                expect(page.locator('[data-macro-mode="lipides:auto"]')).to_have_attribute("aria-pressed", "true")
                page.locator('[data-macro-mode="lipides:pct"]').tap()
                page.fill("#macro-lipides", "30")
                page.locator("#macro-lipides").press("Enter")
                expect(page.locator("#macro-lipides-g")).to_have_text(re.compile(r"60\s*g"))
                # 60 g s'affichent avant l'écriture ; la base se lit quand l'écran dit « Enregistré » (la dernière
                # écriture est revenue), pas avant (relecture t_465fa83e, I4 : seconde passe entière de t_62705c22)
                expect(page.locator("#macros-etat")).to_contain_text("Enregistré")
                p = self.db.lire_profil(1)
                self.assertEqual(p["macros"]["lipides"], {"mode": "pct", "valeur": 30})
                s.locator("[data-info]").tap()
                feuille = page.locator("#infobulle")
                expect(feuille).to_contain_text("1 g par kg de poids visé")
                expect(feuille).to_contain_text("protéines d'abord")
                page.locator("#fermer-infobulle").tap()
                page.wait_for_timeout(600)
                self.contrastes(page, f"objectif et macros {fmt}")
                self.toucher_retour(page, "calculdetail")
                self.toucher_retour(page, "moi")
                self.ecran(page, "jour")
                page.wait_for_timeout(1100)
                self.assertRegex(self.pastilles(page)["lipides"]["texte"], r"0\s*/\s*60\s*g")
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class JetonSante(V5):
    def test_1_remplacer_et_revoquer_demandent_confirmation(self):
        """Q3 : la confirmation dit la conséquence ; « Garder » ne change rien ; confirmer agit."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                self.db.creer_jeton_sante(1)
                avant = self.db.etat_sante(1)["jeton"]["cree_le"]
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour")
                self.onglet(page, "Moi")
                self.ecran(page, "moi").get_by_role("button", name=re.compile("Apple Santé")).tap()
                self.ecran(page, "sante")
                page.locator("#sante-revoquer").tap()
                c = page.locator("#sante-confirmation")
                expect(c).to_be_visible()
                expect(c).to_contain_text("l'iPhone n'enverra plus rien tant que")
                expect(page.locator("#sante-revoquer")).to_be_hidden()  # une seule décision à la fois
                page.wait_for_timeout(600)
                self.contrastes(page, f"confirmation du jeton {fmt}")
                page.locator("#sante-garder").tap()
                expect(c).to_be_hidden()
                self.assertIsNotNone(self.db.etat_sante(1)["jeton"])  # rien n'a changé
                page.locator("#sante-revoquer").tap()
                page.locator("#sante-confirmer").tap()
                attendre(page, "!document.querySelector('#sante-creer').hidden")
                self.assertIsNone(self.db.etat_sante(1)["jeton"])
                page.locator("#sante-creer").tap()  # créer : pas de confirmation (rien n'est coupé)
                expect(page.locator("#sante-jeton-bloc")).to_be_visible()
                premier = page.locator("#sante-jeton").inner_text()
                page.locator("#sante-remplacer").tap()
                expect(c).to_contain_text("l'iPhone n'enverra plus rien tant que")
                expect(page.locator("#sante-jeton-bloc")).to_be_hidden()  # l'ancien jeton ne reste pas affiché
                page.locator("#sante-confirmer").tap()
                expect(page.locator("#sante-jeton-bloc")).to_be_visible()
                self.assertNotEqual(page.locator("#sante-jeton").inner_text(), premier)
                self.assertNotEqual(self.db.etat_sante(1)["jeton"]["cree_le"], None)
                del avant
                self.assertEqual(erreurs, [])
                ctx.close()


if __name__ == "__main__":
    unittest.main()
