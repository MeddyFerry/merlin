"""Recherche dans le catalogue (lecture seule) pour la web app.

Ordre voulu (carte du lot web) : Ciqual en tête pour les aliments bruts, puis les
génériques USDA ; pour les produits de marque, Open Food Facts vendus en France,
puis USDA Branded, puis le reste d'Open Food Facts.

Mesure du 26/11 sur la base réelle (4,8 M d'aliments) : la requête du lot 1
(jointure puis tri par source sur toutes les correspondances) prend 4 à 7 s pour
« poulet » ou « lait ». D'où deux voies :
- les génériques (Ciqual + USDA Foundation et SR Legacy, ~11 700 fiches) sont
  gardés en mémoire et classés en Python ; un index des mots (préfixes) ne fait examiner
  que les fiches qui peuvent correspondre (21 ms → moins de 1 ms par requête) ;
- un seul mot cherché : parmi les génériques d'un même aliment (même tête de nom, avant la
  virgule), le cuit passe devant le cru et le fumé (test d'interface du 26/11 : « saumon »
  donnait « Saumon fumé » avant les saumons cuits), sauf pour les fruits et légumes, où le cru
  passe devant (décision de Meddy du 26/11, relecture t_7c6e5b36 : « pomme », « carotte »,
  « champignon ») ; plusieurs mots : ordre inchangé ;
- les produits de marque passent par l'index plein texte : les fiches les plus pertinentes
  sont lues dans l'ordre ; on retient d'abord les produits Open Food Facts vendus en France,
  avec une marque et une valeur énergétique (bm25 met en tête des fiches nues « Poulet » sans
  marque ; jamais écartés par des fiches étrangères mieux notées par bm25, relecture I2), puis,
  s'il n'y en a pas assez, les CANDIDATS_FTS plus pertinentes de toutes sources ; un budget de
  temps coupe une requête trop longue (résultat partiel signalé).
- aucun filtre sur la valeur de l'énergie : l'eau, le thé, un soda zéro sont à 0 kcal
  (relecture v2, N1). Une fiche passe derrière quand elle est douteuse : ses macros
  contredisent son énergie (4 × P + 4 × G + 9 × L au-delà de 2 × kcal + 5), ou elle est à
  0 kcal sans aucune macro ; une fiche sans marque passe derrière aussi.
- les fiches d'un même produit (même nom, même marque) n'en font qu'une, la plus juste ; le
  regroupement se fait avant la coupe des CANDIDATS_FRANCE produits (relecture v2, m5).
- un mot de 2 lettres est cherché en mot entier (« lu »), un mot de 3 lettres et plus
  en préfixe : un préfixe de 2 lettres balaierait des millions d'entrées.

Vitesse (mesures du 26/11 sur le VPS, 2 cœurs, catalogue réel de 2,1 Go en lecture seule) : à froid, presque
tout le temps passait à lire des pages au hasard dans le fichier (« saumon » : 10 300 pages, 1,6 s cache du
système vidé ; « poulet » : 13 500 pages, 2,2 s, coupé par le budget) :
- bm25 lit, pour CHAQUE fiche qui contient le mot, sa longueur (table aliment_fts_docsize) :
  5 500 pages pour « saumon » (11 400 fiches), 9 500 pour « poulet » (38 000). Sur un grand
  catalogue, ces longueurs (1 octet par fiche, 4,8 Mo) sont gardées en mémoire, chargées en
  arrière-plan à l'ouverture (4 à 6 s ; bm25 de SQLite en attendant). Le nombre de fois où chaque
  mot est dans chaque fiche se lit dans fts5vocab (liste de l'index, comme MATCH, « poulet » 24 ms) :
  bm25 est recalculé en Python avec les formules de FTS5, même ordre au rang près (vérifié sur
  21 requêtes, 5 000 premiers rangs ; seule exception, un mot ou un préfixe présent dans plus de
  FICHES_FREQUENCES_MAX fiches, « de » ou « cho », compté une fois par fiche : l'ordre des marques
  peut alors différer de celui de SQLite). Si la lecture de ces fréquences est coupée par le
  budget, le classement se fait par la longueur des fiches seule et le résultat est dit partiel
  (relecture t_7c6e5b36, m3).
- la jointure par la clé lisait trois pages par fiche (contenu de l'index, index de la clé,
  fiche) : les fiches sont lues par rowid (une page), les rowid de l'index étant ceux de
  `aliment` (stockage.charger remplit les deux dans le même ordre ; vérifié à l'ouverture, sur
  les fiches manquantes et sur les fiches montrées ; sinon, retour à la clé), par lots en
  parallèle sur FILS connexions (le disque du VPS sert plusieurs lectures à la fois : ×3,3 à 4 fils).
- si la requête classée par bm25 est coupée par le budget (petit catalogue, ou longueurs pas
  encore chargées), une requête sans classement (les premières fiches vendues en France, lues
  dans l'ordre de l'index) donne des marques quand même, et le résultat est dit partiel (m11).
"""
from __future__ import annotations

import bisect
import json
import logging
import math
import re
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

from merlin_catalogue import stockage
from merlin_catalogue.modele import NUTRIMENTS_PRINCIPAUX
from merlin_catalogue.valeurs import code_barres as normaliser_code

from .reserve import Reserve

journal = logging.getLogger(__name__)

