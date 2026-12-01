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
pour « Annuler ») et décisions de rattrapage d'un excès (`rattrapage` : jour en excès, décision, premier jour du plan ;
le plan lui-même se recalcule à chaque lecture, d'après ce qui est noté ce jour-là).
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

from .calcul import (RATTRAPAGE_JOUR_MAX_KCAL, Reglage, deficit_semaine_max, macros_du_profil, plan_rattrapage,
                     valider_macros)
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
  PRIMARY KEY (user_id, jour_exces)
);
"""
# colonnes ajoutées après le lot web : la base de Meddy existe déjà, on la complète
_COLONNES_AJOUTEES = {"utilisateur": (("google_sub", "TEXT"), ("email", "TEXT")),
                      "journal": (("id_client", "TEXT"), ("copie_de", "INTEGER"),
                                  # lot web v5 : repas prévu (jour à venir, ou jour venu et pas encore confirmé)
                                  ("prevu", "INTEGER NOT NULL DEFAULT 0")),
                      "pesee": (("origine", "TEXT NOT NULL DEFAULT 'manuel'"),),
                      # lot web v5 : cibles de lipides et de glucides réglées (JSON ; absent = calcul de Merlin)
                      "profil": (("macros", "TEXT"),)}
_INDEX_AJOUTES = ("CREATE UNIQUE INDEX IF NOT EXISTS utilisateur_google ON utilisateur(google_sub) "
                  "WHERE google_sub IS NOT NULL",
                  # clé d'idempotence d'un ajout : un réessai après une réponse perdue ne double pas la ligne
                  "CREATE UNIQUE INDEX IF NOT EXISTS journal_id_client ON journal(user_id, id_client) "
                  "WHERE id_client IS NOT NULL")
VERSION_SCHEMA = 7
CORBEILLE_DELAI = timedelta(minutes=10)  # « Supprimé · Annuler » : la ligne revient telle quelle dans ce délai
LOT_MAX = 20                             # aliments d'un plat enregistré d'un coup (scan photo)
ORIGINES_LOT = ("photo", "web")
RATTRAPAGE_JOURS_PASSES = 2              # hier et avant-hier : un excès plus ancien n'est plus proposé
DECISIONS_RATTRAPAGE = ("accepte", "refuse", "vu")


class EntreeInvalide(ValueError):
    """Ajout refusé ; le message dit pourquoi."""


class CleDejaPrise(ValueError):
    """Clé d'ajout (`id_client`) déjà utilisée pour un autre aliment : rien n'est écrasé."""


class RattrapageImpossible(ValueError):
    """Rattrapage refusé : pas de proposition pour ce jour, ou rien à rattraper dans les bornes."""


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
                      garder_brouillon: bool = False) -> dict:
        """Écrit le réglage et sa cible ; un poids différent de la dernière pesée devient une pesée
        du jour, notée à la main (une pesée reçue de Santé ce jour-là part : la saisie manuelle prime, relecture v4,
        m5) ; le brouillon du réglage, devenu inutile, est effacé, sauf quand c'est une pesée qui
        met le profil à jour (`garder_brouillon`) : un réglage refait et en cours reste (relecture v2, m7)."""
        jour = jour or date.today()
        with self.reserve.connexion() as cx, cx:
            self._utilisateur(cx, user_id)
            cx.execute(
                """INSERT INTO profil(user_id, reglage, calcul, cible_kcal, cible_proteines_g, maj)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET reglage = excluded.reglage, calcul = excluded.calcul,
                     cible_kcal = excluded.cible_kcal, cible_proteines_g = excluded.cible_proteines_g,
                     maj = excluded.maj""",
                (user_id, json.dumps(reglage.vers_dict()), json.dumps(calcul), calcul["cible_kcal"],
                 calcul["proteines_g"], _maintenant()))
            derniere = self._derniere_pesee(cx, user_id)
            if derniere is None or not math.isclose(derniere["poids_kg"], reglage.poids_kg, abs_tol=1e-9):
                # poids saisi au réglage : une pesée manuelle ; celle reçue de Santé le même jour part, comme pour
                # une pesée notée à la main (relecture v4, m5 : une seule pesée ce jour-là)
                cx.execute("DELETE FROM pesee WHERE user_id = ? AND jour = ? AND origine = 'sante'",
                           (user_id, jour.isoformat()))
                cx.execute("INSERT INTO pesee(user_id, jour, poids_kg, cree_le) VALUES (?, ?, ?, ?)",
                           (user_id, jour.isoformat(), reglage.poids_kg, _maintenant()))
            if not garder_brouillon:
                cx.execute("DELETE FROM brouillon WHERE user_id = ?", (user_id,))
        return self.lire_profil(user_id)  # type: ignore[return-value]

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
        with self.reserve.connexion() as cx:
            lignes = [self._ligne(r) for r in cx.execute(
                "SELECT * FROM journal WHERE user_id = ? AND jour = ? ORDER BY id", (user_id, jour.isoformat()))]
        profil = self.lire_profil(user_id)
        cible_base = profil["cible_kcal"] if profil else None
        # lot web v6 : objectif ajusté par un rattrapage accepté (« objectif ajusté −150 »)
        adj = self.ajustements_jours(user_id, profil).get(jour.isoformat()) if profil else None
        retrait = adj["kcal"] if adj else 0.0
        cible = None if cible_base is None else cible_base - retrait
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
            "cible_kcal": cible,
            "cible_base_kcal": cible_base,
            "ajustement_kcal": -retrait if retrait else 0.0,
            "rattrapages": adj["rattrapages"] if adj else [],
            "mange_kcal": mange,
            "reste_kcal": None if cible is None else cible - mange,
            "proteines_g": _somme(x["proteines_g"] for x in lignes),
            "cible_proteines_g": cible_p,
            "repas": repas,
        }
        # état du jour (lot web v3) : anneau, badge des protéines et bandeau de l'appli en dépendent
        j.update(moments.resume_jour(j))
        # hub du jour (lot web v4) : lipides et glucides consommés et visés, données d'Apple Santé, poids du jour
        cibles = macros_du_profil(profil)  # lot web v5 : préférences de Moi → Objectif comprises
        j.update({"lipides_g": _somme(x["lipides_g"] for x in lignes), "glucides_g": _somme(x["glucides_g"] for x in lignes),
                  "cible_lipides_g": cibles["lipides_g"], "cible_glucides_g": cibles["glucides_g"]})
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
                 jour: Optional[date] = None) -> Optional[tuple[dict, dict]]:
        """Fiche d'un aliment (lot web v6) : quantité, repas et jour d'une ligne. Corriger, c'est répondre (lot web
        v5) : une ligne d'aujourd'hui ou d'avant est notée, une ligne à venir est prévue. Rend (ligne, avant), ou None
        si la ligne n'est pas à cet utilisateur ; ``avant`` sert à « Annuler »."""
        if quantite is None and repas is None and jour is None:
            raise EntreeInvalide("rien à modifier : quantite, repas ou jour")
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
            prevu = r["prevu"] if j > aujourdhui.isoformat() and jour is None else int(j > aujourdhui.isoformat())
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

    # --- rattraper un excès (lot web v6) : décision gardée, plan recalculé à chaque lecture (calcul.plan_rattrapage)
    @staticmethod
    def _base_rattrapage(profil: Optional[dict]) -> Optional[dict]:
        """Ce que le plan doit savoir du réglage : cible, métabolisme de base, poids, déficit du jour."""
        if not profil:
            return None
        c, r = profil.get("calcul") or {}, profil.get("reglage") or {}
        mb, dej, poids = c.get("mb"), c.get("dej"), r.get("poids_kg")
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (mb, dej, poids)):
            return None
        cible = profil["cible_kcal"]
        return {"cible_kcal": cible, "mb_kcal": float(mb), "poids_kg": float(poids),
                "deficit_jour_kcal": max(0.0, float(dej) - cible)}

    @staticmethod
    def _mange(cx: sqlite3.Connection, user_id: int, jour: str) -> float:
        """Mangé d'un jour, comme le jour l'affiche (toutes ses lignes)."""
        r = cx.execute("SELECT SUM(energie_kcal_100g * quantite / 100.0) FROM journal WHERE user_id = ? AND jour = ?",
                       (user_id, jour)).fetchone()
        return r[0] or 0.0

    def _plans_acceptes(self, user_id: int, base: Optional[dict]) -> list[dict]:
        """Plans des rattrapages acceptés, dans l'ordre des décisions, recalculés d'après ce qui est noté au jour en
        excès (le plan suit le jour : un excès corrigé change le plan, un excès qui n'en est plus n'en a plus)."""
        if base is None:
            return []
        with self.reserve.connexion() as cx:
            rangs = [(r["jour_exces"], r["debut"], self._mange(cx, user_id, r["jour_exces"])) for r in cx.execute(
                "SELECT jour_exces, debut FROM rattrapage WHERE user_id = ? AND decision = 'accepte' "
                "ORDER BY le, jour_exces", (user_id,))]
        plans, autres = [], []
        for jour_exces, debut, mange in rangs:
            exces = mange - base["cible_kcal"] if moments.etat_jour(base["cible_kcal"], mange) == "depasse" else 0.0
            try:
                d = date.fromisoformat(debut)
            except (TypeError, ValueError):
                continue
            p = plan_rattrapage(exces, d, **base, autres=autres)
            autres += [(date.fromisoformat(j["date"]), j["kcal"]) for j in p["jours"]]
            plans.append({"jour_exces": jour_exces, "debut": debut, "mange_kcal": mange, **p})
        return plans

    def ajustements_jours(self, user_id: int, profil: Optional[dict] = None) -> dict[str, dict]:
        """Objectifs ajustés : {jour: {kcal retirées, rattrapages}} pour chaque jour d'un plan accepté."""
        out: dict[str, dict] = {}
        for p in self._plans_acceptes(user_id, self._base_rattrapage(profil or self.lire_profil(user_id))):
            for j in p["jours"]:
                x = out.setdefault(j["date"], {"kcal": 0.0, "rattrapages": []})
                x["kcal"] += j["kcal"]
                x["rattrapages"].append({"jour_exces": p["jour_exces"], "kcal": j["kcal"]})
        return out

    def _plan_propose(self, user_id: int, jour_exces: date, aujourdhui: date, profil: Optional[dict] = None,
                      decides: Optional[set] = None) -> Optional[dict]:
        """Plan pour un jour passé en excès (hier ou avant-hier) encore sans décision ; None sinon."""
        if not 1 <= (aujourdhui - jour_exces).days <= RATTRAPAGE_JOURS_PASSES:
            return None
        profil = profil or self.lire_profil(user_id)
        base = self._base_rattrapage(profil)
        if base is None:
            return None
        with self.reserve.connexion() as cx:
            if decides is None:
                decides = {r[0] for r in cx.execute("SELECT jour_exces FROM rattrapage WHERE user_id = ?", (user_id,))}
            mange = self._mange(cx, user_id, jour_exces.isoformat())
        if jour_exces.isoformat() in decides or moments.etat_jour(base["cible_kcal"], mange) != "depasse":
            return None
        autres = [(date.fromisoformat(j["date"]), j["kcal"]) for p in self._plans_acceptes(user_id, base)
                  for j in p["jours"]]
        debut = max(jour_exces + timedelta(days=1), aujourdhui)
        p = plan_rattrapage(mange - base["cible_kcal"], debut, **base, autres=autres)
        return {"jour_exces": jour_exces.isoformat(), "mange_kcal": mange, "cible_kcal": base["cible_kcal"],
                "debut": debut.isoformat(), **p, "mb_kcal": base["mb_kcal"],
                "jour_max_kcal": RATTRAPAGE_JOUR_MAX_KCAL, "semaine_max_kcal": deficit_semaine_max(base["poids_kg"])}

    def proposition_rattrapage(self, user_id: int, aujourdhui: date) -> Optional[dict]:
        """« Rattraper sur les prochains jours ? » : le jour passé le plus récent (hier, puis avant-hier) au-delà de
        son objectif (+ 5 %, comme l'anneau) et encore sans décision ; proposé une fois. None sinon."""
        profil = self.lire_profil(user_id)
        with self.reserve.connexion() as cx:
            decides = {r[0] for r in cx.execute("SELECT jour_exces FROM rattrapage WHERE user_id = ?", (user_id,))}
        for k in range(1, RATTRAPAGE_JOURS_PASSES + 1):
            p = self._plan_propose(user_id, aujourdhui - timedelta(days=k), aujourdhui, profil, decides)
            if p is not None:
                return p
        return None

    def rattrapages_actifs(self, user_id: int) -> list[dict]:
        return self._plans_acceptes(user_id, self._base_rattrapage(self.lire_profil(user_id)))

    def decider_rattrapage(self, user_id: int, jour_exces: date, decision: str, aujourdhui: date) -> dict:
        """Accepter (les objectifs des jours du plan sont ajustés), refuser, ou « vu » (rien n'était possible) : la
        décision est gardée, la proposition ne revient pas. Lève RattrapageImpossible (pas de proposition pour ce jour,
        ou rien à rattraper dans les bornes)."""
        if decision not in DECISIONS_RATTRAPAGE:
            raise EntreeInvalide("decision : " + ", ".join(DECISIONS_RATTRAPAGE))
        p = self._plan_propose(user_id, jour_exces, aujourdhui)
        if p is None:
            raise RattrapageImpossible("pas de proposition pour ce jour")
        if decision == "accepte" and not p["jours"]:
            raise RattrapageImpossible("rien à rattraper dans les bornes (métabolisme de base, 300 kcal par jour, "
                                       "1 % du poids par semaine)")
        with self.reserve.connexion() as cx, cx:
            self._utilisateur(cx, user_id)
            cx.execute("INSERT OR IGNORE INTO rattrapage(user_id, jour_exces, decision, debut, le) VALUES (?, ?, ?, ?, ?)",
                       (user_id, jour_exces.isoformat(), decision, p["debut"] if decision == "accepte" else None,
                        _maintenant()))
        return p

    def annuler_rattrapage(self, user_id: int, jour_exces: date, *, defaire: bool = False) -> bool:
        """« Annuler » un rattrapage accepté : les objectifs reviennent, la proposition ne revient pas. ``defaire``
        (« Annuler » du bandeau, juste après la décision) : la décision s'efface, comme si rien n'avait été touché."""
        with self.reserve.connexion() as cx, cx:
            if defaire:
                return cx.execute("DELETE FROM rattrapage WHERE user_id = ? AND jour_exces = ?",
                                  (user_id, jour_exces.isoformat())).rowcount == 1
            return cx.execute("UPDATE rattrapage SET decision = 'annule', le = ? WHERE user_id = ? AND jour_exces = ? "
                              "AND decision = 'accepte'", (_maintenant(), user_id, jour_exces.isoformat())).rowcount == 1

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

    def bilan(self, user_id: int, lundi: date) -> Optional[dict]:
        """Bilan de la semaine qui finit la veille de ``lundi`` (carte du lundi) ; None si rien n'a été noté."""
        debut = lundi - timedelta(days=7)
        jours = self.semaine(user_id, lundi - timedelta(days=1))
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

    def semaine(self, user_id: int, fin: date, n: int = 7) -> list[dict]:
        debut = fin - timedelta(days=n - 1)
        with self.reserve.connexion() as cx:
            rows = cx.execute(
                """SELECT jour, SUM(energie_kcal_100g * quantite / 100.0) AS kcal,
                          SUM(proteines_g_100g * quantite / 100.0) AS prot, COUNT(*) AS n
                   FROM journal WHERE user_id = ? AND jour BETWEEN ? AND ? GROUP BY jour""",
                (user_id, debut.isoformat(), fin.isoformat())).fetchall()
        par_jour = {r["jour"]: r for r in rows}
        profil = self.lire_profil(user_id)
        cible = profil["cible_kcal"] if profil else None
        adj = self.ajustements_jours(user_id, profil) if profil else {}
        out = []
        for i in range(n):
            j = (debut + timedelta(days=i)).isoformat()
            r = par_jour.get(j)
            out.append({"date": j, "mange_kcal": (r["kcal"] or 0.0) if r else 0.0,
                        "proteines_g": (r["prot"] or 0.0) if r else 0.0, "lignes": r["n"] if r else 0,
                        "cible_kcal": None if cible is None else cible - adj.get(j, {}).get("kcal", 0.0)})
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
