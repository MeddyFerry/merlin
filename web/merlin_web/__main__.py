"""Lance la web app Merlin.

  cd web && python3 -m merlin_web --catalogue $MERLIN_DATA/db/catalogue.db \
      --donnees $MERLIN_DATA/db/merlin.db --port 8740 --hote-public merlin-vps.tailcb3ca1.ts.net

Écoute sur 127.0.0.1 seulement (refus d'une autre adresse) : l'accès extérieur
passe par Tailscale (`tailscale serve`), jamais par une ouverture publique.

En service : web/scripts/lancer.sh, qui passe --env /opt/data/.config/merlin/web.env (réglages du service, lus
par le serveur lui-même ; test d'interface du 26/11 : sans eux, Merlin tournait « sans compte »).

Compte Google : MERLIN_GOOGLE_CLIENT_ID (identifiant client, public ; aucun secret client) et
MERLIN_GOOGLE_PROPRIETAIRE (obligatoire : la seule adresse qui reprend les données saisies sans compte),
plus, au besoin, MERLIN_GOOGLE_EMAILS (autres adresses permises, chacune sur un compte neuf) ; toute autre
adresse est refusée. Lancer alors avec /opt/data/venvs/merlin/bin/python (PyJWT, cryptography,
web/requirements.txt). Sans identifiant : mode sans compte (utilisateur 1).

Scan photo (lot web v6) : MERLIN_VISION_CLE_FICHIER (chemin du fichier de la clé OpenAI, prévu
/opt/data/.config/merlin/openai_api_key, droits 600 ; la clé n'est jamais lue au démarrage), MERLIN_VISION_MODELE
(par défaut gpt-6-luna), MERLIN_VISION_FOURNISSEUR (« openai » ou « aucun »). Sans clé posée : « Scan photo pas
encore activé ».
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

from . import reconnaissance
from .comptes import adresse
from .donnees import BaseTropRecente, Donnees
from .portions import Portions
from .recherche import Catalogue
from .serveur import creer_serveur

ADRESSES_LOCALES = ("127.0.0.1", "::1", "localhost")
_CLE_ENV = re.compile(r"^(?:export\s+)?(MERLIN_[A-Z0-9_]+)=(.*)$")


def lire_env(chemin: Path) -> dict[str, str]:
    """Fichier de réglages du service : lignes CLE=valeur (« export » permis, guillemets retirés). Seules les
    clés MERLIN_* comptent ; le fichier est lu comme du texte, jamais exécuté. Absent : aucun réglage."""
    try:
        lignes = chemin.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return {}
    env = {}
    for ligne in lignes:
        m = _CLE_ENV.match(ligne.strip())
        if not m:
            continue
        v = m.group(2).strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        env[m.group(1)] = v
    return env


def charger_env(argv: list[str]) -> None:
    """--env FICHIER (avant l'analyse des options, dont les valeurs par défaut lisent l'environnement) :
    une variable déjà posée dans l'environnement garde sa valeur. Fichier nommé mais absent : une ligne sur
    stderr (relecture t_7c6e5b36, m8 : un chemin faux faisait tourner Merlin « sans compte » en silence)."""
    for i, a in enumerate(argv):
        chemin = a.split("=", 1)[1] if a.startswith("--env=") else argv[i + 1] if a == "--env" and i + 1 < len(argv) else None
        if chemin:
            if not Path(chemin).exists():
                print(f"attention : fichier de réglages --env {chemin} introuvable : aucun réglage lu (sans "
                      "MERLIN_GOOGLE_CLIENT_ID dans l'environnement, Merlin démarre sans compte)",
                      file=sys.stderr, flush=True)
            for k, v in lire_env(Path(chemin)).items():
                os.environ.setdefault(k, v)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    charger_env(argv)
    data = Path(os.environ.get("MERLIN_DATA", "/opt/data/merlin_data"))
    p = argparse.ArgumentParser(prog="merlin_web")
    p.add_argument("--catalogue", type=Path, default=data / "db" / "catalogue.db")
    p.add_argument("--donnees", type=Path, default=data / "db" / "merlin.db")
    p.add_argument("--hote", default="127.0.0.1")
    p.add_argument("--port", type=int, default=int(os.environ.get("MERLIN_PORT", "8740")))
    p.add_argument("--hote-public", action="append", default=[],
                   help="nom servi par Tailscale (répétable) ; aussi MERLIN_HOTES, séparés par des virgules")
    p.add_argument("--env", type=Path, help="fichier de réglages MERLIN_*=valeur, lu sans être exécuté")
    p.add_argument("--fuseau", default=os.environ.get("MERLIN_TZ", "Europe/Paris"))
    p.add_argument("--google-client-id", default=os.environ.get("MERLIN_GOOGLE_CLIENT_ID", ""),
                   help="identifiant client OAuth Google (public) ; aussi MERLIN_GOOGLE_CLIENT_ID. Absent : sans compte")
    p.add_argument("--google-proprietaire", default=os.environ.get("MERLIN_GOOGLE_PROPRIETAIRE", ""),
                   help="adresse Google du propriétaire (obligatoire avec un identifiant client) : seule à reprendre "
                        "les données saisies sans compte ; aussi MERLIN_GOOGLE_PROPRIETAIRE")
    p.add_argument("--google-email", action="append", default=[],
                   help="autre adresse Google permise (répétable), sur un compte neuf ; aussi MERLIN_GOOGLE_EMAILS, "
                        "séparées par des virgules")
    a = p.parse_args(argv)
    if a.hote not in ADRESSES_LOCALES:
        print(f"refusé : écoute sur {a.hote} ; seule la boucle locale est permise (Tailscale sert le port)",
              file=sys.stderr)
        return 2
    if a.donnees.resolve() == a.catalogue.resolve():
        print("refusé : les données de l'utilisateur doivent vivre hors de catalogue.db", file=sys.stderr)
        return 2
    google = None
    client_id = a.google_client_id.strip()
    if client_id:
        # relecture v2, N2 : sans adresse nommée, le premier compte Google venu reprenait l'utilisateur 1
        if adresse(a.google_proprietaire) is None:
            print("refusé : compte Google configuré sans adresse du propriétaire (MERLIN_GOOGLE_PROPRIETAIRE ou "
                  "--google-proprietaire) ; c'est la seule qui reprend les données saisies sans compte",
                  file=sys.stderr)
            return 2
        emails = a.google_email + [e for e in os.environ.get("MERLIN_GOOGLE_EMAILS", "").split(",") if e.strip()]
        try:
            from .comptes import VerificateurGoogle
            google = VerificateurGoogle(client_id, proprietaire=a.google_proprietaire, emails=emails)
        except ImportError:
            print("refusé : compte Google configuré mais PyJWT/cryptography absents "
                  "(lancer avec /opt/data/venvs/merlin/bin/python, web/requirements.txt)", file=sys.stderr)
            return 2
        except ValueError as e:
            print(f"refusé : {e}", file=sys.stderr)
            return 2
        print(f"compte Google actif ({len(google.emails)} adresse(s) permise(s), dont celle du propriétaire)",
              file=sys.stderr, flush=True)
    hotes = a.hote_public + [h for h in os.environ.get("MERLIN_HOTES", "").split(",") if h.strip()]
    catalogue = Catalogue(a.catalogue)
    a.donnees.parent.mkdir(parents=True, exist_ok=True)
    try:
        donnees = Donnees(a.donnees, fuseau=a.fuseau)
    except BaseTropRecente as e:
        catalogue.fermer()
        print(f"refusé : {e}", file=sys.stderr)
        return 2
    portions = Portions(a.catalogue.parent / "portions.db")  # facultatif : sans lui, pas de portions usuelles
    try:  # scan photo (lot web v6) : MERLIN_VISION_* ; sans clé posée, « pas encore activé »
        vision = reconnaissance.depuis_env(os.environ)
    except ValueError as e:
        catalogue.fermer()
        donnees.fermer()
        portions.fermer()
        print(f"refusé : {e}", file=sys.stderr)
        return 2
    srv = creer_serveur(a.hote, a.port, catalogue, donnees, hotes=hotes, fuseau=a.fuseau, google=google,
                        portions=portions, reconnaissance=vision)
    print(f"scan photo : {'actif (' + vision.nom + ', ' + vision.modele + ')' if vision and vision.actif() else 'pas encore activé'}",
          file=sys.stderr, flush=True)
    print(f"Merlin sur http://{a.hote}:{srv.server_address[1]} ({len(catalogue.generiques)} génériques en mémoire, "
          f"{'compte Google' if google else 'sans compte'})", file=sys.stderr, flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        catalogue.fermer()
        donnees.fermer()
        portions.fermer()
    return 0


if __name__ == "__main__":
    sys.exit(main())
