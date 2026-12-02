"""Parcours navigateur du lot web v6 (demandes de Meddy, Telegram du 01/12/2026), aux formats de l'iPhone de Meddy
(430 × 932) et du plus petit iPhone visé (375 × 812).

1. Un aliment d'un repas : le toucher ouvre sa fiche (quantité, kcal, P/L/G, source ; quantité, repas et jour
   modifiables) ; le balayer vers la gauche révèle « Supprimer » (balayage complet : supprimé), avec « Supprimé ·
   Annuler » 5 s ; l'appui long ouvre un menu (Modifier, Dupliquer, Déplacer vers…, Supprimer). Tirer vers le bas sur
   l'écran du jour l'actualise. Chaque geste a une alternative visible : la ligne se touche (fiche), « Supprimer » est
   sur chaque ligne, la fiche fait tout ce que fait le menu, l'onglet « Jour » touché sur le jour l'actualise.
2. L'anneau se dévoile pas à pas : l'écart (« à manger », « au-dessus »), puis le mangé, puis l'objectif, puis
   l'écart de nouveau ; des points disent le niveau ; VoiceOver l'entend ; rien ne bouge avec « réduire les animations ».
3. Scan d'un plat par photo : bouton appareil photo dans l'ajout et dans le repas ; un faux fournisseur dans les
   essais (aucun appel réel) ; vérification (quantité, remplacer, retirer, ajouter, total en direct), « Enregistrer au
   <repas> », annulation ; sans fournisseur : « Scan photo pas encore activé » et la recherche.
4. Rattraper un excès : proposé une fois, plan sur 2 à 4 jours ; accepté, les objectifs sont ajustés et visibles ;
   « Annuler » défait. Règle et libellés de Fable (carte t_09b2930e ; correctifs v6, carte t_80e4c39d).

  cd web && PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_parcours_v6 -v
"""
import re
import struct
import unittest
import zlib
from datetime import timedelta

from merlin_web import calcul

from . import test_parcours_v5 as v5  # module : ses classes de test ne doivent pas être rejouées ici
from .test_parcours_v2 import SANS_NAVIGATEUR, attendre, sync_playwright
from .test_parcours_v3 import aujourdhui

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None

FORMATS = v5.FORMATS
SAUMON, RIZ, SKYR, LAITUE = "ciqual:26037", "ciqual:9125", "ciqual:19024", "ciqual:20031"
PERDRE = dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger", objectif="perdre", poids_vise_kg=77)
GARDER = dict(PERDRE, objectif="garder", poids_vise_kg=None)  # cible 2 530 kcal, métabolisme 1 840
NOMBRE = r"[\s\u202f\u00a0]?"  # séparateur des milliers de fr-FR

# taille réellement touchée (elementFromPoint à ±21 px du centre, skill merlin-web-essais-navigateur)
CIBLE_44 = """(sel) => [...document.querySelectorAll(sel)].filter((e) => e.getClientRects().length && !e.closest('[hidden]'))
  .map((e) => { const r = e.getBoundingClientRect(), cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    const ok = (x, y) => { const t = document.elementFromPoint(x, y); return !!t && (t === e || e.contains(t)); };
    return { nom: (e.getAttribute('aria-label') || e.textContent).trim().slice(0, 40), l: r.width, h: r.height,
             touche: ok(cx - 21, cy) && ok(cx + 21, cy) && ok(cx, cy - 21) && ok(cx, cy + 21) }; })"""


def num(n):
    """Motif d'un entier affiché en français (« 1 505 »)."""
    return f"{n:,}".replace(",", NOMBRE)


def png(largeur=64, hauteur=48):
    """Une vraie image PNG (unie), lue par le navigateur comme une photo."""
    def bloc(type_, donnees):
        return struct.pack(">I", len(donnees)) + type_ + donnees + struct.pack(">I", zlib.crc32(type_ + donnees))
    brut = b"".join(b"\x00" + bytes((200, 120, 80)) * largeur for _ in range(hauteur))
    return (b"\x89PNG\r\n\x1a\n" + bloc(b"IHDR", struct.pack(">IIBBBBB", largeur, hauteur, 8, 2, 0, 0, 0))
            + bloc(b"IDAT", zlib.compress(brut)) + bloc(b"IEND", b""))


