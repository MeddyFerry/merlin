"""Moments (lot web v3, direction artistique demandée par Meddy le 26/11) : ce qui se fête ou se signale
après une action. Module pur (`merlin_web.moments`) puis API réelle sur un port éphémère.

Un moment ne se déclenche qu'au passage d'un seuil (avant : non, après : oui), une seule fois pour ce
passage ; un réessai d'ajout (même id_client) n'en rend aucun.
"""
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

from merlin_web import calcul, moments, serveur
from merlin_web.donnees import Donnees
from merlin_web.recherche import Catalogue

from .fabrique import construire

REGLAGE = dict(poids_kg=87, taille_cm=180, age=32, sexe="homme", activite="leger", objectif="perdre",
               poids_vise_kg=77)


def jour(mange: float, cible: Optional[float] = 2000.0, prot: float = 0.0, cible_p: Optional[float] = 150.0,
         lignes: int = 1) -> dict:
    return {"cible_kcal": cible, "mange_kcal": mange, "proteines_g": prot, "cible_proteines_g": cible_p,
            "nb_lignes": lignes}


def types(liste):
    return [m["type"] for m in liste]


class EtatDuJour(unittest.TestCase):
    def test_bande_de_cinq_pour_cent(self):
        self.assertEqual(moments.etat_jour(None, 500), "sans_cible")
        self.assertEqual(moments.etat_jour(2000, 0), "en_cours")
        self.assertEqual(moments.etat_jour(2000, 1899.9), "en_cours")
        self.assertEqual(moments.etat_jour(2000, 1900), "atteinte")  # − 5 %
        self.assertEqual(moments.etat_jour(2000, 2100), "atteinte")  # + 5 %
        self.assertEqual(moments.etat_jour(2000, 2100.1), "depasse")

    def test_proteines(self):
        self.assertFalse(moments.proteines_atteintes(None, 300))
        self.assertFalse(moments.proteines_atteintes(150, 149.9))
        self.assertTrue(moments.proteines_atteintes(150, 150))

    def test_serie_de_jours_suivis(self):
        j = date(2026, 11, 26)
        self.assertEqual(moments.serie([], j), 0)
        self.assertEqual(moments.serie([j], j), 1)
        self.assertEqual(moments.serie([j - timedelta(days=k) for k in range(7)], j), 7)
        self.assertEqual(moments.serie([j, j - timedelta(days=1), j - timedelta(days=3)], j), 2)  # un trou arrête
        self.assertEqual(moments.serie(["2026-11-26", "2026-11-25"], j), 2)  # dates ISO acceptées


