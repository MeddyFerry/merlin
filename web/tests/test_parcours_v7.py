"""Parcours navigateur du lot web v7 : la dépense réelle dans l'objectif (Meddy, Telegram du 03/12/2026 : « un double
mécanisme journalier et hebdo »), règle, libellés et infobulle de Fable (carte t_a6f5023b), aux formats de l'iPhone de
Meddy (430 × 932) et du plus petit iPhone visé (375 × 812).

1. Chaque jour, le bonus d'activité : la puce « +N activité » sous l'anneau (sans vert de victoire ni rouge d'alerte),
   le budget du jour dans l'anneau (« à manger » = objectif + bonus − mangé) ; l'objectif de base reste visible au
   niveau « objectif » de l'anneau (« 2 530 + 110 activité ») ; la puce ouvre « Comment Merlin calcule », où la ligne
   d'objectif, le détail du jour, le texte de Fable et ses sources sont lus. Un jour calme n'affiche rien ; un historique
   court, une donnée qui manque ou périmée le disent en gris, discrètement.
2. Le jour d'un plan de rattrapage : une seule puce, « Objectif … kcal · rattrapage du … (−…), jour 1 sur 2 · +110
   activité » ; la carte de rattrapage dit l'excès « (bonus d'activité compris) ».
3. Chaque lundi, la proposition du palier voisin (bilan observé des 4 semaines) : une carte non bloquante sur le jour,
   « Passer à … » · « Garder … », « Sans réponse, rien ne change. » ; le geste se défait (« Annuler ») ; refusée, elle
   ne revient pas.
4. Écran Semaine : bonus de la semaine, bilan des 4 semaines, « Revenir à … » pendant 4 semaines. Moi → Objectif :
   l'interrupteur « Bonus d'activité » (allumé par défaut).

  cd web && PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_parcours_v7 -v
"""
import re
import unittest
from datetime import datetime, timedelta, timezone

from merlin_web import calcul

from . import test_parcours_v6 as v6  # module : ses classes de test ne doivent pas être rejouées ici
from .test_parcours_v2 import SANS_NAVIGATEUR, sync_playwright
from .test_parcours_v3 import aujourdhui

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    expect = None

FORMATS = v6.FORMATS
SAUMON = v6.SAUMON
GARDER, PERDRE = v6.GARDER, v6.PERDRE
num = v6.num
L = calcul.LIBELLES_V7


def lundi_de(d):
    return d - timedelta(days=d.weekday())


def fr(n):
    """Un entier comme l'appli l'écrit, espaces normalisées (« 2 257 »)."""
    return f"{round(n):,}".replace(",", " ")


def espaces(t):
    return re.sub(r"[\s\u202f\u00a0]+", " ", t or "").strip()