LOTS_GENERIQUES = ("ciqual", "usda_foundation", "usda_sr_legacy")
RANG_LOT = {"ciqual": 0, "usda_foundation": 1, "usda_sr_legacy": 1, "usda_branded": 3}
RANG_OFF_FRANCE, RANG_OFF_AUTRE, RANG_INCONNU = 2, 4, 5
SOURCE_LIBELLE = {"ciqual": "Ciqual (Anses)", "usda": "USDA FoodData Central", "off": "Open Food Facts"}
CANDIDATS_FTS = 400
# Produits distincts (nom + marque) vendus en France retenus : 60, la limite haute d'une recherche. On lit les fiches
# dans l'ordre de pertinence et on s'arrête au produit de trop.
CANDIDATS_FRANCE = 60
# Fiches lues au plus, dans l'ordre de pertinence (plusieurs fiches par produit dans OFF, beaucoup d'étrangères ou
# sans marque). Rang du 61e produit vendu en France le 26/11 : « poulet » 4 226, « ice cream » 4 092, « pain » 3 511,
# « pizza » 3 250, « jambon » 2 651, la plupart sous 2 000 : à 5 000, les mêmes produits qu'avant.
LIGNES_CLASSEES = 5000
LIGNES_SECOURS = 40  # requête sans classement, quand la requête classée est coupée par le budget
FICHES_PAR_PRODUIT = 6  # fiches gardées par produit pour en choisir la plus juste
# Connexions qui lisent les fiches en parallèle. À froid (cache du système vidé), « ice cream » : 4 fils 349 ms,
# 6 fils 293 ms, 8 fils 299 ms ; « poulet » 301, 261, 242 ms.
FILS = 6
LIGNES_PAR_FIL = 100  # fiches par lecture ; un tour lit FILS × LIGNES_PAR_FIL fiches
# Au-delà de ce temps par fiche pour le premier paquet, les pages ne sont pas dans le cache du système : lecture en
# parallèle. Mesures du 26/11 : 5 à 6 µs par fiche au chaud, 150 à 200 µs à froid.
FROID_S = 30e-6
SEUIL_LONGUEURS = 100_000  # fiches indexées au-delà desquelles leurs longueurs sont gardées en mémoire
CORRESPONDANCES_MAX = 500_000  # rowids lus sans classement, au plus (« de » : 408 000, 0,13 s)
# Fiches qui contiennent un mot au-delà desquelles sa fréquence n'est pas lue dans fts5vocab (comptée 1 partout) :
# « chocolat » (196 000 fiches) 72 ms, « de » (408 000) 131 ms, « cho » (268 000) 95 ms ; « poulet » 9 ms.
FICHES_FREQUENCES_MAX = 250_000
K1, B = 1.2, 0.75  # paramètres de bm25 dans FTS5 (fts5_aux.c)
VERIF_ROWID = 32  # rowid comparés à l'ouverture (index plein texte et `aliment` alignés)
BUDGET_S = 3.0
# Parts du budget. Mesure à froid du 26/11 (cache du système vidé), requête classée seule : « eau » 0,92 s,
# « ice cream » 2,73 s, « poulet » 3,36 s, « cheese » 5,11 s ; secours (40 fiches) seul : 0,05 à 1,55 s.
PART_CLASSEE = 0.6  # classement
PART_RECHERCHE = 0.9  # au-delà, plus de nouvelle requête : le reste sert à lire les fiches retenues
LOT_LECTURE = 100
MAX_MOTS = 6
# `substr(f.cle, 1, 4) = 'off:'` se lit dans le contenu de l'index (petit, lu dans l'ordre) : les fiches
# Ciqual et USDA sont écartées avant d'aller chercher leur ligne dans `aliment`. Mesure à froid du 26/11,
# requête sans classement : « ice cream » 1,25 → 0,54 s, « cheese » 1,35 → 0,37 s.
_REQUETE_FRANCE = (
    "SELECT f.cle, a.nom_fr, a.nom_en, a.marque FROM aliment_fts f JOIN aliment a ON a.cle = f.cle "
    "WHERE aliment_fts MATCH ? AND substr(f.cle, 1, 4) = 'off:' AND a.lot = 'off' "
    "AND instr(a.autres, '\"en:france\"') > 0 AND a.energie_kcal IS NOT NULL AND trim(coalesce(a.marque, '')) != ''")
# bm25 de SQLite : sans jointure, la longueur de chaque fiche correspondante est lue dans aliment_fts_docsize
_REQUETE_CLASSEE = "SELECT f.rowid FROM aliment_fts f WHERE aliment_fts MATCH ? ORDER BY f.rank LIMIT ?"
_REQUETE_INDEX = "SELECT rowid FROM aliment_fts WHERE aliment_fts MATCH ? LIMIT ?"  # ordre de l'index, sans classement
# Occurrences d'un mot (une ligne par occurrence : fiche, position), lues dans la liste de l'index comme MATCH ;
# seules remontent les fiches qui le contiennent plus d'une fois
_VOCAB = "CREATE VIRTUAL TABLE temp.aliment_vocab USING fts5vocab(main, aliment_fts, instance)"
_REPETES_PREFIXE = ("SELECT doc, count(*) FROM temp.aliment_vocab WHERE term >= ? AND term < ? "
                    "GROUP BY doc HAVING count(*) > 1")
_REPETES_MOT = "SELECT doc, count(*) FROM temp.aliment_vocab WHERE term = ? GROUP BY doc HAVING count(*) > 1"

_COLS = ("cle, source, lot, nom_fr, nom_en, marque, code_barres, base, autres, licence, version_source, "
         + ", ".join(NUTRIMENTS_PRINCIPAUX))
# même filtre que _REQUETE_FRANCE, calculé par SQLite pour chaque fiche parcourue
_FRANCE = ("(lot = 'off' AND energie_kcal IS NOT NULL AND trim(coalesce(marque, '')) != '' "
           "AND instr(autres, '\"en:france\"') > 0)")
_FRANCE_A = ("(a.lot = 'off' AND a.energie_kcal IS NOT NULL AND trim(coalesce(a.marque, '')) != '' "
             "AND instr(a.autres, '\"en:france\"') > 0)")

# État d'un générique (noms Ciqual, et USDA en anglais) : cuit, cru ou fumé. « dur » (oeuf dur), « coque », « plat »
# (oeuf au plat) ne comptent que dans un groupe qui a aussi une version crue ou fumée.
_CUIT = frozenset(
    "cuit cuite cuits cuites roti rotie rotis roties grille grillee grilles grillees poele poelee poeles poelees "
    "frit frite frits frites braise braisee braises braisees bouilli bouillie bouillis bouillies vapeur poche pochee "
    "poches pochees dur durs coque brouille brouilles plat saute sautee sautes sautees rissole rissolee rissoles "
    "rissolees mijote mijotee mijotes mijotees "
    "cooked roasted grilled fried boiled baked steamed braised poached broiled".split())
