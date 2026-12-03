"""Correctifs v6 (carte t_80e4c39d, ordre de Meddy du 01/12 soir), parcours navigateur aux formats de l'iPhone de Meddy
(430 × 932) et du plus petit iPhone visé (375 × 812). Écrits avant le code : rouges sur `61031a5`.

- I3 (relecture t_ca680d84) : un double toucher sur « Supprimer » (bouton de la ligne ou rouge révélé), lignes 1, 2 et
  dernière, à 150, 300 et 500 ms : un seul aliment supprimé ; une suppression à la fois ; « Annuler » rend tout ce
  qui a été supprimé pendant que le bandeau est là.
- m5 : la photo n'est plus lisible dans la page après « Enregistrer » (URL locale révoquée).
- m6 : un double toucher sur « Enregistrer au … » note le plat une fois et n'ouvre rien d'autre ; « Annuler » reste.
- m7 : un nom reconnu long et sans espace ne déborde pas de l'écran.
- Règle du rattrapage tranchée par Fable (carte t_09b2930e, commentaire 2/3) : ses libellés mot pour mot (carte de
  proposition, pas de marge, troisième excès en 14 jours, plan accepté, refus, annulation, fin, plan remplacé) et son
  texte de « Comment Merlin calcule ». Exemple de Fable : 4 060 kcal pour un objectif de base de 1 800 (dépense
  2 530, poids 87 kg).

  cd web && PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright MERLIN_GIS_REEL=1 \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_parcours_v6_correctifs -v
"""
import re
import unittest
from datetime import timedelta

from merlin_web import calcul

from . import test_parcours_v6 as v6  # module : ses classes de test ne doivent pas être rejouées ici
from .test_parcours_v2 import SANS_NAVIGATEUR, sync_playwright
from .test_parcours_v3 import aujourdhui

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None

FORMATS = v6.FORMATS
SAUMON, RIZ, SKYR = v6.SAUMON, v6.RIZ, v6.SKYR
PERDRE, GARDER, num = v6.PERDRE, v6.GARDER, v6.num
JOURS = ("Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche")
# une URL locale d'image se lit-elle encore ? (img-src autorise blob: ; fetch est interdit par la CSP)
LISIBLE = """(u) => new Promise((ok) => { const i = new Image(); i.onload = () => ok(i.naturalWidth > 0);
  i.onerror = () => ok(false); i.src = u; })"""
INTERDITS = r"(?i)dette|punition|écart de conduite|craquage|brûler|mérit|attention|faute|culpab"


