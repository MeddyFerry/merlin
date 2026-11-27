"""Recherche : Ciqual en tête, puis USDA génériques ; pour les marques, OFF vendus en France,
puis USDA Branded, puis le reste d'OFF."""
import contextlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from merlin_catalogue import stockage
from merlin_catalogue.modele import Aliment

from merlin_web import recherche
from merlin_web.recherche import Catalogue

from .fabrique import CODE_NUTELLA, CODE_USDA_SEUL, construire
from .test_relecture import catalogue_marques
from .test_relecture_v2 import catalogue_cola, catalogue_eau


class Recherche(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cat = Catalogue(construire(Path(cls.tmp.name)))

    @classmethod
    def tearDownClass(cls):
        cls.cat.fermer()
        cls.tmp.cleanup()

    def cles(self, q, **k):
        return [r["cle"] for r in self.cat.chercher(q, **k)]

    def test_ciqual_en_tete_puis_off_france_puis_autres(self):
        c = self.cles("saumon")
        # Ciqual d'abord, ceux qui commencent par le mot devant ; un seul mot : le saumon cuit avant le fumé
        self.assertEqual(c[:3], ["ciqual:26037", "ciqual:26036", "ciqual:17645"])
        self.assertLess(c.index("off:3263670114416"), c.index("off:4005500074113"))

    def test_mot_entier_avant_prefixe(self):
        c = self.cles("lait")
        self.assertLess(c.index("ciqual:19024b"), c.index("ciqual:20031"))

    def test_sans_energie_exclu(self):
        self.assertNotIn("ciqual:99001", self.cles("saumon"))

    def test_generiques_usda_avant_marques_usda(self):
        c = self.cles("salmon")
        self.assertLess(c.index("usda:175168"), c.index("usda:900001"))
        self.assertTrue(c[0].startswith("ciqual:"))  # nom anglais de Ciqual

    def test_marque_off_france_avant_usda_branded(self):
        c = self.cles("nutella")
        self.assertEqual(c[0], f"off:{CODE_NUTELLA}")
        self.assertIn("usda:900002", c)

    def test_accents_et_plusieurs_mots(self):
        self.assertEqual(self.cles("saumon cuit")[0], "ciqual:26037")
        self.assertIn(f"off:{CODE_NUTELLA}", self.cles("pate a tartiner"))
        self.assertEqual(self.cles("RIZ basmati")[0], "ciqual:9125")

    def test_requetes_vides_ou_bizarres(self):
        for q in ("", "   ", '"', "*", "a", "(-)", "' OR 1=1 --", "NEAR(x y)"):
            with self.subTest(q=q):
                self.assertIsInstance(self.cat.chercher(q), list)

    def test_limite(self):
        self.assertEqual(len(self.cat.chercher("saumon", limite=2)), 2)

    def test_champs_publics(self):
        r = self.cat.chercher("skyr")[0]
        for k in ("cle", "nom", "marque", "source", "source_libelle", "energie_kcal", "proteines_g", "unite"):
            self.assertIn(k, r)
        self.assertEqual(r["source_libelle"], "Ciqual (Anses)")
        self.assertEqual(r["unite"], "g")

    def test_aliment_par_cle(self):
        a = self.cat.aliment("ciqual:26037")
        self.assertEqual(a["nom"], "Saumon, cuit au four")
        self.assertEqual(a["energie_kcal"], 205)
        self.assertEqual(a["licence"], "Etalab 2.0")
        self.assertIsNone(self.cat.aliment("ciqual:inconnu"))

    def test_code_barres(self):
        self.assertEqual(self.cat.par_code(CODE_NUTELLA)["cle"], f"off:{CODE_NUTELLA}")  # OFF FR avant USDA
        self.assertEqual(self.cat.par_code("012345678905")["cle"], "usda:900001")  # UPC-A normalisé
        self.assertIsNone(self.cat.par_code("3017620422004"))  # clé de contrôle fausse
        self.assertIsNone(self.cat.par_code("pas un code"))

    def test_lecture_seule(self):
        with self.cat.reserve.connexion() as cx, self.assertRaises(sqlite3.OperationalError):
            cx.execute("DELETE FROM aliment WHERE cle = 'ciqual:26037'")


VIANDES, FRUITS_LEGUMES, CEREALES, OEUFS = ("viandes, oeufs, poissons", "fruits, légumes, légumineuses et oléagineux",
                                            "produits céréaliers", "viandes, oeufs, poissons")


def _ciqual(code, nom, groupe=None):
    return Aliment("ciqual", code, nom, groupe=groupe, energie_kcal=150, proteines_g=20.0, lipides_g=5.0,
                   licence="Etalab 2.0", version_source="test")


def _usda(code, nom, groupe):
    return Aliment("usda", code, None, nom, groupe=groupe, energie_kcal=50, proteines_g=1.0, licence="CC0 1.0",
                   version_source="test")


def catalogue_cuisson(dossier: Path) -> Path:
    """Noms et groupes Ciqual réels (table 2025) : saumon, pomme, pomme de terre, carotte, champignon, riz, poulet,
    pain, oeuf ; noms et groupes USDA SR Legacy réels : carottes et lentilles."""
    chemin = dossier / "cuisson.db"
    cx = stockage.ouvrir(chemin)
    stockage.charger(cx, [
        _ciqual("26037", "Saumon fumé", VIANDES), _ciqual("26036", "Saumon, élevage, cru", VIANDES),
        _ciqual("26161", "Saumon, sauvage, cru", VIANDES),
        _ciqual("26229", "Saumon, grillé/poêlé", VIANDES), _ciqual("26038", "Saumon, cuit à la vapeur", VIANDES),
        _ciqual("26230", "Saumon, élevage, rôti/cuit au four", VIANDES), _ciqual("26695", "Saumon, sauvage, fumé", VIANDES),
        _ciqual("25210", "Saumon farci, préemballé", "entrées et plats composés"),
        _ciqual("13039", "Pomme, chair et peau, crue", FRUITS_LEGUMES), _ciqual("13111", "Pomme, sèche", FRUITS_LEGUMES),
        _ciqual("13175", "Pomme, chair sans peau, rôtie/cuite au four", FRUITS_LEGUMES),
        _ciqual("4003", "Pomme de terre, bouillie/cuite à l'eau", FRUITS_LEGUMES),
        _ciqual("4008", "Pomme de terre, sans peau, crue", FRUITS_LEGUMES),
        _ciqual("20009", "Carotte, crue", FRUITS_LEGUMES), _ciqual("20353", "Carotte, cuite (aliment moyen)", FRUITS_LEGUMES),
        _ciqual("20307", "Carotte, cuite à la vapeur", FRUITS_LEGUMES), _ciqual("20261", "Carotte, purée", FRUITS_LEGUMES),
        _ciqual("20212", "Champignon, lentin comestible ou shiitaké, cuit", FRUITS_LEGUMES),
        _ciqual("20160", "Champignon, cèpe, cru", FRUITS_LEGUMES), _ciqual("20010", "Champignon, tout type, cru", FRUITS_LEGUMES),
        _ciqual("20011", "Champignon, tout type, appertisé, égoutté", FRUITS_LEGUMES),
        _ciqual("9104", "Riz blanc, cuit, sans sel ajouté", CEREALES), _ciqual("9100", "Riz blanc, cru", CEREALES),
        _ciqual("36017", "Poulet, filet sans peau cru", VIANDES), _ciqual("36018", "Poulet, filet sans peau grillé/poêlé", VIANDES),
        _ciqual("7160", "Pain blanc, sans sel ajouté", CEREALES), _ciqual("7004", "Pain blanc, passé au grille-pain", CEREALES),
        _ciqual("22000", "Oeuf cru", OEUFS), _ciqual("22010", "Oeuf dur", OEUFS), _ciqual("22013", "Oeuf, en poudre", OEUFS),
    ], source="ciqual", version="test", lot="ciqual")
    stockage.charger(cx, [
        _usda("170393", "Carrots, raw", "Vegetables and Vegetable Products"),
        _usda("169339", "Carrots, cooked, boiled, drained, with salt", "Vegetables and Vegetable Products"),
        _usda("172420", "Lentils, raw", "Legumes and Legume Products"),
        _usda("172421", "Lentils, mature seeds, cooked, boiled, without salt", "Legumes and Legume Products"),
        # la lentille germée est classée dans les légumes par l'USDA (relecture t_51495c29, n2)
        _usda("168427", "Lentils, sprouted, raw", "Vegetables and Vegetable Products"),
    ], source="usda", version="test", lot="usda_sr_legacy")
    cx.close()
    return chemin


def cles(cat, q):
    return [r["cle"] for r in cat.chercher(q)]


class OrdreCuisson(unittest.TestCase):
    """Un seul mot : parmi les génériques d'un même aliment, le cuit avant le cru et le fumé (test d'interface du
    26/11 : « saumon » donnait « Saumon fumé » en tête). Plusieurs mots : ordre inchangé."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cat = Catalogue(catalogue_cuisson(Path(cls.tmp.name)))

    @classmethod
    def tearDownClass(cls):
        cls.cat.fermer()
        cls.tmp.cleanup()

    def test_un_mot_cuit_avant_fume_et_cru(self):
        c = cles(self.cat, "saumon")
        # grillé/poêlé, à la vapeur, rôti/cuit au four : les plus courts devant
        self.assertEqual(c[:3], ["ciqual:26229", "ciqual:26038", "ciqual:26230"])
        # le reste garde l'ordre d'avant (le plus court d'abord), « Saumon farci » compris
        self.assertEqual(c[3:], ["ciqual:26037", "ciqual:26036", "ciqual:26161", "ciqual:26695", "ciqual:25210"])

    def test_deux_mots_ordre_inchange(self):
        self.assertEqual(cles(self.cat, "saumon elevage"), ["ciqual:26036", "ciqual:26230"])  # cru (3 mots) d'abord
        self.assertEqual(cles(self.cat, "saumon cuit"), ["ciqual:26038", "ciqual:26230"])

    def test_pomme_crue_puis_seche_avant_la_pomme_de_terre(self):
        # fruits et légumes : cru d'abord (décision de Meddy du 26/11, relecture t_7c6e5b36, Q1) ; la pomme crue,
        # puis la sèche, avant toute pomme de terre ; ensuite l'ordre d'avant la règle du cuit (le plus court)
        c = cles(self.cat, "pomme")
        self.assertEqual(c, ["ciqual:13039", "ciqual:13111", "ciqual:4008", "ciqual:4003", "ciqual:13175"])

    def test_sans_version_crue_rien_ne_bouge(self):
        # « passé au grille-pain » : grillé, mais il n'y a pas de pain cru ; ordre d'avant (le plus court)
        self.assertEqual(cles(self.cat, "pain"), ["ciqual:7160", "ciqual:7004"])

    def test_oeuf_dur_avant_oeuf_cru(self):
        self.assertEqual(cles(self.cat, "oeuf"), ["ciqual:22010", "ciqual:22000", "ciqual:22013"])


class FruitsEtLegumesCruDAbord(unittest.TestCase):
    """Décision de Meddy du 26/11 (relecture t_7c6e5b36, Q1) : « cuit d'abord, sauf fruits et légumes (cru d'abord
    pour eux) ». Un seul mot : un générique du groupe Ciqual « fruits, légumes, légumineuses et oléagineux », ou des
    groupes USDA des légumes et des fruits, passe cru d'abord ; tout le reste garde cuit d'abord."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cat = Catalogue(catalogue_cuisson(Path(cls.tmp.name)))

    @classmethod
    def tearDownClass(cls):
        cls.cat.fermer()
        cls.tmp.cleanup()

    def test_cru_en_tete_pour_les_fruits_et_legumes(self):
        for q, cru in (("pomme", "ciqual:13039"), ("carotte", "ciqual:20009"), ("champignon", "ciqual:20160"),
                       ("carrots", "usda:170393")):
            with self.subTest(q=q):
                self.assertEqual(cles(self.cat, q)[0], cru)

    def test_le_cru_ne_descend_pas(self):
        # « Champignon, cèpe, cru » (3 mots) était déjà devant les autres sans la règle du cuit : il reste en tête,
        # et les deux crus passent devant l'appertisé et le cuit
        self.assertEqual(cles(self.cat, "champignon"), ["ciqual:20160", "ciqual:20010", "ciqual:20011", "ciqual:20212"])
        self.assertEqual(cles(self.cat, "carotte"), ["ciqual:20009", "ciqual:20261", "ciqual:20353", "ciqual:20307"])

    def test_cuit_en_tete_pour_le_reste(self):
        for q, cuit in (("riz", "ciqual:9104"), ("saumon", "ciqual:26229"), ("poulet", "ciqual:36018"),
                        ("lentils", "usda:172421")):  # USDA : les légumineuses ne sont pas des légumes
            with self.subTest(q=q):
                self.assertEqual(cles(self.cat, q)[0], cuit)

    def test_n2_seule_une_fiche_fruit_ou_legume_remonte_crue(self):
        # relecture t_51495c29, n2 : « Lentils, sprouted, raw » (légumes USDA) a la même tête que « Lentils, raw »
        # (légumineuse sèche, groupe Legumes) ; elle ne la fait pas remonter : le cuit reste en tête, puis la
        # lentille sèche crue, puis la germée à sa place (nom plus long)
        self.assertEqual(cles(self.cat, "lentils"), ["usda:172421", "usda:172420", "usda:168427"])
        # la règle des fruits et légumes reste la même pour les fiches qui en sont
        self.assertEqual(cles(self.cat, "carrots"), ["usda:170393", "usda:169339"])

    def test_plusieurs_mots_ordre_inchange(self):
        self.assertEqual(cles(self.cat, "carotte cuite"), ["ciqual:20353", "ciqual:20307"])
        self.assertEqual(cles(self.cat, "champignon tout")[0], "ciqual:20010")