class V7(v6.V6):
    def setUp(self):
        super().setUp()
        with self.db.reserve.connexion() as cx, cx:
            for t in ("recalage", "bonus_jour", "activite_jour"):
                cx.execute(f"DELETE FROM {t} WHERE 1 = 1")

    def sante(self, jours: dict):
        self.db.ecrire_sante(1, {d: {"energie_active_kcal": v} for d, v in jours.items() if v is not None})

    def historique(self, v, avant, n=None):
        n = calcul.FENETRE_REF if n is None else n
        self.sante({avant - timedelta(days=k): v for k in range(1, n + 1)})

    def reception_il_y_a(self, heures):
        quand = (datetime.now(timezone.utc) - timedelta(hours=heures)).isoformat(timespec="seconds")
        with self.db.reserve.connexion() as cx, cx:
            cx.execute("UPDATE sante_reception SET le = ? WHERE user_id = 1", (quand,))
            cx.execute("UPDATE sante_jour SET maj = ? WHERE user_id = 1", (quand,))

    def mange_kcal(self, jour, kcal, repas="soir"):
        """Un repas de ``kcal`` kcal tout rond (1 000 g d'un saumon à kcal/10 pour 100 g)."""
        self.note(jour, repas, (SAUMON, 1000), valeurs={SAUMON: {"energie_kcal": kcal / 10}})

    def page_jour(self, fmt):
        ctx, page, erreurs = self.ouvrir_v4(fmt)
        page.goto(self.base + "/")
        self.jour_affiche(page, aujourdhui())
        return ctx, page, erreurs

    def niveau_objectif(self, page):
        """L'anneau touché deux fois : le niveau « objectif »."""
        for _ in range(2):
            page.locator("#anneau").tap()
        expect(page.locator("#anneau")).to_have_attribute("data-niveau", "2")


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class BonusDuJour(V7):
    def test_1_puce_budget_et_comment_merlin_calcule(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                self.profil(GARDER)  # 2 530 kcal, métabolisme 1 840, « Légèrement actif »
                auj = aujourdhui()
                self.historique(500, auj)
                self.sante({auj: 720})  # bonus 110 (Fable, J2)
                ctx, page, erreurs = self.page_jour(fmt)
                puce = page.locator("#puce-activite")
                expect(puce).to_be_visible()
                expect(puce).to_have_text("+110 activité")
                expect(page.locator("#reste")).to_have_text(re.compile("^" + num(2640) + "$"))  # 2 530 + 110
                expect(page.locator("#etat-activite")).to_be_hidden()
                page.wait_for_timeout(600)
                self.contrastes(page, f"bonus {fmt}")
                self.cibles(page, "#puce-activite", f"puce activité {fmt}")
                # pas de vert de victoire ni de rouge d'alerte sur la puce (Fable)
                fond = page.evaluate("getComputedStyle(document.querySelector('#puce-activite')).backgroundColor")
                for jeton in ("--menthe", "--corail"):
                    couleur = page.evaluate(f"""(() => {{ const e = document.createElement('i');
                        e.style.background = 'var({jeton})'; document.body.append(e);
                        const c = getComputedStyle(e).backgroundColor; e.remove(); return c; }})()""")
                    self.assertNotEqual(fond, couleur, jeton)
                # l'objectif de base reste visible : niveau « objectif » de l'anneau
                self.niveau_objectif(page)
                expect(page.locator("#reste")).to_have_text(re.compile("^" + num(2640) + "$"))
                self.assertEqual(espaces(page.locator("#reste-libelle").text_content()), "2 530 + 110 activité")
                self.assertIn("Objectif 2 530 + 110 activité = 2 640 kcal",
                              espaces(page.locator("#anneau").get_attribute("aria-label")))
                # la puce ouvre « Comment Merlin calcule » : ligne d'objectif, détail du jour, texte et sources
                puce.tap()
                info = page.locator("#infobulle")
                expect(info).to_be_visible()
                z = info.locator("#infobulle-activite")
                expect(z).to_be_visible()
                texte = espaces(z.text_content())
                self.assertIn("Objectif 2 530 + 110 activité = 2 640 kcal", texte)
                self.assertIn("Aujourd'hui : 720 kcal d'activité. Ta référence : 500. Merlin ajoute la moitié de "
                              "l'écart : +110 kcal.", texte)
                # les deux seuils arrivent par GET /api/recalage, après l'ouverture (texte de repli d'ici là) : les
                # attendre avant de lire (la suite entière, chargée, lisait le repli : journal du 04/12 sur e49cf7c)
                expect(info.locator("#info-seuil-hausse")).to_have_text("215\u00a0kcal")
                expect(info.locator("#info-seuil-baisse")).to_have_text("177\u00a0kcal")
                tout = espaces(info.text_content())
                self.assertIn("Activité du jour et niveau d'activité", tout)
                self.assertIn("la moyenne de tes 28 derniers jours, sans les plus hauts ni les plus bas. Elle ne "
                              "descend jamais sous l'activité déjà comptée dans ton niveau. Pour toi : 500 kcal.", tout)
                # révision de Fable du 04/12 (t_e3d4d2c9, § 4.4 et 4.5) : deux seuils, 4 à 8 semaines, coût en jours
                self.assertIn("Si elle dépasse la dépense comptée d'au moins 215 kcal, ou si elle est en dessous d'au "
                              "moins 177 kcal, et que l'écart dépasse les variations de la balance", tout)
                self.assertIn("sur les 4 à 8 dernières semaines", tout)
                self.assertIn("Il faut 2 pesées et 6 journées saisies par semaine.", tout)
                self.assertIn("soit 4 à 9 jours de plus pour perdre 10 kg", tout)
                self.assertIn("C'est la balance qui tranche, pas la montre.", tout)
                self.assertIn("L'excès se mesure bonus d'activité compris. Merlin ne te proposera jamais de bouger "
                              "pour rattraper.", tout)
                self.assertNotIn("L'activité physique n'entre pas dans le calcul", tout)
                for source in ("Choe et Kang 2025", "Shcherbina et al. 2017", "Careau et al. 2021",
                               "Westerterp 2004", "Hall et Chow 2011", "Heymsfield et al. 2011"):
                    self.assertIn(source, tout)
                self.assertEqual(info.locator('a[href="https://pubmed.ncbi.nlm.nih.gov/40199339"]').count(), 1)
                self.assertNotRegex(tout, r"(?i)mériter|gagner|débloquer|récompense|brûler|il te manque|paresseux")
                page.wait_for_timeout(400)
                self.contrastes(page, f"infobulle activité {fmt}")
                page.locator("#fermer-infobulle").tap()
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_jour_calme_rien_etats_en_gris(self):
        fmt = FORMATS[1]
        auj = aujourdhui()
        self.remise()
        self.profil(GARDER)
        # sans Apple Santé : rien, ni puce ni ligne
        ctx, page, erreurs = self.page_jour(fmt)
        expect(page.locator("#puce-activite")).to_be_hidden()
        expect(page.locator("#etat-activite")).to_be_hidden()
        expect(page.locator("#reste")).to_have_text(re.compile("^" + num(2530) + "$"))
        ctx.close()
        # jour calme : rien sur l'écran (ni zéro, ni signe moins)
        self.historique(500, auj)
        self.sante({auj: 380})
        ctx, page, erreurs = self.page_jour(fmt)
        expect(page.locator("#puce-activite")).to_be_hidden()
        expect(page.locator("#etat-activite")).to_be_hidden()
        self.assertNotRegex(espaces(page.locator(".etats").text_content()), r"[+−-]\s?0\b")
        ctx.close()
        # historique court, puis données périmées : une ligne grise, discrète
        self.remise()
        self.profil(GARDER)
        self.historique(500, auj, n=8)
        self.sante({auj: 900})
        ctx, page, erreurs = self.page_jour(fmt)
        e = page.locator("#etat-activite")
        expect(e).to_have_text("Bonus d'activité : Merlin apprend ton rythme, encore 6 jours.")
        expect(page.locator("#puce-activite")).to_be_hidden()
        page.wait_for_timeout(500)
        self.contrastes(page, "historique court")
        ctx.close()
        self.historique(500, auj)
        self.reception_il_y_a(49)
        ctx, page, erreurs = self.page_jour(fmt)
        expect(page.locator("#etat-activite")).to_have_text(
            "Pas de données Santé depuis 2 jours : bonus d'activité en pause.")
        expect(page.locator("#reste")).to_have_text(re.compile("^" + num(2530) + "$"))
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_3_jour_de_plan_et_exces_bonus_compris(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                self.profil(GARDER)
                auj = aujourdhui()
                hier = auj - timedelta(days=1)
                self.historique(500, hier)
                self.sante({hier: 720, auj: 720})  # bonus 110 hier et aujourd'hui
                self.mange_kcal(hier, 2530 + 110 + 340)
                ctx, page, erreurs = self.page_jour(fmt)
                carte = page.locator("#rattrapage")
                expect(carte).to_be_visible()
                expect(carte.locator("h2")).to_contain_text(
                    "340 kcal au-dessus de l'objectif (bonus d'activité compris)")
                expect(page.locator("#recalage")).to_be_hidden()  # une carte à la fois
                carte.get_by_role("button", name="Rattraper en douceur").tap()
                expect(carte).to_be_hidden()
                plan = self.db.rattrapages_actifs(1, auj)[0]
                retrait = next(j["reduction"] for j in plan["jours"] if j["date"] == auj.isoformat())
                ajuste = page.locator("#puce-ajuste")
                expect(ajuste).to_be_visible()
                self.assertEqual(espaces(ajuste.text_content()),
                                 f"Objectif {fr(2530 - retrait)} kcal · rattrapage du {hier.strftime('%d/%m')} "
                                 f"(−{fr(retrait)}), jour 1 sur {len(plan['jours'])} · +110 activité")
                expect(page.locator("#puce-activite")).to_be_hidden()  # une seule puce
                expect(page.locator("#reste")).to_have_text(re.compile("^" + num(round(2530 - retrait + 110)) + "$"))
                page.wait_for_timeout(500)
                self.contrastes(page, f"jour de plan {fmt}")
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class PropositionDuLundi(V7):
    def bilan(self, jours=28):
        """``jours`` jours de repas à 2 000 kcal et une pesée par jour (−2,9 kg par 28 jours) avant le lundi de la
        semaine : Fable, H2 (28 jours) ; 56 jours : la fenêtre de 8 semaines (révision du 04/12)."""
        auj = aujourdhui()
        debut = lundi_de(auj) - timedelta(days=jours)
        motif = [1, -1, 0.5, -0.5]
        with self.db.reserve.connexion() as cx, cx:  # la pesée du réglage, loin avant la fenêtre (amorce faite)
            cx.execute("UPDATE pesee SET jour = ? WHERE user_id = 1", ((auj - timedelta(days=200)).isoformat(),))
        # et un premier repas le même jour : le suivi part du premier repas saisi (relecture t_8494e6fb, I2)
        self.mange_kcal(auj - timedelta(days=200), 2000, "midi")
        for t in range(jours):
            self.mange_kcal(debut + timedelta(days=t), 2000, "midi")
            self.db.ajouter_pesee(1, round(87.0 - 2.9 * t / 28 + 0.3 * motif[t % 4], 4), debut + timedelta(days=t))

    def test_1_passer_annuler_garder(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                self.bilan()
                ctx, page, erreurs = self.page_jour(fmt)
                carte = page.locator("#recalage")
                expect(carte).to_be_visible()
                expect(carte.locator("h2")).to_have_text("Tu dépenses plus que prévu")
                expect(carte.locator(".puce")).to_have_text("Bilan des 4 semaines")
                texte = espaces(carte.text_content())
                self.assertIn("Sur 4 semaines, tu as mangé 2 000 kcal par jour en moyenne et perdu 2,9 kg.", texte)
                self.assertIn("Avec le niveau « Modérément actif », ton objectif passerait de 1 812 à", texte)
                self.assertIn("Sans réponse, rien ne change.", texte)
                self.assertNotRegex(texte, r"(?i)mériter|gagner|récompense|paresseux|faute")
                page.wait_for_timeout(600)
                self.contrastes(page, f"recalage {fmt}")
                self.cibles(page, "#recalage button", f"recalage {fmt}")
                carte.get_by_role("button", name="Passer à « Modérément actif »").tap()
                expect(carte).to_be_hidden()
                self.toast(page, "C'est fait : niveau « Modérément actif », objectif")
                expect(page.locator("#toast-texte")).to_contain_text("Tu peux revenir en arrière pendant 4 semaines.")
                self.assertEqual(self.db.lire_profil(1)["reglage"]["activite"], "modere")
                page.locator("#toast-annuler").tap()  # défait : la proposition revient
                expect(carte).to_be_visible()
                self.assertEqual(self.db.lire_profil(1)["reglage"]["activite"], "leger")
                page.wait_for_timeout(700)
                carte.get_by_role("button", name="Garder « Légèrement actif »").tap()
                expect(carte).to_be_hidden()
                expect(page.locator("#toast-texte")).to_have_text(
                    "C'est noté : on garde « Légèrement actif ». Merlin n'en reparle pas avant 4 semaines.")
                page.reload()
                self.jour_affiche(page, aujourdhui())
                expect(carte).to_be_hidden()
                self.assertEqual(erreurs, [])
                ctx.close()

    def test_2_semaine_bilan_bonus_et_revenir(self):
        fmt = FORMATS[0]
        auj = aujourdhui()
        self.remise()
        self.bilan()
        self.historique(500, auj)
        # « Modérément actif » accepté : la référence monte à l'activité qu'il paie déjà (727 kcal) ; 1 450 : +300
        self.sante({auj: 1450})
        self.db.decider_recalage(1, lundi_de(auj), "accepte", auj)
        ctx, page, erreurs = self.ouvrir_v4(fmt)
        page.goto(self.base + "/")
        self.jour_affiche(page, auj)
        page.locator('.screen.on [data-onglet="semaine"]').tap()
        s = self.ecran(page, "semaine")
        z = s.locator("#semaine-activite")
        expect(z).to_be_visible()
        bonus = sum(self.db.jour(1, lundi_de(auj) + timedelta(days=k), auj)["bonus_kcal"] for k in range(7))
        self.assertGreater(bonus, 0)
        expect(z.locator("#semaine-bonus")).to_contain_text(f"Bonus d'activité cette semaine : +{bonus} kcal sur")
        revenir = z.get_by_role("button", name="Revenir à « Légèrement actif »")
        expect(revenir).to_be_visible()
        page.wait_for_timeout(500)
        self.contrastes(page, "semaine v7")
        self.cibles(page, "#semaine-activite button", "semaine v7")
        revenir.tap()
        expect(page.locator("#toast-texte")).to_have_text(re.compile(
            r"^Revenu à « Légèrement actif »\. Objectif : " + num(1812) + " kcal\\.$"))
        expect(revenir).to_be_hidden()
        self.assertEqual(self.db.lire_profil(1)["reglage"]["activite"], "leger")
        # une semaine à venir : pas de bilan
        s.locator("#semaine-apres").tap()
        expect(z.locator("#semaine-bilan")).to_be_hidden()
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_3_semaine_bilan_en_attente(self):
        self.remise()
        ctx, page, erreurs = self.ouvrir_v4(FORMATS[1])
        page.goto(self.base + "/")
        self.jour_affiche(page, aujourdhui())
        page.locator('.screen.on [data-onglet="semaine"]').tap()
        s = self.ecran(page, "semaine")
        expect(s.locator("#semaine-bilan")).to_contain_text("Bilan des 4 semaines : disponible à partir du")
        expect(s.locator("#semaine-bonus")).to_be_hidden()
        expect(s.get_by_role("button", name=re.compile("^Revenir à"))).to_have_count(0)
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_4_bilan_de_8_semaines_puis_garder(self):
        """Révision de Fable du 04/12 (t_e3d4d2c9) : 8 semaines de données, la carte dit « Bilan des 8 semaines » et
        « Sur 8 semaines, … » ; après « Garder », l'écran Semaine dit la dépense réelle et la dépense comptée (gel)."""
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                self.bilan(jours=56)
                ctx, page, erreurs = self.page_jour(fmt)
                carte = page.locator("#recalage")
                expect(carte).to_be_visible()
                expect(carte.locator(".puce")).to_have_text("Bilan des 8 semaines")
                texte = espaces(carte.text_content())
                self.assertIn("Sur 8 semaines, tu as mangé 2 000 kcal par jour en moyenne et perdu 5,8 kg.", texte)
                self.assertNotIn("4 semaines", texte)
                page.wait_for_timeout(600)
                self.contrastes(page, f"recalage 8 semaines {fmt}")
                self.cibles(page, "#recalage button", f"recalage 8 semaines {fmt}")
                carte.get_by_role("button", name="Garder « Légèrement actif »").tap()
                expect(carte).to_be_hidden()
                expect(page.locator("#toast-texte")).to_have_text(
                    "C'est noté : on garde « Légèrement actif ». Merlin n'en reparle pas avant 4 semaines.")
                page.locator('.screen.on [data-onglet="semaine"]').tap()
                s = self.ecran(page, "semaine")
                ligne = s.locator("#semaine-bilan")
                expect(ligne).to_be_visible()
                expect(ligne).to_have_text(re.compile(r"^Sur 8 semaines : dépense réelle d'environ 2" + v6.NOMBRE
                                                      + r"8\d\d kcal par jour\. Merlin compte " + num(2530) + r"\.$"))
                page.wait_for_timeout(600)
                self.contrastes(page, f"semaine gel {fmt}")
                self.assertEqual(erreurs, [])
                ctx.close()


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class Interrupteur(V7):
    def test_1_couper_le_bonus(self):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                self.remise()
                self.profil(GARDER)
                auj = aujourdhui()
                self.historique(500, auj)
                self.sante({auj: 720})
                ctx, page, erreurs = self.page_jour(fmt)
                expect(page.locator("#puce-activite")).to_be_visible()
                page.locator('.screen.on [data-onglet="moi"]').tap()
                self.ecran(page, "moi")
                page.locator('.screen.on [data-go="calculdetail"]').tap()
                s = self.ecran(page, "calculdetail")
                b = s.get_by_role("switch", name="Bonus d'activité")
                expect(b).to_be_visible()
                expect(b).to_have_attribute("aria-checked", "true")
                expect(s.locator("#bonus-aide")).to_have_text(L["interrupteur_aide"])
                page.wait_for_timeout(400)
                self.contrastes(page, f"interrupteur {fmt}")
                self.cibles(page, "#bonus-actif", f"interrupteur {fmt}")
                b.tap()
                expect(b).to_have_attribute("aria-checked", "false")
                for _ in range(50):
                    if not self.db.lire_profil(1)["bonus_actif"]:
                        break
                    page.wait_for_timeout(100)
                self.assertFalse(self.db.lire_profil(1)["bonus_actif"])
                page.locator('.screen.on .retour[data-retour]').tap()
                page.locator('.screen.on [data-onglet="jour"]').tap()
                self.jour_affiche(page, auj)
                expect(page.locator("#puce-activite")).to_be_hidden()
                expect(page.locator("#reste")).to_have_text(re.compile("^" + num(2530) + "$"))
                self.assertEqual(erreurs, [])
                ctx.close()


if __name__ == "__main__":
    unittest.main()
