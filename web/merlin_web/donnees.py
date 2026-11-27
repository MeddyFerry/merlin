"""Données de l'utilisateur : base SQLite séparée du catalogue (mode WAL, délai d'attente).

Chaque table porte `user_id`. Sans compte, un seul utilisateur (`user_id` 1) ; avec Google,
un utilisateur par compte (`google_sub`) ; seule l'adresse du propriétaire reprend l'utilisateur 1.
Une ligne de journal copie les valeurs de l'aliment au moment de l'ajout (nom, source,
licence, version, valeurs pour 100 g) : un rechargement du catalogue ne réécrit pas le passé.
Chaque pesée est gardée avec sa date et son heure ; le réglage en cours (brouillon) vit
côté serveur, pas seulement dans la page.

Versions du schéma (PRAGMA user_version) : 3 = lot web v2 (pesées, brouillon, comptes, clé d'ajout) ;
4 = la pesée du poids déjà au profil est créée pour une base d'avant les pesées (relecture v2, m6).
Une base d'une version plus récente que ce code est refusée, jamais « remise » à la sienne (m12).
"""
from __future__ import annotations

import hashlib
import json
import math
import secrets
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from merlin_catalogue.modele import NUTRIMENTS_PRINCIPAUX

from . import moments

from .calcul import Reglage
from .reserve import Reserve