def catalogue_skyr(dossier: Path) -> Path:
    """Marques qui répètent le mot cherché (« SKYR Fraise » de SKYR : 2 fois « skyr », 3 jetons) face à des fiches
    plus courtes où il n'apparaît qu'une fois (« Skyr » de Danone) : bm25 met les premières devant."""
    def off(code, nom, marque):
        return Aliment("off", code, nom, marque=marque, energie_kcal=70, proteines_g=10.0, glucides_g=4.0,
                       lipides_g=0.2, autres={"pays": ["en:france"]}, licence="ODbL 1.0", version_source="test")
    chemin = dossier / "skyr.db"
    cx = stockage.ouvrir(chemin)
    stockage.charger(cx, [off("101", "Skyr", "Danone"), off("102", "Skyr", "Isey"), off("103", "skyr", "Migros"),
                          off("104", "SKYR Fraise", "SKYR"), off("105", "Skyr vanille", "Skyr"),
                          off("106", "Skyr nature", "Isey Skyr"), off("107", "Skyr mangue passion", "Skyr"),
                          off("108", "Yaourt façon skyr", "Lidl"), off("109", "Skyr", "Skyr")],
                     source="off", version="test", lot="off")
    cx.close()
    return chemin


def decaler_index(chemin: Path, de: int = 1000) -> None:
    """Index plein texte réécrit à part : ses rowid ne sont plus ceux de `aliment` (relecture du chemin par rowid)."""
    cx = stockage.ouvrir(chemin)
    lignes = cx.execute("SELECT rowid, cle, texte FROM aliment_fts").fetchall()
    cx.execute("DELETE FROM aliment_fts")
    cx.executemany("INSERT INTO aliment_fts(rowid, cle, texte) VALUES (?, ?, ?)",
                   [(r + de, c, t) for r, c, t in lignes])
    cx.commit()
    cx.close()


