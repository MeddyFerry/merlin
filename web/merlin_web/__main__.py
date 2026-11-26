"""Lance la web app Merlin.

  cd web && python3 -m merlin_web --catalogue $MERLIN_DATA/db/catalogue.db \
      --donnees $MERLIN_DATA/db/merlin.db --port 8740 --hote-public merlin-vps.tailcb3ca1.ts.net

Écoute sur 127.0.0.1 seulement (refus d'une autre adresse) : l'accès extérieur
passe par Tailscale (`tailscale serve`), jamais par une ouverture publique.

Compte Google : MERLIN_GOOGLE_CLIENT_ID (identifiant client, public ; aucun secret client) et
MERLIN_GOOGLE_PROPRIETAIRE (obligatoire : la seule adresse qui reprend les données saisies sans compte),
plus, au besoin, MERLIN_GOOGLE_EMAILS (autres adresses permises, chacune sur un compte neuf) ; toute autre
adresse est refusée. Lancer alors avec /opt/data/venvs/merlin/bin/python (PyJWT, cryptography,
web/requirements.txt). Sans identifiant : mode sans compte (utilisateur 1).
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .comptes import adresse
from .donnees import BaseTropRecente, Donnees
from .recherche import Catalogue
from .serveur import creer_serveur

ADRESSES_LOCALES = ("127.0.0.1", "::1", "localhost")


def main(argv: list[str] | None = None) -> int:
    data = Path(os.environ.get("MERLIN_DATA", "/opt/data/merlin_data"))
    p = argparse.ArgumentParser(prog="merlin_web")
    p.add_argument("--catalogue", type=Path, default=data / "db" / "catalogue.db")
    p.add_argument("--donnees", type=Path, default=data / "db" / "merlin.db")
    p.add_argument("--hote", default="127.0.0.1")
    p.add_argument("--port", type=int, default=int(os.environ.get("MERLIN_PORT", "8740")))
    p.add_argument("--hote-public", action="append", default=[],
                   help="nom servi par Tailscale (répétable) ; aussi MERLIN_HOTES, séparés par des virgules")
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
    srv = creer_serveur(a.hote, a.port, catalogue, donnees, hotes=hotes, fuseau=a.fuseau, google=google)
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
