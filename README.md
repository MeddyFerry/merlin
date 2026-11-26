# Merlin

Un compteur de calories, seulement, simplement. Application iPhone et Apple Watch,
pilotable aussi depuis un assistant (Jarvis, Claude, ChatGPT) par un serveur MCP.

- Architecture : [ARCHITECTURE.md](ARCHITECTURE.md)
- Historique : [CHANGELOG.md](CHANGELOG.md)

## Contenu du dépôt

| Dossier | Rôle |
|---|---|
| `catalogue/` | pipeline du catalogue d'aliments (Ciqual, USDA, Open Food Facts), Python standard, sans dépendance |
| `design/` | maquette v3 et logo |

## Catalogue

```bash
cd catalogue
python3 -m unittest discover -s tests -t .           # tests
MERLIN_DATA=/chemin/donnees bash scripts/charger_tout.sh   # télécharge et charge tout
python3 -m merlin_catalogue --base /chemin/donnees/db/catalogue.db chercher "saumon cuit"
```

Les fichiers téléchargés et la base ne sont pas versionnés (`MERLIN_DATA`, hors dépôt).
Sources : Anses Ciqual 2025 (Etalab 2.0), USDA FoodData Central (CC0),
Open Food Facts (ODbL / DbCL).