class ApresAjout(unittest.TestCase):
    def test_premier_aliment_du_jour(self):
        m = moments.apres_ajout(jour(0, lignes=0), jour(300))
        self.assertEqual(types(m), ["premier"])
        self.assertEqual(m[0]["titre"], "Bien commencé")
        self.assertEqual(moments.apres_ajout(jour(300), jour(600, lignes=2)), [])  # rien à fêter

    def test_proteines_atteintes_une_fois(self):
        self.assertEqual(types(moments.apres_ajout(jour(900, prot=140), jour(1000, prot=152, lignes=2))), ["proteines"])
        self.assertEqual(moments.apres_ajout(jour(1000, prot=152), jour(1100, prot=160, lignes=2)), [])

    def test_cible_atteinte_a_cinq_pour_cent(self):
        m = moments.apres_ajout(jour(1700), jour(1950, lignes=2))
        self.assertEqual(types(m), ["cible"])
        self.assertEqual(m[0]["ton"], "succes")
        self.assertEqual(moments.apres_ajout(jour(1950), jour(2000, lignes=2)), [])  # déjà dans la bande

    def test_depassement_sans_reproche(self):
        m = moments.apres_ajout(jour(1950), jour(2180, lignes=2))
        self.assertEqual(types(m), ["depassement"])
        d = m[0]
        self.assertEqual((d["ton"], d["ecart_kcal"]), ("erreur", 180))
        self.assertIn("180", d["titre"])
        texte = (d["titre"] + " " + d["texte"]).lower()
        for mot in ("trop", "dépass", "attention", "!", "erreur", "échec", "raté"):
            self.assertNotIn(mot, texte)
        self.assertEqual(moments.apres_ajout(jour(2180), jour(2300, lignes=2)), [])  # déjà au-dessus
        # d'un coup de sous la bande à au-dessus : seulement le dépassement
        self.assertEqual(types(moments.apres_ajout(jour(1000), jour(2500, lignes=2))), ["depassement"])

    def test_serie_remplace_le_premier_aliment(self):
        for n in (3, 7, 30):
            m = moments.apres_ajout(jour(0, lignes=0), jour(300), serie_jours=n)
            self.assertEqual(types(m), ["serie"], n)
            self.assertEqual(m[0]["jours"], n)
            self.assertEqual(m[0]["ton"], "attention")
        for n in (1, 2, 4, 8, 31):
            self.assertEqual(types(moments.apres_ajout(jour(0, lignes=0), jour(300), serie_jours=n)), ["premier"], n)

    def test_ordre_d_importance(self):
        m = moments.apres_ajout(jour(0, prot=0, lignes=0), jour(1950, prot=160), serie_jours=7)
        self.assertEqual(types(m), ["serie", "cible", "proteines"])
        m = moments.apres_ajout(jour(0, prot=0, lignes=0), jour(1950, prot=160))
        self.assertEqual(types(m), ["cible", "proteines", "premier"])

    def test_sans_cible_pas_de_seuil(self):
        self.assertEqual(types(moments.apres_ajout(jour(0, cible=None, cible_p=None, lignes=0),
                                                   jour(5000, cible=None, cible_p=None))), ["premier"])

    def test_chaque_moment_dit_un_mot(self):
        """WCAG 1.4.1 : la couleur n'est jamais le seul signal, chaque moment a un titre."""
        tous = (moments.apres_ajout(jour(0, prot=0, lignes=0), jour(1950, prot=160), serie_jours=3)
                + moments.apres_ajout(jour(1950), jour(2200, lignes=2))
                + moments.apres_ajout(jour(0, lignes=0), jour(10)) + moments.apres_pesee([87.0], 85.9, "perdre")
                + moments.apres_pesee([87.0], 86.5, "perdre"))
        self.assertEqual({m["type"] for m in tous},
                         {"serie", "cible", "proteines", "depassement", "premier", "jalon", "pesee"})
        for m in tous:
            self.assertTrue(m["titre"].strip(), m)
            self.assertIn(m["ton"], {"action", "succes", "attention", "erreur", "info"})


class ApresPesee(unittest.TestCase):
    def test_pesee_notee(self):
        m = moments.apres_pesee([87.0], 86.4, "perdre")
        self.assertEqual(types(m), ["pesee"])
        self.assertEqual(m[0]["ton"], "attention")

    def test_chaque_kg_perdu_est_un_jalon(self):
        self.assertEqual(types(moments.apres_pesee([87.0], 86.0, "perdre")), ["jalon"])  # 87 − 86 = 1 kg pile
        m = moments.apres_pesee([87.0, 86.4], 85.9, "perdre")
        self.assertEqual((types(m), m[0]["kg"]), (["jalon"], 1))
        self.assertIn("1 kg", m[0]["titre"])
        # remonter puis redescendre au même kg n'est pas un nouveau jalon : le record compte
        self.assertEqual(types(moments.apres_pesee([87.0, 85.9, 86.2], 85.8, "perdre")), ["pesee"])
        m = moments.apres_pesee([87.0, 85.9, 86.2], 84.9, "perdre")
        self.assertEqual((types(m), m[0]["kg"]), (["jalon"], 2))
        # deux kilos d'un coup : un seul jalon, le plus grand
        self.assertEqual(moments.apres_pesee([87.0], 84.7, "perdre")[0]["kg"], 2)

    def test_pas_de_jalon_hors_perte(self):
        for objectif in ("garder", "muscle", None):
            self.assertEqual(types(moments.apres_pesee([87.0], 85.0, objectif)), ["pesee"], objectif)
        self.assertEqual(types(moments.apres_pesee([], 85.0, "perdre")), ["pesee"])  # pas de départ
        self.assertEqual(types(moments.apres_pesee([87.0], 87.6, "perdre")), ["pesee"])