def jour_fr(d, majuscule=True):
    """« Samedi 28/11 » (libellés de Fable)."""
    j = JOURS[d.weekday()]
    return f"{j if majuscule else j.lower()} {d:%d/%m}"


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class DoubleToucher(v6.V6):
    NOMS = ("Saumon, cuit au four", "Riz basmati, cuit, sans sel ajouté", "Skyr, nature")

    def trois(self):
        self.note5(aujourdhui(), "midi", (SAUMON, 150), (RIZ, 100), (SKYR, 100))

    def lignes_repas(self, page):
        return page.locator(".screen.on #repas-lignes .ligne[data-ligne]")

    def deux_touchers(self, page, loc, ecart):
        b = loc.bounding_box()
        x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        page.touchscreen.tap(x, y)
        page.wait_for_timeout(ecart)
        page.touchscreen.tap(x, y)

    def test_1_un_seul_aliment_supprime(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                self.trois()
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ouvre_repas(page, "midi")
                lignes = self.lignes_repas(page)
                expect(lignes).to_have_count(3)
                for rang in (0, 1, 2):
                    for ecart in (150, 300, 500):
                        with self.subTest(ligne=rang + 1, ecart=ecart):
                            nom = lignes.nth(rang).locator(".nom").first.text_content()
                            self.deux_touchers(page, lignes.nth(rang).locator(".retirer"), ecart)
                            page.wait_for_timeout(900)
                            self.assertEqual(len(self.notees()), 2, (rang, ecart, self.notees()))
                            expect(lignes).to_have_count(2)
                            self.toast(page, "Supprimé")
                            self.assertIn(nom.split(",")[0][:5], page.locator("#toast-texte").text_content())
                            page.locator("#toast-annuler").tap()
                            expect(lignes).to_have_count(3)
                            self.assertEqual(sorted(x[0] for x in self.notees()), sorted(self.NOMS))
                            page.wait_for_timeout(700)
                # le rouge révélé par balayage, au milieu de la liste
                self.balaie(page, lignes.nth(1), 0.35)
                rouge = lignes.nth(1).locator(".supprimer-revele")
                expect(rouge).to_be_visible()
                self.deux_touchers(page, rouge, 300)
                page.wait_for_timeout(900)
                self.assertEqual(len(self.notees()), 2)
                page.locator("#toast-annuler").tap()
                expect(lignes).to_have_count(3)
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_deux_suppressions_voulues_un_seul_annuler(self):
        """Deux suppressions bien séparées (une seconde) : la seconde attend la première ; « Annuler » rend les
        deux."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                self.trois()
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ouvre_repas(page, "midi")
                lignes = self.lignes_repas(page)
                lignes.nth(0).locator(".retirer").tap()
                expect(lignes).to_have_count(2)
                page.wait_for_timeout(1000)
                lignes.nth(1).locator(".retirer").tap()
                expect(lignes).to_have_count(1)
                self.assertEqual([x[0] for x in self.notees()], ["Riz basmati, cuit, sans sel ajouté"])
                self.toast(page, "2 aliments supprimés")
                page.locator("#toast-annuler").tap()
                expect(lignes).to_have_count(3)
                self.assertEqual(sorted(x[0] for x in self.notees()), sorted(self.NOMS))
                self.toast_sans_annuler(page, "2 aliments sont revenus.")
                self.assertEqual(erreurs, [])
                ctx.close()

    def toast_sans_annuler(self, page, texte):
        expect(page.locator("#toast")).to_be_visible()
        expect(page.locator("#toast-texte")).to_have_text(texte)


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class PhotoCorrectifs(v6.V6):
    SORTIE = [{"nom": "saumon", "quantite": 150, "unite": "g", "confiance": 0.9, "etat": "cuit"},
              {"nom": "riz basmati", "quantite": 180, "unite": "g", "confiance": 0.7, "etat": "cuit"}]

    def prend_photo(self, page, bouton):
        with page.expect_file_chooser() as choix:
            page.locator(bouton).tap()
        choix.value.set_files(files=[{"name": "plat.png", "mimeType": "image/png", "buffer": v6.png()}])

    def test_1_m5_m6_double_toucher_et_photo_oubliee(self):
        for fmt in FORMATS:
            for depart in ("repas", "jour"):
                with self.subTest(format=fmt, depart=depart):
                    self.remise()
                    self.srv.reconnaissance = v6.Faux(self.SORTIE)
                    ctx, page, erreurs = self.ouvrir_v4(fmt)
                    page.goto(self.base + "/")
                    self.jour_affiche(page, aujourdhui())
                    if depart == "repas":
                        self.ouvre_repas(page, "midi")
                        self.prend_photo(page, "#faim-photo")
                    else:
                        self.ecran(page, "jour").locator(".plus").tap()
                        self.ecran(page, "ajout")
                        self.prend_photo(page, "#ouvre-photo")
                    p = self.ecran(page, "photo")
                    expect(p.locator("#photo-lignes [data-element]")).to_have_count(2)
                    url = page.locator("#photo-image").get_attribute("src")
                    self.assertTrue(url and url.startswith("blob:"), url)
                    self.assertTrue(page.evaluate(LISIBLE, url))  # la sonde voit bien la photo avant
                    b = page.locator("#photo-enregistrer").bounding_box()
                    x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
                    page.touchscreen.tap(x, y)
                    page.wait_for_timeout(300)
                    page.touchscreen.tap(x, y)  # tombe sur l'écran d'arrivée : rien ne doit s'y ouvrir
                    page.wait_for_timeout(900)
                    self.ecran(page, depart)
                    self.assertEqual(len(self.notees()), 2)
                    expect(page.locator("#toast-annuler")).to_be_visible()  # « Annuler » n'est pas perdu
                    self.assertFalse(page.evaluate(LISIBLE, url), "la photo est encore lisible dans la page")
                    # la sonde elle-même : l'image révoquée ne se charge pas (erreur attendue, celle qui prouve m5)
                    erreurs[:] = [e for e in erreurs if "net::ERR_FILE_NOT_FOUND" not in e]
                    self.assertIsNone(page.locator("#photo-image").get_attribute("src"))
                    self.assertEqual(erreurs, [])
                    ctx.close()

    def test_2_m7_nom_long_sans_espace(self):
        long = "Saumonfuméàl'anethetcitronvertsurlitderizbasmatietlégumesgrillésdusoleil"
        self.assertLessEqual(len(long), 80)
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                self.srv.reconnaissance = v6.Faux([{"nom": long, "quantite": 150, "unite": "g", "confiance": 0.6, "etat": "cuit"}])
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.ecran(page, "jour").locator(".plus").tap()
                self.ecran(page, "ajout")
                self.prend_photo(page, "#ouvre-photo")
                p = self.ecran(page, "photo")
                expect(p.locator("#photo-lignes [data-element]")).to_have_count(1)
                page.wait_for_timeout(400)
                droite = page.evaluate("() => Math.max(...[...document.querySelectorAll('.screen.on *')]"
                                       ".map((e) => e.getBoundingClientRect().right))")
                if droite > fmt[0] + 0.5:  # ce qui déborde, pour le message
                    droite = (droite, page.evaluate("(l) => [...document.querySelectorAll('.screen.on *')]"
                                                    ".filter((e) => e.getBoundingClientRect().right > l).map((e) => "
                                                    "e.tagName + '.' + e.className + ' ' + getComputedStyle(e).overflowWrap)",
                                                    fmt[0]))
                self.assertLessEqual(droite, fmt[0] + 0.5) if not isinstance(droite, tuple) else self.fail(droite)
                self.assertLessEqual(page.evaluate("document.scrollingElement.scrollWidth"), fmt[0])
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class RattrapageFable(v6.V6):
    """Objectif de base 1 800 kcal (dépense 2 530, poids 87 kg, plancher 1 530) : les chiffres de Fable."""

    def profil_base(self, cible=1800.0, reglage=PERDRE):
        r = calcul.valider_reglage(reglage)
        c = calcul.calculer(r, aujourdhui())
        c["cible_kcal"] = cible
        self.db.ecrire_profil(1, r, c, jour=aujourdhui() - timedelta(days=40))

    def mange(self, jour, kcal, repas="soir"):
        a = dict(self.cat.aliment(SAUMON), energie_kcal=100)
        return self.db.ajouter(1, a, kcal, repas, jour)

    def carte(self, page):
        return page.locator("#rattrapage")

    def test_1_proposition_acceptation_semaine_annulation(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                self.profil_base()
                auj = aujourdhui()
                hier = auj - timedelta(days=1)
                self.mange(hier, 4060)
                ctx, page, erreurs = self.ouvrir_v4(fmt)
                page.goto(self.base + "/")
                self.jour_affiche(page, auj)
                carte = self.carte(page)
                expect(carte).to_be_visible()
                expect(carte.locator("h2")).to_have_text(re.compile(
                    "^" + re.escape(jour_fr(hier)) + " : " + num(2260) + " kcal au-dessus de l'objectif$"))
                texte = re.sub(r"[\s\u202f\u00a0]+", " ", carte.text_content())
                self.assertIn("Ça arrive, et ça pèse peu : au pire 0,3 kg, soit environ 3 jours de plus sur ton "
                              "parcours. Tu peux reprendre comme d'habitude, ou en rattraper une partie en douceur.", texte)
                self.assertIn("Rattrapage proposé : 270 kcal de moins par jour pendant 4 jours (objectif 1 530 au "
                              "lieu de 1 800). 1 080 kcal rattrapées sur 2 260.", texte)
                self.assertIn("Le reste (1 180 kcal) n'est pas rattrapé : aller plus loin te ferait manger trop peu.", texte)
                self.assertNotRegex(texte, INTERDITS)
                expect(carte.get_by_role("button", name="Rattraper en douceur")).to_be_visible()
                expect(carte.get_by_role("button", name="Reprendre normalement")).to_be_visible()
                page.wait_for_timeout(600)
                self.contrastes(page, f"rattrapage {fmt}")
                self.cibles(page, "#rattrapage button", f"rattrapage {fmt}")
                carte.get_by_role("button", name="Rattraper en douceur").tap()
                expect(carte).to_be_hidden()
                self.toast(page, f"Rattrapage en place jusqu'au {jour_fr(auj + timedelta(days=3), False)}.")
                expect(page.locator("#reste")).to_have_text(re.compile("^" + num(1530) + "$"))
                puce = page.locator("#puce-ajuste")
                expect(puce).to_be_visible()
                expect(puce).to_have_text(re.compile(r"^Objectif " + num(1530) + r" kcal · rattrapage du "
                                                     + f"{hier:%d/%m}" + r" \(−270\), jour 1 sur 4$"))
                b = puce.bounding_box()
                self.assertLessEqual(b["x"] + b["width"], fmt[0])
                # écran Semaine : « Rattrapage du 28/11 : 540 sur 1 080 kcal »
                self.onglet(page, "Semaine")
                s = self.ecran(page, "semaine")
                expect(s.locator("#semaine-rattrapage")).to_have_text(re.compile(
                    rf"^Rattrapage du {hier:%d/%m} : 0 sur {num(1080)} kcal$"))
                self.onglet(page, "Jour")
                self.jour_affiche(page, auj)
                # « Comment Merlin calcule » : le texte de Fable, puis « Annuler le rattrapage » avec sa question
                page.locator("#puce-ajuste").tap()
                info = page.locator("#infobulle")
                expect(info).to_be_visible()
                expect(info.locator("#info-plancher")).to_be_visible()  # lu au serveur à l'ouverture
                expect(info.locator("#infobulle-rattrapage")).to_be_visible()
                t = re.sub(r"[\s\u202f\u00a0]+", " ", info.text_content())
                for phrase in ("Quand un jour dépasse son objectif d'au moins 300 kcal, Merlin propose de reprendre une "
                               "partie de l'écart sur les 2 à 4 jours suivants. Rien ne change sans ton accord, et tu "
                               "peux annuler à tout moment.",
                               "Au plus 300 kcal de moins par jour.",
                               "Jamais sous 1 500 kcal, et jamais plus de 1 000 kcal de déficit sur un jour. Pour toi : "
                               "pas sous 1 530 kcal.",
                               "Sur 7 jours, le déficit reste sous le plafond de 1 % du poids.",
                               "Sous 300 kcal, rien n'est proposé : c'est la marge d'erreur du comptage.",
                               "Après 3 excès en 14 jours, Merlin ne propose plus de rattraper : il suggère de revoir "
                               "l'objectif.",
                               # lot web v7 : ligne remplacée par Fable (carte t_a6f5023b, commentaire 2/4)
                               "L'excès se mesure bonus d'activité compris. Merlin ne te proposera jamais de bouger pour "
                               "rattraper.",
                               "Westenhoefer", "Polivy", "NICE NG246", "Urban"):
                    self.assertIn(phrase, t)
                self.assertNotIn("jamais sous ton métabolisme de base", t)  # la règle provisoire est partie
                self.assertNotIn("L'activité physique n'entre pas dans le calcul", t)  # remplacée en v7 (Fable)
                info.get_by_role("button", name=re.compile("^Annuler le rattrapage")).tap()
                q = info.locator("#rattrapage-question")
                expect(q).to_be_visible()
                expect(q).to_contain_text("Annuler le rattrapage ? Tes objectifs reviennent à la normale dès aujourd'hui.")
                expect(q.get_by_role("button", name="Garder le plan")).to_be_visible()
                q.get_by_role("button", name="Garder le plan").tap()
                expect(q).to_be_hidden()
                self.assertEqual(len(self.db.rattrapages_actifs(1, auj)), 1)
                info.get_by_role("button", name=re.compile("^Annuler le rattrapage")).tap()
                q.get_by_role("button", name="Annuler le rattrapage").tap()
                expect(page.locator("#annonce")).to_have_text("Rattrapage annulé. Objectifs revenus à la normale.")
                page.locator("#fermer-infobulle").tap()
                expect(page.locator("#puce-ajuste")).to_be_hidden()
                expect(page.locator("#reste")).to_have_text(re.compile("^" + num(1800) + "$"))
                expect(carte).to_be_hidden()  # annulé : pas reproposé
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_refus_et_defaire(self):
        self.remise()
        self.profil_base()
        auj = aujourdhui()
        self.mange(auj - timedelta(days=1), 4060)
        ctx, page, erreurs = self.ouvrir_v4(FORMATS[1])
        page.goto(self.base + "/")
        self.jour_affiche(page, auj)
        carte = self.carte(page)
        carte.get_by_role("button", name="Rattraper en douceur").tap()
        page.locator("#toast-annuler").tap()  # défait juste après : la proposition revient
        expect(carte).to_be_visible()
        expect(page.locator("#reste")).to_have_text(re.compile("^" + num(1800) + "$"))
        page.wait_for_timeout(700)
        carte.get_by_role("button", name="Reprendre normalement").tap()
        expect(carte).to_be_hidden()
        expect(page.locator("#toast-texte")).to_have_text("C'est noté : objectifs inchangés.")
        page.wait_for_function("() => !(history.state && history.state.couche)")
        page.reload()
        self.jour_affiche(page, auj)
        expect(carte).to_be_hidden()
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_3_pas_de_marge(self):
        self.remise()
        self.profil_base(cible=1573.0)
        auj = aujourdhui()
        self.mange(auj - timedelta(days=1), 2700)
        ctx, page, erreurs = self.ouvrir_v4(FORMATS[0])
        page.goto(self.base + "/")
        self.jour_affiche(page, auj)
        carte = self.carte(page)
        expect(carte).to_be_visible()
        texte = re.sub(r"[\s\u202f\u00a0]+", " ", carte.text_content())
        self.assertIn("Ça arrive, et ça pèse peu : au pire 0,1 kg. Tes objectifs des prochains jours sont déjà au plus "
                      "bas raisonnable : rien à rattraper, tu reprends comme d'habitude.", texte)
        self.assertEqual([b.text_content().strip() for b in carte.locator("button:visible").all()], ["OK"])
        carte.get_by_role("button", name="OK").tap()
        expect(carte).to_be_hidden()
        page.reload()
        self.jour_affiche(page, auj)
        expect(carte).to_be_hidden()
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_4_troisieme_exces_en_14_jours(self):
        self.remise()
        self.profil_base()
        auj = aujourdhui()
        hier = auj - timedelta(days=1)
        for k in (12, 6):
            self.mange(hier - timedelta(days=k), 2200)
        self.mange(hier, 4060)
        ctx, page, erreurs = self.ouvrir_v4(FORMATS[1])
        page.goto(self.base + "/")
        self.jour_affiche(page, auj)
        carte = self.carte(page)
        expect(carte).to_be_visible()
        expect(carte.locator("h2")).to_have_text("3 jours au-dessus de l'objectif en 2 semaines")
        texte = re.sub(r"[\s\u202f\u00a0]+", " ", carte.text_content())
        self.assertIn("Pas de rattrapage proposé cette fois : enchaîner excès et restriction entretient le cycle. Ton "
                      "objectif est peut-être trop serré ; un déficit plus petit, tenu tous les jours, avance plus vite.",
                      texte)
        self.assertNotRegex(texte, INTERDITS)
        self.assertEqual([b.text_content().strip() for b in carte.locator("button:visible").all()],
                         ["Revoir mon objectif", "OK"])
        carte.get_by_role("button", name="Revoir mon objectif").tap()
        self.ecran(page, "calculdetail")  # Moi → Objectif
        self.assertIsNone(self.db.proposition_rattrapage(1, auj))  # vu : plus reproposé
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_5_plan_remplace_et_fin(self):
        """Un nouvel excès pendant un plan : « Ce plan remplace le rattrapage du … » ; un plan fini la veille :
        « Rattrapage du … terminé. Objectifs revenus à la normale. »"""
        self.remise()
        self.profil_base()
        auj = aujourdhui()
        j1 = auj - timedelta(days=2)
        self.mange(j1, 4060)
        self.db.decider_rattrapage(1, j1, "accepte", auj - timedelta(days=1))  # plan d'hier à après-demain
        self.mange(auj - timedelta(days=1), 2300)  # 500 au-dessus de la base
        ctx, page, erreurs = self.ouvrir_v4(FORMATS[1])
        page.goto(self.base + "/")
        self.jour_affiche(page, auj)
        carte = self.carte(page)
        expect(carte).to_be_visible()
        expect(carte).to_contain_text(f"Ce plan remplace le rattrapage du {j1:%d/%m}.")
        carte.get_by_role("button", name="Rattraper en douceur").tap()
        expect(carte).to_be_hidden()
        actifs = self.db.rattrapages_actifs(1, auj)
        self.assertEqual([a["jour_exces"] for a in actifs], [(auj - timedelta(days=1)).isoformat()])
        ctx.close()
        # fin : plan de 4 jours fini hier
        self.remise()
        self.profil_base()
        j = auj - timedelta(days=5)
        self.mange(j, 4060)
        self.db.decider_rattrapage(1, j, "accepte", auj - timedelta(days=4))
        ctx, page, erreurs = self.ouvrir_v4(FORMATS[0])
        page.goto(self.base + "/")
        self.jour_affiche(page, auj)
        expect(page.locator("#toast-texte")).to_have_text(f"Rattrapage du {j:%d/%m} terminé. Objectifs revenus à la normale.")
        expect(page.locator("#puce-ajuste")).to_be_hidden()
        page.reload()
        self.jour_affiche(page, auj)
        page.wait_for_timeout(800)
        self.assertNotIn("terminé", page.locator("#toast-texte").text_content() or "")  # une fois
        self.assertEqual(erreurs, [])
        ctx.close()


if __name__ == "__main__":
    unittest.main()
