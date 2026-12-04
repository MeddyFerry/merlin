"""Données de l'utilisateur : base SQLite séparée du catalogue (mode WAL, délai d'attente).

Chaque table porte `user_id`. Sans compte, un seul utilisateur (`user_id` 1) ; avec Google,
un utilisateur par compte (`google_sub`) ; seule l'adresse du propriétaire reprend l'utilisateur 1.
Une ligne de journal copie les valeurs de l'aliment au moment de l'ajout (nom, source,
licence, version, valeurs pour 100 g) : un rechargement du catalogue ne réécrit pas le passé.
Chaque pesée est gardée avec sa date et son heure ; le réglage en cours (brouillon) vit
côté serveur, pas seulement dans la page.

Versions du schéma (PRAGMA user_version) : 3 = lot web v2 (pesées, brouillon, comptes, clé d'ajout) ;
4 = la pesée du poids déjà au profil est créée pour une base d'avant les pesées (relecture v2, m6) ;
5 = lot web v4 : origine d'une pesée (« manuel » ou « sante »), ligne copiée (`copie_de`), données reçues
d'Apple Santé par jour (`sante_jour`), jeton du pont Santé (`sante_jeton`, empreinte seulement) et dernière
réception (`sante_reception`) ; 6 = lot web v5 : repas prévu (`journal.prevu`, 1 tant qu'il n'est pas confirmé ;
les lignes déjà notées pour un jour à venir le deviennent), préférences des cibles de lipides et de glucides
(`profil.macros`) ; 7 = lot web v6 : corbeille des lignes supprimées (`journal_corbeille`, la ligne entière, 10 minutes
pour « Annuler ») et rattrapages d'un excès (`rattrapage` : jour en excès, décision, premier jour du plan, plan gardé
jour par jour, ce qui l'a calculé, jour de coupe d'une annulation ou d'un remplacement ; règle de Fable, carte
t_09b2930e : les jours passés d'un plan gardent leur objectif, le plan se recalcule quand le jour en excès ou le
réglage change) ; 8 = lot web v7 : coefficient d'activité par jour (`activite_jour` : à partir de quel jour quel
coefficient ; un jour passé garde le sien, donc son objectif de base), recalage du coefficient le lundi (`recalage` :
semaine, palier de départ et proposé, sens, décision, jour de la décision ou de l'annulation, bilan qui l'a fondé) et
interrupteur du bonus d'activité (`bonus_jour` : à partir de tel jour, coupé ou allumé) ; règle de Fable, carte
t_a6f5023b.
Une base d'une version plus récente que ce code est refusée, jamais « remise » à la sienne (m12).
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from merlin_catalogue.modele import NUTRIMENTS_PRINCIPAUX

from . import moments
from . import repas as repas_mod

from . import calcul as calcul_mod
from .calcul import (COEFFICIENTS, GARDE_CYCLE, JOURS_MAX, KCAL_PAR_KG, SEUIL_EXCES, VALIDITE_JOURS,
                     Reglage, macros_du_profil, plan_rattrapage, valider_macros)
from .reserve import Reserve

REPAS = ("matin", "midi", "soir", "collation")
QUANTITE_MAX = 5000.0
DELAI_S = 30.0
UTILISATEUR_DEFAUT = 1
DUREE_SESSION = timedelta(days=90)
COPIE_LIGNES_MAX = 40        # aliments d'un repas copié
COPIE_DESTINATIONS_MAX = 14  # deux semaines d'un même repas (meal prep)
RETRAIT_MAX = 600            # lignes retirées ou confirmées d'un coup
ID_MIN, ID_MAX = -(2 ** 63), 2 ** 63 - 1  # entiers de SQLite : un identifiant au-delà est refusé (400), jamais 500
_LOT = re.compile(r"^[A-Za-z0-9-]{8,40}$")
CHAMPS_SANTE = ("energie_active_kcal", "energie_repos_kcal", "pas")

_COLS_100 = [f"{n}_100g" for n in NUTRIMENTS_PRINCIPAUX]

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS utilisateur (
  id INTEGER PRIMARY KEY,
  nom TEXT NOT NULL,
  cree_le TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS profil (
  user_id INTEGER PRIMARY KEY REFERENCES utilisateur(id),
  reglage TEXT NOT NULL,
  calcul TEXT NOT NULL,
  cible_kcal REAL NOT NULL,
  cible_proteines_g REAL NOT NULL,
  maj TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS journal (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES utilisateur(id),
  jour TEXT NOT NULL,
  repas TEXT NOT NULL CHECK (repas IN ('matin', 'midi', 'soir', 'collation')),
  cle TEXT NOT NULL,
  nom TEXT NOT NULL,
  marque TEXT,
  source TEXT NOT NULL,
  lot TEXT,
  licence TEXT,
  version_source TEXT,
  unite TEXT NOT NULL DEFAULT 'g',
  quantite REAL NOT NULL CHECK (quantite > 0),
  {", ".join(f"{c} REAL" for c in _COLS_100)},
  origine TEXT NOT NULL DEFAULT 'web',
  cree_le TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS journal_user_jour ON journal(user_id, jour);
CREATE TABLE IF NOT EXISTS pesee (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES utilisateur(id),
  jour TEXT NOT NULL,
  poids_kg REAL NOT NULL CHECK (poids_kg > 0),
  cree_le TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pesee_user_jour ON pesee(user_id, jour);
CREATE TABLE IF NOT EXISTS brouillon (
  user_id INTEGER PRIMARY KEY REFERENCES utilisateur(id),
  reglage TEXT NOT NULL,
  etape TEXT,
  maj TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS session (
  jeton_sha256 TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES utilisateur(id),
  cree_le TEXT NOT NULL,
  expire_le TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS session_user ON session(user_id);
CREATE TABLE IF NOT EXISTS sante_jour (
  user_id INTEGER NOT NULL REFERENCES utilisateur(id),
  jour TEXT NOT NULL,
  energie_active_kcal REAL,
  energie_repos_kcal REAL,
  pas REAL,
  maj TEXT NOT NULL,
  PRIMARY KEY (user_id, jour)
);
CREATE TABLE IF NOT EXISTS sante_jeton (
  user_id INTEGER PRIMARY KEY REFERENCES utilisateur(id),
  jeton_sha256 TEXT NOT NULL UNIQUE,
  cree_le TEXT NOT NULL,
  dernier_usage TEXT
);
CREATE TABLE IF NOT EXISTS sante_reception (
  user_id INTEGER PRIMARY KEY REFERENCES utilisateur(id),
  le TEXT NOT NULL,
  jours INTEGER NOT NULL,
  pesees INTEGER NOT NULL,
  periode TEXT,
  regroupement TEXT
);
CREATE TABLE IF NOT EXISTS journal_corbeille (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES utilisateur(id),
  supprime_le TEXT NOT NULL,
  ligne TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rattrapage (
  user_id INTEGER NOT NULL REFERENCES utilisateur(id),
  jour_exces TEXT NOT NULL,
  decision TEXT NOT NULL CHECK (decision IN ('accepte', 'refuse', 'vu', 'annule')),
  debut TEXT,
  le TEXT NOT NULL,
  plan TEXT,
  entrees TEXT,
  coupe_au TEXT,
  remplace TEXT,
  note TEXT,
  note_le TEXT,
  PRIMARY KEY (user_id, jour_exces)
);
CREATE TABLE IF NOT EXISTS activite_jour (
  user_id INTEGER NOT NULL REFERENCES utilisateur(id),
  jour TEXT NOT NULL,
  activite TEXT NOT NULL,
  origine TEXT NOT NULL,
  le TEXT NOT NULL,
  PRIMARY KEY (user_id, jour)
);
CREATE TABLE IF NOT EXISTS recalage (
  user_id INTEGER NOT NULL REFERENCES utilisateur(id),
  lundi TEXT NOT NULL,
  de TEXT NOT NULL,
  vers TEXT NOT NULL,
  sens INTEGER NOT NULL CHECK (sens IN (1, -1)),
  decision TEXT NOT NULL CHECK (decision IN ('accepte', 'refuse', 'annule')),
  jour TEXT NOT NULL,
  le TEXT NOT NULL,
  annule_le TEXT,
  entrees TEXT,
  PRIMARY KEY (user_id, lundi)
);
CREATE TABLE IF NOT EXISTS bonus_jour (
  user_id INTEGER NOT NULL REFERENCES utilisateur(id),
  jour TEXT NOT NULL,
  actif INTEGER NOT NULL CHECK (actif IN (0, 1)),
  le TEXT NOT NULL,
  PRIMARY KEY (user_id, jour)
);
"""
# colonnes ajoutées après le lot web : la base de Meddy existe déjà, on la complète
_COLONNES_AJOUTEES = {"utilisateur": (("google_sub", "TEXT"), ("email", "TEXT")),
                      "journal": (("id_client", "TEXT"), ("copie_de", "INTEGER"),
                                  # lot web v5 : repas prévu (jour à venir, ou jour venu et pas encore confirmé)
                                  ("prevu", "INTEGER NOT NULL DEFAULT 0")),
                      "pesee": (("origine", "TEXT NOT NULL DEFAULT 'manuel'"),),
                      # lot web v5 : cibles de lipides et de glucides réglées (JSON ; absent = calcul de Merlin)
                      "profil": (("macros", "TEXT"),),
                      # correctifs v6 (règle de Fable) : une base de travail du lot v6 a la table sans ces colonnes
                      "rattrapage": (("plan", "TEXT"), ("entrees", "TEXT"), ("coupe_au", "TEXT"), ("remplace", "TEXT"),
                                     ("note", "TEXT"), ("note_le", "TEXT"))}
_INDEX_AJOUTES = ("CREATE UNIQUE INDEX IF NOT EXISTS utilisateur_google ON utilisateur(google_sub) "
                  "WHERE google_sub IS NOT NULL",
                  # clé d'idempotence d'un ajout : un réessai après une réponse perdue ne double pas la ligne
                  "CREATE UNIQUE INDEX IF NOT EXISTS journal_id_client ON journal(user_id, id_client) "
                  "WHERE id_client IS NOT NULL")
VERSION_SCHEMA = 8
DEBUT_DES_TEMPS = "0001-01-01"           # coefficient d'avant le premier changement noté (lot web v7)
CORBEILLE_DELAI = timedelta(minutes=10)  # « Supprimé · Annuler » : la ligne revient telle quelle dans ce délai
LOT_MAX = 20                             # aliments d'un plat enregistré d'un coup (scan photo)
ORIGINES_LOT = ("photo", "web")
DECISIONS_RATTRAPAGE = ("accepte", "refuse", "vu")
DECISIONS_RECALAGE = ("accepte", "refuse")
BONUS_RIEN = {"bonus": 0, "cause": None, "reference": None, "excedent": 0, "credit_plein": 0.0}  # lot web v7
# ce qu'un jour dit de son objectif (lot web v7), le même dans le jour, la semaine, le journal et l'export
OBJECTIF_JOUR = ("cible_kcal", "cible_base_kcal", "ajustement_kcal", "rattrapages", "activite", "activite_libelle",
                 "coefficient", "objectif_kcal", "bonus_kcal", "bonus", "budget_kcal", "depense_kcal",
                 "journee_exceptionnelle", "activite_textes")


class EntreeInvalide(ValueError):
    """Ajout refusé ; le message dit pourquoi."""


class CleDejaPrise(ValueError):
    """Clé d'ajout (`id_client`) déjà utilisée pour un autre aliment : rien n'est écrasé."""


class RattrapageImpossible(ValueError):
    """Rattrapage refusé : pas de proposition pour ce jour, ou rien à rattraper dans les bornes."""


class RecalageImpossible(ValueError):
    """Recalage refusé : rien de proposé cette semaine, ou déjà décidé (lot web v7)."""


class BaseTropRecente(RuntimeError):
    """Base d'une version de schéma plus récente que ce code : on ne l'ouvre pas."""


def _maintenant() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _somme(valeurs) -> float:
    return sum(v for v in valeurs if v is not None)


def _empreinte(jeton: str) -> str:
    return hashlib.sha256(jeton.encode("utf-8")).hexdigest()