_CRU = frozenset("cru crue crus crues fume fumee fumes fumees raw smoked".split())
_VIDES = frozenset("a au aux la le les l d de du des en et ou".split())
CUIT, AUTRE, CRU = 0, 1, 2
# Fruits et légumes : cru d'abord (décision de Meddy du 26/11, relecture t_7c6e5b36, Q1 : « cuit d'abord, sauf fruits
# et légumes »). La règle suit le groupe de chaque fiche dans sa source (sans accents ni majuscules), fiche par fiche :
# les fruits et légumes d'une même tête se classent entre eux, cru d'abord ; ses autres fiches entre elles, cuit
# d'abord (relecture t_51495c29, n2 : « Lentils, sprouted, raw » est un légume USDA, « Lentils, raw » une légumineuse
# sèche, qui ne remonte pas).
# Ciqual n'a qu'un groupe « fruits, légumes, légumineuses et oléagineux », pris en entier : les légumineuses sèches y
# sont « sèches », pas « crues » (lentilles, pois chiches : rien ne bouge), mais quelques fiches fraîches le sont
# (fève, flageolet, châtaigne) ainsi que la pomme de terre et la patate douce. USDA sépare légumes et fruits des
# légumineuses, dont les graines sèches sont « raw » (« Lentils, raw ») : seuls les légumes et les fruits. Open Food
# Facts n'a pas de génériques (marques seulement) : pas concerné.
GROUPES_CRU_D_ABORD = ("fruits, legumes", "vegetables and vegetable products", "fruits and fruit juices")


def cru_d_abord(groupe: Optional[str]) -> bool:
    return stockage.normaliser(groupe or "").startswith(GROUPES_CRU_D_ABORD)


def mots(texte: Optional[str]) -> list[str]:
    return re.findall(r"\w+", stockage.normaliser(texte or ""))


def rang(lot: str, autres: Optional[str]) -> int:
    if lot in RANG_LOT:
        return RANG_LOT[lot]
    if lot == "off":
        try:
            pays = (json.loads(autres or "{}") or {}).get("pays") or []
        except (ValueError, AttributeError):
            pays = []
        return RANG_OFF_FRANCE if "en:france" in pays else RANG_OFF_AUTRE
    return RANG_INCONNU


def _position(requete: list[str], nom: list[str]) -> Optional[tuple[int, int]]:
    """Si chaque mot de la requête préfixe un mot du nom : (mots seulement préfixes, position du
    premier mot) ; sinon None. « lait » classe « Lait entier » (mot entier) avant « Laitue »."""
    premier, partiels = 0, 0
    for i, q in enumerate(requete):
        pos = next((j for j, m in enumerate(nom) if m == q), None)
        if pos is None:
            pos = next((j for j, m in enumerate(nom) if m.startswith(q)), None)
            partiels += 1
        if pos is None:
            return None
        if i == 0:
            premier = pos
    return partiels, premier


def etat(nom: Optional[str]) -> tuple[tuple[str, ...], int]:
    """(tête, état) d'un nom de générique. La tête : les mots avant la première virgule ou parenthèse, sans les mots
    d'état ni les mots vides (« Saumon fumé » et « Saumon, grillé/poêlé » : saumon ; « Pomme de terre, crue » :
    pomme terre). L'état : CRU (cru ou fumé), sinon CUIT, sinon AUTRE."""
    texte = stockage.normaliser(nom or "")
    tete = re.split(r"[,(]", texte, maxsplit=1)[0]
    tout = set(re.findall(r"\w+", texte))
    return (tuple(m for m in re.findall(r"\w+", tete) if m not in _CUIT and m not in _CRU and m not in _VIDES),
            CRU if tout & _CRU else CUIT if tout & _CUIT else AUTRE)


def ordonner_generiques(trouves: list[tuple], un_mot: bool) -> list[dict]:
    """trouves : (préfixe, clé, (tête, état), fiche, fruit ou légume) avec préfixe = (rang, langue, mots préfixes,
    position du premier mot) et clé = (nombre de mots, longueur du nom) ; plus petit d'abord.

    Un seul mot cherché : un groupe réunit les fiches de même préfixe, de même tête et de même nature (fruit ou légume
    selon leur source, cru_d_abord, ou non) ; chaque groupe suit sa règle, les autres fiches ne bougent pas.
    - Hors fruits et légumes : si le groupe a une version cuite et une crue ou fumée, les cuites remontent juste
      devant la mieux placée des autres ; rien d'autre ne bouge (« Pain blanc, passé au grille-pain » reste où il
      était : pas de pain cru).
    - Fruits et légumes : les crues remontent juste devant la mieux placée des autres du groupe (sèche, appertisée,
      cuite…), sans jamais descendre.
    Une fiche crue qui n'est pas elle-même un fruit ou un légume ne remonte donc pas, même si un légume a la même tête
    (« Lentils, raw », légumineuse sèche, et « Lentils, sprouted, raw », légume USDA : le cuit reste en tête ;
    relecture t_51495c29, n2)."""
    if not un_mot:
        trouves.sort(key=lambda x: (x[0], x[1]))
        return [x[3] for x in trouves]
    # (préfixe, tête, fruit ou légume) → [cru présent, meilleure clé non cuite, meilleure clé non crue] : les fruits et
    # légumes d'une tête et ses autres fiches forment deux groupes, chacun avec sa règle
    groupes: dict[tuple, list] = {}
    for p, k, (tete, e), _, fl in trouves:
        g = groupes.setdefault((p, tete, fl), [False, None, None])
        if e != CUIT:
            g[0] = g[0] or e == CRU
            g[1] = k if g[1] is None or k < g[1] else g[1]
        if e != CRU:
            g[2] = k if g[2] is None or k < g[2] else g[2]

    def cle(x):
        p, k, (tete, e), _, fl = x
        g = groupes[(p, tete, fl)]
        if fl:
            if e == CRU and g[2] is not None:
                return p, min(k, g[2]), 0, k
            return p, k, 1, k
        if e == CUIT and g[0]:
            return p, g[1], 0, k
        return p, k, 1, k

    trouves.sort(key=cle)
    return [x[3] for x in trouves]


