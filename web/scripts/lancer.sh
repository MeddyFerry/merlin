#!/bin/sh
# Lance la web app Merlin en service (test d'interface du 26/11 : sans ses réglages, Merlin tournait « sans compte »).
# Les réglages du service (MERLIN_GOOGLE_CLIENT_ID, MERLIN_GOOGLE_PROPRIETAIRE, MERLIN_HOTES…) sont dans
# /opt/data/.config/merlin/web.env (droits 600), ou le fichier nommé par MERLIN_ENV ; le serveur le lit lui-même
# (--env), comme du texte : rien n'y est exécuté. Python : /opt/data/venvs/merlin (PyJWT pour le compte Google),
# ou MERLIN_PYTHON. Les autres options passent au serveur :
#   web/scripts/lancer.sh --catalogue /opt/data/merlin_data/db/catalogue.db \
#     --donnees /opt/data/merlin_data/db/merlin.db --port 8740 --hote-public merlin-vps.tailcb3ca1.ts.net
set -eu
ici=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ici"
exec "${MERLIN_PYTHON:-/opt/data/venvs/merlin/bin/python}" -m merlin_web \
  --env "${MERLIN_ENV:-/opt/data/.config/merlin/web.env}" "$@"