class Faux:
    """Faux fournisseur de reconnaissance : la sortie donnée, les appels comptés ; aucune image gardée."""
    nom = "faux"

    def __init__(self, sortie):
        self.sortie, self.appels = sortie, []

    def actif(self):
        return True

    def reconnaitre(self, image, type_mime):
        self.appels.append((len(image), type_mime, image[:3]))
        return self.sortie


class V6(v5.V5):
    def setUp(self):
        super().setUp()
        with self.db.reserve.connexion() as cx, cx:
            for t in ("journal_corbeille", "rattrapage"):
                cx.execute(f"DELETE FROM {t} WHERE 1 = 1")
        self.srv.reconnaissance = None

    def profil(self, reglage):
        r = calcul.valider_reglage(reglage)
        self.db.ecrire_profil(1, r, calcul.calculer(r, aujourdhui()), jour=aujourdhui() - timedelta(days=40))

    def ligne(self, page, nom):
        return page.locator(".screen.on #repas-lignes .ligne[data-ligne]").filter(has_text=nom)

    def notees(self, jour=None):
        jour = jour or aujourdhui()
        return [(x["nom"], x["quantite"], x["repas"], x["jour"]) for x in self.db.journal_periode(1, jour, jour)]

    @staticmethod
    def doigt(page, points, pause=16, tenir=0):
        """Geste du doigt par CDP : toucher au premier point, glisser par les suivants, lever ; ``tenir`` ms avant de
        lever (appui long)."""
        cdp = page.context.new_cdp_session(page)
        for i, (x, y) in enumerate(points):
            cdp.send("Input.dispatchTouchEvent", {"type": "touchStart" if i == 0 else "touchMove",
                                                  "touchPoints": [{"x": x, "y": y}]})
            page.wait_for_timeout(pause)
        if tenir:
            page.wait_for_timeout(tenir)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        cdp.detach()

    def balaie(self, page, loc, part, pas=8):
        """Balayage vers la gauche de ``part`` de la largeur de la ligne, parti de son bord droit (90 %)."""
        b = loc.bounding_box()
        x0, y = b["x"] + b["width"] * 0.9, b["y"] + b["height"] / 2
        dx = -b["width"] * part
        self.doigt(page, [(x0 + dx * i / pas, y + i * 0.3) for i in range(pas + 1)])

    def appui_long(self, page, loc, ms=700):
        b = loc.bounding_box()
        self.doigt(page, [(b["x"] + b["width"] * 0.4, b["y"] + b["height"] / 2)], tenir=ms)

    def cibles(self, page, sel, quoi):
        """Zone réellement touchée de 44 px (règle du dépôt, preuves lot-web-v5/essais/audit_ux.py) : le doigt à ±21 px
        du centre tombe encore sur la cible ; une petite pastille s'agrandit par un pseudo-élément, sans que le dessin
        bouge."""
        mesures = page.evaluate(CIBLE_44, sel)
        self.assertTrue(mesures, f"{quoi} : aucune cible trouvée ({sel})")
        for c in mesures:
            self.assertTrue(c["touche"], f"{quoi} : {c['nom']} ne se touche pas sur 44 px ({c['l']:.0f}×{c['h']:.0f})")

    def toast(self, page, texte):
        expect(page.locator("#toast")).to_be_visible()
        expect(page.locator("#toast-texte")).to_contain_text(texte)
        expect(page.locator("#toast-annuler")).to_be_visible()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class AlimentDuRepas(V6):
    def test_1_toucher_ouvre_la_fiche_et_change_la_quantite(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                self.note5(auj, "midi", (SAUMON, 150), (RIZ, 100))
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                s = self.ouvre_repas(page, "midi")
                self.cibles(page, ".screen.on #repas-lignes .ouvre-aliment, .screen.on #repas-lignes .retirer", f"repas {fmt}")
                self.ligne(page, "Saumon").locator(".ouvre-aliment").tap()
                f = self.ecran(page, "aliment")
                expect(f.locator("#t-aliment")).to_have_text("Saumon, cuit au four")
                expect(page.locator("#aliment-quantite")).to_have_value("150")
                expect(page.locator("#aliment-kcal")).to_have_text("308")
                expect(page.locator("#aliment-prot")).to_have_text(re.compile(r"^33,8$|^34$"))
                expect(page.locator("#aliment-source")).to_contain_text("Ciqual")
                expect(f.locator('[data-aliment-repas="midi"]')).to_have_attribute("aria-pressed", "true")
                expect(page.locator("#aliment-jour")).to_have_value(auj.isoformat())
                self.assertEqual(self.principaux(page), ["Enregistrer"])  # une seule action principale
                page.wait_for_timeout(600)
                self.contrastes(page, f"fiche {fmt}")
                self.cibles(page, ".screen.on [data-aliment-repas], .screen.on .bas button", f"fiche {fmt}")
                page.locator("#aliment-quantite").fill("200")
                expect(page.locator("#aliment-kcal")).to_have_text("410")  # en direct, du catalogue enregistré
                page.locator("#aliment-enregistrer").tap()
                s = self.ecran(page, "repas")
                expect(self.ligne(page, "Saumon")).to_contain_text("200 g")
                self.toast(page, "Enregistré")
                self.assertIn(("Saumon, cuit au four", 200.0, "midi", auj.isoformat()), self.notees())
                self.toucher_retour(page, "repas")
                self.jour_affiche(page, auj)
                expect(page.locator("#reste")).to_have_text(re.compile("^" + num(1272) + "$"))  # 1 812 − 410 − 130
                # repas et jour : la ligne passe au soir d'hier ; « Annuler » la ramène
                hier = auj - timedelta(days=1)
                self.ouvre_repas(page, "midi")
                self.ligne(page, "Saumon").locator(".ouvre-aliment").tap()
                self.ecran(page, "aliment")
                page.locator('[data-aliment-repas="soir"]').tap()
                page.locator("#aliment-jour").fill(hier.isoformat())
                page.locator("#aliment-enregistrer").tap()
                self.ecran(page, "repas")
                expect(self.ligne(page, "Saumon")).to_have_count(0)
                self.toast(page, "Déplacé")
                self.assertIn(("Saumon, cuit au four", 200.0, "soir", hier.isoformat()), self.notees(hier))
                page.locator("#toast-annuler").tap()
                expect(self.ligne(page, "Saumon")).to_have_count(1)
                self.assertIn(("Saumon, cuit au four", 200.0, "midi", auj.isoformat()), self.notees())
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_balayer_pour_supprimer_puis_annuler(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                self.note5(auj, "midi", (SAUMON, 150), (RIZ, 100))
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ouvre_repas(page, "midi")
                saumon = self.ligne(page, "Saumon")
                bouton = saumon.locator(".supprimer-revele")
                expect(bouton).to_be_hidden()
                # le contenu suit le doigt tout de suite (retour visible < 100 ms) : relevé pendant le geste
                b = saumon.bounding_box()
                cdp = page.context.new_cdp_session(page)
                x, y = b["x"] + b["width"] * 0.7, b["y"] + b["height"] / 2
                cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
                cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x - 40, "y": y}]})
                decale = page.evaluate("(n) => [...document.querySelectorAll('.screen.on #repas-lignes .ligne')]"
                                       ".find((l) => l.textContent.includes(n)).querySelector('.ligne-glisse').style.transform",
                                       "Saumon")
                self.assertIn("translateX(-", decale)
                for k in range(2, 6):
                    cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x - 20 * k - 40, "y": y}]})
                    page.wait_for_timeout(16)
                cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
                cdp.detach()
                expect(bouton).to_be_visible()  # révélé, rouge, comme Mail et Rappels
                r = bouton.bounding_box()
                self.assertTrue(r["x"] + r["width"] <= fmt[0] + 0.5 and r["width"] >= 44, r)
                self.ecran(page, "repas")  # le geste appartient à la ligne : pas de retour, pas de changement de jour
                bouton.tap()
                expect(saumon).to_have_count(0)
                self.assertEqual([x[0] for x in self.notees()], ["Riz basmati, cuit, sans sel ajouté"])
                self.toast(page, "Supprimé")
                page.locator("#toast-annuler").tap()
                expect(self.ligne(page, "Saumon")).to_have_count(1)
                self.assertEqual(sorted(x[0] for x in self.notees()), ["Riz basmati, cuit, sans sel ajouté",
                                                                       "Saumon, cuit au four"])
                # balayage complet : supprimé d'un geste ; le bandeau part après 5 s, la suppression reste
                self.balaie(page, self.ligne(page, "Riz"), 0.8)
                expect(self.ligne(page, "Riz")).to_have_count(0)
                self.toast(page, "Supprimé")
                page.wait_for_timeout(5600)
                self.assertFalse(page.locator("#toast-annuler").is_visible())
                self.assertEqual([x[0] for x in self.notees()], ["Saumon, cuit au four"])
                # l'alternative visible : « Supprimer » sur chaque ligne (VoiceOver)
                self.ligne(page, "Saumon").get_by_role("button", name="Supprimer Saumon, cuit au four").tap()
                expect(page.locator("#repas-faim")).to_be_visible()
                self.toast(page, "Supprimé")
                page.locator("#toast-annuler").tap()
                expect(self.ligne(page, "Saumon")).to_have_count(1)
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_3_appui_long_menu_contextuel(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                self.note5(auj, "midi", (SAUMON, 150), (RIZ, 100))
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ouvre_repas(page, "midi")
                menu = page.locator("#menu-aliment")
                self.appui_long(page, self.ligne(page, "Riz"))
                expect(menu).to_be_visible()
                self.ecran(page, "repas")  # l'appui long n'ouvre pas la fiche
                expect(menu.locator("h2")).to_contain_text("Riz basmati")
                self.assertEqual([t.strip() for t in menu.locator("[data-menu]").all_text_contents()],
                                 ["Modifier", "Dupliquer", "Déplacer vers…", "Supprimer"])
                page.wait_for_timeout(400)
                self.cibles(page, "#menu-aliment button", f"menu {fmt}")
                menu.locator('[data-menu="dupliquer"]').tap()
                expect(menu).to_be_hidden()
                expect(self.ligne(page, "Riz")).to_have_count(2)
                self.toast(page, "Dupliqué")
                page.locator("#toast-annuler").tap()
                expect(self.ligne(page, "Riz")).to_have_count(1)
                self.assertEqual(len(self.notees()), 2)
                # Déplacer vers… : les autres repas du jour
                self.appui_long(page, self.ligne(page, "Riz"))
                menu.locator('[data-menu="deplacer"]').tap()
                expect(menu.locator("[data-deplacer]")).to_have_count(3)
                menu.locator('[data-deplacer="soir"]').tap()
                expect(menu).to_be_hidden()
                expect(self.ligne(page, "Riz")).to_have_count(0)
                self.toast(page, "Déplacé")
                self.assertIn(("Riz basmati, cuit, sans sel ajouté", 100.0, "soir", auj.isoformat()), self.notees())
                page.locator("#toast-annuler").tap()
                expect(self.ligne(page, "Riz")).to_have_count(1)
                # Modifier : la fiche ; Supprimer : supprimé, avec « Annuler »
                self.appui_long(page, self.ligne(page, "Saumon"))
                menu.locator('[data-menu="modifier"]').tap()
                self.ecran(page, "aliment")
                expect(page.locator("#t-aliment")).to_have_text("Saumon, cuit au four")
                self.toucher_retour(page, "aliment")
                self.ecran(page, "repas")
                self.appui_long(page, self.ligne(page, "Saumon"))
                menu.locator('[data-menu="supprimer"]').tap()
                expect(self.ligne(page, "Saumon")).to_have_count(0)
                self.toast(page, "Supprimé")
                # un toucher court ouvre la fiche, jamais le menu
                self.ligne(page, "Riz").locator(".ouvre-aliment").tap()
                self.ecran(page, "aliment")
                expect(menu).to_be_hidden()
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Anneau(V6):
    def niveau(self, page, texte, libelle, n):
        expect(page.locator("#reste")).to_have_text(re.compile("^" + texte + "$"))
        expect(page.locator("#reste-libelle")).to_have_text(libelle)
        expect(page.locator("#anneau")).to_have_attribute("data-niveau", str(n))
        self.assertEqual(page.evaluate("[...document.querySelectorAll('#anneau .niveaux i')].map((i) => i.classList.contains('on'))"),
                         [k == n for k in range(3)])

    def test_1_trois_touchers(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                self.note5(auj, "midi", (SAUMON, 150))  # 307,5 kcal ; cible 1 812,25
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                anneau = page.locator("#anneau")
                self.niveau(page, num(1505), "à manger", 0)
                self.assertEqual(anneau.evaluate("(e) => e.tagName"), "BUTTON")
                self.assertRegex(anneau.get_attribute("aria-label"), r"1\s?505 kcal à manger")
                anneau.tap()
                self.niveau(page, "308", "mangées", 1)
                expect(page.locator("#annonce")).to_contain_text("308 kcal mangées")
                self.assertRegex(anneau.get_attribute("aria-label"), "308 kcal mangées")
                anneau.tap()
                self.niveau(page, num(1812), "objectif du jour", 2)
                expect(page.locator("#annonce")).to_contain_text("objectif")
                anneau.tap()
                self.niveau(page, num(1505), "à manger", 0)
                self.jour_affiche(page, auj)  # toucher l'anneau ne change pas de jour
                page.wait_for_timeout(600)
                self.contrastes(page, f"anneau {fmt}")
                ctx.close()
                # au-dessus de l'objectif : l'écart, puis le mangé ; rien ne s'anime avec « réduire les animations »
                self.note5(auj, "soir", (SAUMON, 800))
                ctx, page, erreurs2 = self.ouvrir_v4(fmt, reduced_motion="reduce")
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                self.niveau(page, num(135), "au-dessus", 0)  # 307,5 + 1 640 − 1 812,25
                self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('#anneau .centre')).transitionDuration"
                                               ".split(',').every((d) => parseFloat(d) === 0)"), True)
                page.locator("#anneau").tap()
                self.niveau(page, num(1948), "mangées", 1)
                self.assertEqual(erreurs + erreurs2, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class TirerPourActualiser(V6):
    def test_1_tirer_vers_le_bas(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                auj = aujourdhui()
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                expect(page.locator("#reste")).to_have_text(re.compile("^" + num(1812) + "$"))
                self.note5(auj, "midi", (SAUMON, 150))  # noté ailleurs (autre appareil)
                b = page.locator("#semainier").bounding_box()
                x, y = fmt[0] / 2, b["y"] + b["height"] + 30
                self.doigt(page, [(x, y + k * 22) for k in range(9)], pause=24)
                expect(page.locator("#reste")).to_have_text(re.compile("^" + num(1505) + "$"))
                expect(page.locator("#annonce")).to_contain_text("actualisé")
                self.jour_affiche(page, auj)
                # alternative visible : l'onglet « Jour », touché sur le jour, l'actualise aussi
                self.note5(auj, "soir", (RIZ, 100))
                self.onglet(page, "Jour")
                expect(page.locator("#reste")).to_have_text(re.compile("^" + num(1374) + "$"))
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class ScanPhoto(V6):
    SORTIE = [{"nom": "saumon", "quantite": 150, "unite": "g", "confiance": 0.9},
              {"nom": "riz basmati", "quantite": 180, "unite": "g", "confiance": 0.7}]

    def prend_photo(self, page, bouton):
        with page.expect_file_chooser() as choix:
            page.locator(bouton).tap()
        fichier = choix.value
        self.assertEqual(fichier.element.get_attribute("capture"), "environment")  # caméra directe sur iPhone
        self.assertEqual(fichier.element.get_attribute("accept"), "image/*")
        fichier.set_files(files=[{"name": "plat.png", "mimeType": "image/png", "buffer": png()}])

    def test_1_sans_fournisseur(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour").locator(".plus").tap()
                s = self.ecran(page, "ajout")
                bouton = s.locator("#ouvre-photo")
                expect(bouton).to_be_visible()  # visible même sans fournisseur
                expect(bouton).to_have_attribute("aria-label", "Photo d'un plat")
                bouton.tap()
                p = self.ecran(page, "photo")
                expect(p.locator("#photo-inactif")).to_be_visible()
                expect(p.locator("#photo-inactif")).to_contain_text("Scan photo pas encore activé")
                expect(p.locator("#photo-verif")).to_be_hidden()
                self.assertEqual(self.principaux(page), ["Chercher un aliment"])
                page.wait_for_timeout(600)
                self.contrastes(page, f"photo inactive {fmt}")
                p.get_by_role("button", name="Chercher un aliment").tap()
                self.ecran(page, "ajout")
                self.assertEqual(page.evaluate("document.activeElement && document.activeElement.id"), "recherche")
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_deux_aliments_une_quantite_corrigee(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                faux = Faux(self.SORTIE)
                self.srv.reconnaissance = faux
                auj = aujourdhui()
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                self.ouvre_repas(page, "midi")
                touchers = 1
                self.prend_photo(page, "#faim-photo")  # action rapide du repas (repas vide)
                p = self.ecran(page, "photo")
                lignes = p.locator("#photo-lignes [data-element]")
                expect(lignes).to_have_count(2)
                self.assertEqual(faux.appels[0][1], "image/jpeg")  # réduite et réencodée par le téléphone
                self.assertEqual(faux.appels[0][2], b"\xff\xd8\xff")
                expect(lignes.nth(0)).to_contain_text("Saumon, cuit au four")
                expect(lignes.nth(1)).to_contain_text("Riz basmati, cuit")
                expect(lignes.nth(0).locator("input")).to_have_value("150")
                enregistrer = page.locator("#photo-enregistrer")
                expect(enregistrer).to_have_text(re.compile(r"Enregistrer au midi · 542 kcal"))
                self.assertEqual(self.principaux(page), [enregistrer.text_content().strip()])
                self.assertEqual(self.notees(), [])  # rien n'est écrit avant « Enregistrer »
                page.wait_for_timeout(600)
                self.contrastes(page, f"vérification {fmt}")
                self.cibles(page, ".screen.on #photo-lignes button, .screen.on #photo-lignes input", f"vérification {fmt}")
                lignes.nth(1).locator("input").fill("120")
                expect(enregistrer).to_have_text(re.compile(r"Enregistrer au midi · 464 kcal"))  # total en direct
                enregistrer.tap()
                touchers += 1
                self.ecran(page, "repas")
                self.assertLessEqual(touchers, 3)
                self.assertEqual(sorted((x[0], x[1], x[2]) for x in self.notees()),
                                 [("Riz basmati, cuit, sans sel ajouté", 120.0, "midi"), ("Saumon, cuit au four", 150.0, "midi")])
                self.assertEqual({x["origine"] for x in self.db.journal_periode(1, auj, auj)}, {"photo"})
                self.toast(page, "Midi")
                page.locator("#toast-annuler").tap()
                expect(page.locator("#repas-faim")).to_be_visible()
                self.assertEqual(self.notees(), [])
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_3_remplacer_retirer_ajouter(self):
        self.remise()
        self.srv.reconnaissance = Faux(self.SORTIE + [{"nom": "zzz inconnu", "quantite": 30, "unite": "g", "confiance": 0.2}])
        ctx, page, erreurs = self.ouvrir_v4(FORMATS[1])
        page.goto(self.base + "/")
        self.ecran(page, "jour").locator(".plus").tap()
        self.ecran(page, "ajout")
        self.prend_photo(page, "#ouvre-photo")
        p = self.ecran(page, "photo")
        lignes = p.locator("#photo-lignes [data-element]")
        expect(lignes).to_have_count(3)
        expect(lignes.nth(2)).to_contain_text("À choisir")  # rien de sûr dans le catalogue
        expect(page.locator("#photo-enregistrer")).to_be_disabled()
        # bouton coupé : la raison est dite, au-dessus de lui (état d'erreur explicite)
        expect(page.locator("#photo-manque")).to_be_visible()
        expect(page.locator("#photo-manque")).to_have_text("Choisis « zzz inconnu » dans le catalogue, ou retire-le du plat.")
        lignes.nth(2).get_by_role("button", name=re.compile("^Retirer")).tap()
        expect(lignes).to_have_count(2)
        expect(page.locator("#photo-enregistrer")).to_be_enabled()
        expect(page.locator("#photo-manque")).to_be_hidden()
        lignes.nth(0).get_by_role("button", name=re.compile("^Remplacer")).tap()
        feuille = page.locator("#photo-cherche")
        expect(feuille).to_be_visible()
        feuille.locator("input").fill("saumon")
        feuille.locator('[data-cle="ciqual:26036"]').tap()
        expect(feuille).to_be_hidden()
        expect(lignes.nth(0)).to_contain_text("Saumon fumé")
        expect(lignes.nth(0).locator("input")).to_have_value("150")  # la quantité reste
        p.get_by_role("button", name="+ Ajouter un aliment").tap()
        feuille.locator("input").fill("skyr")
        feuille.locator(f'[data-cle="{SKYR}"]').tap()
        expect(lignes).to_have_count(3)
        expect(lignes.nth(2)).to_contain_text("Skyr")
        lignes.nth(2).locator("input").fill("100")
        # 167 × 1,5 + 130,4 × 1,8 + 61 = 546,22
        expect(page.locator("#photo-enregistrer")).to_have_text(re.compile(r"· 546 kcal"))
        page.locator('[data-photo-repas="soir"]').tap()
        expect(page.locator("#photo-enregistrer")).to_have_text(re.compile(r"^Enregistrer au soir"))
        page.locator("#photo-enregistrer").tap()
        self.ecran(page, "jour")
        self.assertEqual(sorted(x[0] for x in self.notees() if x[2] == "soir"),
                         ["Riz basmati, cuit, sans sel ajouté", "Saumon fumé", "Skyr, nature"])
        self.assertEqual(erreurs, [])
        ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Rattrapage(V6):
    """Libellés et règle tranchés par Fable (carte t_09b2930e ; correctifs v6, carte t_80e4c39d), qui remplacent ceux
    du lot : le reste de ses libellés est dans test_parcours_v6_correctifs.RattrapageFable."""

    def test_1_plan_accepte_puis_annule(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                self.profil(GARDER)
                auj = aujourdhui()
                hier = auj - timedelta(days=1)
                self.note5(hier, "soir", (SAUMON, 1500))  # 3 075 kcal : 545 de plus
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                carte = page.locator("#rattrapage")
                expect(carte).to_be_visible()
                expect(carte.locator("h2")).to_contain_text("545 kcal au-dessus de l'objectif")
                texte = re.sub(r"[\s\u202f\u00a0]+", " ", carte.text_content())
                # objectif de base = dépense : la phrase s'arrête après les kg (Fable, commentaire 2/3)
                self.assertIn("Ça arrive, et ça pèse peu : au pire 0,1 kg. Tu peux reprendre comme d'habitude, ou en "
                              "rattraper une partie en douceur.", texte)
                # réductions inégales (273 et 272) : la phrase de Fable dit l'écart
                self.assertIn("Rattrapage proposé : 272 à 273 kcal de moins par jour pendant 2 jours (objectif 2 257 à "
                              "2 258 au lieu de 2 530). 545 kcal rattrapées sur 545.", texte)
                self.assertNotRegex(texte, r"(?i)faute|trop mang|culpab|mauvais|dette|punition")  # sans reproche
                expect(page.locator("#reste")).to_have_text(re.compile("^" + num(2530) + "$"))
                page.wait_for_timeout(600)
                self.contrastes(page, f"rattrapage {fmt}")
                self.cibles(page, "#rattrapage button", f"rattrapage {fmt}")
                carte.get_by_role("button", name="Rattraper en douceur").tap()
                expect(carte).to_be_hidden()
                expect(page.locator("#reste")).to_have_text(re.compile("^" + num(2257) + "$"))  # 2 530 − 273
                expect(page.locator("#puce-ajuste")).to_be_visible()
                expect(page.locator("#puce-ajuste")).to_contain_text("(−273), jour 1 sur 2")
                self.toast(page, "Rattrapage en place jusqu'au")
                page.locator("#toast-annuler").tap()  # défait : comme avant, la proposition revient
                expect(carte).to_be_visible()
                expect(page.locator("#puce-ajuste")).to_be_hidden()
                expect(page.locator("#reste")).to_have_text(re.compile("^" + num(2530) + "$"))
                page.wait_for_timeout(700)
                carte.get_by_role("button", name="Rattraper en douceur").tap()
                expect(page.locator("#puce-ajuste")).to_be_visible()
                # expliqué dans « Comment Merlin calcule », et annulable de là, après une question
                page.locator("#puce-ajuste").tap()
                info = page.locator("#infobulle")
                expect(info).to_be_visible()
                expect(info).to_contain_text("Rattraper un excès")
                expect(info.locator("#infobulle-rattrapage")).to_contain_text("−273")
                info.get_by_role("button", name=re.compile("^Annuler le rattrapage")).tap()
                info.locator("#rattrapage-question").get_by_role("button", name="Annuler le rattrapage").tap()
                expect(info.locator("#infobulle-rattrapage")).not_to_contain_text("−273")
                page.locator("#fermer-infobulle").tap()
                expect(page.locator("#puce-ajuste")).to_be_hidden()
                expect(page.locator("#reste")).to_have_text(re.compile("^" + num(2530) + "$"))
                expect(carte).to_be_hidden()  # annulé : pas reproposé
                # fermer la feuille retire son entrée d'historique (history.go(-1), asynchrone) : un rechargement
                # lancé avant est annulé par ce retour (net::ERR_ABORTED, vu une fois sur la suite complète)
                page.wait_for_function("() => !(history.state && history.state.couche)")
                page.reload()
                self.jour_affiche(page, auj)
                expect(page.locator("#reste")).to_have_text(re.compile("^" + num(2530) + "$"))
                expect(carte).to_be_hidden()
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_perdre_le_plancher_de_fable_et_reprendre_normalement(self):
        """Règle provisoire : objectif « perdre » sous le métabolisme, rien ne se rattrapait. Règle de Fable : plancher
        max(1 500, dépense − 1 000) = 1 530, donc 282 kcal de moins par jour."""
        self.remise()
        auj = aujourdhui()
        self.note5(auj - timedelta(days=1), "soir", (SAUMON, 1500))
        ctx, page, erreurs = self.ouvrir_v4(FORMATS[1])
        page.goto(self.base + "/")
        self.jour_affiche(page, auj)
        carte = page.locator("#rattrapage")
        expect(carte).to_be_visible()
        expect(carte).to_contain_text("282 kcal de moins par jour pendant 4 jours")
        expect(carte).not_to_contain_text("métabolisme")
        carte.get_by_role("button", name="Reprendre normalement").tap()
        expect(carte).to_be_hidden()
        expect(page.locator("#toast-texte")).to_have_text("C'est noté : objectifs inchangés.")
        page.reload()
        self.jour_affiche(page, auj)
        expect(carte).to_be_hidden()
        self.assertEqual(erreurs, [])
        ctx.close()


if __name__ == "__main__":
    unittest.main()
