"""Correctifs v6, second tour (carte t_a5591a2e, relecture en aveugle t_c8ab9189), côté serveur. Écrits avant le code :
rouges sur `6b9d580`.

I4 : deux plans de rattrapage ne s'empilent jamais. Un plan court (2 ou 3 jours) gardait une fenêtre de 4 jours
ouverte après son dernier jour ; si son jour J était corrigé à la hausse, ou si l'objectif de base baissait, pendant
qu'un second plan courait, le premier était rallongé par-dessus le second (relecture : 1 260 kcal pour un plancher de
1 530, −540 kcal par jour). Règle : à l'acceptation d'un plan, tout plan accepté plus ancien est clos (ses jours
passés restent, il ne se recalcule plus) ; un plan n'est jamais recalculé quand un autre a un jour aujourd'hui ou
après. « Annuler » juste après l'acceptation rend le plan clos tel qu'il était.

Invariants de Fable vérifiés sur l'état de l'appli (pas seulement sur la fonction pure), par jour : au plus 300 kcal
retirées, objectif jamais sous le plancher max(1 500, dépense − 1 000), un seul plan ; et un seul plan avec un jour
aujourd'hui ou après. Rejoués : B3, la base qui passe de 1 900 à 1 700 pendant la fenêtre d'un plan fini
(sonde_rattrapage3), le plan retiré puis un autre accepté puis J recorrigé, et les 400 scénarios tirés de B6 (mêmes
graines que la sonde de la relecture).

n1 : le second nom d'une tête Ciqual « X ou Y » est reconnu (vrai catalogue, lecture seule ; écrit avant le code, rouge
sur `991960a`).

  cd web && python3 -m unittest tests.test_v6_correctifs2 -v
"""
import json
import random
import unittest
from datetime import date, timedelta
from unittest import mock

from merlin_web import calcul
from merlin_web.donnees import RattrapageImpossible

from . import test_v6_correctifs as v6c  # modules : leurs classes de test ne doivent pas être rejouées ici
from . import test_v6_serveur as v6s

SAUMON = v6s.SAUMON