class Donnees:
    def __init__(self, chemin: Path | str, *, delai_s: float = DELAI_S, fuseau: str = "Europe/Paris"):
        self.chemin = str(chemin)
        self.delai_s = delai_s
        self.fuseau = ZoneInfo(fuseau)
        self.reserve = Reserve(self._ouvrir)
        with self.reserve.connexion() as cx:
            version = cx.execute("PRAGMA user_version").fetchone()[0]
            if version > VERSION_SCHEMA:  # avant toute écriture, même un CREATE TABLE IF NOT EXISTS
                self.reserve.fermer()
                raise BaseTropRecente(f"{self.chemin} : schéma en version {version}, plus récent que ce code "
                                      f"({VERSION_SCHEMA}) ; la base n'est pas ouverte")
            cx.executescript(SCHEMA)
            self._migrer(cx, version)
            self._vider_corbeille(cx)  # relecture t_ca680d84, m3 : rien ne reste au-delà du délai
            cx.execute("INSERT OR IGNORE INTO utilisateur(id, nom, cree_le) VALUES (?, ?, ?)",
                       (UTILISATEUR_DEFAUT, "Meddy", _maintenant()))
            cx.commit()

    def _migrer(self, cx: sqlite3.Connection, version: int) -> None:
        for table, colonnes in _COLONNES_AJOUTEES.items():
            presentes = {r[1] for r in cx.execute(f"PRAGMA table_info({table})")}
            for nom, type_ in colonnes:
                if nom not in presentes:
                    cx.execute(f"ALTER TABLE {table} ADD COLUMN {nom} {type_}")
        for sql in _INDEX_AJOUTES:
            cx.execute(sql)
        if version < 4:
            # profil écrit avant les pesées : son poids devient la première pesée, à la date et à l'heure du
            # profil (relecture v2, m6 : en service, 1 profil et 0 pesée)
            for r in cx.execute("SELECT user_id, reglage, maj FROM profil p WHERE NOT EXISTS "
                                "(SELECT 1 FROM pesee WHERE pesee.user_id = p.user_id)").fetchall():
                try:
                    poids = json.loads(r["reglage"]).get("poids_kg")
                    quand = datetime.fromisoformat(r["maj"])
                except (ValueError, TypeError, AttributeError):
                    continue
                if isinstance(poids, (int, float)) and not isinstance(poids, bool) and poids > 0:
                    jour = (quand if quand.tzinfo else quand.replace(tzinfo=timezone.utc)).astimezone(self.fuseau)
                    cx.execute("INSERT INTO pesee(user_id, jour, poids_kg, cree_le) VALUES (?, ?, ?, ?)",
                               (r["user_id"], jour.date().isoformat(), float(poids), r["maj"]))
        if version < 6:
            # lot web v5 : ce qui est déjà noté pour un jour à venir (copies du lot v4) est un repas prévu
            cx.execute("UPDATE journal SET prevu = 1 WHERE jour > ?", (self.aujourdhui().isoformat(),))
        cx.execute(f"PRAGMA user_version = {VERSION_SCHEMA}")

    # --- connexions : prêtées par la réserve le temps d'une opération
    def _ouvrir(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.chemin, timeout=self.delai_s, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA synchronous=NORMAL")
        return c

    def fermer(self) -> None:
        self.reserve.fermer()

    def aujourdhui(self) -> date:
        """Aujourd'hui dans le fuseau de l'utilisateur (le serveur passe le sien quand il l'a)."""
        return datetime.now(self.fuseau).date()

    @staticmethod
    def _utilisateur(cx: sqlite3.Connection, user_id: int) -> None:
        cx.execute("INSERT OR IGNORE INTO utilisateur(id, nom, cree_le) VALUES (?, ?, ?)",
                   (user_id, f"utilisateur {user_id}", _maintenant()))

    # --- profil et cible
    def ecrire_profil(self, user_id: int, reglage: Reglage, calcul: dict, *, jour: Optional[date] = None,
                      garder_brouillon: bool = False, origine: str = "reglage", noter_pesee: bool = True) -> dict:
        """Écrit le réglage et sa cible ; un poids différent de la dernière pesée devient une pesée
        du jour, notée à la main (une pesée reçue de Santé ce jour-là part : la saisie manuelle prime, relecture v4,
        m5) ; le brouillon du réglage, devenu inutile, est effacé, sauf quand c'est une pesée qui
        met le profil à jour (`garder_brouillon`) : un réglage refait et en cours reste (relecture v2, m7).
        Lot web v7 : un coefficient d'activité changé vaut à partir de ``jour`` (``origine`` : « reglage » ou
        « recalage ») ; les jours d'avant gardent le leur. Un premier profil (ou un profil réécrit après effacement)
        repart sans historique de coefficient. ``noter_pesee`` False (recalage du coefficient) : aucune pesée."""
        jour = jour or date.today()
        with self.reserve.connexion() as cx, cx:
            self._utilisateur(cx, user_id)
            self._noter_activite(cx, user_id, reglage.activite, jour, origine)
            cx.execute(
                """INSERT INTO profil(user_id, reglage, calcul, cible_kcal, cible_proteines_g, maj)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET reglage = excluded.reglage, calcul = excluded.calcul,
                     cible_kcal = excluded.cible_kcal, cible_proteines_g = excluded.cible_proteines_g,
                     maj = excluded.maj""",
                (user_id, json.dumps(reglage.vers_dict()), json.dumps(calcul), calcul["cible_kcal"],
                 calcul["proteines_g"], _maintenant()))
            derniere = self._derniere_pesee(cx, user_id)
            if noter_pesee and (derniere is None or not math.isclose(derniere["poids_kg"], reglage.poids_kg,
                                                                      abs_tol=1e-9)):
                # poids saisi au réglage : une pesée manuelle ; celle reçue de Santé le même jour part, comme pour
                # une pesée notée à la main (relecture v4, m5 : une seule pesée ce jour-là)
                cx.execute("DELETE FROM pesee WHERE user_id = ? AND jour = ? AND origine = 'sante'",
                           (user_id, jour.isoformat()))
                cx.execute("INSERT INTO pesee(user_id, jour, poids_kg, cree_le) VALUES (?, ?, ?, ?)",
                           (user_id, jour.isoformat(), reglage.poids_kg, _maintenant()))
            if not garder_brouillon:
                cx.execute("DELETE FROM brouillon WHERE user_id = ?", (user_id,))
        return self.lire_profil(user_id)  # type: ignore[return-value]

    @staticmethod
    def _noter_activite(cx: sqlite3.Connection, user_id: int, activite: str, jour: date, origine: str) -> None:
        """Coefficient d'activité par jour (lot web v7) : la table garde « à partir de tel jour, tel coefficient ».
        Sans changement de coefficient, rien n'est écrit ; au premier changement, le coefficient d'avant est noté
        depuis le début des temps, pour que les jours passés le gardent."""
        r = cx.execute("SELECT reglage FROM profil WHERE user_id = ?", (user_id,)).fetchone()
        if r is None:
            cx.execute("DELETE FROM activite_jour WHERE user_id = ?", (user_id,))  # nouveau profil : de zéro
            return
        try:
            avant = json.loads(r["reglage"]).get("activite")
        except (TypeError, ValueError, AttributeError):
            avant = None
        if avant not in COEFFICIENTS or avant == activite:
            return
        maintenant = _maintenant()
        if cx.execute("SELECT 1 FROM activite_jour WHERE user_id = ? LIMIT 1", (user_id,)).fetchone() is None:
            cx.execute("INSERT INTO activite_jour(user_id, jour, activite, origine, le) VALUES (?, ?, ?, ?, ?)",
                       (user_id, DEBUT_DES_TEMPS, avant, "depart", maintenant))
        j = jour.isoformat()
        cx.execute("""INSERT INTO activite_jour(user_id, jour, activite, origine, le) VALUES (?, ?, ?, ?, ?)
                      ON CONFLICT(user_id, jour) DO UPDATE SET activite = excluded.activite, origine = excluded.origine,
                        le = excluded.le""", (user_id, j, activite, origine, maintenant))
        # un retour au coefficient d'avant le même jour (« Annuler », réglage refait deux fois) : la ligne du jour,
        # devenue inutile, part ; le dernier changement redevient celui d'avant
        prec = cx.execute("SELECT activite FROM activite_jour WHERE user_id = ? AND jour < ? ORDER BY jour DESC LIMIT 1",
                          (user_id, j)).fetchone()
        if prec is not None and prec["activite"] == activite:
            cx.execute("DELETE FROM activite_jour WHERE user_id = ? AND jour = ?", (user_id, j))

    @staticmethod
    def _activites(cx: sqlite3.Connection, user_id: int) -> list[tuple[str, str]]:
        """(jour, coefficient) des changements de coefficient, dans l'ordre (vide : le coefficient du profil)."""
        return [(r["jour"], r["activite"]) for r in cx.execute(
            "SELECT jour, activite FROM activite_jour WHERE user_id = ? ORDER BY jour", (user_id,))
            if r["activite"] in COEFFICIENTS]

    @staticmethod
    def _activite_du(changements: list[tuple[str, str]], jour: str, defaut: str) -> str:
        act = defaut
        for j, a in changements:
            if j > jour:
                break
            act = a
        return act

    def lire_profil(self, user_id: int) -> Optional[dict]:
        with self.reserve.connexion() as cx:
            r = cx.execute("SELECT * FROM profil WHERE user_id = ?", (user_id,)).fetchone()
        if r is None:
            return None
        try:
            prefs = valider_macros(json.loads(r["macros"])) if r["macros"] else valider_macros({})
        except (ValueError, TypeError):
            prefs = valider_macros({})  # préférence illisible : le calcul de Merlin, jamais une erreur
        p = {"reglage": json.loads(r["reglage"]), "calcul": json.loads(r["calcul"]),
             "cible_kcal": r["cible_kcal"], "cible_proteines_g": r["cible_proteines_g"], "maj": r["maj"], "macros": prefs}
        p["cibles"] = macros_du_profil(p)  # lot web v5 : lipides et glucides visés, préférences comprises
        p["bonus_actif"] = self.bonus_actif(user_id)  # lot web v7 : interrupteur « Bonus d'activité »
        return p

    def ecrire_macros(self, user_id: int, preferences: dict) -> Optional[dict]:
        """Cibles de lipides et de glucides réglées (lot web v5, déjà validées) ; un réglage refait les garde.
        None sans profil."""
        with self.reserve.connexion() as cx, cx:
            n = cx.execute("UPDATE profil SET macros = ? WHERE user_id = ?",
                           (json.dumps(valider_macros(preferences)), user_id)).rowcount
        return self.lire_profil(user_id) if n else None

    # --- brouillon du réglage (questions en cours)
    def ecrire_brouillon(self, user_id: int, reglage: dict, etape: Optional[str]) -> dict:
        with self.reserve.connexion() as cx, cx:
            self._utilisateur(cx, user_id)
            cx.execute("""INSERT INTO brouillon(user_id, reglage, etape, maj) VALUES (?, ?, ?, ?)
                          ON CONFLICT(user_id) DO UPDATE SET reglage = excluded.reglage, etape = excluded.etape,
                            maj = excluded.maj""", (user_id, json.dumps(reglage), etape, _maintenant()))
        return self.lire_brouillon(user_id)  # type: ignore[return-value]

    def lire_brouillon(self, user_id: int) -> Optional[dict]:
        with self.reserve.connexion() as cx:
            r = cx.execute("SELECT * FROM brouillon WHERE user_id = ?", (user_id,)).fetchone()
        if r is None:
            return None
        return {"reglage": json.loads(r["reglage"]), "etape": r["etape"], "maj": r["maj"]}

    # --- pesées
    @staticmethod
    def _derniere_pesee(cx: sqlite3.Connection, user_id: int) -> Optional[sqlite3.Row]:
        return cx.execute("SELECT * FROM pesee WHERE user_id = ? ORDER BY jour DESC, cree_le DESC, id DESC LIMIT 1",
                          (user_id,)).fetchone()

    def ajouter_pesee(self, user_id: int, poids_kg: float, jour: date, *, cree_le: Optional[str] = None,
                      avec_statut: bool = False):
        """Note une pesée à la main. Le même poids qu'à la dernière pesée du même jour (Entrée puis sortie du champ,
        réessai) rend cette pesée-là, sans doublon. Une pesée reçue d'Apple Santé le même jour part : la saisie
        manuelle prime (lot web v4). ``avec_statut`` : rend (pesée, nouvelle)."""
        with self.reserve.connexion() as cx:
            with cx:
                self._utilisateur(cx, user_id)
                cx.execute("DELETE FROM pesee WHERE user_id = ? AND jour = ? AND origine = 'sante'",
                           (user_id, jour.isoformat()))
                r = cx.execute("SELECT * FROM pesee WHERE user_id = ? AND jour = ? ORDER BY cree_le DESC, id DESC "
                               "LIMIT 1", (user_id, jour.isoformat())).fetchone()
                nouvelle = r is None or not math.isclose(r["poids_kg"], float(poids_kg), abs_tol=1e-9)
                if nouvelle:
                    cur = cx.execute("INSERT INTO pesee(user_id, jour, poids_kg, cree_le) VALUES (?, ?, ?, ?)",
                                     (user_id, jour.isoformat(), float(poids_kg), cree_le or _maintenant()))
                    r = cx.execute("SELECT * FROM pesee WHERE id = ?", (cur.lastrowid,)).fetchone()
        return (dict(r), nouvelle) if avec_statut else dict(r)

    def derniere_pesee(self, user_id: int) -> Optional[dict]:
        with self.reserve.connexion() as cx:
            r = self._derniere_pesee(cx, user_id)
        return dict(r) if r else None

    def pesees(self, user_id: int, du: Optional[date], au: Optional[date]) -> list[dict]:
        """Pesées de la période (bornes comprises, absentes = sans limite), dans l'ordre chronologique."""
        sql, args = "SELECT id, jour, poids_kg, cree_le, origine FROM pesee WHERE user_id = ?", [user_id]
        if du:
            sql, args = sql + " AND jour >= ?", args + [du.isoformat()]
        if au:
            sql, args = sql + " AND jour <= ?", args + [au.isoformat()]
        with self.reserve.connexion() as cx:
            return [dict(r) for r in cx.execute(sql + " ORDER BY jour, cree_le, id", args)]

    # --- journal
    def ajouter(self, user_id: int, aliment: dict, quantite, repas: str, jour: date,
                origine: str = "web", *, cree_le: Optional[str] = None, id_client: Optional[str] = None,
                avec_statut: bool = False, prevu: Optional[bool] = None, aujourdhui: Optional[date] = None):
        """Ajoute une ligne. ``id_client`` (clé tirée par le téléphone pour cet ajout) : un second envoi de
        la même clé rend la ligne déjà notée, mise à jour si la quantité, le repas ou le jour ont changé
        entre-temps (réponse perdue puis correction : relecture v2, m3) ; la même clé pour un autre aliment
        lève CleDejaPrise. ``avec_statut`` : rend (ligne, nouvelle). Une ligne pour un jour à venir est toujours
        prévue (lot web v5) ; ``prevu`` la marque prévue pour un autre jour (essais, import)."""
        aujourdhui = aujourdhui or self.aujourdhui()
        if not aliment or not aliment.get("cle"):
            raise EntreeInvalide("aliment inconnu")
        if isinstance(quantite, bool) or not isinstance(quantite, (int, float)):
            raise EntreeInvalide("quantité : nombre attendu")
        # la borne d'abord : un entier géant se compare sans erreur, math.isfinite le refuserait par OverflowError
        if not 0 < quantite <= QUANTITE_MAX or not math.isfinite(quantite):
            raise EntreeInvalide(f"quantité : entre 0 et {QUANTITE_MAX:g}")
        if repas not in REPAS:
            raise EntreeInvalide("repas : " + ", ".join(REPAS))
        if aliment.get("energie_kcal") is None:
            raise EntreeInvalide("aliment sans valeur énergétique")
        if id_client is not None:
            r = self._reprendre(user_id, id_client, aliment["cle"], float(quantite), repas, jour, aujourdhui)
            if r is not None:
                return (self._ligne(r), False) if avec_statut else self._ligne(r)
        cols = ["user_id", "jour", "repas", "cle", "nom", "marque", "source", "lot", "licence", "version_source",
                "unite", "quantite", *_COLS_100, "origine", "cree_le", "id_client", "prevu"]
        vals = [user_id, jour.isoformat(), repas, aliment["cle"], aliment["nom"], aliment.get("marque"),
                aliment["source"], aliment.get("lot"), aliment.get("licence"), aliment.get("version_source"),
                aliment.get("unite") or "g", float(quantite),
                *(aliment.get(n) for n in NUTRIMENTS_PRINCIPAUX), origine, cree_le or _maintenant(), id_client,
                int(bool(prevu) or jour > aujourdhui)]
        with self.reserve.connexion() as cx:
            try:
                with cx:
                    self._utilisateur(cx, user_id)
                    cur = cx.execute(f"INSERT INTO journal({', '.join(cols)}) "
                                     f"VALUES ({', '.join('?' * len(cols))})", vals)
                r, nouvelle = cx.execute("SELECT * FROM journal WHERE id = ?", (cur.lastrowid,)).fetchone(), True
            except sqlite3.IntegrityError:
                if id_client is None:
                    raise
                r, nouvelle = None, False
        if r is None:  # deux envois simultanés de la même clé : le second reprend la ligne du premier
            r = self._reprendre(user_id, id_client, aliment["cle"], float(quantite), repas, jour,  # type: ignore[arg-type]
                                aujourdhui)
            if r is None:  # ligne retirée entre-temps
                raise EntreeInvalide("ajout concurrent : réessaie")
        return (self._ligne(r), nouvelle) if avec_statut else self._ligne(r)

    def _reprendre(self, user_id: int, id_client: str, cle: str, quantite: float, repas: str,
                   jour: date, aujourdhui: date) -> Optional[sqlite3.Row]:
        """Ligne déjà notée sous cette clé (ou None), mise aux valeurs de ce dernier envoi ; déplacée vers un jour
        à venir, elle devient prévue, vers aujourd'hui ou avant, notée (lot web v5)."""
        with self.reserve.connexion() as cx, cx:
            r = cx.execute("SELECT * FROM journal WHERE user_id = ? AND id_client = ?", (user_id, id_client)).fetchone()
            if r is None:
                return None
            if r["cle"] != cle:
                raise CleDejaPrise("id_client : déjà utilisé pour un autre aliment")
            if (r["quantite"], r["repas"], r["jour"]) != (quantite, repas, jour.isoformat()):
                cx.execute("UPDATE journal SET quantite = ?, repas = ?, jour = ?, prevu = ? WHERE id = ? AND user_id = ?",
                           (quantite, repas, jour.isoformat(), int(jour > aujourdhui), r["id"], user_id))
                r = cx.execute("SELECT * FROM journal WHERE id = ?", (r["id"],)).fetchone()
            return r

    def retirer(self, user_id: int, ligne_id: int) -> Optional[dict]:
        """Supprime une ligne (lot web v6 : elle passe par la corbeille, la ligne entière, pour « Annuler » pendant
        ``CORBEILLE_DELAI``). Rend la ligne supprimée, ou None si elle n'est pas à cet utilisateur."""
        if not ID_MIN <= ligne_id <= ID_MAX:
            return None
        with self.reserve.connexion() as cx, cx:
            r = cx.execute("SELECT * FROM journal WHERE id = ? AND user_id = ?", (ligne_id, user_id)).fetchone()
            if r is None:
                return None
            self._vider_corbeille(cx)
            cx.execute("DELETE FROM journal WHERE id = ? AND user_id = ?", (ligne_id, user_id))
            cx.execute("INSERT OR REPLACE INTO journal_corbeille(id, user_id, supprime_le, ligne) VALUES (?, ?, ?, ?)",
                       (ligne_id, user_id, _maintenant(), json.dumps(dict(r))))
        return self._ligne(r)

    @staticmethod
    def _perime(quand: str, maintenant: datetime) -> bool:
        try:
            d = datetime.fromisoformat(quand)
        except (TypeError, ValueError):
            return True
        d = d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        return maintenant - d > CORBEILLE_DELAI

    def _vider_corbeille(self, cx: sqlite3.Connection) -> None:
        """Une ligne supprimée ne reste pas : passé le délai d'« Annuler », elle quitte la corbeille."""
        maintenant = datetime.now(timezone.utc)
        for r in cx.execute("SELECT id, supprime_le FROM journal_corbeille").fetchall():
            if self._perime(r["supprime_le"], maintenant):
                cx.execute("DELETE FROM journal_corbeille WHERE id = ?", (r["id"],))

    def restaurer(self, user_id: int, ids) -> list[dict]:
        """« Annuler » après « Supprimer » (lot web v6) : les lignes de cet utilisateur supprimées depuis moins de
        ``CORBEILLE_DELAI`` reviennent telles quelles (même identifiant, mêmes valeurs enregistrées). Une ligne déjà
        revenue, d'un autre utilisateur ou trop ancienne : rien. Rend les lignes revenues."""
        if not isinstance(ids, list) or len(ids) > RETRAIT_MAX or not all(
                isinstance(i, int) and not isinstance(i, bool) and ID_MIN <= i <= ID_MAX for i in ids):
            raise EntreeInvalide(f"ids : liste d'entiers ({RETRAIT_MAX} au plus, de −2^63 à 2^63 − 1)")
        maintenant = datetime.now(timezone.utc)
        revenues = []
        with self.reserve.connexion() as cx:
            cx.execute("BEGIN IMMEDIATE")
            try:
                colonnes = {r[1] for r in cx.execute("PRAGMA table_info(journal)")}
                for i in ids:
                    r = cx.execute("SELECT * FROM journal_corbeille WHERE id = ? AND user_id = ?", (i, user_id)).fetchone()
                    if r is None:
                        continue
                    cx.execute("DELETE FROM journal_corbeille WHERE id = ?", (i,))
                    if self._perime(r["supprime_le"], maintenant):
                        continue
                    ligne = {k: v for k, v in json.loads(r["ligne"]).items() if k in colonnes}
                    if cx.execute("SELECT 1 FROM journal WHERE id = ?", (i,)).fetchone():
                        ligne.pop("id", None)  # identifiant repris entre-temps : la ligne revient sous un autre
                    if ligne.get("id_client") and cx.execute("SELECT 1 FROM journal WHERE user_id = ? AND id_client = ?",
                                                             (user_id, ligne["id_client"])).fetchone():
                        ligne["id_client"] = None
                    cur = cx.execute(f"INSERT INTO journal({', '.join(ligne)}) VALUES ({', '.join('?' * len(ligne))})",
                                     list(ligne.values()))
                    revenues.append(cur.lastrowid)
                cx.commit()
            except BaseException:
                cx.rollback()
                raise
            return [self._ligne(cx.execute("SELECT * FROM journal WHERE id = ?", (i,)).fetchone()) for i in revenues]

    def jour_de_ligne(self, user_id: int, ligne_id: int) -> Optional[str]:
        with self.reserve.connexion() as cx:
            r = cx.execute("SELECT jour FROM journal WHERE id = ? AND user_id = ?", (ligne_id, user_id)).fetchone()
        return r["jour"] if r else None

    @staticmethod
    def _ligne(r: sqlite3.Row) -> dict:
        f = r["quantite"] / 100.0
        d = {k: r[k] for k in ("id", "jour", "repas", "cle", "nom", "marque", "source", "licence",
                               "version_source", "unite", "quantite", "origine", "cree_le", "copie_de")}
        d["prevu"] = bool(r["prevu"])
        for n in NUTRIMENTS_PRINCIPAUX:
            v = r[f"{n}_100g"]
            d[f"{n}_100g"] = v
            d[n] = None if v is None else v * f
        return d

    def jour(self, user_id: int, jour: date, aujourdhui: Optional[date] = None) -> dict:
        """Le jour affiché. Lot web v5 : ``futur`` (jour à venir : on le planifie), ``point`` du bandeau semaine,
        repas prévus (``prevu``) et, le jour venu, ceux à confirmer (« Tu as bien mangé ça ? ») ; un repas prévu
        compte dans son jour (c'est le journal du jour quand il arrive), jamais dans le passé."""
        aujourdhui = aujourdhui or self.aujourdhui()
        with self.reserve.connexion() as cx, cx:
            self._vider_corbeille(cx)  # relecture t_ca680d84, m3 : passé 10 minutes, sans attendre une suppression
        with self.reserve.connexion() as cx:
            lignes = [self._ligne(r) for r in cx.execute(
                "SELECT * FROM journal WHERE user_id = ? AND jour = ? ORDER BY id", (user_id, jour.isoformat()))]
        profil = self.lire_profil(user_id)
        # lot web v6 : objectif ajusté par un rattrapage accepté (règle de Fable : « Objectif 1 530 kcal · rattrapage
        # du 28/11 (−270), jour 2 sur 4 ») ; lot web v7 : coefficient en vigueur ce jour-là, bonus d'activité et budget
        # du jour, du même calcul que la semaine et le journal (`objectifs_jours`)
        o = self.objectifs_jours(user_id, jour, jour, aujourdhui, profil)[jour.isoformat()]
        cible = o["cible_kcal"]
        cible_p = profil["cible_proteines_g"] if profil else None
        repas = {}
        for nom in REPAS:
            ls = [x for x in lignes if x["repas"] == nom]
            repas[nom] = {"energie_kcal": _somme(x["energie_kcal"] for x in ls),
                          "proteines_g": _somme(x["proteines_g"] for x in ls), "lignes": ls,
                          "prevu": bool(ls) and all(x["prevu"] for x in ls), "resume": repas_mod.resume(ls)}
        mange = _somme(x["energie_kcal"] for x in lignes)
        j = {
            "date": jour.isoformat(),
            **{k: o[k] for k in OBJECTIF_JOUR},
            "mange_kcal": mange,
            "reste_kcal": None if cible is None else cible - mange,
            "proteines_g": _somme(x["proteines_g"] for x in lignes),
            "cible_proteines_g": cible_p,
            "repas": repas,
        }
        # état du jour (lot web v3) : anneau, badge des protéines et bandeau de l'appli en dépendent
        j.update(moments.resume_jour(j))
        # hub du jour (lot web v4) : lipides et glucides consommés et visés, données d'Apple Santé, poids du jour.
        # Un jour de rattrapage : les protéines ne baissent pas, la réduction se prend sur lipides et glucides selon
        # la règle des macros (Fable, t_09b2930e, S18) ; un bonus d'activité (v7) va de même aux glucides
        j.update({"lipides_g": _somme(x["lipides_g"] for x in lignes), "glucides_g": _somme(x["glucides_g"] for x in lignes),
                  "cible_lipides_g": o["cible_lipides_g"], "cible_glucides_g": o["cible_glucides_g"]})
        j["macros"] = {"proteines": moments.etat_macro(cible_p, j["proteines_g"], minimum=True),
                       "lipides": moments.etat_macro(j["cible_lipides_g"], j["lipides_g"]),
                       "glucides": moments.etat_macro(j["cible_glucides_g"], j["glucides_g"])}
        j["sante"] = self.sante_jour(user_id, jour)
        j["sante_reliee"] = self.sante_reliee(user_id)
        with self.reserve.connexion() as cx:
            du_jour = cx.execute("SELECT poids_kg FROM pesee WHERE user_id = ? AND jour = ? ORDER BY cree_le DESC, "
                                 "id DESC LIMIT 1", (user_id, jour.isoformat())).fetchone()
            dernier = cx.execute("SELECT jour, poids_kg FROM pesee WHERE user_id = ? AND jour <= ? ORDER BY jour DESC, "
                                 "cree_le DESC, id DESC LIMIT 1", (user_id, jour.isoformat())).fetchone()
        j["poids"] = {"jour_kg": du_jour["poids_kg"] if du_jour else None,
                      "dernier_kg": dernier["poids_kg"] if dernier else None,
                      "dernier_jour": dernier["jour"] if dernier else None}
        # lot web v5 : jour à venir, point du bandeau, repas à confirmer le jour venu
        j["futur"] = jour > aujourdhui
        j["aujourdhui"] = aujourdhui.isoformat()
        j["point"] = moments.point_jour(j, lignes, futur=j["futur"])
        j["a_confirmer"] = [] if j["futur"] else [
            {"repas": nom, "ids": [x["id"] for x in r["lignes"] if x["prevu"]],
             "resume": repas_mod.resume([x for x in r["lignes"] if x["prevu"]]),
             "energie_kcal": _somme(x["energie_kcal"] for x in r["lignes"] if x["prevu"])}
            for nom, r in repas.items() if any(x["prevu"] for x in r["lignes"])]
        return j

    def confirmer(self, user_id: int, ids, aujourdhui: date, *, annuler: bool = False) -> int:
        """« Tu as bien mangé ça ? » — oui (lot web v5) : les lignes prévues d'aujourd'hui ou d'avant deviennent
        notées ; un jour à venir ne se confirme pas. ``annuler`` : « Annuler » juste après « Oui », les mêmes lignes
        (d'aujourd'hui ou d'avant, de cet utilisateur) redeviennent prévues. Rend le nombre de lignes changées."""
        if not isinstance(ids, list) or len(ids) > RETRAIT_MAX or not all(
                isinstance(i, int) and not isinstance(i, bool) and ID_MIN <= i <= ID_MAX for i in ids):
            raise EntreeInvalide(f"ids : liste d'entiers ({RETRAIT_MAX} au plus, de −2^63 à 2^63 − 1)")
        avant, apres = (0, 1) if annuler else (1, 0)
        with self.reserve.connexion() as cx, cx:
            return sum(cx.execute("UPDATE journal SET prevu = ? WHERE id = ? AND user_id = ? AND prevu = ? AND jour <= ?",
                                  (apres, i, user_id, avant, aujourdhui.isoformat())).rowcount for i in ids)

    def modifier_quantite(self, user_id: int, ligne_id: int, quantite, aujourdhui: date) -> Optional[dict]:
        """Corrige la quantité d'une ligne (lot web v5 : « Modifier » d'un repas prévu, le jour venu). Voir
        ``modifier``."""
        r = self.modifier(user_id, ligne_id, aujourdhui, quantite=quantite)
        return r[0] if r else None

    def modifier(self, user_id: int, ligne_id: int, aujourdhui: date, *, quantite=None, repas: Optional[str] = None,
                 jour: Optional[date] = None, prevu=None) -> Optional[tuple[dict, dict]]:
        """Fiche d'un aliment (lot web v6) : quantité, repas et jour d'une ligne. Corriger, c'est répondre (lot web
        v5) : une ligne d'aujourd'hui ou d'avant est notée, une ligne à venir est prévue. Rend (ligne, avant), ou None
        si la ligne n'est pas à cet utilisateur ; ``avant`` sert à « Annuler ». ``prevu`` (« Annuler » d'une
        modification, relecture t_ca680d84, m4) : une ligne d'aujourd'hui redevient prévue ; jamais un jour passé."""
        if quantite is None and repas is None and jour is None and prevu is None:
            raise EntreeInvalide("rien à modifier : quantite, repas, jour ou prevu")
        if prevu is not None and not isinstance(prevu, bool):
            raise EntreeInvalide("prevu : true ou false")
        if quantite is not None:
            if isinstance(quantite, bool) or not isinstance(quantite, (int, float)):
                raise EntreeInvalide("quantité : nombre attendu")
            if not 0 < quantite <= QUANTITE_MAX or not math.isfinite(quantite):
                raise EntreeInvalide(f"quantité : entre 0 et {QUANTITE_MAX:g}")
        if repas is not None and repas not in REPAS:
            raise EntreeInvalide("repas : " + ", ".join(REPAS))
        if not ID_MIN <= ligne_id <= ID_MAX:
            return None
        with self.reserve.connexion() as cx, cx:
            r = cx.execute("SELECT * FROM journal WHERE id = ? AND user_id = ?", (ligne_id, user_id)).fetchone()
            if r is None:
                return None
            j = jour.isoformat() if jour else r["jour"]
            if prevu is True and j < aujourdhui.isoformat():
                raise EntreeInvalide("prevu : un jour passé n'est jamais prévu")
            if prevu is True or j > aujourdhui.isoformat():
                prevu = 1 if prevu is True or jour is not None else r["prevu"]
            else:
                prevu = 0
            cx.execute("UPDATE journal SET quantite = ?, repas = ?, jour = ?, prevu = ? WHERE id = ? AND user_id = ?",
                       (float(quantite) if quantite is not None else r["quantite"], repas or r["repas"], j, prevu,
                        ligne_id, user_id))
            apres = cx.execute("SELECT * FROM journal WHERE id = ?", (ligne_id,)).fetchone()
        return self._ligne(apres), self._ligne(r)

    def dupliquer(self, user_id: int, ligne_id: int, *, id_client: Optional[str] = None) -> Optional[tuple[dict, bool]]:
        """Dupliquer (menu d'un aliment, lot web v6) : la même ligne, au même repas, avec ses valeurs enregistrées ;
        ``id_client`` : un réessai rend la même copie. Rend (copie, nouvelle), ou None si la ligne est inconnue."""
        if not ID_MIN <= ligne_id <= ID_MAX:
            return None
        cols = ["user_id", "jour", "repas", "cle", "nom", "marque", "source", "lot", "licence", "version_source",
                "unite", "quantite", *_COLS_100, "origine", "cree_le", "id_client", "copie_de", "prevu"]
        with self.reserve.connexion() as cx:
            cx.execute("BEGIN IMMEDIATE")
            try:
                if id_client is not None:
                    deja = cx.execute("SELECT * FROM journal WHERE user_id = ? AND id_client = ?",
                                      (user_id, id_client)).fetchone()
                    if deja is not None:
                        cx.commit()
                        return self._ligne(deja), False
                s = cx.execute("SELECT * FROM journal WHERE id = ? AND user_id = ?", (ligne_id, user_id)).fetchone()
                if s is None:
                    cx.commit()
                    return None
                vals = [user_id, s["jour"], s["repas"], s["cle"], s["nom"], s["marque"], s["source"], s["lot"],
                        s["licence"], s["version_source"], s["unite"], s["quantite"], *(s[c] for c in _COLS_100), "copie",
                        _maintenant(), id_client, ligne_id, s["prevu"]]
                i = cx.execute(f"INSERT INTO journal({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                               vals).lastrowid
                cx.commit()
            except BaseException:
                cx.rollback()
                raise
            return self._ligne(cx.execute("SELECT * FROM journal WHERE id = ?", (i,)).fetchone()), True

    def ajouter_lot(self, user_id: int, elements: list, repas: str, jour: date, *, lot: str, origine: str = "photo",
                    aujourdhui: Optional[date] = None) -> tuple[list[dict], bool]:
        """Un plat d'un coup (scan photo, lot web v6) : ``elements`` = [(aliment du catalogue, quantité)], tout ou
        rien. ``lot`` : clé tirée par le téléphone ; un réessai rend les lignes déjà notées, sans doublon. Les valeurs
        viennent du catalogue (jamais du modèle de reconnaissance). Rend (lignes, nouvelles)."""
        aujourdhui = aujourdhui or self.aujourdhui()
        if not isinstance(elements, list) or not 1 <= len(elements) <= LOT_MAX:
            raise EntreeInvalide(f"lignes : de 1 à {LOT_MAX}")
        if not (isinstance(lot, str) and _LOT.match(lot)):
            raise EntreeInvalide("lot : 8 à 40 lettres, chiffres ou tirets")
        if origine not in ORIGINES_LOT:
            raise EntreeInvalide("origine : " + ", ".join(ORIGINES_LOT))
        if repas not in REPAS:
            raise EntreeInvalide("repas : " + ", ".join(REPAS))
        for a, q in elements:
            if isinstance(q, bool) or not isinstance(q, (int, float)) or not 0 < q <= QUANTITE_MAX or not math.isfinite(q):
                raise EntreeInvalide(f"quantité : nombre entre 0 et {QUANTITE_MAX:g}")
            if a.get("energie_kcal") is None:
                raise EntreeInvalide(f"{a.get('nom') or a.get('cle')} : aliment sans valeur énergétique")
        cols = ["user_id", "jour", "repas", "cle", "nom", "marque", "source", "lot", "licence", "version_source",
                "unite", "quantite", *_COLS_100, "origine", "cree_le", "id_client", "prevu"]
        with self.reserve.connexion() as cx:
            cx.execute("BEGIN IMMEDIATE")  # deux envois du même plat en même temps : un seul écrit
            try:
                deja = cx.execute("SELECT * FROM journal WHERE user_id = ? AND id_client GLOB ? ORDER BY id",
                                  (user_id, f"{lot}.*")).fetchall()
                if deja:
                    cx.commit()
                    return [self._ligne(r) for r in deja], False
                self._utilisateur(cx, user_id)
                ids, quand = [], _maintenant()
                for k, (a, q) in enumerate(elements):
                    vals = [user_id, jour.isoformat(), repas, a["cle"], a["nom"], a.get("marque"), a["source"],
                            a.get("lot"), a.get("licence"), a.get("version_source"), a.get("unite") or "g", float(q),
                            *(a.get(n) for n in NUTRIMENTS_PRINCIPAUX), origine, quand, f"{lot}.{k}", int(jour > aujourdhui)]
                    ids.append(cx.execute(f"INSERT INTO journal({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                                          vals).lastrowid)
                cx.commit()
            except BaseException:
                cx.rollback()
                raise
            return [self._ligne(cx.execute("SELECT * FROM journal WHERE id = ?", (i,)).fetchone()) for i in ids], True

    # --- rattraper un excès (lot web v6). Règle tranchée par Fable (carte t_09b2930e, commentaire 1/3, « Règles autour
    # de la fonction ») ; le calcul est calcul.plan_rattrapage, sa fonction de référence. Ici, l'état de l'appli :
    # - déclenchement : un jour J passé, de J+1 à J+3, consommé − objectif de base ≥ 300 ; l'excès se mesure toujours
    #   sur l'objectif de base, jamais sur l'objectif réduit par un plan (T10) ;
    # - garde : 3 jours en excès sur 14 jours glissants, J compris : pas de plan, carte « Revoir mon objectif » (T8) ;
    # - premier jour du plan : aujourd'hui si le consommé du jour ≤ objectif de base − 300, sinon demain (T11) ;
    # - un seul plan : un nouveau remplace l'ancien, dont le solde est abandonné ; à l'acceptation, tout plan accepté
    #   plus ancien, même fini, est clos (relecture t_c8ab9189, I4) et un plan ne se recalcule jamais quand un autre a
    #   un jour aujourd'hui ou après : par jour, au plus un plan, au plus 300 kcal, jamais sous le plancher ;
    # - refus, expiration, annulation : jamais reproposé pour ce jour J (T7a) ;
    # - annulation : aujourd'hui et les jours à venir reviennent à l'objectif de base, les jours passés gardent le leur
    #   (T7b) ; « Annuler » juste après la décision (bandeau) l'efface, et un plan remplacé revient ;
    # - jour J modifié : recalcul avec ``deja_rattrape`` = réductions des jours de plan passés et ``jours_max`` = jours
    #   restants de la fenêtre (4 jours depuis le premier jour du plan) ; sous le seuil, le plan est retiré (T7c, T7d) ;
    #   même recalcul si le poids, le coefficient ou l'objectif de base change ;
    # - jour de plan non tenu : pas de report, pas de message.
    # Le plan est gardé jour par jour (``plan``) avec ce qui l'a calculé (``entrees``) : il ne bouge que si ces entrées
    # changent, et ses jours passés ne bougent jamais.
    @staticmethod
    def _base_rattrapage(profil: Optional[dict]) -> Optional[dict]:
        """Objectif de base (hors rattrapage), dépense (MB × coefficient) et poids du réglage, en kcal entières."""
        if not profil:
            return None
        c, r = profil.get("calcul") or {}, profil.get("reglage") or {}
        cible, dej, poids_kg = profil.get("cible_kcal"), c.get("dej"), r.get("poids_kg")
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                   for v in (cible, dej, poids_kg)):
            return None
        return {"base": round(cible), "depense": round(dej), "poids": float(poids_kg)}

    @staticmethod
    def _mange(cx: sqlite3.Connection, user_id: int, jour: str) -> int:
        """Mangé d'un jour, comme le jour l'affiche (toutes ses lignes), en kcal entières."""
        r = cx.execute("SELECT SUM(energie_kcal_100g * quantite / 100.0) FROM journal WHERE user_id = ? AND jour = ?",
                       (user_id, jour)).fetchone()
        return round(r[0] or 0.0)

    @staticmethod
    def _plan_de(r) -> list[dict]:
        """Jours du plan d'une décision, sans ceux d'après sa coupe (annulation, remplacement)."""
        try:
            plan = json.loads(r["plan"]) if r["plan"] else []
        except (TypeError, ValueError):
            return []
        coupe = r["coupe_au"]
        return [j for j in plan if isinstance(j, dict) and isinstance(j.get("date"), str)
                and (coupe is None or j["date"] < coupe)]

    @staticmethod
    def _fenetre(debut: str) -> str:
        return (date.fromisoformat(debut) + timedelta(days=JOURS_MAX - 1)).isoformat()

    def _a_venir(self, rangs, auj: str) -> set:
        """Jours en excès des plans (acceptés ou coupés) qui ont un jour de réduction aujourd'hui ou après."""
        return {r["jour_exces"] for r in rangs if r["decision"] in ("accepte", "annule")
                and any(j["date"] >= auj and j.get("reduction", 0) > 0 for j in self._plan_de(r))}

    def _actualiser(self, cx: sqlite3.Connection, user_id: int, base: dict, aujourdhui: date,
                    profil: Optional[dict] = None) -> None:
        """Recalcul du plan en cours si le jour en excès ou le réglage a changé depuis son calcul (Fable : « Jour J
        modifié »). Ses jours passés restent ; une note du jour dit « mis à jour » ou « retiré » quand c'est J qui a
        changé. Écrit seulement quand quelque chose change. Un seul plan (relecture t_c8ab9189, I4) : un plan n'est
        jamais recalculé quand un autre a un jour aujourd'hui ou après (sinon un plan court fini, sa fenêtre encore
        ouverte, se rallongeait par-dessus le plan en cours)."""
        auj = aujourdhui.isoformat()
        # le plus récent d'abord : s'il court (ou repart), les plus anciens ne bougent plus
        rangs = cx.execute("SELECT * FROM rattrapage WHERE user_id = ? ORDER BY le DESC, jour_exces DESC",
                           (user_id,)).fetchall()
        a_venir = self._a_venir(rangs, auj)
        for r in rangs:
            if r["decision"] != "accepte" or r["debut"] is None:
                continue
            fin = self._fenetre(r["debut"])
            if fin < auj:
                continue  # fenêtre passée : le plan ne bouge plus
            if a_venir - {r["jour_exces"]}:
                continue  # un autre plan court aujourd'hui ou après : celui-ci ne bouge pas
            try:
                avant = json.loads(r["entrees"]) if r["entrees"] else {}
            except (TypeError, ValueError):
                avant = {}
            # lot web v7 (Fable) : l'excès de J se mesure sur son objectif de base + son bonus d'activité ; un bonus
            # qui change (donnée Santé arrivée après coup) se traite comme un « jour J modifié ».
            cj = self._jours_calcul(cx, user_id, profil, date.fromisoformat(r["jour_exces"]),
                                    date.fromisoformat(r["jour_exces"]), aujourdhui)[r["jour_exces"]] if profil else None
            bj = cj["bonus"] if cj else dict(BONUS_RIEN)
            entrees = {"consomme": self._mange(cx, user_id, r["jour_exces"]), **base, "bonus": bj["bonus"],
                       "objectif_j": round(cj["base"]) if cj else base["base"]}
            # relecture t_8494e6fb, m4 : une journée devenue « très active » (bonus plafonné avant comme après,
            # l'activité couvre maintenant l'écart : Fable, pas de rattrapage) compte aussi comme un jour J modifié
            exces_j, proposer_j = calcul_mod.exces_du_jour(entrees["consomme"], entrees["objectif_j"], bj)
            if exces_j >= SEUIL_EXCES and not proposer_j:
                entrees["exceptionnelle"] = True
            # relecture t_8494e6fb, m5 : un plan écrit par la v6 (entrées : consommé, base, dépense, poids ; sans bonus)
            # garde ses chiffres en v7 tant que ses propres entrées ne changent pas : le bonus, que la v6 ne comptait
            # pas, ne le recalcule pas à lui seul
            v6 = bool(avant) and "bonus" not in avant
            if v6 and all(entrees.get(k) == v for k, v in avant.items()):
                continue
            if not v6 and avant == entrees:
                continue
            plan = self._plan_de(r)
            passes = [j for j in plan if j["date"] < auj]
            depart = max(aujourdhui, date.fromisoformat(r["debut"]))
            jours_max = (date.fromisoformat(fin) - depart).days + 1
            if proposer_j:
                p = plan_rattrapage(entrees["consomme"], entrees["objectif_j"] + bj["bonus"], [base["base"]],
                                    base["depense"], base["poids"], deja_rattrape=sum(j["reduction"] for j in passes),
                                    jours_max=jours_max)
            else:  # sous le seuil, ou journée exceptionnelle : plus rien à rattraper
                p = {"jours": []}
            nouveau = passes + [{"date": (depart + timedelta(days=j["jour"] - 1)).isoformat(),
                                 "reduction": j["reduction"], "objectif_base": j["objectif_base"]} for j in p["jours"]]
            note, note_le = r["note"], r["note_le"]
            # le bandeau dit « corrigé » quand c'est J qui a changé (mangé, bonus, journée très active), pas le réglage
            change_j = any(avant.get(k) != entrees.get(k) for k in (("consomme",) if v6 else
                                                                     ("consomme", "bonus", "exceptionnelle")))
            if change_j:
                note, note_le = ("mis_a_jour" if p["jours"] else "retire"), auj
            cx.execute("UPDATE rattrapage SET plan = ?, entrees = ?, note = ?, note_le = ? WHERE user_id = ? AND "
                       "jour_exces = ?", (json.dumps(nouveau), json.dumps(entrees), note, note_le, user_id,
                                          r["jour_exces"]))
            if any(j["date"] >= auj and j["reduction"] > 0 for j in nouveau):
                a_venir.add(r["jour_exces"])

    def _rangs_rattrapage(self, user_id: int, aujourdhui: date, profil: Optional[dict] = None):
        """(base, décisions) après actualisation du plan en cours ; base None sans réglage complet."""
        profil = profil if profil is not None else self.lire_profil(user_id)
        base = self._base_rattrapage(profil)
        with self.reserve.connexion() as cx, cx:
            if base is not None:
                self._actualiser(cx, user_id, base, aujourdhui, profil)
            rangs = cx.execute("SELECT * FROM rattrapage WHERE user_id = ? ORDER BY le, jour_exces",
                               (user_id,)).fetchall()
        return base, rangs

    def _actif(self, rangs, aujourdhui: date) -> Optional[dict]:
        """Le plan en cours : accepté, un jour de réduction aujourd'hui ou après. Un seul."""
        auj = aujourdhui.isoformat()
        for r in reversed(rangs):
            if r["decision"] != "accepte":
                continue
            plan = [j for j in self._plan_de(r) if j["reduction"] > 0]
            if any(j["date"] >= auj for j in plan):
                return self._resume_plan(r, plan, aujourdhui)
        return None

    @staticmethod
    def _resume_plan(r, plan: list[dict], aujourdhui: date) -> dict:
        auj = aujourdhui.isoformat()
        jours = [{"date": j["date"], "jour": k + 1, "reduction": j["reduction"],
                  "objectif": j["objectif_base"] - j["reduction"], "objectif_base": j["objectif_base"]}
                 for k, j in enumerate(plan)]
        return {"jour_exces": r["jour_exces"], "debut": r["debut"], "fin": plan[-1]["date"] if plan else None,
                "jours": jours, "jours_total": len(jours), "rattrape": sum(j["reduction"] for j in plan),
                "fait": sum(j["reduction"] for j in plan if j["date"] < auj)}

    def ajustements_jours(self, user_id: int, profil: Optional[dict] = None,
                          aujourdhui: Optional[date] = None) -> dict[str, dict]:
        """Objectifs ajustés : {jour: {kcal retirées, rattrapages}} pour chaque jour d'un plan accepté (jours passés
        d'un plan annulé ou remplacé compris : ils gardent leur objectif)."""
        _, rangs = self._rangs_rattrapage(user_id, aujourdhui or self.aujourdhui(), profil)
        out: dict[str, dict] = {}
        for r in rangs:
            if r["decision"] not in ("accepte", "annule"):
                continue
            plan = [j for j in self._plan_de(r) if j["reduction"] > 0]
            for k, j in enumerate(plan):
                x = out.setdefault(j["date"], {"kcal": 0.0, "rattrapages": []})
                x["kcal"] += j["reduction"]
                x["rattrapages"].append({"jour_exces": r["jour_exces"], "kcal": j["reduction"], "jour_n": k + 1,
                                         "jours_total": len(plan)})
        return out

    # --- objectif, bonus et budget de chaque jour (lot web v7) : un seul calcul pour le jour, la semaine, le journal,
    # l'export et le futur serveur MCP
    @staticmethod
    def _bases_par_activite(profil: dict, aujourdhui: date) -> dict[str, dict]:
        """Pour chaque coefficient : objectif de base (MB × coefficient − déficit, le calcul du réglage) et dépense
        (MB × coefficient), avec le poids et le reste du réglage en cours. Le coefficient du profil reprend sa cible
        enregistrée telle quelle."""
        r = profil.get("reglage") or {}
        out: dict[str, dict] = {}
        for act in COEFFICIENTS:
            if act == r.get("activite"):
                c = profil.get("calcul") or {}
                out[act] = {"cible": profil["cible_kcal"], "dej": c.get("dej")}
                continue
            try:
                c = calcul_mod.calculer(calcul_mod.valider_reglage(dict(r, activite=act)), aujourdhui)
            except (calcul_mod.ReglageInvalide, TypeError, KeyError):
                continue
            out[act] = {"cible": c["cible_kcal"], "dej": c["dej"]}
        return out

    @staticmethod
    def _valeur_du(changements: list, jour: str, defaut):
        """Valeur en vigueur un jour donné, d'après des changements « à partir de tel jour » triés par jour."""
        v = defaut
        for j, x in changements:
            if j > jour:
                break
            v = x
        return v

    @staticmethod
    def _heures_depuis_reception(cx: sqlite3.Connection, user_id: int) -> Optional[float]:
        """Heures depuis la dernière réception d'Apple Santé (lot web v7, « périmé » au-delà de 48 h) ; None : jamais."""
        r = cx.execute("SELECT le FROM sante_reception WHERE user_id = ?", (user_id,)).fetchone()
        quand = r["le"] if r else cx.execute("SELECT MAX(maj) FROM sante_jour WHERE user_id = ?",
                                             (user_id,)).fetchone()[0]
        if not quand:
            return None
        try:
            t = datetime.fromisoformat(quand)
        except ValueError:
            return None
        t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - t).total_seconds() / 3600)

    def _jours_calcul(self, cx: sqlite3.Connection, user_id: int, profil: dict, du: date, au: date,
                      aujourdhui: date) -> dict[str, dict]:
        """Par jour, hors rattrapage (lot web v7) : coefficient en vigueur, objectif de base, dépense, kcal mangées et
        bonus d'activité (règle de Fable, `calcul.bonus_du_jour`). Un jour à venir n'a pas de bonus (« futur ») ; sans
        énergie active jamais reçue : « sans_sante » ; un jour passé se calcule avec 0 h depuis la réception."""
        r = profil.get("reglage") or {}
        defaut = r.get("activite")
        bases = self._bases_par_activite(profil, aujourdhui)
        mb = (profil.get("calcul") or {}).get("mb")
        mb_ok = isinstance(mb, (int, float)) and not isinstance(mb, bool) and math.isfinite(mb)
        changements = self._activites(cx, user_id)
        interrupteur = [(x["jour"], bool(x["actif"])) for x in cx.execute(
            "SELECT jour, actif FROM bonus_jour WHERE user_id = ? ORDER BY jour", (user_id,))]
        debut = du - timedelta(days=calcul_mod.FENETRE_REF)
        actives = {x["jour"]: x["energie_active_kcal"] for x in cx.execute(
            "SELECT jour, energie_active_kcal FROM sante_jour WHERE user_id = ? AND jour BETWEEN ? AND ? AND "
            "energie_active_kcal IS NOT NULL", (user_id, debut.isoformat(), au.isoformat()))}
        jamais = not cx.execute("SELECT EXISTS (SELECT 1 FROM sante_jour WHERE user_id = ? AND energie_active_kcal IS "
                                "NOT NULL)", (user_id,)).fetchone()[0]
        heures = self._heures_depuis_reception(cx, user_id)
        manges = {x["jour"]: x["kcal"] for x in cx.execute(
            "SELECT jour, SUM(energie_kcal_100g * quantite / 100.0) AS kcal FROM journal WHERE user_id = ? AND jour "
            "BETWEEN ? AND ? GROUP BY jour", (user_id, du.isoformat(), au.isoformat()))}
        out: dict[str, dict] = {}
        for i in range((au - du).days + 1):
            d = du + timedelta(days=i)
            iso = d.isoformat()
            act = self._activite_du(changements, iso, defaut)
            if act not in bases:
                act = defaut
            base = bases[act]
            actif = self._valeur_du(interrupteur, iso, True)
            a = actives.get(iso)
            h = heures if d == aujourdhui else 0.0
            if d > aujourdhui:
                b = dict(BONUS_RIEN, cause="futur")
            elif actif and (jamais or not mb_ok):
                b = dict(BONUS_RIEN, cause="sans_sante")
            else:
                hist = [actives.get((d - timedelta(days=k)).isoformat()) for k in range(calcul_mod.FENETRE_REF, 0, -1)]
                b = calcul_mod.bonus_du_jour(a, hist, mb, COEFFICIENTS[act], h, actif)
            out[iso] = {"activite": act, "base": base["cible"], "dej": base["dej"], "bonus": b, "actif_kcal": a,
                        "heures": h, "mange": manges.get(iso)}
        return out

    def objectifs_jours(self, user_id: int, du: date, au: date, aujourdhui: Optional[date] = None,
                        profil: Optional[dict] = None) -> dict[str, dict]:
        """Pour chaque jour de ``du`` à ``au`` : coefficient en vigueur ce jour-là, objectif de base, rattrapage (v6),
        objectif (base − rattrapage), bonus d'activité (règle de Fable) et sa cause, budget du jour (objectif + bonus) ;
        ``cible_kcal`` = le budget (anneau, reste, état du jour) ; cibles de protéines, lipides et glucides du budget ;
        ce que l'écran en dit (``activite_textes``). Sans profil : tout à None."""
        aujourdhui = aujourdhui or self.aujourdhui()
        profil = profil if profil is not None else self.lire_profil(user_id)
        n = (au - du).days + 1
        jours = [(du + timedelta(days=i)) for i in range(max(0, n))]
        defaut = ((profil or {}).get("reglage") or {}).get("activite")
        if not profil or defaut not in COEFFICIENTS or not jours:
            vide = {"activite": None, "activite_libelle": None, "coefficient": None, "cible_base_kcal": None,
                    "ajustement_kcal": 0.0, "rattrapages": [], "objectif_kcal": None, "bonus_kcal": 0, "bonus": None,
                    "budget_kcal": None, "cible_kcal": None, "depense_kcal": None, "cible_proteines_g": None,
                    "cible_lipides_g": None, "cible_glucides_g": None, "journee_exceptionnelle": False,
                    "activite_textes": calcul_mod.textes_activite({}, None, None)}
            return {d.isoformat(): dict(vide) for d in jours}
        adj = self.ajustements_jours(user_id, profil, aujourdhui)
        with self.reserve.connexion() as cx:
            calc = self._jours_calcul(cx, user_id, profil, du, au, aujourdhui)
        proteines = profil.get("cible_proteines_g")
        poids = (profil.get("reglage") or {}).get("poids_kg")
        out: dict[str, dict] = {}
        for d in jours:
            iso = d.isoformat()
            c = calc[iso]
            b = c["bonus"]
            x = adj.get(iso)
            retrait = x["kcal"] if x else 0.0
            bud = calcul_mod.budget_jour(c["base"], retrait, b["bonus"], c["dej"], poids)
            cible = bud["budget_kcal"]
            m = macros_du_profil(profil if cible == profil["cible_kcal"] else dict(profil, cible_kcal=cible))
            textes = calcul_mod.textes_activite(b, bud["objectif_kcal"], cible, actif=c["actif_kcal"],
                                                heures=c["heures"], ce_jour=d == aujourdhui)
            # journée exceptionnelle (Fable) : un jour passé, bonus plafonné, l'activité couvre l'écart : pas de
            # rattrapage proposé, et le détail le dit
            exceptionnelle = False
            if d < aujourdhui and c["mange"] is not None:
                exces, proposer = calcul_mod.exces_du_jour(round(c["mange"]), round(c["base"]), b)
                exceptionnelle = exces >= calcul_mod.SEUIL_EXCES and not proposer
                if exceptionnelle:
                    textes["detail"] = " ".join(t for t in (textes["detail"],
                                                            calcul_mod.LIBELLES_V7["journee_exceptionnelle"]) if t)
            out[iso] = {"activite": c["activite"], "activite_libelle": calcul_mod.LIBELLES_ACTIVITE[c["activite"]],
                        "coefficient": COEFFICIENTS[c["activite"]], "cible_base_kcal": c["base"],
                        "ajustement_kcal": -retrait if retrait else 0.0, "rattrapages": x["rattrapages"] if x else [],
                        "objectif_kcal": bud["objectif_kcal"], "bonus_kcal": bud["bonus_kcal"],
                        "bonus": dict(b, actif_kcal=c["actif_kcal"], heures_depuis_reception=c["heures"]),
                        "budget_kcal": cible, "cible_kcal": cible, "depense_kcal": c["dej"],
                        "cible_proteines_g": proteines, "cible_lipides_g": m["lipides_g"],
                        "cible_glucides_g": m["glucides_g"], "journee_exceptionnelle": exceptionnelle,
                        "activite_textes": textes}
        return out

    # --- interrupteur « Bonus d'activité » (lot web v7, Fable : allumé par défaut) : à partir de tel jour, coupé ou
    # allumé ; les jours passés gardent leur bonus
    def bonus_actif(self, user_id: int, jour: Optional[date] = None) -> bool:
        jour = jour or self.aujourdhui()
        with self.reserve.connexion() as cx:
            rangs = [(x["jour"], bool(x["actif"])) for x in cx.execute(
                "SELECT jour, actif FROM bonus_jour WHERE user_id = ? ORDER BY jour", (user_id,))]
        return self._valeur_du(rangs, jour.isoformat(), True)

    def ecrire_bonus(self, user_id: int, actif: bool, jour: date) -> Optional[dict]:
        """Coupe ou rallume le bonus d'activité à partir de ``jour``. None sans profil."""
        if self.lire_profil(user_id) is None:
            return None
        j = jour.isoformat()
        with self.reserve.connexion() as cx, cx:
            cx.execute("""INSERT INTO bonus_jour(user_id, jour, actif, le) VALUES (?, ?, ?, ?)
                          ON CONFLICT(user_id, jour) DO UPDATE SET actif = excluded.actif, le = excluded.le""",
                       (user_id, j, 1 if actif else 0, _maintenant()))
            prec = cx.execute("SELECT actif FROM bonus_jour WHERE user_id = ? AND jour < ? ORDER BY jour DESC LIMIT 1",
                              (user_id, j)).fetchone()
            if bool(prec["actif"] if prec else 1) == bool(actif):  # retour à l'état d'avant : la ligne part
                cx.execute("DELETE FROM bonus_jour WHERE user_id = ? AND jour = ?", (user_id, j))
        return self.lire_profil(user_id)

    # --- recalage du coefficient, le lundi (lot web v7, règle de Fable) : le bilan observé (repas saisis + pente du
    # poids) juge le palier, sur la plus longue fenêtre complète de 28 à 56 jours avant le lundi (révision du 04/12,
    # t_e3d4d2c9 ; la fenêtre court par-dessus un changement de niveau, elle n'est jamais remise à zéro) ; le palier
    # voisin est proposé une fois, visible la semaine tant que rien n'est décidé ; sans réponse, rien ne change ;
    # accepter change le coefficient à partir de ce jour-là (les jours passés gardent le leur) ; « Annuler » juste après
    # défait ; « Revenir à … » pendant 4 semaines annule (vaut refus)
    @staticmethod
    def lundi_de(d: date) -> date:
        return d - timedelta(days=d.weekday())

    def _recalage_calcule(self, user_id: int, lundi: date, aujourdhui: date,
                          profil: Optional[dict] = None) -> Optional[dict]:
        """Le bilan du lundi et sa proposition : {bilan, hebdo, proposition (None sans palier proposé), texte}."""
        profil = profil if profil is not None else self.lire_profil(user_id)
        r = (profil or {}).get("reglage") or {}
        activite = r.get("activite")
        mb = ((profil or {}).get("calcul") or {}).get("mb")
        if not profil or activite not in COEFFICIENTS or not isinstance(mb, (int, float)) or isinstance(mb, bool):
            return None
        debut = lundi - timedelta(days=calcul_mod.FENETRE_BILAN_MAX)  # la plus longue fenêtre possible
        fin = lundi - timedelta(days=1)
        with self.reserve.connexion() as cx:
            manges = {x["jour"]: x["kcal"] for x in cx.execute(
                "SELECT jour, SUM(energie_kcal_100g * quantite / 100.0) AS kcal FROM journal WHERE user_id = ? AND "
                "jour BETWEEN ? AND ? GROUP BY jour", (user_id, debut.isoformat(), fin.isoformat()))}
            premieres: dict[str, float] = {}
            for x in cx.execute("SELECT jour, poids_kg FROM pesee WHERE user_id = ? AND jour BETWEEN ? AND ? ORDER BY "
                                "jour, cree_le, id", (user_id, debut.isoformat(), fin.isoformat())):
                premieres.setdefault(x["jour"], x["poids_kg"])  # une pesée par jour : la première
            # relecture t_8494e6fb, I2 : le suivi commence au premier repas saisi ; une pesée plus ancienne (Apple Santé
            # en envoie d'avant Merlin) ne raccourcit pas l'amorce de 14 jours
            premier = cx.execute("SELECT MIN(jour) FROM journal WHERE user_id = ?", (user_id,)).fetchone()[0]
            changements = [j for j, _ in self._activites(cx, user_id) if j != DEBUT_DES_TEMPS]
            refus = {1: None, -1: None}
            for x in cx.execute("SELECT sens, decision, jour, annule_le FROM recalage WHERE user_id = ? AND decision IN "
                                "('refuse', 'annule') AND sens IN (1, -1)", (user_id,)):
                quand = x["annule_le"] if x["decision"] == "annule" else x["jour"]
                if quand and (refus[x["sens"]] is None or quand > refus[x["sens"]]):
                    refus[x["sens"]] = quand
            calc = self._jours_calcul(cx, user_id, profil, debut, fin, aujourdhui)
        n_max = calcul_mod.FENETRE_BILAN_MAX
        repas = [manges.get((debut + timedelta(days=t)).isoformat()) for t in range(n_max)]
        pesees = [((date.fromisoformat(j) - debut).days, kg) for j, kg in sorted(premieres.items())]
        # du premier jour suivi (premier repas saisi, I2) au dimanche de la veille, compris (Fable, `fenetre_max`)
        suivi = (lundi - date.fromisoformat(premier)).days if premier else 0
        bil = calcul_mod.bilan_observe(repas, pesees, mb, suivi)
        # bonus moyen sur les jours mêmes du bilan (Fable : « sur les b["fenetre"] jours du bilan »)
        f = bil.get("fenetre") or calcul_mod.FENETRE_BILAN
        jours_f = [(lundi - timedelta(days=k)).isoformat() for k in range(1, f + 1)]
        bonus_moyen = sum(calc[j]["bonus"]["bonus"] for j in jours_f if j in calc) / f
        depuis = lambda j: (lundi - date.fromisoformat(j)).days if j else None  # noqa: E731
        coef = COEFFICIENTS[activite]
        h = calcul_mod.proposition_hebdo(bil, mb, coef, bonus_moyen, depuis(max(changements) if changements else None),
                                         depuis(refus[1]), depuis(refus[-1]))
        motif = h["motif"]
        dispo = None
        if motif == "amorce":
            d = (date.fromisoformat(premier) if premier else lundi) + timedelta(
                days=calcul_mod.JOURS_AMORCE + calcul_mod.FENETRE_BILAN)
            d += timedelta(days=(7 - d.weekday()) % 7)
            dispo = d.strftime("%d/%m")
        texte = calcul_mod.texte_bilan(h, bil, calcul_mod.LIBELLES_ACTIVITE[activite], dispo)
        out = {"lundi": lundi.isoformat(), "bilan": {**bil, **{k: h[k] for k in ("ecart", "seuil", "depense_comptee")
                                                                if k in h}, "motif": motif, "texte": texte,
                                                    "bonus_moyen_kcal": bonus_moyen},
               "proposition": None}
        if motif != "proposition":
            return out
        vers = next(k for k, v in COEFFICIENTS.items() if v == h["coef_propose"])
        bases = self._bases_par_activite(profil, aujourdhui)
        if vers not in bases:
            return out
        p = {"lundi": lundi.isoformat(), "de": activite, "vers": vers, "sens": h["sens"], "bilan": out["bilan"],
             "depense_comptee": h["depense_comptee"], "ecart_kcal": h["ecart"], "seuil_kcal": h["seuil"],
             "libelle_de": calcul_mod.LIBELLES_ACTIVITE[activite], "libelle_vers": calcul_mod.LIBELLES_ACTIVITE[vers],
             "coefficient_de": coef, "coefficient_vers": h["coef_propose"],
             "objectif_de_kcal": bases[activite]["cible"], "objectif_vers_kcal": bases[vers]["cible"]}
        p["textes"] = self._textes_recalage(p)
        out["proposition"] = p
        return out

    @staticmethod
    def _textes_recalage(p: dict) -> dict:
        e, L = calcul_mod._entier_fr, calcul_mod.LIBELLES_V7
        b = p["bilan"]
        perte = b.get("perte_kg") or 0.0
        v = {"n": calcul_mod.semaines_du_bilan(b), "mange": e(b["mange_moyen"]),
             "perdu": "perdu" if perte >= 0 else "pris",
             "perte": calcul_mod._decimal_fr(abs(perte)), "observee": e(b["depense_observee"]),
             "comptee": e(p["depense_comptee"]), "libelle_de": p["libelle_de"], "libelle_vers": p["libelle_vers"],
             "objectif_de": e(p["objectif_de_kcal"]), "objectif_vers": e(p["objectif_vers_kcal"])}
        hausse = p["sens"] > 0
        return {"puce": L["puce_bilan"].format(**v), "titre": L["titre_hausse" if hausse else "titre_baisse"],
                "texte": L["texte_hausse" if hausse else "texte_baisse"].format(**v),
                "accepter": L["accepter"].format(**v), "refuser": L["refuser"].format(**v),
                "sans_reponse": L["sans_reponse"], "accepte": L["accepte"].format(**v),
                "refuse": L["refuse"].format(**v), "revenir": L["revenir"].format(**v), "annule": L["annule"].format(**v)}

    def decision_recalage(self, user_id: int, lundi: date) -> Optional[dict]:
        with self.reserve.connexion() as cx:
            r = cx.execute("SELECT lundi, de, vers, sens, decision, jour, le, annule_le FROM recalage WHERE user_id = ? "
                           "AND lundi = ?", (user_id, lundi.isoformat())).fetchone()
        return dict(r) if r else None

    def etat_recalage(self, user_id: int, aujourdhui: date, lundi: Optional[date] = None) -> dict:
        """Ce que l'appli montre (GET /api/recalage) : la proposition de la semaine en cours tant que rien n'est décidé,
        le bilan du lundi demandé (écran Semaine ; aucun pour une semaine à venir), la décision de cette semaine-là, le
        retour en arrière possible pendant 4 semaines et le bonus d'activité de la semaine."""
        courant = self.lundi_de(aujourdhui)
        lundi = lundi or courant
        profil = self.lire_profil(user_id)
        calc = self._recalage_calcule(user_id, lundi, aujourdhui, profil) if lundi <= courant else None
        decision = self.decision_recalage(user_id, lundi)
        proposition = calc["proposition"] if calc and lundi == courant and decision is None else None
        jours = self.objectifs_jours(user_id, lundi, lundi + timedelta(days=6), aujourdhui, profil) if profil else {}
        bonus = [o["bonus_kcal"] for o in jours.values() if o["bonus_kcal"]]
        kcal = sum(bonus)
        semaine = {"kcal": kcal, "jours": len(bonus), "texte": calcul_mod.LIBELLES_V7["semaine_bonus"].format(
            kcal=kcal, jours=len(bonus), s="s" if len(bonus) > 1 else "") if kcal else None}
        mb = ((profil or {}).get("calcul") or {}).get("mb")
        a_mb = isinstance(mb, (int, float)) and not isinstance(mb, bool)
        # « d'au moins {215} kcal, ou … en dessous d'au moins {177} kcal » de l'infobulle (révision de Fable du 04/12)
        hausse = round(calcul_mod.PART_SEUIL_HAUSSE * calcul_mod.PAS_COEF * mb) if a_mb else None
        baisse = round(calcul_mod.PART_SEUIL_BAISSE * calcul_mod.PAS_COEF * mb) if a_mb else None
        return {"lundi": lundi.isoformat(), "proposition": proposition, "bilan": calc["bilan"] if calc else None,
                "decision": decision, "annulable": self.recalage_annulable(user_id, aujourdhui, profil),
                "semaine_bonus": semaine, "seuil_hausse_kcal": hausse, "seuil_baisse_kcal": baisse}

    def proposition_recalage(self, user_id: int, aujourdhui: date) -> Optional[dict]:
        lundi = self.lundi_de(aujourdhui)
        if self.decision_recalage(user_id, lundi) is not None:
            return None
        calc = self._recalage_calcule(user_id, lundi, aujourdhui)
        return calc["proposition"] if calc else None

    def recalage_annulable(self, user_id: int, aujourdhui: date, profil: Optional[dict] = None) -> Optional[dict]:
        """Le dernier recalage accepté depuis moins de 4 semaines, si le coefficient est toujours celui-là : « Revenir à
        … » (réglages, écran Semaine)."""
        profil = profil if profil is not None else self.lire_profil(user_id)
        if not profil:
            return None
        with self.reserve.connexion() as cx:
            r = cx.execute("SELECT * FROM recalage WHERE user_id = ? AND decision = 'accepte' ORDER BY jour DESC, le DESC "
                           "LIMIT 1", (user_id,)).fetchone()
        if r is None or profil["reglage"].get("activite") != r["vers"] or r["de"] not in COEFFICIENTS:
            return None
        jusqu = date.fromisoformat(r["jour"]) + timedelta(days=calcul_mod.GEL_JOURS)
        if aujourdhui > jusqu:
            return None
        bases = self._bases_par_activite(profil, aujourdhui)
        libelle_de = calcul_mod.LIBELLES_ACTIVITE[r["de"]]
        return {"lundi": r["lundi"], "de": r["de"], "vers": r["vers"], "jusqu_au": jusqu.isoformat(),
                "libelle_de": libelle_de, "objectif_de_kcal": bases[r["de"]]["cible"] if r["de"] in bases else None,
                "texte": calcul_mod.LIBELLES_V7["revenir"].format(libelle_de=libelle_de)}

    def _profil_avec_activite(self, user_id: int, profil: dict, activite: str, aujourdhui: date) -> dict:
        r = calcul_mod.valider_reglage(dict(profil["reglage"], activite=activite))
        return self.ecrire_profil(user_id, r, calcul_mod.calculer(r, aujourdhui), jour=aujourdhui,
                                  garder_brouillon=True, origine="recalage", noter_pesee=False)

    def _mention_rattrapage(self, user_id: int, aujourdhui: date, avant: Optional[dict] = None) -> str:
        """Ce que le bandeau dit du plan en cours après un changement de niveau : « recalculé » s'il court encore ;
        « s'arrête » (relecture t_8494e6fb, m6) si le plan en cours ``avant`` le changement n'a plus de jour devant."""
        actifs = self.rattrapages_actifs(user_id, aujourdhui)
        if actifs:
            j = date.fromisoformat(actifs[0]["jour_exces"]).strftime("%d/%m")
            return calcul_mod.LIBELLES_V7["rattrapage_recalcule"].format(jour=j)
        if avant:
            j = date.fromisoformat(avant["jour_exces"]).strftime("%d/%m")
            return calcul_mod.LIBELLES_V7["rattrapage_arrete"].format(jour=j)
        return ""

    def _plans_gardes(self, user_id: int, aujourdhui: date) -> tuple[list[dict], Optional[dict]]:
        """Avant un changement de niveau (accepté, ou « Revenir à … ») : les plans acceptés tels qu'ils sont, actualisés
        sur le niveau d'avant (« Annuler » juste après les rend tels quels, relecture t_8494e6fb, m1 et m3), et le plan
        en cours (m6)."""
        _, rangs = self._rangs_rattrapage(user_id, aujourdhui)
        gardes = [{k: r[k] for k in ("jour_exces", "plan", "entrees", "note", "note_le")} for r in rangs
                  if r["decision"] == "accepte"]
        return gardes, self._actif(rangs, aujourdhui)

    @staticmethod
    def _rendre_plans(cx: sqlite3.Connection, user_id: int, gardes) -> None:
        """Les plans gardés par ``_plans_gardes`` reprennent leurs jours et leurs entrées : le niveau d'avant étant
        revenu, leurs entrées sont de nouveau celles du jour et ils ne se recalculent pas."""
        for g in gardes or []:
            cx.execute("UPDATE rattrapage SET plan = ?, entrees = ?, note = ?, note_le = ? WHERE user_id = ? AND "
                       "jour_exces = ? AND decision = 'accepte'",
                       (g["plan"], g["entrees"], g["note"], g["note_le"], user_id, g["jour_exces"]))

    def _entrees_recalage(self, user_id: int, lundi: date) -> dict:
        """Ce que la ligne d'un lundi garde : {bilan, rattrapage_avant (acceptation), rattrapage_avant_retour
        (« Revenir à … »)} ; une ligne écrite avant ces correctifs ne gardait que le bilan."""
        with self.reserve.connexion() as cx:
            r = cx.execute("SELECT entrees FROM recalage WHERE user_id = ? AND lundi = ?",
                           (user_id, lundi.isoformat())).fetchone()
        try:
            e = json.loads(r["entrees"]) if r and r["entrees"] else {}
        except (TypeError, ValueError):
            e = {}
        return e if isinstance(e, dict) and "bilan" in e else {"bilan": e}

    def decider_recalage(self, user_id: int, lundi: date, decision: str, aujourdhui: date) -> dict:
        """Accepter (le coefficient du profil passe au palier proposé, à partir d'aujourd'hui ; un plan de rattrapage en
        cours se recalcule) ou refuser (Merlin n'en reparle pas avant 4 semaines dans ce sens). La décision est gardée,
        la proposition ne revient pas. Lève EntreeInvalide, ou RecalageImpossible (rien de proposé cette semaine)."""
        if decision not in DECISIONS_RECALAGE:
            raise EntreeInvalide("decision : " + ", ".join(DECISIONS_RECALAGE))
        if lundi != self.lundi_de(aujourdhui):
            raise RecalageImpossible("pas de proposition pour cette semaine")
        p = self.proposition_recalage(user_id, aujourdhui)
        if p is None:
            raise RecalageImpossible("pas de proposition pour cette semaine")
        # m1 : le plan de rattrapage tel qu'il est avant le nouveau niveau, pour « Annuler »
        gardes, actif = self._plans_gardes(user_id, aujourdhui) if decision == "accepte" else ([], None)
        with self.reserve.connexion() as cx, cx:
            self._utilisateur(cx, user_id)
            n = cx.execute("INSERT OR IGNORE INTO recalage(user_id, lundi, de, vers, sens, decision, jour, le, entrees) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           (user_id, lundi.isoformat(), p["de"], p["vers"], p["sens"], decision, aujourdhui.isoformat(),
                            _maintenant(), json.dumps({"bilan": p["bilan"], "rattrapage_avant": gardes}))).rowcount
        if not n:
            raise RecalageImpossible("déjà décidé")
        profil = self.lire_profil(user_id)
        texte = p["textes"]["refuse"]
        if decision == "accepte" and profil:
            profil = self._profil_avec_activite(user_id, profil, p["vers"], aujourdhui)
            texte = p["textes"]["accepte"] + self._mention_rattrapage(user_id, aujourdhui, actif)
        return {"recalage": p, "decision": decision, "profil": profil, "texte": texte}

    def annuler_recalage(self, user_id: int, lundi: date, aujourdhui: date, *, defaire: bool = False) -> Optional[dict]:
        """``defaire`` (« Annuler » juste après la décision) : la décision s'efface, comme si rien n'avait été touché ;
        acceptée, le coefficient d'avant revient, et le plan de rattrapage en cours redevient tel qu'il était (relecture
        t_8494e6fb, m1). Sinon, « Revenir à … » (4 semaines après une acceptation) : le palier d'avant revient à partir
        d'aujourd'hui, les jours passés gardent le leur, et cela vaut un refus dans ce sens ; ``defaire`` le jour même
        le défait (m3 : « Annuler » du bandeau, comme partout) : niveau accepté, décision, gel et plan de rattrapage
        reviennent. None : rien à annuler."""
        d = self.decision_recalage(user_id, lundi)
        if d is None:
            return None
        profil = self.lire_profil(user_id)
        libelle_de = calcul_mod.LIBELLES_ACTIVITE.get(d["de"], d["de"])
        entrees = self._entrees_recalage(user_id, lundi)
        if defaire and d["decision"] == "annule":
            if d["annule_le"] != aujourdhui.isoformat():
                return None
            if profil and profil["reglage"].get("activite") == d["de"]:
                profil = self._profil_avec_activite(user_id, profil, d["vers"], aujourdhui)
            with self.reserve.connexion() as cx, cx:
                cx.execute("UPDATE recalage SET decision = 'accepte', annule_le = NULL WHERE user_id = ? AND lundi = ?",
                           (user_id, lundi.isoformat()))
                self._rendre_plans(cx, user_id, entrees.get("rattrapage_avant_retour"))
            texte = calcul_mod.LIBELLES_V7["revenir_annule"].format(
                libelle_vers=calcul_mod.LIBELLES_ACTIVITE.get(d["vers"], d["vers"]),
                objectif_vers=calcul_mod._entier_fr(profil["cible_kcal"]) if profil else "—")
            return {**d, "decision": "accepte", "annule_le": None, "profil": profil, "texte": texte}
        if defaire:
            if d["decision"] == "accepte" and profil and profil["reglage"].get("activite") == d["vers"]:
                profil = self._profil_avec_activite(user_id, profil, d["de"], aujourdhui)
            with self.reserve.connexion() as cx, cx:
                cx.execute("DELETE FROM recalage WHERE user_id = ? AND lundi = ?", (user_id, lundi.isoformat()))
                if d["decision"] == "accepte":
                    self._rendre_plans(cx, user_id, entrees.get("rattrapage_avant"))
            return {**d, "profil": profil, "texte": None}
        a = self.recalage_annulable(user_id, aujourdhui, profil)
        if d["decision"] != "accepte" or a is None or a["lundi"] != d["lundi"]:
            return None
        gardes, actif = self._plans_gardes(user_id, aujourdhui)  # m3 : pour « Annuler » ; m6 : le plan en cours
        profil = self._profil_avec_activite(user_id, profil, d["de"], aujourdhui)  # type: ignore[arg-type]
        with self.reserve.connexion() as cx, cx:
            cx.execute("UPDATE recalage SET decision = 'annule', annule_le = ?, entrees = ? WHERE user_id = ? AND "
                       "lundi = ?", (aujourdhui.isoformat(), json.dumps({**entrees, "rattrapage_avant_retour": gardes}),
                                     user_id, lundi.isoformat()))
        texte = calcul_mod.LIBELLES_V7["annule"].format(libelle_de=libelle_de,
                                                        objectif_de=calcul_mod._entier_fr(profil["cible_kcal"]))
        return {**d, "decision": "annule", "profil": profil,
                "texte": texte + self._mention_rattrapage(user_id, aujourdhui, actif)}

    def _plan_propose(self, user_id: int, jour_exces: date, aujourdhui: date, base: Optional[dict], rangs) -> Optional[dict]:
        """Proposition pour un jour J passé (J+1 à J+3) encore sans décision, au moins 300 kcal au-dessus de
        l'objectif de base, plus récent que le jour du plan en cours ; None sinon. ``type`` : « plan »,
        « pas_de_marge » (rien ne tient dans les bornes) ou « garde » (3e excès en 14 jours)."""
        if base is None or not 1 <= (aujourdhui - jour_exces).days <= VALIDITE_JOURS:
            return None
        j = jour_exces.isoformat()
        if any(r["jour_exces"] == j for r in rangs):
            return None
        actif = self._actif(rangs, aujourdhui)
        if actif is not None and j <= actif["jour_exces"]:
            return None
        n, fenetre = GARDE_CYCLE
        profil = self.lire_profil(user_id)
        with self.reserve.connexion() as cx:
            # lot web v7 (Fable, t_a6f5023b) : l'excès se mesure sur l'objectif de base du jour J + son bonus
            # d'activité ; une journée exceptionnelle ne propose rien ; la garde des 3 excès compte les mêmes excès
            jours = self._jours_calcul(cx, user_id, profil, jour_exces - timedelta(days=fenetre - 1), jour_exces,
                                       aujourdhui) if profil else {}
            aujourd = self._mange(cx, user_id, aujourdhui.isoformat())
        if j not in jours:
            return None
        cj = jours[j]
        consomme, objectif_j, bj = round(cj["mange"] or 0.0), round(cj["base"]), cj["bonus"]
        exces, proposer = calcul_mod.exces_du_jour(consomme, objectif_j, bj)
        if not proposer:
            return None
        exces_14 = sum(1 for c in jours.values()
                       if calcul_mod.exces_du_jour(round(c["mange"] or 0.0), round(c["base"]), c["bonus"])[1])
        deficit = base["depense"] - base["base"]
        prop = {"jour_exces": j, "consomme_kcal": consomme, "objectif_base": base["base"], "exces_kcal": exces,
                "kg": round(exces / KCAL_PAR_KG, 1), "jours_parcours": round(exces / deficit) if deficit > 0 else None,
                "remplace": actif["jour_exces"] if actif else None, "jours": [], "rattrape": 0, "abandonne": exces,
                "plancher": None, "debut": None, "fin": None, "motif": None, "bonus_kcal": bj["bonus"],
                "mention_bonus": calcul_mod.LIBELLES_V7["exces_bonus"] if bj["bonus"] else ""}
        if exces_14 >= n:
            return {**prop, "type": "garde", "motif": "garde"}
        debut = aujourdhui if aujourd <= base["base"] - SEUIL_EXCES else aujourdhui + timedelta(days=1)
        p = plan_rattrapage(consomme, objectif_j + bj["bonus"], [base["base"]], base["depense"], base["poids"])
        if not p["jours"]:
            return {**prop, "type": "pas_de_marge", "motif": p["motif"], "abandonne": p["abandonne"]}
        jours = [{"date": (debut + timedelta(days=x["jour"] - 1)).isoformat(), "jour": x["jour"],
                  "reduction": x["reduction"], "objectif": x["objectif"], "objectif_base": x["objectif_base"]}
                 for x in p["jours"]]
        return {**prop, "type": "plan", "jours": jours, "rattrape": p["rattrape"], "abandonne": p["abandonne"],
                "plancher": p["plancher"], "debut": debut.isoformat(), "fin": jours[-1]["date"],
                "entrees": {"consomme": consomme, **base, "bonus": bj["bonus"], "objectif_j": objectif_j}}

    def proposition_rattrapage(self, user_id: int, aujourdhui: date) -> Optional[dict]:
        """La carte du jour : le jour passé le plus récent (hier, puis J+2, J+3) au moins 300 kcal au-dessus de son
        objectif de base et encore sans décision ; proposée une fois. None sinon."""
        base, rangs = self._rangs_rattrapage(user_id, aujourdhui)
        for k in range(1, VALIDITE_JOURS + 1):
            p = self._plan_propose(user_id, aujourdhui - timedelta(days=k), aujourdhui, base, rangs)
            if p is not None:
                p.pop("entrees", None)
                return p
        return None

    def rattrapages_actifs(self, user_id: int, aujourdhui: Optional[date] = None) -> list[dict]:
        """Le plan en cours (un seul : liste vide ou d'un élément)."""
        aujourdhui = aujourdhui or self.aujourdhui()
        _, rangs = self._rangs_rattrapage(user_id, aujourdhui)
        a = self._actif(rangs, aujourdhui)
        return [a] if a else []

    def notes_rattrapage(self, user_id: int, aujourdhui: date) -> list[dict]:
        """Ce qui est arrivé aujourd'hui à un plan : « mis_a_jour » ou « retire » (jour J corrigé), « fin » (le plan
        s'est fini hier)."""
        auj = aujourdhui.isoformat()
        _, rangs = self._rangs_rattrapage(user_id, aujourdhui)
        out = []
        for r in rangs:
            if r["note_le"] == auj and r["note"] in ("mis_a_jour", "retire"):
                out.append({"type": r["note"], "jour_exces": r["jour_exces"]})
            plan = [j for j in self._plan_de(r) if j["reduction"] > 0]
            # fini de lui-même hier : accepté, ou clos après sa fin par l'acceptation d'un autre plan (I4) ; pas un
            # plan coupé en cours (annulé, remplacé), dont un jour au moins est à sa coupe ou après
            entier = r["decision"] == "accepte" or (
                r["decision"] == "annule" and r["coupe_au"] is not None and bool(plan)
                and len(plan) == len([j for j in self._plan_de({"plan": r["plan"], "coupe_au": None})
                                      if j["reduction"] > 0]))
            if (entier and plan and r["note"] != "retire"
                    and (date.fromisoformat(plan[-1]["date"]) + timedelta(days=1)).isoformat() == auj):
                out.append({"type": "fin", "jour_exces": r["jour_exces"]})
        return out

    def decider_rattrapage(self, user_id: int, jour_exces: date, decision: str, aujourdhui: date) -> dict:
        """Accepter (les objectifs des jours du plan sont ajustés ; un plan en cours est remplacé), refuser, ou « vu »
        (pas de marge, garde : « OK ») : la décision est gardée, la proposition ne revient pas. Lève
        RattrapageImpossible (pas de proposition pour ce jour, ou rien à accepter)."""
        if decision not in DECISIONS_RATTRAPAGE:
            raise EntreeInvalide("decision : " + ", ".join(DECISIONS_RATTRAPAGE))
        base, rangs = self._rangs_rattrapage(user_id, aujourdhui)
        p = self._plan_propose(user_id, jour_exces, aujourdhui, base, rangs)
        if p is None:
            raise RattrapageImpossible("pas de proposition pour ce jour")
        if decision == "accepte" and p["type"] != "plan":
            raise RattrapageImpossible("rien à rattraper : " + ("troisième excès en 14 jours" if p["type"] == "garde"
                                                               else "les objectifs sont déjà au plus bas raisonnable"))
        entrees = p.pop("entrees", None)
        auj = aujourdhui.isoformat()
        with self.reserve.connexion() as cx, cx:
            self._utilisateur(cx, user_id)
            clos = None
            if decision == "accepte":
                # un seul plan : l'ancien s'arrête aujourd'hui, son solde est abandonné ; ses jours passés restent.
                # Relecture t_c8ab9189, I4 : tout plan accepté plus ancien dont la fenêtre de recalcul est encore
                # ouverte est clos, même fini (sans jour à venir) : il ne se recalcule plus, ni ne se rallonge
                # par-dessus celui-ci. « Annuler » juste après (defaire) le rend tel qu'il était.
                ouverts = [r["jour_exces"] for r in cx.execute(
                    "SELECT jour_exces, debut FROM rattrapage WHERE user_id = ? AND decision = 'accepte' AND "
                    "jour_exces != ? ORDER BY le, jour_exces", (user_id, jour_exces.isoformat())).fetchall()
                    if r["debut"] is None or self._fenetre(r["debut"]) >= auj or r["jour_exces"] == p["remplace"]]
                for j in ouverts:
                    cx.execute("UPDATE rattrapage SET decision = 'annule', coupe_au = ? WHERE user_id = ? AND "
                               "jour_exces = ? AND decision = 'accepte'", (auj, user_id, j))
                clos = p["remplace"] or (ouverts[-1] if ouverts else None)
            plan = [{"date": x["date"], "reduction": x["reduction"], "objectif_base": x["objectif_base"]}
                    for x in p["jours"]] if decision == "accepte" else None
            cx.execute("INSERT OR IGNORE INTO rattrapage(user_id, jour_exces, decision, debut, le, plan, entrees, "
                       "remplace) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (user_id, jour_exces.isoformat(), decision, p["debut"] if decision == "accepte" else None,
                        _maintenant(), json.dumps(plan) if plan else None,
                        json.dumps(entrees) if decision == "accepte" and entrees else None, clos))
        return p

    def annuler_rattrapage(self, user_id: int, jour_exces: date, aujourdhui: Optional[date] = None, *,
                           defaire: bool = False) -> bool:
        """« Annuler le rattrapage » : aujourd'hui et les jours à venir reviennent à l'objectif de base, les jours
        passés gardent le leur ; la proposition ne revient pas. ``defaire`` (« Annuler » du bandeau, juste après la
        décision) : la décision s'efface, comme si rien n'avait été touché, et un plan qu'elle remplaçait revient."""
        aujourdhui = aujourdhui or self.aujourdhui()
        j = jour_exces.isoformat()
        with self.reserve.connexion() as cx, cx:
            if defaire:
                r = cx.execute("SELECT remplace FROM rattrapage WHERE user_id = ? AND jour_exces = ?",
                               (user_id, j)).fetchone()
                if r is None:
                    return False
                cx.execute("DELETE FROM rattrapage WHERE user_id = ? AND jour_exces = ?", (user_id, j))
                if r["remplace"]:
                    cx.execute("UPDATE rattrapage SET decision = 'accepte', coupe_au = NULL WHERE user_id = ? AND "
                               "jour_exces = ? AND decision = 'annule'", (user_id, r["remplace"]))
                return True
            return cx.execute("UPDATE rattrapage SET decision = 'annule', coupe_au = ?, le = ? WHERE user_id = ? AND "
                              "jour_exces = ? AND decision = 'accepte'",
                              (aujourdhui.isoformat(), _maintenant(), user_id, j)).rowcount == 1

    def jours_notes(self, user_id: int, jusqu_a: date, n: int = 40) -> list[str]:
        """Jours (AAAA-MM-JJ) avec au moins une ligne, sur les ``n`` jours finissant par ``jusqu_a``."""
        debut = jusqu_a - timedelta(days=n - 1)
        with self.reserve.connexion() as cx:
            return [r["jour"] for r in cx.execute(
                "SELECT DISTINCT jour FROM journal WHERE user_id = ? AND jour BETWEEN ? AND ? ORDER BY jour",
                (user_id, debut.isoformat(), jusqu_a.isoformat()))]

    def serie(self, user_id: int, jusqu_a: date) -> int:
        """Jours d'affilée suivis (au moins un aliment), en finissant par ``jusqu_a``."""
        return moments.serie(self.jours_notes(user_id, jusqu_a, max(moments.SERIES) + 1), jusqu_a)

    def bilan(self, user_id: int, lundi: date, aujourdhui: Optional[date] = None) -> Optional[dict]:
        """Bilan de la semaine qui finit la veille de ``lundi`` (carte du lundi) ; None si rien n'a été noté."""
        debut = lundi - timedelta(days=7)
        jours = self.semaine(user_id, lundi - timedelta(days=1), aujourdhui=aujourdhui)
        pesees = self.pesees(user_id, debut, lundi - timedelta(days=1))
        avant = self.pesees(user_id, None, debut - timedelta(days=1))
        profil = self.lire_profil(user_id)
        return moments.bilan_semaine(jours, profil["cible_proteines_g"] if profil else None, pesees,
                                     avant[-1]["poids_kg"] if avant else None)

    def journal_periode(self, user_id: int, du: Optional[date], au: Optional[date]) -> list[dict]:
        """Lignes de la période (bornes comprises, absentes = sans limite), par jour puis heure d'ajout."""
        sql, args = "SELECT * FROM journal WHERE user_id = ?", [user_id]
        if du:
            sql, args = sql + " AND jour >= ?", args + [du.isoformat()]
        if au:
            sql, args = sql + " AND jour <= ?", args + [au.isoformat()]
        with self.reserve.connexion() as cx:
            return [self._ligne(r) for r in cx.execute(sql + " ORDER BY jour, cree_le, id", args)]

    def semaine(self, user_id: int, fin: date, n: int = 7, aujourdhui: Optional[date] = None) -> list[dict]:
        debut = fin - timedelta(days=n - 1)
        with self.reserve.connexion() as cx:
            rows = cx.execute(
                """SELECT jour, SUM(energie_kcal_100g * quantite / 100.0) AS kcal,
                          SUM(proteines_g_100g * quantite / 100.0) AS prot, COUNT(*) AS n
                   FROM journal WHERE user_id = ? AND jour BETWEEN ? AND ? GROUP BY jour""",
                (user_id, debut.isoformat(), fin.isoformat())).fetchall()
        par_jour = {r["jour"]: r for r in rows}
        obj = self.objectifs_jours(user_id, debut, fin, aujourdhui)  # lot web v7 : le budget de chaque jour
        out = []
        for i in range(n):
            j = (debut + timedelta(days=i)).isoformat()
            r = par_jour.get(j)
            out.append({"date": j, "mange_kcal": (r["kcal"] or 0.0) if r else 0.0,
                        "proteines_g": (r["prot"] or 0.0) if r else 0.0, "lignes": r["n"] if r else 0,
                        "cible_kcal": obj[j]["cible_kcal"], "objectif_kcal": obj[j]["objectif_kcal"],
                        "bonus_kcal": obj[j]["bonus_kcal"]})
        return out

    def recents(self, user_id: int, n: int = 8, *, jusqu_a: Optional[date] = None) -> list[dict]:
        """Aliments notés en dernier ; un repas prévu pour un jour à venir n'en est pas (lot web v5)."""
        jusqu_a = jusqu_a or self.aujourdhui()
        with self.reserve.connexion() as cx:
            rows = cx.execute(
                """SELECT j.cle, j.nom, j.marque, j.source, j.unite, j.quantite, j.energie_kcal_100g
                   FROM journal j JOIN (SELECT cle, MAX(id) AS dernier FROM journal WHERE user_id = ? AND jour <= ?
                                        GROUP BY cle ORDER BY dernier DESC LIMIT ?) d ON j.id = d.dernier
                   ORDER BY j.id DESC""", (user_id, jusqu_a.isoformat(), n)).fetchall()
        return [dict(r) for r in rows]

    def derniere_quantite(self, user_id: int, cle: str) -> Optional[float]:
        """Quantité de la dernière ligne notée pour cet aliment, même s'il n'est plus dans les récents."""
        with self.reserve.connexion() as cx:
            r = cx.execute("SELECT quantite FROM journal WHERE user_id = ? AND cle = ? ORDER BY id DESC LIMIT 1",
                           (user_id, cle)).fetchone()
        return r[0] if r else None

    # --- repas à reprendre (lot web v4) : hier, récents, habituels, « Comme d'habitude ? », copies
    def _repas_autour(self, user_id: int, jour: date, aujourdhui: date) -> list[dict]:
        du = min(jour - timedelta(days=1), aujourdhui - timedelta(days=repas_mod.JOURS_RECENTS - 1))
        return repas_mod.grouper(self.journal_periode(user_id, du, max(jour, aujourdhui)))

    def suggestions_repas(self, user_id: int, jour: date, repas: str, aujourdhui: date) -> dict:
        if repas not in REPAS:
            raise EntreeInvalide("repas : " + ", ".join(REPAS))
        return repas_mod.suggestions(self._repas_autour(user_id, jour, aujourdhui), jour, repas, aujourdhui)

    def comme_habitude(self, user_id: int, jour: date, repas: str, aujourdhui: date) -> Optional[dict]:
        groupes = self._repas_autour(user_id, jour, aujourdhui)
        lignes = next((m["lignes"] for m in groupes if (m["jour"], m["repas"]) == (jour.isoformat(), repas)), [])
        return repas_mod.comme_habitude(groupes, lignes, aujourdhui, repas)

    def copier(self, user_id: int, lignes: list, vers: list, *, lot: Optional[str] = None,
               origine: str = "copie", aujourdhui: Optional[date] = None) -> tuple[list[dict], bool]:
        """Copie des lignes du journal vers d'autres repas (``vers`` : [(jour, repas)]). Chaque copie recopie les
        valeurs enregistrées de sa ligne source (nom, source, licence, version, valeurs pour 100 g), jamais celles du
        catalogue du jour, avec la quantité donnée pour cette ligne. ``lot`` : clé tirée par le téléphone ; un
        réessai du même lot rend les lignes déjà copiées, sans doublon. Une copie vers un jour à venir est un repas
        prévu (lot web v5). Rend (lignes, nouvelles)."""
        aujourdhui = aujourdhui or self.aujourdhui()
        if not isinstance(lignes, list) or not 1 <= len(lignes) <= COPIE_LIGNES_MAX:
            raise EntreeInvalide(f"lignes : de 1 à {COPIE_LIGNES_MAX}")
        if not isinstance(vers, list) or not 1 <= len(vers) <= COPIE_DESTINATIONS_MAX:
            raise EntreeInvalide(f"vers : de 1 à {COPIE_DESTINATIONS_MAX} repas")
        if lot is not None and not (isinstance(lot, str) and _LOT.match(lot)):
            raise EntreeInvalide("lot : 8 à 40 lettres, chiffres ou tirets")
        demandes = []
        for x in lignes:
            if not isinstance(x, dict) or isinstance(x.get("id"), bool) or not isinstance(x.get("id"), int):
                raise EntreeInvalide("lignes : {id, quantite} attendus")
            if not ID_MIN <= x["id"] <= ID_MAX:  # relecture v4, m3 : SQLite lèverait OverflowError
                raise EntreeInvalide("lignes : identifiant hors bornes")
            q = x.get("quantite")
            # la borne avant math.isfinite : un entier géant le ferait lever (relecture v4, m3)
            if isinstance(q, bool) or not isinstance(q, (int, float)) or not 0 < q <= QUANTITE_MAX or not math.isfinite(q):
                raise EntreeInvalide(f"quantité : nombre entre 0 et {QUANTITE_MAX:g}")
            demandes.append((x["id"], float(q)))
        destinations = []
        for d in vers:
            if not (isinstance(d, tuple) and len(d) == 2 and isinstance(d[0], date) and d[1] in REPAS):
                raise EntreeInvalide("vers : (jour, repas) ; repas : " + ", ".join(REPAS))
            if d not in destinations:
                destinations.append(d)
        with self.reserve.connexion() as cx:
            cx.execute("BEGIN IMMEDIATE")  # deux envois du même lot en même temps : un seul copie
            try:
                if lot is not None:
                    # clés des lignes d'un lot : « <lot>.<rang> » (le point n'entre jamais dans la clé d'un ajout
                    # simple) ; GLOB respecte la casse, et le lot n'a ni *, ni ?, ni crochet
                    deja = cx.execute("SELECT * FROM journal WHERE user_id = ? AND id_client GLOB ? ORDER BY id",
                                      (user_id, f"{lot}.*")).fetchall()
                    if deja:
                        cx.commit()
                        return [self._ligne(r) for r in deja], False
                sources = {}
                for lid, _ in demandes:
                    r = cx.execute("SELECT * FROM journal WHERE id = ? AND user_id = ?", (lid, user_id)).fetchone()
                    if r is None:
                        raise EntreeInvalide(f"ligne {lid} inconnue")
                    sources[lid] = r
                for jour, repas in destinations:
                    if any((sources[lid]["jour"], sources[lid]["repas"]) == (jour.isoformat(), repas) for lid, _ in demandes):
                        raise EntreeInvalide("un repas ne se copie pas sur lui-même")
                self._utilisateur(cx, user_id)
                cols = ["user_id", "jour", "repas", "cle", "nom", "marque", "source", "lot", "licence", "version_source",
                        "unite", "quantite", *_COLS_100, "origine", "cree_le", "id_client", "copie_de", "prevu"]
                ids, k, quand = [], 0, _maintenant()
                for jour, repas in destinations:
                    for lid, q in demandes:
                        s = sources[lid]
                        vals = [user_id, jour.isoformat(), repas, s["cle"], s["nom"], s["marque"], s["source"], s["lot"],
                                s["licence"], s["version_source"], s["unite"], q, *(s[c] for c in _COLS_100), origine,
                                quand, f"{lot}.{k}" if lot else None, lid, int(jour > aujourdhui)]
                        ids.append(cx.execute(f"INSERT INTO journal({', '.join(cols)}) "
                                              f"VALUES ({', '.join('?' * len(cols))})", vals).lastrowid)
                        k += 1
                cx.commit()
            except BaseException:
                cx.rollback()
                raise
            out = [self._ligne(cx.execute("SELECT * FROM journal WHERE id = ?", (i,)).fetchone()) for i in ids]
        return out, True

    def retirer_lignes(self, user_id: int, ids: list) -> int:
        """Retire des lignes de cet utilisateur (annulation d'une copie) ; rend le nombre retiré."""
        if not isinstance(ids, list) or len(ids) > RETRAIT_MAX or not all(
                isinstance(i, int) and not isinstance(i, bool) and ID_MIN <= i <= ID_MAX for i in ids):
            raise EntreeInvalide(f"ids : liste d'entiers ({RETRAIT_MAX} au plus, de −2^63 à 2^63 − 1)")
        with self.reserve.connexion() as cx, cx:
            return sum(cx.execute("DELETE FROM journal WHERE id = ? AND user_id = ?", (i, user_id)).rowcount for i in ids)

    def exporter(self, user_id: int) -> dict:
        return {"exporte_le": _maintenant(), "profil": self.lire_profil(user_id),
                "journal": self.journal_periode(user_id, None, None), "pesees": self.pesees(user_id, None, None)}

    # --- Apple Santé (lot web v4) : jeton du pont, jours reçus, poids reçu
    def creer_jeton_sante(self, user_id: int) -> str:
        """Nouveau jeton du pont Santé, rendu une seule fois ; la base n'en garde que l'empreinte SHA-256. Un jeton
        précédent de cet utilisateur cesse de marcher."""
        jeton = secrets.token_urlsafe(32)
        with self.reserve.connexion() as cx, cx:
            self._utilisateur(cx, user_id)
            cx.execute("""INSERT INTO sante_jeton(user_id, jeton_sha256, cree_le, dernier_usage) VALUES (?, ?, ?, NULL)
                          ON CONFLICT(user_id) DO UPDATE SET jeton_sha256 = excluded.jeton_sha256,
                            cree_le = excluded.cree_le, dernier_usage = NULL""",
                       (user_id, _empreinte(jeton), _maintenant()))
        return jeton

    def revoquer_jeton_sante(self, user_id: int) -> bool:
        with self.reserve.connexion() as cx, cx:
            return cx.execute("DELETE FROM sante_jeton WHERE user_id = ?", (user_id,)).rowcount == 1

    def uid_jeton_sante(self, jeton: Optional[str]) -> Optional[int]:
        if not jeton or not isinstance(jeton, str) or len(jeton) > 200:
            return None
        with self.reserve.connexion() as cx, cx:
            r = cx.execute("SELECT user_id FROM sante_jeton WHERE jeton_sha256 = ?", (_empreinte(jeton),)).fetchone()
            if r is None:
                return None
            cx.execute("UPDATE sante_jeton SET dernier_usage = ? WHERE user_id = ?", (_maintenant(), r["user_id"]))
        return r["user_id"]

    def etat_sante(self, user_id: int) -> dict:
        """Ce que l'écran « Apple Santé » montre : jeton (dates seulement), dernière réception, données reçues."""
        with self.reserve.connexion() as cx:
            j = cx.execute("SELECT cree_le, dernier_usage FROM sante_jeton WHERE user_id = ?", (user_id,)).fetchone()
            r = cx.execute("SELECT le, jours, pesees, periode, regroupement FROM sante_reception WHERE user_id = ?",
                           (user_id,)).fetchone()
        return {"jeton": dict(j) if j else None, "reception": dict(r) if r else None, "reliee": self.sante_reliee(user_id)}

    def sante_reliee(self, user_id: int) -> bool:
        """Des données de Santé sont déjà arrivées pour cet utilisateur (jours ou pesées)."""
        with self.reserve.connexion() as cx:
            return cx.execute("SELECT EXISTS (SELECT 1 FROM sante_jour WHERE user_id = ?) OR EXISTS "
                              "(SELECT 1 FROM pesee WHERE user_id = ? AND origine = 'sante')",
                              (user_id, user_id)).fetchone()[0] == 1

    def sante_jour(self, user_id: int, jour: date) -> Optional[dict]:
        with self.reserve.connexion() as cx:
            r = cx.execute("SELECT energie_active_kcal, energie_repos_kcal, pas, maj FROM sante_jour WHERE user_id = ? "
                           "AND jour = ?", (user_id, jour.isoformat())).fetchone()
        return dict(r) if r else None

    def ecrire_sante(self, user_id: int, jours: dict, *, periode: Optional[str] = None,
                     regroupement: Optional[str] = None) -> dict:
        """Jours reçus de Santé ({date: {champ: valeur}}). Un champ reçu remplace celui du même jour reçu avant (un
        envoi porte le total du jour jusqu'à l'heure de l'envoi) ; un champ absent garde sa valeur. Le poids devient
        la pesée du jour, origine « sante », sauf si une pesée a été notée à la main ce jour-là (elle prime) ; une
        seule pesée de Santé par jour, mise à jour. Rend {jours, pesees} (jours écrits, pesées créées ou changées)."""
        n_jours = n_pesees = 0
        maintenant = _maintenant()
        with self.reserve.connexion() as cx, cx:
            self._utilisateur(cx, user_id)
            for j in sorted(jours):
                vals = jours[j]
                champs = {c: vals[c] for c in CHAMPS_SANTE if vals.get(c) is not None}
                if champs:
                    cx.execute(f"""INSERT INTO sante_jour(user_id, jour, {', '.join(champs)}, maj)
                                   VALUES (?, ?, {', '.join('?' * len(champs))}, ?)
                                   ON CONFLICT(user_id, jour) DO UPDATE SET
                                   {', '.join(f'{c} = excluded.{c}' for c in champs)}, maj = excluded.maj""",
                               (user_id, j.isoformat(), *champs.values(), maintenant))
                    n_jours += 1
                poids = vals.get("poids_kg")
                if poids is None:
                    continue
                if not champs:
                    n_jours += 1
                pesees = cx.execute("SELECT id, poids_kg, origine FROM pesee WHERE user_id = ? AND jour = ?",
                                    (user_id, j.isoformat())).fetchall()
                if any(p["origine"] != "sante" for p in pesees):
                    continue  # saisie manuelle ce jour-là : elle prime
                if pesees:
                    if not math.isclose(pesees[-1]["poids_kg"], poids, abs_tol=1e-9):
                        cx.execute("UPDATE pesee SET poids_kg = ?, cree_le = ? WHERE id = ?",
                                   (float(poids), maintenant, pesees[-1]["id"]))
                        n_pesees += 1
                    for p in pesees[:-1]:
                        cx.execute("DELETE FROM pesee WHERE id = ? AND origine = 'sante'", (p["id"],))
                else:
                    cx.execute("INSERT INTO pesee(user_id, jour, poids_kg, cree_le, origine) VALUES (?, ?, ?, ?, 'sante')",
                               (user_id, j.isoformat(), float(poids), maintenant))
                    n_pesees += 1
            cx.execute("""INSERT INTO sante_reception(user_id, le, jours, pesees, periode, regroupement)
                          VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET le = excluded.le,
                          jours = excluded.jours, pesees = excluded.pesees, periode = excluded.periode,
                          regroupement = excluded.regroupement""",
                       (user_id, maintenant, n_jours, n_pesees, (periode or None) and periode[:40],
                        (regroupement or None) and regroupement[:40]))
        return {"jours": n_jours, "pesees": n_pesees}

    # --- comptes Google et sessions
    def utilisateur(self, user_id: int) -> Optional[dict]:
        with self.reserve.connexion() as cx:
            r = cx.execute("SELECT id, nom, email FROM utilisateur WHERE id = ?", (user_id,)).fetchone()
        return dict(r) if r else None

    def utilisateur_google(self, sub: str, email: Optional[str], nom: Optional[str], *, proprietaire: str) -> int:
        """Utilisateur du compte Google `sub`. Seule l'adresse du propriétaire reprend l'utilisateur 1
        (données saisies sans compte), et seulement s'il n'est pas déjà rattaché ; tout autre compte naît
        vide (relecture v2, N2 : avant, le premier compte venu prenait les données)."""
        moi = (proprietaire or "").strip().lower()
        with self.reserve.connexion() as cx:
            cx.execute("BEGIN IMMEDIATE")  # deux connexions simultanées : une seule reprend l'utilisateur 1
            try:
                r = cx.execute("SELECT id FROM utilisateur WHERE google_sub = ?", (sub,)).fetchone()
                u1 = cx.execute("SELECT google_sub FROM utilisateur WHERE id = ?", (UTILISATEUR_DEFAUT,)).fetchone()
                if r:
                    uid = r["id"]
                    cx.execute("UPDATE utilisateur SET email = ? WHERE id = ?", (email, uid))
                elif moi and email == moi and (u1 is None or u1["google_sub"] is None):
                    self._utilisateur(cx, UTILISATEUR_DEFAUT)
                    cx.execute("UPDATE utilisateur SET google_sub = ?, email = ? WHERE id = ?",
                               (sub, email, UTILISATEUR_DEFAUT))
                    uid = UTILISATEUR_DEFAUT
                else:
                    uid = cx.execute("INSERT INTO utilisateur(nom, cree_le, google_sub, email) VALUES (?, ?, ?, ?)",
                                     ((nom or email or "compte Google")[:120], _maintenant(), sub, email)).lastrowid
                cx.commit()
            except BaseException:
                cx.rollback()
                raise
        return int(uid)  # type: ignore[arg-type]

    def creer_session(self, user_id: int, *, duree: timedelta = DUREE_SESSION) -> str:
        """Rend un jeton de session ; la base n'en garde que l'empreinte SHA-256."""
        jeton = secrets.token_urlsafe(32)
        maintenant = datetime.now(timezone.utc)
        with self.reserve.connexion() as cx, cx:
            cx.execute("DELETE FROM session WHERE expire_le <= ?", (maintenant.isoformat(timespec="seconds"),))
            cx.execute("INSERT INTO session(jeton_sha256, user_id, cree_le, expire_le) VALUES (?, ?, ?, ?)",
                       (_empreinte(jeton), user_id, maintenant.isoformat(timespec="seconds"),
                        (maintenant + duree).isoformat(timespec="seconds")))
        return jeton

    def utilisateur_de_session(self, jeton: Optional[str]) -> Optional[int]:
        if not jeton or len(jeton) > 200:
            return None
        with self.reserve.connexion() as cx:
            r = cx.execute("SELECT user_id FROM session WHERE jeton_sha256 = ? AND expire_le > ?",
                           (_empreinte(jeton), _maintenant())).fetchone()
        return r["user_id"] if r else None

    def fermer_session(self, jeton: Optional[str]) -> None:
        if not jeton:
            return
        with self.reserve.connexion() as cx, cx:
            cx.execute("DELETE FROM session WHERE jeton_sha256 = ?", (_empreinte(jeton),))