def douteuse(d: dict) -> bool:
    """Fiche à ne pas montrer en tête : énergie contredite par les macros (estimation au-delà de
    2 × kcal + 5 ; marge pour les polyols, les fibres comptées dans les glucides des fiches américaines
    et les arrondis d'étiquette), ou 0 kcal sans aucune macro (on ne sait pas si c'est vrai).
    0 kcal avec 0 g de macros (eau, thé, soda zéro) n'est pas douteux (relecture v2, N1)."""
    kcal = d.get("energie_kcal")
    if kcal is None:
        return True
    macros = (d.get("proteines_g"), d.get("glucides_g"), d.get("lipides_g"))
    if all(m is None for m in macros):
        return kcal <= 0
    p, g, lip = (m or 0 for m in macros)
    return 4 * p + 4 * g + 9 * lip > 2 * max(kcal, 0) + 5


def produit(nom: Optional[str], marque: Optional[str]) -> tuple[str, str]:
    """Clé d'un produit : nom et marque normalisés (fiches multiples d'OFF pour un même produit)."""
    return " ".join(mots(nom)), " ".join(mots(marque))


def public(r: sqlite3.Row | dict) -> dict:
    d = {
        "cle": r["cle"],
        "nom": r["nom_fr"] or r["nom_en"],
        "marque": r["marque"],
        "source": r["source"],
        "source_libelle": SOURCE_LIBELLE.get(r["source"], r["source"]),
        "lot": r["lot"],
        "rang": rang(r["lot"], r["autres"]),
        "code_barres": r["code_barres"],
        "unite": "ml" if (r["base"] or "").lower().startswith("100ml") else "g",
        "licence": r["licence"],
        "version_source": r["version_source"],
    }
    for n in NUTRIMENTS_PRINCIPAUX:
        d[n] = r[n]
    return d


def _jetons(sz: bytes, borne: int = 255) -> int:
    """Jetons d'une fiche : somme des entiers (varint SQLite, un par colonne) de aliment_fts_docsize, bornée."""
    total, v = 0, 0
    for o in sz:
        v = (v << 7) | (o & 0x7F)
        if o < 0x80:
            total, v = total + v, 0
    return min(total, borne)


def _coupe(e: sqlite3.OperationalError) -> bool:
    return "interrupt" in str(e).lower()


def _phrase(m: str) -> str:
    """2 lettres : mot entier ; 3 et plus : préfixe (syntaxe FTS5, mot entre guillemets)."""
    return f'"{m}"*' if len(m) >= 3 else f'"{m}"'


def ouvrir_vocab(chemin: str) -> sqlite3.Connection:
    """Connexion en lecture seule (mode=ro : le fichier ne peut pas être écrit) avec la table temporaire fts5vocab ;
    query_only (comme stockage.ouvrir_lecture) une fois la table créée : elle ne vit que dans la base temporaire de
    la connexion, mais query_only l'interdirait."""
    cx = sqlite3.connect(Path(chemin).resolve().as_uri() + "?mode=ro", uri=True, timeout=stockage.DELAI_S,
                         check_same_thread=False)
    try:
        cx.execute(_VOCAB)
        cx.execute("PRAGMA query_only=ON")
    except sqlite3.Error:
        cx.close()
        raise
    return cx


class _Interrompue(Exception):
    """Requête classée coupée par le budget."""


