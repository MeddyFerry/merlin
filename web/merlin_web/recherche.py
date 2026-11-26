"""Recherche dans le catalogue (lecture seule) pour la web app.

Ordre voulu (carte du lot web) : Ciqual en tête pour les aliments bruts, puis les
génériques USDA ; pour les produits de marque, Open Food Facts vendus en France,
puis USDA Branded, puis le reste d'Open Food Facts.

Mesure du 26/11 sur la base réelle (4,8 M d'aliments) : la requête du lot 1
(jointure puis tri par source sur toutes les correspondances) prend 4 à 7 s pour
« poulet » ou « lait ». D'où deux voies :
- les génériques (Ciqual + USDA Foundation et SR Legacy, ~11 700 fiches) sont
  gardés en mémoire et classés en Python ;
- les produits de marque passent par l'index plein texte, en deux requêtes : d'abord
  les produits Open Food Facts vendus en France, avec une marque et une valeur énergétique
  (bm25 met en tête des fiches nues « Poulet » sans marque ; jamais écartés par des fiches
  étrangères mieux notées par bm25, relecture I2), puis les N plus pertinentes de
  toutes sources si la première ne suffit pas ; un budget de temps coupe une requête
  trop longue (résultat partiel signalé).
- aucun filtre sur la valeur de l'énergie : l'eau, le thé, un soda zéro sont à 0 kcal
  (relecture v2, N1). Une fiche passe derrière quand elle est douteuse : ses macros
  contredisent son énergie (4 × P + 4 × G + 9 × L au-delà de 2 × kcal + 5), ou elle est à
  0 kcal sans aucune macro ; une fiche sans marque passe derrière aussi.
- les fiches d'un même produit (même nom, même marque) n'en font qu'une, la plus juste ; le
  regroupement se fait avant la coupe des CANDIDATS_FRANCE produits (relecture v2, m5).
- un mot de 2 lettres est cherché en mot entier (« lu »), un mot de 3 lettres et plus
  en préfixe : un préfixe de 2 lettres balaierait des millions d'entrées.
- à froid (catalogue de 2,1 Go hors du cache du système), la requête classée peut dépasser
  le budget (relecture v2, m11 : « ice cream » 3,13 s, aucune marque). Elle n'en a qu'une
  part ; coupée, une requête sans classement (les premières fiches vendues en France, lues
  dans l'ordre de l'index, qui s'arrête dès qu'elle en a assez) donne des marques quand même,
  et le résultat est dit partiel.

Mesure du 26/11 (catalogue réel, lecture seule) : la requête « vendus en France »
prend 0,03 à 0,64 s à chaud (« ice cream ») ; la requête toutes sources 0,03 à 1,9 s.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from pathlib import Path
from typing import Optional

from merlin_catalogue import stockage
from merlin_catalogue.modele import NUTRIMENTS_PRINCIPAUX
from merlin_catalogue.valeurs import code_barres as normaliser_code

from .reserve import Reserve

LOTS_GENERIQUES = ("ciqual", "usda_foundation", "usda_sr_legacy")
RANG_LOT = {"ciqual": 0, "usda_foundation": 1, "usda_sr_legacy": 1, "usda_branded": 3}
RANG_OFF_FRANCE, RANG_OFF_AUTRE, RANG_INCONNU = 2, 4, 5
SOURCE_LIBELLE = {"ciqual": "Ciqual (Anses)", "usda": "USDA FoodData Central", "off": "Open Food Facts"}
CANDIDATS_FTS = 400
# Produits distincts (nom + marque) pris dans la requête « vendus en France » : 60, la limite haute d'une
# recherche. FTS5 classe toutes les correspondances puis les rend dans l'ordre ; la jointure avec
# `aliment` (2,1 Go, lue au hasard) ne porte que sur les lignes lues : on s'arrête dès qu'on a assez de
# produits. Mesure du 26/11 : « ice cream » avec LIMIT 2000 (toutes les correspondances jointes),
# 3,85 s à froid ; arrêt au 60e produit, voir CHANGELOG.
CANDIDATS_FRANCE = 60
LIGNES_FRANCE = 2000  # au plus, pour les trouver (plusieurs fiches par produit dans OFF)
LIGNES_SECOURS = 40  # requête sans classement, quand la requête classée est coupée par le budget
FICHES_PAR_PRODUIT = 6  # fiches gardées par produit pour en choisir la plus juste
BUDGET_S = 3.0
# Parts du budget. Mesure à froid du 26/11 (cache du système vidé), requête classée seule : « eau » 0,92 s,
# « ice cream » 2,73 s, « poulet » 3,36 s, « cheese » 5,11 s ; secours (40 fiches) seul : 0,05 à 1,55 s.
PART_CLASSEE = 0.6  # requête classée « vendus en France »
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

_COLS = ("cle, source, lot, nom_fr, nom_en, marque, code_barres, base, autres, licence, version_source, "
         + ", ".join(NUTRIMENTS_PRINCIPAUX))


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


class Catalogue:
    def __init__(self, chemin: Path | str, *, budget_s: float = BUDGET_S):
        if not Path(chemin).is_file():  # sqlite créerait une base vide à la place
            raise FileNotFoundError(f"catalogue introuvable : {chemin}")
        self.chemin = str(chemin)
        self.budget_s = budget_s
        self.reserve = Reserve(lambda: stockage.ouvrir_lecture(self.chemin, check_same_thread=False))
        self.generiques: list[tuple[dict, list[str], list[str]]] = []
        place = ",".join("?" * len(LOTS_GENERIQUES))
        with self.reserve.connexion() as cx:
            for r in cx.execute(
                    f"SELECT {_COLS} FROM aliment WHERE lot IN ({place}) AND energie_kcal IS NOT NULL",
                    LOTS_GENERIQUES):
                self.generiques.append((public(r), mots(r["nom_fr"]), mots(r["nom_en"])))

    def fermer(self) -> None:
        self.reserve.fermer()

    # --- recherche
    def _generiques(self, q: list[str]) -> list[tuple]:
        out = []
        for d, fr, en in self.generiques:
            pos, langue, nom = _position(q, fr), 0, fr
            if pos is None:
                pos, langue, nom = _position(q, en), 1, en
            if pos is not None:
                out.append(((d["rang"], langue, *pos, len(nom), len(d["nom"] or "")), d))
        out.sort(key=lambda x: x[0])
        return [d for _, d in out]

    def _marques(self, q: list[str]) -> tuple[list[dict], bool]:
        utiles = [m for m in q if len(m) >= 2][:MAX_MOTS]
        if not utiles:
            return [], False
        # 2 lettres : mot entier ; 3 et plus : préfixe (syntaxe FTS5, mots entre guillemets)
        requete = " ".join(f'"{m}"*' if len(m) >= 3 else f'"{m}"' for m in utiles)
        with self.reserve.connexion() as cx:
            return self._marques_sql(cx, requete, utiles)

    def _marques_sql(self, cx: sqlite3.Connection, requete: str, utiles: list[str]) -> tuple[list[dict], bool]:
        t0 = time.monotonic()
        echeance = [t0 + self.budget_s * PART_CLASSEE]  # relue par le gestionnaire de progression
        cx.set_progress_handler(lambda: 1 if time.monotonic() > echeance[0] else 0, 20000)
        produits: dict[tuple[str, str], list[str]] = {}  # dans l'ordre de pertinence
        cles: list[str] = []
        partiel = False

        def retient(curseur) -> None:
            """Lit les lignes dans l'ordre et s'arrête au produit de trop : seules les lignes lues sont
            jointes à `aliment`."""
            try:
                for cle, nom_fr, nom_en, marque in curseur:
                    k = produit(nom_fr or nom_en, marque)
                    fiches = produits.get(k)
                    if fiches is None:
                        if len(produits) >= CANDIDATS_FRANCE:
                            break
                        fiches = produits[k] = []
                    if len(fiches) < FICHES_PAR_PRODUIT:
                        fiches.append(cle)
            finally:
                curseur.close()

        try:
            try:
                # produits vendus en France, regroupés avant la coupe (relecture v2, m5)
                retient(cx.execute(_REQUETE_FRANCE + " ORDER BY f.rank LIMIT ?", (requete, LIGNES_FRANCE)))
            except sqlite3.OperationalError as e:
                if "interrupt" not in str(e).lower():
                    raise
                partiel = True
                produits.clear()
                # à froid : premières fiches de l'index, sans classement, de quoi montrer des marques (m11)
                echeance[0] = t0 + self.budget_s * PART_RECHERCHE
                try:
                    retient(cx.execute(_REQUETE_FRANCE + " LIMIT ?", (requete, LIGNES_SECOURS)))
                except sqlite3.OperationalError as e2:
                    if "interrupt" not in str(e2).lower():
                        raise
            cles = [c for fiches in produits.values() for c in fiches]
            if len(produits) < CANDIDATS_FRANCE and not partiel:
                # pas assez de produits vendus en France : les plus pertinents de toutes sources, derrière
                echeance[0] = t0 + self.budget_s * PART_RECHERCHE
                try:
                    cles += [r[0] for r in cx.execute(
                        "SELECT cle FROM aliment_fts WHERE aliment_fts MATCH ? ORDER BY rank LIMIT ?",
                        (requete, CANDIDATS_FTS))]
                except sqlite3.OperationalError as e:
                    if "interrupt" not in str(e).lower():
                        raise
                    partiel = True
            ordre: dict[str, int] = {}
            for c in cles:
                ordre.setdefault(c, len(ordre))
            rows, partiel_lecture = self._lire(cx, list(ordre), echeance, t0 + self.budget_s)
            partiel = partiel or partiel_lecture
        finally:
            cx.set_progress_handler(None, 0)
        classes = []
        for r in rows:
            d = public(r)
            pos = _position(utiles, mots(d["nom"]))
            doute = douteuse(d)
            faible = doute or not (d["marque"] or "").strip()
            classes.append(((faible, d["rang"], doute, *((99, 99) if pos is None else pos), ordre[d["cle"]]), d))
        classes.sort(key=lambda x: x[0])
        vus, out = set(), []
        for _, d in classes:  # même produit en plusieurs fiches : la plus juste, la mieux classée
            k = produit(d["nom"], d["marque"])
            if k not in vus:
                vus.add(k)
                out.append(d)
        return out, partiel

    @staticmethod
    def _lire(cx: sqlite3.Connection, cles: list[str], echeance: list[float], fin: float) -> tuple[list, bool]:
        """Fiches complètes des clés retenues, par lots, dans l'ordre de pertinence : coupé par le budget,
        on garde ce qui est déjà lu."""
        echeance[0] = fin
        lots = ",".join("?" * len(LOTS_GENERIQUES))
        rows: list = []
        for i in range(0, len(cles), LOT_LECTURE):
            lot = cles[i:i + LOT_LECTURE]
            try:
                rows += cx.execute(
                    f"SELECT {_COLS} FROM aliment WHERE cle IN ({','.join('?' * len(lot))}) "
                    f"AND energie_kcal IS NOT NULL AND lot NOT IN ({lots})", (*lot, *LOTS_GENERIQUES)).fetchall()
            except sqlite3.OperationalError as e:
                if "interrupt" not in str(e).lower():
                    raise
                return rows, True
        return rows, False

    def chercher_detail(self, requete: str, limite: int = 30) -> dict:
        limite = max(1, min(int(limite), 60))
        q = mots(requete)[:MAX_MOTS]
        if not q:
            return {"resultats": [], "partiel": False}
        gen = self._generiques(q)
        marques, partiel = self._marques(q)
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
