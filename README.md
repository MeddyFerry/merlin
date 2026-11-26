# Merlin

Un compteur de calories, seulement, simplement. Application iPhone et Apple Watch,
pilotable aussi depuis un assistant (Jarvis, Claude, ChatGPT) par un serveur MCP.
En attendant l'appli native : une web app installable sur l'écran d'accueil (PWA).

- Architecture : [ARCHITECTURE.md](ARCHITECTURE.md)
- Historique : [CHANGELOG.md](CHANGELOG.md)

## Contenu du dépôt

| Dossier | Rôle |
|---|---|
| `catalogue/` | pipeline du catalogue d'aliments (Ciqual, USDA, Open Food Facts), Python standard, sans dépendance |
| `web/` | web app (PWA) : serveur Python standard, écrans de la maquette v3, tests unitaires et Playwright |
| `design/` | maquette v3 et logo (le logo ne se retouche pas : la web app le sert tel quel) |

## Catalogue

```bash
cd catalogue
python3 -m unittest discover -s tests -t .           # tests
MERLIN_DATA=/chemin/donnees bash scripts/charger_tout.sh   # télécharge et charge tout
python3 -m merlin_catalogue --base /chemin/donnees/db/catalogue.db chercher "saumon cuit"
```

Les fichiers téléchargés et la base ne sont pas versionnés (`MERLIN_DATA`, hors dépôt).
Sources : Anses Ciqual 2025 (Etalab 2.0), USDA FoodData Central (CC0),
Open Food Facts (ODbL / DbCL). La base est en mode WAL : une lecture pendant un chargement
ne bloque plus.

## Web app (PWA)

Lancer le serveur (Python 3.13, bibliothèque standard seulement) :

```bash
cd web
python3 -m merlin_web \
  --catalogue /opt/data/merlin_data/db/catalogue.db \
  --donnees   /opt/data/merlin_data/db/merlin.db \
  --port 8740 --hote-public merlin-vps.tailcb3ca1.ts.net
```

- Écoute sur `127.0.0.1` seulement (toute autre adresse est refusée). L'iPhone y accède par
  Tailscale : `tailscale serve` renvoie `https://merlin-vps.tailcb3ca1.ts.net` (réseau privé)
  vers `http://127.0.0.1:8740`. `--hote-public` (ou `MERLIN_HOTES`) autorise ce nom.
- Données de l'utilisateur dans `merlin.db`, séparée du catalogue ; un seul utilisateur
  (`user_id` 1) tant qu'il n'y a pas de compte. Fuseau du jour : `--fuseau` (défaut `Europe/Paris`).
- Installer sur l'iPhone : ouvrir l'adresse Tailscale dans Safari, Partager, « Sur l'écran d'accueil ».
- Le scan de code-barres par la caméra demande `BarcodeDetector` (absent de Safari iOS à ce jour) :
  sinon, saisie du code.

Tests :

```bash
cd web
python3 -m unittest discover -s tests -t .           # unitaires (le test navigateur est sauté sans Playwright)
PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \
  /opt/data/venvs/scrapling/bin/python -m unittest discover -s tests -t .   # tout, navigateur compris
```

Icônes de l'appli, rendues du logo sans retouche :
`PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright /opt/data/venvs/scrapling/bin/python web/outils/icones.py`.