class PlansQuiNeSEmpilentPas(v6s.Base):
    """Objectif de base fixé (1 800 kcal par défaut ; dépense 2 530, poids 87 kg, plancher 1 530)."""

    def profil_base(self, cible=1800.0):
        r = calcul.valider_reglage(v6s.PERDRE)
        self.c = calcul.calculer(r, v6s.auj())
        self.c["cible_kcal"] = cible
        self.db.ecrire_profil(1, r, self.c, jour=v6s.auj() - timedelta(days=40))
        self.base_kcal = round(cible)
        self.plancher = max(calcul.PLANCHER_ABS, round(self.c["dej"]) - calcul.DEFICIT_JOUR_MAX)

    def setUp(self):
        super().setUp()
        self.profil_base()

    def mange(self, jour, kcal, repas="soir"):
        """Une ligne de ``kcal`` kcal (100 kcal pour 100 g : la quantité en g est le nombre de kcal)."""
        return self.note(jour, repas, (SAUMON, kcal), valeurs={"energie_kcal": 100})[0]

    def le(self, d):
        return mock.patch.object(self.srv, "aujourdhui", lambda: d)

    def jour_api(self, jour, auj):
        with self.le(auj):
            code, r = self.json("GET", f"/api/jour?date={jour.isoformat()}")
        self.assertEqual(code, 200, r)
        return r

    def decide(self, j, decision, auj):
        with self.le(auj):
            return self.json("POST", "/api/rattrapage", {"jour_exces": j.isoformat(), "decision": decision})

    def corrige(self, ligne, kcal, auj):
        with self.le(auj):
            code, r = self.json("PATCH", f"/api/journal/{ligne['id']}", {"quantite": kcal})
        self.assertEqual(code, 200, r)

    def a_venir(self, auj):
        """Plans (jour en excès) qui ont un jour de réduction aujourd'hui ou après, toutes décisions confondues."""
        with self.db.reserve.connexion() as cx:
            rangs = cx.execute("SELECT * FROM rattrapage WHERE user_id = 1").fetchall()
        return sorted(r["jour_exces"] for r in rangs
                      if any(j["date"] >= auj.isoformat() and j["reduction"] > 0 for j in self.db._plan_de(r)))

    def invariants(self, auj, quoi, *, base=None, plancher=None, de=-6, a=9, ecran=True):
        """Règles de Fable sur l'état de l'appli, jour par jour, de ``de`` à ``a`` jours autour d'aujourd'hui."""
        base = self.base_kcal if base is None else base
        plancher = self.plancher if plancher is None else plancher
        adj = self.db.ajustements_jours(1, None, auj)
        for k in range(de, a):
            d = (auj + timedelta(days=k)).isoformat()
            x = adj.get(d)
            if not x:
                continue
            self.assertLessEqual(x["kcal"], calcul.REDUC_MAX_JOUR, f"{quoi} : plus de 300 kcal retirées le {d} : {x}")
            self.assertLessEqual(len(x["rattrapages"]), 1, f"{quoi} : deux plans le {d} : {x}")
            self.assertGreaterEqual(base - x["kcal"], plancher, f"{quoi} : objectif sous le plancher le {d} : {x}")
        self.assertLessEqual(len(self.a_venir(auj)), 1, f"{quoi} : plusieurs plans avec un jour à venir")
        if ecran:  # ce que l'écran montre (GET /api/jour), aujourd'hui et les jours à venir
            for k in range(0, a):
                j = self.jour_api(auj + timedelta(days=k), auj)
                self.assertGreaterEqual(j["cible_kcal"], plancher, f"{quoi} : {j['date']} : {j['cible_kcal']}")
                self.assertLessEqual(-j["ajustement_kcal"], calcul.REDUC_MAX_JOUR, f"{quoi} : {j['date']}")
                self.assertLessEqual(len(j["rattrapages"]), 1, f"{quoi} : {j['date']} : {j['rattrapages']}")

    def test_1_B3_plan_fini_puis_jour_J_corrige_pendant_un_autre_plan(self):
        """B3 de la relecture : A (excès de 300 à D−1) accepté à D, fini à D+1 ; B (excès de 2 260 à D+1) accepté à
        D+2 ; à D+2, le jour D−1 corrigé de 2 100 à 4 060 kcal. A ne reprend rien par-dessus B."""
        d = v6s.auj()
        ja, jb = d - timedelta(days=1), d + timedelta(days=1)
        la = self.mange(ja, 2100)
        self.assertEqual(self.decide(ja, "accepte", d)[0], 200)
        self.assertEqual([self.jour_api(d + timedelta(days=k), d)["cible_kcal"] for k in (0, 1, 2)], [1650, 1650, 1800])
        self.mange(jb, 4060)
        d2 = d + timedelta(days=2)
        code, r = self.decide(jb, "accepte", d2)
        self.assertEqual(code, 200, r)
        self.corrige(la, 4060, d2)
        self.assertEqual([self.jour_api(d2 + timedelta(days=k), d2)["cible_kcal"] for k in range(5)],
                         [1530, 1530, 1530, 1530, 1800])
        j = self.jour_api(d2, d2)
        self.assertEqual(j["rattrapages"], [{"jour_exces": jb.isoformat(), "kcal": 270, "jour_n": 1, "jours_total": 4}])
        self.assertEqual(self.jour_api(d, d2)["cible_kcal"], 1650)  # les jours passés de A gardent leur objectif
        self.assertEqual(self.a_venir(d2), [jb.isoformat()])
        with self.le(d2):
            e = self.json("GET", "/api/rattrapage")[1]
        self.assertEqual([a["jour_exces"] for a in e["actifs"]], [jb.isoformat()])
        self.assertNotIn({"type": "mis_a_jour", "jour_exces": ja.isoformat()}, e["notes"])  # rien n'a bougé pour A
        self.invariants(d2, "B3")
        self.invariants(d2 + timedelta(days=1), "B3, lendemain")

    def test_2_objectif_de_base_qui_baisse_pendant_la_fenetre_d_un_plan_fini(self):
        """sonde_rattrapage3 : base 1 900, A (excès de 300) fini, B en cours ; Moi → Objectif passe la base à 1 700 :
        rien sous le plancher (1 530), un seul plan par jour."""
        self.profil_base(1900.0)
        d = v6s.auj()
        self.mange(d - timedelta(days=1), 2200)
        self.assertEqual(self.decide(d - timedelta(days=1), "accepte", d)[0], 200)
        jb = d + timedelta(days=1)
        self.mange(jb, 4160)
        d2 = d + timedelta(days=2)
        self.assertEqual(self.decide(jb, "accepte", d2)[0], 200)
        self.invariants(d2, "base 1 900")
        self.profil_base(1700.0)
        self.assertEqual(self.jour_api(d2, d2)["cible_kcal"], 1530)
        self.assertEqual([x["jour_exces"] for x in self.jour_api(d2 + timedelta(days=1), d2)["rattrapages"]],
                         [jb.isoformat()])
        self.invariants(d2, "base 1 700")

    def test_3_plan_retire_puis_autre_plan_puis_J_recorrige(self):
        """Seconde voie de B6 : A retiré (J corrigé sous le seuil), B accepté, puis J de A recorrigé à la hausse."""
        d = v6s.auj()
        ja = d - timedelta(days=1)
        la = self.mange(ja, 4060)
        self.decide(ja, "accepte", d)
        d1 = d + timedelta(days=1)
        self.corrige(la, 1900, d1)  # 100 au-dessus : sous le seuil, A est retiré
        self.assertEqual(self.a_venir(d1), [])
        self.mange(d1, 2700)  # 900 au-dessus de la base
        d2 = d + timedelta(days=2)
        self.assertEqual(self.decide(d1, "accepte", d2)[0], 200)
        self.corrige(la, 4060, d2)  # J de A de nouveau en excès, sa fenêtre encore ouverte (jusqu'à d+3)
        self.assertEqual(self.a_venir(d2), [d1.isoformat()])
        self.invariants(d2, "retiré puis remplacé")

    def test_4_l_acceptation_clot_les_plans_plus_anciens_et_annuler_les_rend(self):
        """À l'acceptation de B, A (fini, fenêtre encore ouverte) est clos ; « Annuler » juste après rend A tel qu'il
        était, et seul, A se rallonge de nouveau si son jour J est corrigé (B4 de la relecture, conforme)."""
        d = v6s.auj()
        ja, jb, d2 = d - timedelta(days=1), d + timedelta(days=1), d + timedelta(days=2)
        la = self.mange(ja, 2100)
        self.decide(ja, "accepte", d)
        self.mange(jb, 4060)
        self.decide(jb, "accepte", d2)
        with self.db.reserve.connexion() as cx:
            a = cx.execute("SELECT * FROM rattrapage WHERE user_id = 1 AND jour_exces = ?", (ja.isoformat(),)).fetchone()
        self.assertEqual((a["decision"], a["coupe_au"]), ("annule", d2.isoformat()))
        self.assertEqual(json.loads(a["plan"])[-1]["date"], (d + timedelta(days=1)).isoformat())  # ses jours restent
        with self.le(d2):
            code, r = self.json("POST", "/api/rattrapage/annuler", {"jour_exces": jb.isoformat(), "defaire": True})
        self.assertEqual(code, 200, r)
        self.assertEqual(r["proposition"]["jour_exces"], jb.isoformat())
        with self.db.reserve.connexion() as cx:
            a = cx.execute("SELECT * FROM rattrapage WHERE user_id = 1 AND jour_exces = ?", (ja.isoformat(),)).fetchone()
        self.assertEqual((a["decision"], a["coupe_au"]), ("accepte", None))
        self.corrige(la, 4060, d2)  # seul plan : il se rallonge dans sa fenêtre (règle de Fable, T7c)
        self.assertEqual([self.jour_api(d2 + timedelta(days=k), d2)["cible_kcal"] for k in (0, 1, 2)], [1530, 1530, 1800])
        self.invariants(d2, "après annuler")

    def test_5_fin_du_plan_dite_meme_si_un_autre_est_accepte_ce_jour_la(self):
        """Le plan A clos par l'acceptation de B le lendemain de sa fin : « Rattrapage du … terminé » reste dit."""
        d = v6s.auj()
        ja, jb, d2 = d - timedelta(days=1), d + timedelta(days=1), d + timedelta(days=2)
        self.mange(ja, 2100)
        self.decide(ja, "accepte", d)  # d et d+1
        self.mange(jb, 4060)
        with self.le(d2):
            self.assertIn({"type": "fin", "jour_exces": ja.isoformat()}, self.json("GET", "/api/rattrapage")[1]["notes"])
        self.decide(jb, "accepte", d2)
        with self.le(d2):
            self.assertIn({"type": "fin", "jour_exces": ja.isoformat()}, self.json("GET", "/api/rattrapage")[1]["notes"])
        # un plan coupé (remplacé en cours) n'est pas dit « terminé »
        self.setUp()
        jc = d - timedelta(days=1)
        self.mange(jc, 4060)
        self.decide(jc, "accepte", d)  # d à d+3
        self.mange(d, 2200, "midi")
        d1 = d + timedelta(days=1)
        self.decide(d, "accepte", d1)
        for k in range(1, 6):
            with self.le(d + timedelta(days=k)):
                notes = self.json("GET", "/api/rattrapage")[1]["notes"]
            self.assertNotIn({"type": "fin", "jour_exces": jc.isoformat()}, notes, k)

    def test_6_B6_scenarios_tires(self):
        """B6 de la relecture, mêmes graines : accepter, refuser, corriger un jour, annuler, au hasard sur 6 jours ;
        les invariants à chaque pas."""
        D = date(2026, 12, 2)
        db, cat = self.db, self.cat

        def j(n):
            return D + timedelta(days=n)

        def mange(jour, kcal):
            return db.ajouter(1, dict(cat.aliment(SAUMON), energie_kcal=100), kcal, "soir", jour)

        violations = []
        for s in range(400):
            r2 = random.Random(s)
            base = r2.choice([1573, 1600, 1700, 1800, 1900, 2100])
            with db.reserve.connexion() as cx, cx:
                for t in ("journal", "profil", "journal_corbeille", "rattrapage"):
                    cx.execute(f"DELETE FROM {t} WHERE 1 = 1")
            r = calcul.valider_reglage(v6s.PERDRE)
            c = calcul.calculer(r, D)
            c["cible_kcal"] = float(base)
            db.ecrire_profil(1, r, c, jour=D - timedelta(days=40))
            plancher = max(1500, round(c["dej"]) - 1000)
            lignes = {}
            for k in range(-3, 6):
                if r2.random() < 0.55:
                    lignes[k] = mange(j(k), base + r2.choice([-400, -100, 0, 250, 300, 350, 600, 900, 1500, 2300]))
            for pas in range(0, 6):
                auj = j(pas)
                p = db.proposition_rattrapage(1, auj)
                if p is not None:
                    try:
                        db.decider_rattrapage(1, date.fromisoformat(p["jour_exces"]),
                                              r2.choice(["accepte", "accepte", "refuse", "vu"]) if p["type"] == "plan"
                                              else "vu", auj)
                    except RattrapageImpossible:
                        pass
                if r2.random() < 0.35 and lignes:
                    k = r2.choice([x for x in lignes if x <= pas] or list(lignes))
                    if k <= pas:
                        db.modifier(1, lignes[k]["id"], auj, quantite=base + r2.choice([-300, 0, 200, 400, 1000, 2500]))
                if r2.random() < 0.12:
                    for a in db.rattrapages_actifs(1, auj):
                        db.annuler_rattrapage(1, date.fromisoformat(a["jour_exces"]), auj)
                adj = db.ajustements_jours(1, None, auj)
                for jour_iso, x in adj.items():
                    if x["kcal"] > 300 or base - x["kcal"] < plancher or len(x["rattrapages"]) > 1:
                        violations.append((s, pas, jour_iso, x))
                if len(self.a_venir(auj)) > 1:
                    violations.append((s, pas, "plusieurs plans à venir", self.a_venir(auj)))
        self.assertEqual(violations, [])


