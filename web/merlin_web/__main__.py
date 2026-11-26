"""Lance la web app Merlin.

  cd web && python3 -m merlin_web --catalogue $MERLIN_DATA/db/catalogue.db \
      --donnees $MERLIN_DATA/db/merlin.db --port 8740 --hote-public merlin-vps.tailcb3ca1.ts.net

Écoute sur 127.0.0.1 seulement (refus d'une autre adresse) : l'accès extérieur
passe par Tailscale (`tailscale serve`), jamais par une ouverture publique.

Compte Google : MERLIN_GOOGLE_CLIENT_ID (identifiant client, public ; aucun secret client) et,
conseillé, MERLIN_GOOGLE_EMAILS ; lancer alors avec /opt/data/venvs/merlin/bin/python (PyJWT,
cryptography, web/requirements.txt). Sans identifiant : mode sans compte (utilisateur 1).
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .donnees import Donnees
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
    p.add_argument("--google-email", action="append", default=[],
                   help="adresse Google autorisée (répétable) ; aussi MERLIN_GOOGLE_EMAILS, séparées par des virgules")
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
        emails = a.google_email + [e for e in os.environ.get("MERLIN_GOOGLE_EMAILS", "").split(",") if e.strip()]
        try:
            from .comptes import VerificateurGoogle
            google = VerificateurGoogle(client_id, emails=emails)
        except ImportError:
            print("refusé : compte Google configuré mais PyJWT/cryptography absents "
                  "(lancer avec /opt/data/venvs/merlin/bin/python, web/requirements.txt)", file=sys.stderr)
            return 2
        except ValueError as e:
            print(f"refusé : {e}", file=sys.stderr)
            return 2
        portee = f"{len(google.emails)} adresse(s) autorisée(s)" if google.emails else \
            "tout compte Google vérifié (MERLIN_GOOGLE_EMAILS conseillé)"
        print(f"compte Google actif ({portee})", file=sys.stderr, flush=True)
    hotes = a.hote_public + [h for h in os.environ.get("MERLIN_HOTES", "").split(",") if h.strip()]
    catalogue = Catalogue(a.catalogue)
    a.donnees.parent.mkdir(parents=True, exist_ok=True)
    donnees = Donnees(a.donnees)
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