class BilanDeLaSemaine(unittest.TestCase):
    def semaine(self, valeurs, cible=2000.0):
        lundi = date(2026, 11, 23)
        return [{"date": (lundi + timedelta(days=i)).isoformat(), "mange_kcal": v or 0.0,
                 "proteines_g": 160.0 if v else 0.0, "lignes": 1 if v else 0, "cible_kcal": cible}
                for i, v in enumerate(valeurs)]

    def test_bilan(self):
        b = moments.bilan_semaine(self.semaine([1950, 2300, None, 1800, 2000, None, 1500]), 150.0,
                                  [{"jour": "2026-11-24", "poids_kg": 86.0}, {"jour": "2026-11-28", "poids_kg": 85.2}],
                                  poids_avant=86.6)
        self.assertEqual((b["du"], b["au"]), ("2026-11-23", "2026-11-29"))
        self.assertEqual(b["jours_notes"], 5)
        self.assertAlmostEqual(b["moyenne_kcal"], (1950 + 2300 + 1800 + 2000 + 1500) / 5)
        self.assertEqual(b["jours_dans_cible"], 2)  # 1 950 et 2 000 (1 800 est sous la bande)
        self.assertEqual(b["jours_proteines"], 5)
        self.assertAlmostEqual(b["variation_kg"], -1.4)  # dernière pesée de la semaine − pesée d'avant

    def test_semaine_vide_ou_sans_pesee(self):
        self.assertIsNone(moments.bilan_semaine(self.semaine([None] * 7), 150.0, [], None))
        b = moments.bilan_semaine(self.semaine([1900] + [None] * 6), 150.0, [], None)
        self.assertIsNone(b["variation_kg"])
        b = moments.bilan_semaine(self.semaine([1900] + [None] * 6), 150.0, [{"jour": "2026-11-25", "poids_kg": 85.0}], None)
        self.assertIsNone(b["variation_kg"])  # une seule pesée, rien avant : pas de variation