class Catalogue:
    def __init__(self, chemin: Path | str, *, budget_s: float = BUDGET_S):
        if not Path(chemin).is_file():  # sqlite créerait une base vide à la place
            raise FileNotFoundError(f"catalogue introuvable : {chemin}")
        self.chemin = str(chemin)
        self.budget_s = budget_s
        # une connexion par fil de lecture, gardées ouvertes (leur cache de pages sert d'une recherche à l'autre)
        self.reserve = Reserve(lambda: stockage.ouvrir_lecture(self.chemin, check_same_thread=False), taille=FILS)
        # (fiche, mots fr, mots en, (tête, état) fr, (tête, état) en, fruit ou légume)
        self.generiques: list[tuple] = []
        # noms bruts (français, anglais) des génériques, dans le même ordre : le rapprochement d'une photo lit leurs
        # segments (rapprochement.py, lot web v6)
        self.noms_generiques: list[tuple] = []
        place = ",".join("?" * len(LOTS_GENERIQUES))
        with self.reserve.connexion() as cx:
            for r in cx.execute(
                    f"SELECT {_COLS}, groupe FROM aliment WHERE lot IN ({place}) AND energie_kcal IS NOT NULL",
                    LOTS_GENERIQUES):
                self.generiques.append((public(r), mots(r["nom_fr"]), mots(r["nom_en"]), etat(r["nom_fr"]),
                                        etat(r["nom_en"]), cru_d_abord(r["groupe"])))
                self.noms_generiques.append((r["nom_fr"], r["nom_en"]))
            self.par_rowid = self._rowid_alignes(cx)
            fin = cx.execute("SELECT rowid FROM aliment_fts ORDER BY rowid DESC LIMIT 1").fetchone()
        paires = sorted({(m, i) for i, g in enumerate(self.generiques) for m in (*g[1], *g[2])})
        self._mots_gen = [m for m, _ in paires]  # mots des noms, triés : les préfixes se trouvent par dichotomie
        self._ids_gen = [i for _, i in paires]
        self._pool = ThreadPoolExecutor(max_workers=FILS - 1, thread_name_prefix="merlin-recherche")
        self._vocab = Reserve(lambda: ouvrir_vocab(self.chemin), taille=2)
        self._sans_vocab = False  # fts5vocab indisponible : longueur seule (fréquence 1)
        self._longueurs: Optional[bytearray] = None
        self._n_fiches = self._jetons_total = 0  # pour bm25 : nombre de fiches et de jetons de l'index
        self._pret = threading.Event()
        self._ferme = False
        if fin is not None and fin[0] > SEUIL_LONGUEURS:
            threading.Thread(target=self._charger_longueurs, name="merlin-longueurs", daemon=True).start()
        else:
            self._pret.set()

    def fermer(self) -> None:
        self._ferme = True
        self._pool.shutdown(wait=False)
        self.reserve.fermer()
        self._vocab.fermer()

    @property
    def classement(self) -> str:
        """« memoire » : longueurs des fiches en mémoire ; « bm25 » : classement de SQLite."""
        return "memoire" if self._longueurs is not None else "bm25"

    def attendre(self, delai_s: Optional[float] = None) -> bool:
        """Attend la fin du chargement des longueurs (s'il y en a un) ; vrai s'il est fini."""
        return self._pret.wait(delai_s)

    def _charger_longueurs(self) -> None:
        t = time.monotonic()
        try:
            cx = stockage.ouvrir_lecture(self.chemin, check_same_thread=False)
            try:
                fin = cx.execute("SELECT max(id) FROM aliment_fts_docsize").fetchone()[0] or 0
                longueurs = bytearray(fin + 1)
                n = total = 0
                for i, sz in cx.execute("SELECT id, sz FROM aliment_fts_docsize"):
                    if len(sz) == 2 and sz[0] < 0x80 and sz[1] < 0x80:  # deux colonnes de moins de 128 jetons
                        jetons = sz[0] + sz[1]
                        longueurs[i] = jetons
                    else:
                        jetons = _jetons(sz, 1 << 62)
                        longueurs[i] = min(jetons, 255)
                    total += jetons
                    n += 1
                    if not n % 100_000 and self._ferme:
                        return
                self._n_fiches, self._jetons_total = n, total
                self._longueurs = longueurs
                journal.info("recherche : longueurs de %d fiches en mémoire en %.1f s", n, time.monotonic() - t)
            finally:
                cx.close()
        except (sqlite3.Error, MemoryError) as e:  # table absente (autre schéma), base fermée : bm25 de SQLite
            journal.warning("recherche : longueurs non chargées (%s), classement bm25 de SQLite", e)
        finally:
            self._pret.set()

    @staticmethod
    def _rowid_alignes(cx: sqlite3.Connection) -> bool:
        """Les rowid de l'index plein texte sont-ils ceux de `aliment` ? Échantillon de VERIF_ROWID + 1 fiches."""
        bas = cx.execute("SELECT rowid FROM aliment_fts ORDER BY rowid LIMIT 1").fetchone()
        haut = cx.execute("SELECT rowid FROM aliment_fts ORDER BY rowid DESC LIMIT 1").fetchone()
        if bas is None:
            return True
        for k in range(VERIF_ROWID + 1):
            r = cx.execute("SELECT rowid, cle FROM aliment_fts WHERE rowid >= ? ORDER BY rowid LIMIT 1",
                           (bas[0] + (haut[0] - bas[0]) * k // VERIF_ROWID,)).fetchone()
            a = cx.execute("SELECT cle FROM aliment WHERE rowid = ?", (r[0],)).fetchone()
            if a is None or a[0] != r[1]:
                return False
        return True

    # --- recherche
    def _generiques(self, q: list[str]) -> list[dict]:
        debut = bisect.bisect_left(self._mots_gen, q[0])
        fin = bisect.bisect_left(self._mots_gen, q[0] + "\U0010ffff")
        trouves = []
        for i in sorted(set(self._ids_gen[debut:fin])):  # fiches dont un mot commence par le premier mot cherché
            d, fr, en, etat_fr, etat_en, fl = self.generiques[i]
            pos, langue, nom, e = _position(q, fr), 0, fr, etat_fr
            if pos is None:
                pos, langue, nom, e = _position(q, en), 1, en, etat_en
            if pos is not None:
                trouves.append(((d["rang"], langue, *pos), (len(nom), len(d["nom"] or "")), e, d, fl))
        return ordonner_generiques(trouves, len(q) == 1)

    def _marques(self, q: list[str], limite: int = CANDIDATS_FRANCE) -> tuple[list[dict], bool]:
        utiles = [m for m in q if len(m) >= 2][:MAX_MOTS]
        if not utiles:
            return [], False
        requete = " ".join(_phrase(m) for m in utiles)
        with self.reserve.connexion() as cx:
            return self._marques_sql(cx, requete, utiles, limite)

    def _marques_sql(self, cx: sqlite3.Connection, requete: str, utiles: list[str],
                     limite: int = CANDIDATS_FRANCE) -> tuple[list[dict], bool]:
        t0 = time.monotonic()
        echeance = [t0 + self.budget_s * PART_CLASSEE]  # relue par le gestionnaire de progression
        cx.set_progress_handler(lambda: 1 if time.monotonic() > echeance[0] else 0, 20000)
        par_rowid = self.par_rowid
        try:
            try:
                rowids, partiel = self._classer(cx, requete, utiles, echeance[0])
                echeance[0] = t0 + self.budget_s * PART_RECHERCHE
                cles, rid, partiel_lecture, decales = self._parcourir(cx, rowids, echeance, par_rowid)
                lignes, coupe = self._lire(cx, cles, echeance, t0 + self.budget_s, rid if par_rowid else None)
                partiel_lecture = partiel_lecture or coupe
            except _Interrompue:
                # à froid : premières fiches de l'index, sans classement, de quoi montrer des marques (m11)
                echeance[0] = t0 + self.budget_s * PART_RECHERCHE
                cles, partiel, rid, decales = self._secours(cx, requete), True, {}, False
                lignes, partiel_lecture = self._lire(cx, cles, echeance, t0 + self.budget_s)
            partiel = partiel or partiel_lecture
            out = self._classer_marques(cles, lignes, utiles)
            if par_rowid and not decales and rid:  # les fiches montrées sont bien celles de l'index
                echeance[0] = t0 + self.budget_s
                decales = self._decales(cx, [(rid[d["cle"]], d["cle"]) for d in out[:limite]])
        finally:
            cx.set_progress_handler(None, 0)
        if decales:  # index plein texte et `aliment` désalignés : par la clé désormais
            journal.warning("recherche : rowid de l'index et de `aliment` désalignés, lecture par la clé")
            self.par_rowid = False
            return self._marques_sql(cx, requete, utiles, limite)
        return out, partiel

    def _classer(self, cx: sqlite3.Connection, requete: str, utiles: list[str],
                 echeance: float) -> tuple[list[int], bool]:
        """Rowids de l'index, du plus pertinent au moins pertinent ; _Interrompue si bm25 est coupé par le budget."""
        longueurs = self._longueurs
        if longueurs is not None:
            ids: list[int] = []
            partiel = False
            try:
                ids.extend(r[0] for r in cx.execute(_REQUETE_INDEX, (requete, CORRESPONDANCES_MAX)))
            except sqlite3.OperationalError as e:
                if not _coupe(e):
                    raise
                partiel = True  # coupé dans la liste de l'index : on classe ce qu'on a
            if not ids or max(ids) < len(longueurs):  # sinon, fiches ajoutées après le chargement : bm25 de SQLite
                ids.sort()  # rowid croissant (ordre de l'index) : départage les scores égaux, comme FTS5
                classes, coupe = self._bm25(ids, utiles, longueurs, echeance)
                return classes, partiel or coupe or len(ids) >= CORRESPONDANCES_MAX
        try:
            return [r[0] for r in cx.execute(_REQUETE_CLASSEE, (requete, LIGNES_CLASSEES))], False
        except sqlite3.OperationalError as e:
            if not _coupe(e):
                raise
            raise _Interrompue from None

    def _bm25(self, ids: list[int], utiles: list[str], longueurs: bytearray,
              echeance: float) -> tuple[list[int], bool]:
        """Les LIGNES_CLASSEES premiers rowids (triés par rowid en entrée) dans l'ordre de ORDER BY rank de FTS5 :
        bm25 de fts5_aux.c, mêmes formules dans le même ordre, à score égal rowid croissant ; longueur des fiches en
        mémoire, fréquence de chaque mot lue dans fts5vocab (sans elle : fréquence 1, l'ordre par longueur). Rend
        aussi « coupé » : fréquences non lues faute de temps, le classement n'est qu'approché (relecture
        t_7c6e5b36, m3)."""
        frequences, coupe = self._frequences(utiles, len(ids), echeance)
        if frequences is None:
            frequences = [({}, len(ids))] * len(utiles)
        n = max(self._n_fiches, 1)
        avgdl = max(self._jetons_total, 1) / n
        idf = []
        for _, n_hit in frequences:
            v = math.log((n - n_hit + 0.5) / (n_hit + 0.5))
            idf.append(v if v > 0.0 else 1e-6)

        def score(d: float, freqs: list[float]) -> float:
            s = 0.0
            for w, f in zip(idf, freqs):
                s += w * ((f * (K1 + 1.0)) / (f + K1 * (1 - B + B * d / avgdl)))
            return s

        # chaque mot une fois dans la fiche : le score décroît avec la longueur, tri par longueur (fait par Python
        # en C, stable : rowid croissant à longueur égale) ; les fiches qui répètent un mot, à part, puis fusion
        un = [1.0] * len(idf)
        base = [score(float(d), un) for d in range(256)]
        repetes = set().union(*(f.keys() for f, _ in frequences))
        if repetes:
            speciaux = sorted((-score(float(longueurs[i]), [float(f.get(i, 1)) for f, _ in frequences]), i)
                              for i in ids if i in repetes)
            reste = [i for i in ids if i not in repetes]
        else:
            speciaux, reste = [], list(ids)
        reste.sort(key=longueurs.__getitem__)
        out: list[int] = []
        a = b = 0
        while len(out) < LIGNES_CLASSEES and (a < len(speciaux) or b < len(reste)):
            if b == len(reste) or (a < len(speciaux) and speciaux[a] < (-base[longueurs[reste[b]]], reste[b])):
                out.append(speciaux[a][1])
                a += 1
            else:
                out.append(reste[b])
                b += 1
        return out, coupe

    def _frequences(self, utiles: list[str], n_requete: int,
                    echeance: float) -> tuple[Optional[list[tuple[dict[int, int], int]]], bool]:
        """Pour chaque mot cherché : (fréquence dans les fiches qui le contiennent plus d'une fois, nombre de fiches
        qui le contiennent), lus dans fts5vocab et l'index (comme MATCH : pas de lecture des fiches). Un seul mot :
        le nombre de fiches est celui de la requête (et ne change pas l'ordre). Rend (fréquences ou None, coupé par
        le budget) ; fts5vocab indisponible : (None, False), classement par longueur seule, pour toujours."""
        if self._sans_vocab:
            return None, False
        try:
            with self._vocab.connexion() as vx:
                vx.set_progress_handler(lambda: 1 if time.monotonic() > echeance else 0, 20000)
                try:
                    out = []
                    for m in utiles:
                        n_hit = n_requete if len(utiles) == 1 else vx.execute(
                            "SELECT count(*) FROM aliment_fts WHERE aliment_fts MATCH ?", (_phrase(m),)).fetchone()[0]
                        if n_hit > FICHES_FREQUENCES_MAX:  # mot très courant : fréquence 1
                            out.append(({}, n_hit))
                        elif len(m) >= 3:
                            out.append((dict(vx.execute(_REPETES_PREFIXE, (m, m + "\U0010ffff"))), n_hit))
                        else:
                            out.append((dict(vx.execute(_REPETES_MOT, (m,))), n_hit))
                    return out, False
                finally:
                    vx.set_progress_handler(None, 0)
        except sqlite3.OperationalError as e:
            if _coupe(e):
                return None, True  # budget épuisé : longueur seule cette fois, résultat dit partiel (m3)
            journal.warning("recherche : fts5vocab indisponible (%s), classement par longueur seule", e)
        except sqlite3.Error as e:
            journal.warning("recherche : fts5vocab indisponible (%s), classement par longueur seule", e)
        self._sans_vocab = True
        return None, False

    def _parcourir(self, cx: sqlite3.Connection, rowids: list[int], echeance: list[float], par_rowid: bool):
        """Fiches lues dans l'ordre de pertinence, par tours de FILS × LIGNES_PAR_FIL (clé, noms, marque, vendue en
        France) : les produits vendus en France, regroupés avant la coupe (m5), jusqu'au produit de trop ; s'il en
        manque, les CANDIDATS_FTS fiches les plus pertinentes de toutes sources, derrière. Rend (clés retenues dans
        l'ordre, rowid par clé, partiel, désalignement constaté)."""
        produits: dict[tuple[str, str], list[str]] = {}
        autres: list[str] = []
        rid: dict[str, int] = {}
        manquants: list[int] = []
        complet = partiel = False
        tour = FILS * LIGNES_PAR_FIL
        mode: list[Optional[bool]] = [None]  # lecture en parallèle ? décidé sur le premier paquet
        for debut in range(0, len(rowids), tour):
            if time.monotonic() > echeance[0]:
                partiel = True
                break
            lot = rowids[debut:debut + tour]
            lues, coupe = self._lire_rowids(cx, lot, echeance[0], par_rowid, mode)
            for n, i in enumerate(lot, debut):
                r = lues.get(i)
                if r is None:
                    if not coupe:
                        manquants.append(i)
                    continue
                cle, nom_fr, nom_en, marque, france = r
                rid.setdefault(cle, i)
                if france:
                    k = produit(nom_fr or nom_en, marque)
                    fiches = produits.get(k)
                    if fiches is None:
                        if len(produits) >= CANDIDATS_FRANCE:
                            complet = True
                            break
                        fiches = produits[k] = []
                    if len(fiches) < FICHES_PAR_PRODUIT:
                        fiches.append(cle)
                if n < CANDIDATS_FTS:
                    autres.append(cle)
            if complet or coupe:
                partiel = partiel or coupe
                break
        cles = [c for fiches in produits.values() for c in fiches]
        if len(produits) < CANDIDATS_FRANCE and not partiel:
            cles += autres
        decales = par_rowid and bool(manquants) and self._manquants_decales(cx, manquants)
        return cles, rid, partiel, decales

    def _lire_rowids(self, cx: sqlite3.Connection, rowids: list[int], echeance: float, par_rowid: bool,
                     mode: list[Optional[bool]]) -> tuple[dict[int, tuple], bool]:
        """Fiches de ces rowid de l'index, par paquets de LIGNES_PAR_FIL. Le premier paquet de la recherche est lu sur
        `cx` et chronométré : au chaud (pages dans le cache du système), les fils ne font que se disputer les deux
        cœurs (« poulet », 4 200 fiches : 26 ms en série, 62 ms sur 6 fils) ; à froid, chaque fiche attend le
        disque, qui sert plusieurs lectures à la fois : les paquets suivants vont aux fils, sur des connexions de la
        réserve. Rend ((clé, nom_fr, nom_en, marque, vendue en France) par rowid, coupé par le budget)."""
        paquets = [rowids[i:i + LIGNES_PAR_FIL] for i in range(0, len(rowids), LIGNES_PAR_FIL)]
        resultats = []
        if mode[0] is None:
            t = time.monotonic()
            resultats.append(self._lire_paquet(cx, paquets.pop(0), par_rowid))
            mode[0] = time.monotonic() - t > FROID_S * LIGNES_PAR_FIL
        if paquets and mode[0]:
            futurs = [self._pool.submit(self._lire_paquet_reserve, p, echeance, par_rowid) for p in paquets[1:]]
            resultats += [self._lire_paquet(cx, paquets[0], par_rowid)] + [f.result() for f in futurs]
        else:
            resultats += [self._lire_paquet(cx, p, par_rowid) for p in paquets]
        lues: dict[int, tuple] = {}
        for fiches, _ in resultats:
            lues.update(fiches)
        return lues, any(c for _, c in resultats)

    def _lire_paquet_reserve(self, rowids: list[int], echeance: float, par_rowid: bool):
        with self.reserve.connexion() as cx:
            cx.set_progress_handler(lambda: 1 if time.monotonic() > echeance else 0, 20000)
            try:
                return self._lire_paquet(cx, rowids, par_rowid)
            finally:
                cx.set_progress_handler(None, 0)

    @staticmethod
    def _lire_paquet(cx: sqlite3.Connection, rowids: list[int], par_rowid: bool) -> tuple[dict, bool]:
        place = ",".join("?" * len(rowids))
        if par_rowid:  # une page par fiche
            sql = f"SELECT rowid, cle, nom_fr, nom_en, marque, {_FRANCE} FROM aliment WHERE rowid IN ({place})"
        else:  # contenu de l'index, puis index de la clé, puis fiche
            sql = (f"SELECT f.rowid, a.cle, a.nom_fr, a.nom_en, a.marque, {_FRANCE_A} FROM aliment_fts f "
                   f"JOIN aliment a ON a.cle = f.cle WHERE f.rowid IN ({place})")
        try:
            return {r[0]: tuple(r)[1:] for r in cx.execute(sql, sorted(rowids))}, False
        except sqlite3.OperationalError as e:
            if not _coupe(e):
                raise
            return {}, True

    @staticmethod
    def _manquants_decales(cx: sqlite3.Connection, rowids: list[int]) -> bool:
        """Des rowid de l'index sans fiche à ce rowid dans `aliment`. Fiche en double dans un même chargement
        (INSERT OR REPLACE) : l'ancienne entrée de l'index reste, mais la clé a aussi une entrée au bon rowid (le
        catalogue réel du 26/11 a 39 entrées d'index de plus que de fiches) ; sinon, les tables sont désalignées."""
        rowids = rowids[:LOT_LECTURE]
        try:
            place = ",".join("?" * len(rowids))
            cles = [r[0] for r in cx.execute(f"SELECT cle FROM aliment_fts WHERE rowid IN ({place})", rowids)]
            if not cles:
                return False
            place = ",".join("?" * len(cles))
            ici = cx.execute(f"SELECT rowid, cle FROM aliment WHERE cle IN ({place})", cles).fetchall()
        except sqlite3.OperationalError as e:
            if not _coupe(e):
                raise
            return False  # budget épuisé : vérifié à la prochaine recherche
        return Catalogue._decales(cx, [(r[0], r[1]) for r in ici])

    @staticmethod
    def _decales(cx: sqlite3.Connection, paires: list[tuple[int, str]]) -> bool:
        """Vrai si l'une de ces fiches (rowid de `aliment`, clé) n'a pas la même clé au même rowid dans l'index."""
        if not paires:
            return False
        place = ",".join("?" * len(paires))
        try:
            index = dict(cx.execute(f"SELECT rowid, cle FROM aliment_fts WHERE rowid IN ({place})",
                                    [p[0] for p in paires]))
        except sqlite3.OperationalError as e:
            if not _coupe(e):
                raise
            return False  # budget épuisé : vérifié à la prochaine recherche
        return any(index.get(i) != c for i, c in paires)

    @staticmethod
    def _secours(cx: sqlite3.Connection, requete: str) -> list[str]:
        """Requête sans classement : les premières fiches vendues en France dans l'ordre de l'index (m11)."""
        produits: dict[tuple[str, str], list[str]] = {}
        curseur = None
        try:
            curseur = cx.execute(_REQUETE_FRANCE + " LIMIT ?", (requete, LIGNES_SECOURS))
            for cle, nom_fr, nom_en, marque in curseur:
                fiches = produits.setdefault(produit(nom_fr or nom_en, marque), [])
                if len(fiches) < FICHES_PAR_PRODUIT:
                    fiches.append(cle)
        except sqlite3.OperationalError as e:
            if not _coupe(e):
                raise
        finally:
            if curseur is not None:
                curseur.close()
        return [c for fiches in produits.values() for c in fiches]

    @staticmethod
    def _lire(cx: sqlite3.Connection, cles: list[str], echeance: list[float], fin: float,
              rid: Optional[dict[str, int]] = None) -> tuple[dict, bool]:
        """Fiches complètes des clés retenues, par lots, dans l'ordre de pertinence ; par rowid quand on l'a (pages
        déjà lues par le parcours), sinon par la clé. Coupé par le budget, on garde ce qui est déjà lu."""
        echeance[0] = fin
        uniques = list(dict.fromkeys(cles))
        lignes: dict[str, sqlite3.Row] = {}
        for i in range(0, len(uniques), LOT_LECTURE):
            lot = uniques[i:i + LOT_LECTURE]
            place = ",".join("?" * len(lot))
            if rid is not None:
                sql, args = f"SELECT {_COLS} FROM aliment WHERE rowid IN ({place})", sorted(rid[c] for c in lot)
            else:
                sql, args = f"SELECT {_COLS} FROM aliment WHERE cle IN ({place})", lot
            try:
                for r in cx.execute(sql, args):
                    lignes[r["cle"]] = r
            except sqlite3.OperationalError as e:
                if not _coupe(e):
                    raise
                return lignes, True
        return lignes, False

    @staticmethod
    def _classer_marques(cles: list[str], lignes: dict, utiles: list[str]) -> list[dict]:
        ordre: dict[str, int] = {}
        for c in cles:
            ordre.setdefault(c, len(ordre))
        classes = []
        for c in ordre:
            r = lignes.get(c)
            if r is None or r["energie_kcal"] is None or r["lot"] in LOTS_GENERIQUES:
                continue
            d = public(r)
            pos = _position(utiles, mots(d["nom"]))
            doute = douteuse(d)
            faible = doute or not (d["marque"] or "").strip()
            classes.append(((faible, d["rang"], doute, *((99, 99) if pos is None else pos), ordre[c]), d))
        classes.sort(key=lambda x: x[0])
        vus, out = set(), []
        for _, d in classes:  # même produit en plusieurs fiches : la plus juste, la mieux classée
            k = produit(d["nom"], d["marque"])
            if k not in vus:
                vus.add(k)
                out.append(d)
        return out

    def chercher_detail(self, requete: str, limite: int = 30) -> dict:
        limite = max(1, min(int(limite), 60))
        q = mots(requete)[:MAX_MOTS]
        if not q:
            return {"resultats": [], "partiel": False}
        gen = self._generiques(q)
        marques, partiel = self._marques(q, limite)
        part_gen = gen[:max(limite // 2, limite - len(marques))]
        return {"resultats": (part_gen + marques)[:limite], "partiel": partiel}

    def chercher(self, requete: str, limite: int = 30) -> list[dict]:
        return self.chercher_detail(requete, limite)["resultats"]

    # --- fiches
    def aliment(self, cle: str) -> Optional[dict]:
        if not isinstance(cle, str) or len(cle) > 64:
            return None
        with self.reserve.connexion() as cx:
            r = cx.execute(f"SELECT {_COLS} FROM aliment WHERE cle = ?", (cle,)).fetchone()
        return public(r) if r else None

    def par_code(self, code: str) -> Optional[dict]:
        c = normaliser_code(code) if isinstance(code, str) and len(code) <= 32 else None
        if c is None:
            return None
        with self.reserve.connexion() as cx:
            rows = cx.execute(
                f"SELECT {_COLS} FROM aliment WHERE code_barres = ? AND energie_kcal IS NOT NULL", (c,)).fetchall()
        if not rows:
            return None
        return min((public(r) for r in rows), key=lambda d: d["rang"])