REPAS = ("matin", "midi", "soir", "collation")
QUANTITE_MAX = 5000.0
DELAI_S = 30.0
UTILISATEUR_DEFAUT = 1
DUREE_SESSION = timedelta(days=90)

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
"""
# colonnes ajoutées après le lot web : la base de Meddy existe déjà, on la complète
_COLONNES_AJOUTEES = {"utilisateur": (("google_sub", "TEXT"), ("email", "TEXT")),
                      "journal": (("id_client", "TEXT"),)}
_INDEX_AJOUTES = ("CREATE UNIQUE INDEX IF NOT EXISTS utilisateur_google ON utilisateur(google_sub) "
                  "WHERE google_sub IS NOT NULL",
                  # clé d'idempotence d'un ajout : un réessai après une réponse perdue ne double pas la ligne
                  "CREATE UNIQUE INDEX IF NOT EXISTS journal_id_client ON journal(user_id, id_client) "
                  "WHERE id_client IS NOT NULL")
VERSION_SCHEMA = 4


class EntreeInvalide(ValueError):
    """Ajout refusé ; le message dit pourquoi."""


class CleDejaPrise(ValueError):
    """Clé d'ajout (`id_client`) déjà utilisée pour un autre aliment : rien n'est écrasé."""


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

    @staticmethod
    def _utilisateur(cx: sqlite3.Connection, user_id: int) -> None:
        cx.execute("INSERT OR IGNORE INTO utilisateur(id, nom, cree_le) VALUES (?, ?, ?)",
                   (user_id, f"utilisateur {user_id}", _maintenant()))

    # --- profil et cible
    def ecrire_profil(self, user_id: int, reglage: Reglage, calcul: dict, *, jour: Optional[date] = None,
                      garder_brouillon: bool = False) -> dict:
        """Écrit le réglage et sa cible ; un poids différent de la dernière pesée devient une pesée
        du jour ; le brouillon du réglage, devenu inutile, est effacé, sauf quand c'est une pesée qui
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
        return {"reglage": json.loads(r["reglage"]), "calcul": json.loads(r["calcul"]),
                "cible_kcal": r["cible_kcal"], "cible_proteines_g": r["cible_proteines_g"], "maj": r["maj"]}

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
        """Note une pesée. Le même poids qu'à la dernière pesée du même jour (Entrée puis sortie du champ,
        réessai) rend cette pesée-là, sans doublon. ``avec_statut`` : rend (pesée, nouvelle)."""
        with self.reserve.connexion() as cx:
            with cx:
                self._utilisateur(cx, user_id)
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
        sql, args = "SELECT id, jour, poids_kg, cree_le FROM pesee WHERE user_id = ?", [user_id]
        if du:
            sql, args = sql + " AND jour >= ?", args + [du.isoformat()]
        if au:
            sql, args = sql + " AND jour <= ?", args + [au.isoformat()]
        with self.reserve.connexion() as cx:
            return [dict(r) for r in cx.execute(sql + " ORDER BY jour, cree_le, id", args)]

    # --- journal
    def ajouter(self, user_id: int, aliment: dict, quantite, repas: str, jour: date,
                origine: str = "web", *, cree_le: Optional[str] = None, id_client: Optional[str] = None,
                avec_statut: bool = False):
        """Ajoute une ligne. ``id_client`` (clé tirée par le téléphone pour cet ajout) : un second envoi de
        la même clé rend la ligne déjà notée, mise à jour si la quantité, le repas ou le jour ont changé
        entre-temps (réponse perdue puis correction : relecture v2, m3) ; la même clé pour un autre aliment
        lève CleDejaPrise. ``avec_statut`` : rend (ligne, nouvelle)."""
        if not aliment or not aliment.get("cle"):
            raise EntreeInvalide("aliment inconnu")
        if isinstance(quantite, bool) or not isinstance(quantite, (int, float)) or not math.isfinite(quantite):
            raise EntreeInvalide("quantité : nombre attendu")
        if not 0 < quantite <= QUANTITE_MAX:
            raise EntreeInvalide(f"quantité : entre 0 et {QUANTITE_MAX:g}")
        if repas not in REPAS:
            raise EntreeInvalide("repas : " + ", ".join(REPAS))
        if aliment.get("energie_kcal") is None:
            raise EntreeInvalide("aliment sans valeur énergétique")
        if id_client is not None:
            r = self._reprendre(user_id, id_client, aliment["cle"], float(quantite), repas, jour)
            if r is not None:
                return (self._ligne(r), False) if avec_statut else self._ligne(r)
        cols = ["user_id", "jour", "repas", "cle", "nom", "marque", "source", "lot", "licence", "version_source",
                "unite", "quantite", *_COLS_100, "origine", "cree_le", "id_client"]
        vals = [user_id, jour.isoformat(), repas, aliment["cle"], aliment["nom"], aliment.get("marque"),
                aliment["source"], aliment.get("lot"), aliment.get("licence"), aliment.get("version_source"),
                aliment.get("unite") or "g", float(quantite),
                *(aliment.get(n) for n in NUTRIMENTS_PRINCIPAUX), origine, cree_le or _maintenant(), id_client]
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
            r = self._reprendre(user_id, id_client, aliment["cle"], float(quantite), repas, jour)  # type: ignore[arg-type]
            if r is None:  # ligne retirée entre-temps
                raise EntreeInvalide("ajout concurrent : réessaie")
        return (self._ligne(r), nouvelle) if avec_statut else self._ligne(r)

    def _reprendre(self, user_id: int, id_client: str, cle: str, quantite: float, repas: str,
                   jour: date) -> Optional[sqlite3.Row]:
        """Ligne déjà notée sous cette clé (ou None), mise aux valeurs de ce dernier envoi."""
        with self.reserve.connexion() as cx, cx:
            r = cx.execute("SELECT * FROM journal WHERE user_id = ? AND id_client = ?", (user_id, id_client)).fetchone()
            if r is None:
                return None
            if r["cle"] != cle:
                raise CleDejaPrise("id_client : déjà utilisé pour un autre aliment")
            if (r["quantite"], r["repas"], r["jour"]) != (quantite, repas, jour.isoformat()):
                cx.execute("UPDATE journal SET quantite = ?, repas = ?, jour = ? WHERE id = ? AND user_id = ?",
                           (quantite, repas, jour.isoformat(), r["id"], user_id))
                r = cx.execute("SELECT * FROM journal WHERE id = ?", (r["id"],)).fetchone()
            return r

    def retirer(self, user_id: int, ligne_id: int) -> bool:
        with self.reserve.connexion() as cx, cx:
            n = cx.execute("DELETE FROM journal WHERE id = ? AND user_id = ?", (ligne_id, user_id)).rowcount
        return n == 1

    def jour_de_ligne(self, user_id: int, ligne_id: int) -> Optional[str]:
        with self.reserve.connexion() as cx:
            r = cx.execute("SELECT jour FROM journal WHERE id = ? AND user_id = ?", (ligne_id, user_id)).fetchone()
        return r["jour"] if r else None

    @staticmethod
    def _ligne(r: sqlite3.Row) -> dict:
        f = r["quantite"] / 100.0
        d = {k: r[k] for k in ("id", "jour", "repas", "cle", "nom", "marque", "source", "licence",
                               "version_source", "unite", "quantite", "origine", "cree_le")}
        for n in NUTRIMENTS_PRINCIPAUX:
            v = r[f"{n}_100g"]
            d[f"{n}_100g"] = v
            d[n] = None if v is None else v * f
        return d

    def jour(self, user_id: int, jour: date) -> dict:
        with self.reserve.connexion() as cx:
            lignes = [self._ligne(r) for r in cx.execute(
                "SELECT * FROM journal WHERE user_id = ? AND jour = ? ORDER BY id", (user_id, jour.isoformat()))]
        profil = self.lire_profil(user_id)
        cible = profil["cible_kcal"] if profil else None
        cible_p = profil["cible_proteines_g"] if profil else None
        repas = {}
        for nom in REPAS:
            ls = [x for x in lignes if x["repas"] == nom]
            repas[nom] = {"energie_kcal": _somme(x["energie_kcal"] for x in ls),
                          "proteines_g": _somme(x["proteines_g"] for x in ls), "lignes": ls}
        mange = _somme(x["energie_kcal"] for x in lignes)
        j = {
            "date": jour.isoformat(),
            "cible_kcal": cible,
            "mange_kcal": mange,
            "reste_kcal": None if cible is None else cible - mange,
            "proteines_g": _somme(x["proteines_g"] for x in lignes),
            "cible_proteines_g": cible_p,
            "repas": repas,
        }
        # état du jour (lot web v3) : anneau, badge des protéines et bandeau de l'appli en dépendent
        j.update(moments.resume_jour(j))
        return j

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
        out = []
        for i in range(n):
            j = (debut + timedelta(days=i)).isoformat()
            r = par_jour.get(j)
            out.append({"date": j, "mange_kcal": (r["kcal"] or 0.0) if r else 0.0,
                        "proteines_g": (r["prot"] or 0.0) if r else 0.0,
                        "lignes": r["n"] if r else 0, "cible_kcal": cible})
        return out

    def recents(self, user_id: int, n: int = 8) -> list[dict]:
        with self.reserve.connexion() as cx:
            rows = cx.execute(
                """SELECT j.cle, j.nom, j.marque, j.source, j.unite, j.quantite, j.energie_kcal_100g
                   FROM journal j JOIN (SELECT cle, MAX(id) AS dernier FROM journal WHERE user_id = ?
                                        GROUP BY cle ORDER BY dernier DESC LIMIT ?) d ON j.id = d.dernier
                   ORDER BY j.id DESC""", (user_id, n)).fetchall()
        return [dict(r) for r in rows]

    def derniere_quantite(self, user_id: int, cle: str) -> Optional[float]:
        """Quantité de la dernière ligne notée pour cet aliment, même s'il n'est plus dans les récents."""
        with self.reserve.connexion() as cx:
            r = cx.execute("SELECT quantite FROM journal WHERE user_id = ? AND cle = ? ORDER BY id DESC LIMIT 1",
                           (user_id, cle)).fetchone()
        return r[0] if r else None

    def exporter(self, user_id: int) -> dict:
        return {"exporte_le": _maintenant(), "profil": self.lire_profil(user_id),
                "journal": self.journal_periode(user_id, None, None), "pesees": self.pesees(user_id, None, None)}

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