class ApiMoments(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.cat = Catalogue(construire(d))
        cls.db = Donnees(d / "merlin.db")
        cls.srv = serveur.creer_serveur("127.0.0.1", 0, cls.cat, cls.db, journal=False)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.cat.fermer()
        cls.db.fermer()
        cls.tmp.cleanup()

    def setUp(self):
        with self.db.reserve.connexion() as cx, cx:
            for t in ("journal", "pesee", "profil"):
                cx.execute(f"DELETE FROM {t}")
        self.auj = self.srv.aujourdhui()
        r = calcul.valider_reglage(REGLAGE)
        self.calc = calcul.calculer(r, self.auj)
        self.db.ecrire_profil(1, r, self.calc, jour=self.auj)  # première pesée : 87 kg

    def json(self, methode, chemin, corps=None):
        data = None if corps is None else json.dumps(corps).encode()
        h = {"Content-Type": "application/json"} if corps is not None else {}
        req = urllib.request.Request(self.base + chemin, data=data, method=methode, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def ajoute(self, cle, quantite, **k):
        return self.json("POST", "/api/journal", dict(cle=cle, quantite=quantite, repas="midi",
                                                      jour=self.auj.isoformat(), **k))

    def test_ajouts_et_seuils(self):
        code, r = self.ajoute("ciqual:19024", 100, id_client="essai-0001")  # skyr : 61 kcal, 10,5 g
        self.assertEqual((code, types(r["moments"])), (201, ["premier"]))
        code, r = self.ajoute("ciqual:19024", 100, id_client="essai-0001")  # réessai : même ligne, pas de fête
        self.assertEqual((code, r["moments"]), (200, []))
        self.assertEqual(types(self.ajoute("ciqual:19024", 100)[1]["moments"]), [])
        # saumon : 205 kcal et 22,5 g pour 100 g ; protéines visées 1,8 g/kg × 77 (poids visé) = 138,6 g
        self.assertEqual(types(self.ajoute("ciqual:26037", 500)[1]["moments"]), [])  # 21 + 112,5 g : pas encore
        r = self.ajoute("ciqual:26037", 30)[1]  # 133,5 + 6,75 g ≥ 138,6 : protéines atteintes
        self.assertEqual(types(r["moments"]), ["proteines"])
        cible = self.calc["cible_kcal"]
        mange = r["jour"]["mange_kcal"]
        q = round((cible - mange) / 205 * 100, 1)
        r = self.ajoute("ciqual:26037", q)[1]  # juste sur la cible
        self.assertIn("cible", types(r["moments"]))
        self.assertEqual(r["jour"]["etat"], "atteinte")
        r = self.ajoute("ciqual:26037", 200)[1]  # + 410 kcal : au-dessus de la bande
        self.assertEqual(types(r["moments"]), ["depassement"])
        self.assertEqual(r["moments"][0]["ecart_kcal"], round(r["jour"]["mange_kcal"] - cible))
        self.assertEqual(r["jour"]["etat"], "depasse")
        _, j = self.json("GET", f"/api/jour?date={self.auj.isoformat()}")
        self.assertEqual((j["etat"], j["ecart_kcal"], j["nb_lignes"]), ("depasse", r["moments"][0]["ecart_kcal"], 6))
        self.assertTrue(j["proteines_atteintes"])

    def test_proteines_au_passage_seulement(self):
        self.ajoute("ciqual:26037", 600)  # 135 g
        r = self.ajoute("ciqual:26037", 100)[1]  # 157,5 g ≥ 138,6
        self.assertIn("proteines", types(r["moments"]))
        self.assertNotIn("proteines", types(self.ajoute("ciqual:19024", 50)[1]["moments"]))

    def test_serie_de_trois_jours(self):
        a = self.cat.aliment("ciqual:19024")
        for k in (1, 2):
            self.db.ajouter(1, a, 100, "midi", self.auj - timedelta(days=k))
        r = self.ajoute("ciqual:19024", 100)[1]
        self.assertEqual(types(r["moments"]), ["serie"])
        self.assertEqual(r["moments"][0]["jours"], 3)

    def test_jour_passe_pas_de_serie(self):
        a = self.cat.aliment("ciqual:19024")
        self.db.ajouter(1, a, 100, "midi", self.auj - timedelta(days=3))
        self.db.ajouter(1, a, 100, "midi", self.auj - timedelta(days=1))
        hier = self.auj - timedelta(days=2)  # combler le trou d'avant-hier : premier aliment de ce jour-là
        _, r = self.json("POST", "/api/journal", dict(cle="ciqual:19024", quantite=100, repas="midi",
                                                      jour=hier.isoformat()))
        self.assertEqual(types(r["moments"]), ["premier"])

    def test_pesees_et_jalons(self):
        def pese(p):
            code, r = self.json("POST", "/api/pesees", {"poids_kg": p})
            self.assertEqual(code, 201)
            return types(r["moments"]), r["moments"]
        self.assertEqual(pese(86.4)[0], ["pesee"])
        t, m = pese(85.9)
        self.assertEqual((t, m[0]["kg"]), (["jalon"], 1))
        self.assertEqual(pese(86.2)[0], ["pesee"])
        self.assertEqual(pese(85.8)[0], ["pesee"])
        t, m = pese(84.9)
        self.assertEqual((t, m[0]["kg"]), (["jalon"], 2))

    def test_pesee_passee_pas_de_moment(self):
        # pesée d'un jour passé, pas la plus récente : notée, le profil ne bouge pas, pas de fête
        code, r = self.json("POST", "/api/pesees", {"poids_kg": 80.0,
                                                    "jour": (self.auj - timedelta(days=30)).isoformat()})
        self.assertEqual((code, r["moments"]), (201, []))

    def test_bilan_du_lundi(self):
        lundi = self.auj - timedelta(days=self.auj.weekday())
        if lundi == self.auj:
            lundi += timedelta(days=7)
        a = self.cat.aliment("ciqual:26037")
        debut = lundi - timedelta(days=7)
        self.db.ajouter(1, a, 900, "midi", debut)  # 1 845 kcal : dans la bande de 1 812
        self.db.ajouter(1, a, 300, "midi", debut + timedelta(days=2))
        code, r = self.json("GET", f"/api/bilan?lundi={lundi.isoformat()}")
        self.assertEqual(code, 200)
        b = r["bilan"]
        self.assertEqual((b["du"], b["au"]), (debut.isoformat(), (lundi - timedelta(days=1)).isoformat()))
        self.assertEqual((b["jours_notes"], b["jours_dans_cible"]), (2, 1))
        self.assertAlmostEqual(b["cible_kcal"], self.calc["cible_kcal"])
        code, r = self.json("GET", f"/api/bilan?lundi={(lundi + timedelta(days=14)).isoformat()}")
        self.assertEqual((code, r["bilan"]), (200, None))  # semaine vide : pas de carte
        code, r = self.json("GET", f"/api/bilan?lundi={(lundi + timedelta(days=1)).isoformat()}")
        self.assertEqual(code, 400)  # pas un lundi
        self.assertEqual(self.json("GET", "/api/bilan?lundi=hier")[0], 400)


if __name__ == "__main__":
    unittest.main()