class CheminRapide(unittest.TestCase):
    """Grand catalogue : longueurs des fiches (ce que lit bm25) gardées en mémoire, fiches lues par rowid, en parallèle.
    Mêmes résultats que le classement bm25 de SQLite, gardé pour les petits catalogues."""
    REQUETES = ("saumon", "salmon", "nutella", "pate a tartiner", "skyr", "lait", "riz basmati", "saumon cuit", "lu",
                "ice cream", "jambon", "coca cola", "eau", "cristaline")

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.chemins = []
        for nom, fabrique in (("fabrique", construire), ("marques", catalogue_marques), ("cola", catalogue_cola),
                              ("eau", catalogue_eau), ("skyr", catalogue_skyr)):
            (d / nom).mkdir()
            cls.chemins.append(fabrique(d / nom))
        refs = [Catalogue(c) for c in cls.chemins]
        with mock.patch.object(recherche, "CANDIDATS_FRANCE", 3):  # coupe : seuls les 3 premiers selon bm25 entrent
            cls.ref = {(c, q): cles(cat, q) for c, cat in zip(cls.chemins, refs) for q in cls.REQUETES}
        cls.ref_complet = {(c, q): cles(cat, q) for c, cat in zip(cls.chemins, refs) for q in cls.REQUETES}
        for cat in refs:
            assert cat.classement == "bm25", cat.classement
            cat.fermer()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def ouvrir(self, chemin) -> Catalogue:
        with mock.patch.object(recherche, "SEUIL_LONGUEURS", 0):
            cat = Catalogue(chemin)
        self.addCleanup(cat.fermer)
        self.assertTrue(cat.attendre(10))
        self.assertEqual(cat.classement, "memoire")
        return cat

    def verifier(self, cat, chemin, ref_chemin=None):
        for q in self.REQUETES:
            with self.subTest(q=q, catalogue=chemin.parent.name):
                self.assertEqual(cles(cat, q), self.ref_complet[(ref_chemin or chemin, q)])
                with mock.patch.object(recherche, "CANDIDATS_FRANCE", 3):
                    self.assertEqual(cles(cat, q), self.ref[(ref_chemin or chemin, q)])

    def test_repetition_du_mot_comme_bm25(self):
        # « Skyr » de Skyr, « SKYR Fraise » de SKYR, « Skyr vanille » de Skyr passent devant « Skyr » de Danone
        chemin = self.chemins[-1]
        self.assertEqual(self.ref[(chemin, "skyr")], ["off:109", "off:104", "off:105"])
        self.verifier(self.ouvrir(chemin), chemin)

    def test_memes_resultats_que_bm25(self):
        for chemin in self.chemins:
            self.verifier(self.ouvrir(chemin), chemin)

    def test_lecture_en_parallele(self):
        # comme à froid (FROID_S négatif) et une fiche par paquet : tous les fils servent
        for chemin in self.chemins:
            cat = self.ouvrir(chemin)
            with mock.patch.object(recherche, "LIGNES_PAR_FIL", 1), mock.patch.object(recherche, "FROID_S", -1), \
                    mock.patch.object(cat, "_lire_paquet_reserve", wraps=cat._lire_paquet_reserve) as fil:
                self.verifier(cat, chemin)
            self.assertTrue(fil.called)

    def test_au_chaud_en_serie(self):
        # premier paquet lu plus vite que FROID_S par fiche (ici 1 s) : le reste en série, sans les fils
        cat = self.ouvrir(self.chemins[1])
        with mock.patch.object(recherche, "LIGNES_PAR_FIL", 1), mock.patch.object(recherche, "FROID_S", 1.0), \
                mock.patch.object(cat, "_lire_paquet_reserve", wraps=cat._lire_paquet_reserve) as fil:
            self.verifier(cat, self.chemins[1])
        self.assertFalse(fil.called)

    def test_rowid_decales_a_l_ouverture(self):
        (Path(self.tmp.name) / "decale").mkdir()
        chemin = construire(Path(self.tmp.name) / "decale")  # même contenu que la fabrique
        decaler_index(chemin)
        cat = self.ouvrir(chemin)
        self.assertFalse(cat.par_rowid)
        self.verifier(cat, chemin, self.chemins[0])

    def test_m3_frequences_coupees_par_le_budget_resultat_partiel(self):
        """Relecture t_7c6e5b36, m3 : la lecture des fréquences (fts5vocab) coupée par le budget laisse un classement
        par longueur seule ; la réponse le dit (partiel), et fts5vocab n'est pas marqué indisponible pour autant."""
        cat = self.ouvrir(self.chemins[-1])
        self.assertFalse(cat.chercher_detail("skyr")["partiel"])  # témoin : fréquences lues

        class Coupee:
            def set_progress_handler(self, *a):
                pass

            def execute(self, *a):
                raise sqlite3.OperationalError("interrupted")

        @contextlib.contextmanager
        def coupee():
            yield Coupee()

        with mock.patch.object(cat._vocab, "connexion", coupee):
            r = cat.chercher_detail("skyr")
        self.assertTrue(r["resultats"])
        self.assertTrue(r["partiel"])
        self.assertFalse(cat._sans_vocab)
        self.assertFalse(cat.chercher_detail("skyr")["partiel"])  # la recherche suivante lit les fréquences

    def test_rowid_decales_apres_ouverture(self):
        (Path(self.tmp.name) / "decale2").mkdir()
        chemin = construire(Path(self.tmp.name) / "decale2")
        cat = self.ouvrir(chemin)
        self.assertTrue(cat.par_rowid)
        decaler_index(chemin)
        self.verifier(cat, chemin, self.chemins[0])
        self.assertFalse(cat.par_rowid)


if __name__ == "__main__":
    unittest.main()