@unittest.skipUnless(v6c.CATALOGUE_REEL.is_file(), f"catalogue réel absent : {v6c.CATALOGUE_REEL}")
class SecondNomDUneTete(unittest.TestCase):
    """n1 de la relecture t_c8ab9189 : une tête Ciqual « X ou Y » (« Châtaigne ou marron », « Sandwich grec ou kebab »)
    a deux noms pour le même aliment ; le second n'était pas reconnu (sonde_ou : 21 sur 76), et le nom partait vers un
    plat qui le contient (kebab → « Sauce kebab », 433 kcal au lieu de 232). Vrai catalogue, lecture seule."""

    @classmethod
    def setUpClass(cls):
        from merlin_catalogue import stockage
        from merlin_web.rapprochement import Rapprocheur
        from merlin_web.recherche import Catalogue
        cls.normaliser = staticmethod(stockage.normaliser)
        cls.cat = Catalogue(v6c.CATALOGUE_REEL)
        cls.r = Rapprocheur(cls.cat)

    @classmethod
    def tearDownClass(cls):
        cls.cat.fermer()

    def tete(self, nom, etat):
        a = self.r.rapprocher(nom, etat)
        self.assertIsNotNone(a, nom)
        return self.normaliser(a["nom"]).replace("œ", "oe")

    def test_1_noms_courants(self):
        for nom, etat, tete in (("kebab", "autre", "sandwich grec ou kebab"), ("crème glacée", "autre", "glace ou creme glacee"),
                                ("colin", "cru", "lieu jaune ou colin"), ("colin", "cuit", "lieu jaune ou colin"),
                                ("pâté impérial", "cuit", "nem ou pate imperial"), ("blettes", "cuit", "bette ou blette")):
            with self.subTest(nom=nom, etat=etat):
                self.assertTrue(self.tete(nom, etat).startswith(tete), self.tete(nom, etat))

    def test_2_la_tete_directe_passe_devant(self):
        """Le second nom ne passe qu'après une fiche dont la tête commence par l'aliment, et seulement pour deux noms
        courts (« Sauce au fromage pour risotto ou pâtes » n'est pas une autre façon de dire « pâtes »)."""
        self.assertTrue(self.tete("pâtes", "cuit").startswith("pates seches"))
        self.assertTrue(self.tete("semoule", "cuit").startswith("semoule ou graine de couscous"))
        self.assertTrue(self.tete("lait fermenté", "autre").startswith("lait fermente"))

    def test_3_toutes_les_tetes_x_ou_y(self):
        """La sonde de la relecture (sonde_ou.py), en test : chaque second nom des têtes Ciqual « X ou Y » (un ou deux
        mots chacun), demandé dans l'état de sa fiche. 21 sur 76 avant ; plancher mesuré : 63."""
        import re
        vus, total, bons = set(), 0, 0
        for (d, *_), (nom_fr, _en) in zip(self.cat.generiques, self.cat.noms_generiques):
            if not nom_fr or not d["cle"].startswith("ciqual:"):
                continue
            tete = nom_fr.split(",")[0].split("(")[0].strip()
            m = re.fullmatch(r"([\w'’-]+(?: [\w'’-]+)?) ou ([\w'’-]+(?: [\w'’-]+)?)", tete)
            if not m or m.group(2).lower() in vus:
                continue
            vus.add(m.group(2).lower())
            bas = nom_fr.lower()
            etat = ("cru" if re.search(r"\bcrue?s?\b", bas) else "cuit" if re.search(r"cuit|bouilli|grill|rôti|frit", bas)
                    else "autre")
            a = self.r.rapprocher(m.group(2), etat)
            total += 1
            bons += bool(a) and a["nom"].split(",")[0].split("(")[0].strip() == tete
        self.assertEqual(total, 76)
        self.assertGreaterEqual(bons, 63)


if __name__ == "__main__":
    unittest.main()
