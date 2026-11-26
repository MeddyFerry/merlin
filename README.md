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

Portions usuelles (pot, tranche, c. à soupe…), quand la source les donne : fichier séparé
`portions.db`, construit à partir des fichiers bruts déjà téléchargés. La commande n'écrit jamais
dans `catalogue.db` ni `merlin.db`. Elle construit dans un fichier temporaire, puis remplace d'un
bloc (`os.replace`). En cas d'échec, l'ancien fichier reste en place.

```bash
R=/chemin/donnees/raw
python3 -m merlin_catalogue portions --sortie /chemin/donnees/db/portions.db \
  --off $R/off/products_AAAA-MM-JJ.csv.gz \
  --usda $R/usda/FoodData_Central_foundation_food_json_2026-10-29.json \
  --usda $R/usda/FoodData_Central_sr_legacy_food_json_2018-04.json \
  --usda $R/usda/FoodData_Central_branded_food_json_2026-10-29.json   # ≈ 4 min 20
```

Table `portion(cle, libelle, quantite, unite g|ml, source)` : au plus 4 portions par aliment, de 1 à
2000 g ou ml. Libellé « mesure (quantité unité) », 60 caractères au plus ; les mesures USDA courantes
sont traduites (cup → tasse, tbsp → c. à soupe…), le reste garde le texte d'origine. La table `meta`
donne la date de construction, le nom, la taille et la version de chaque fichier brut. Ciqual ne donne
pas de portions. Côté web, `merlin_web.portions.Portions(chemin).lire(cle)` lit ce fichier en lecture
seule ; s'il manque, la liste est vide.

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
- Décodeur pour les navigateurs sans `BarcodeDetector` : `web/static/lecteur-code.js`
  (`MerlinCode.pret`, `MerlinCode.lire(canvas ou vidéo)` → chiffres ou `null`, EAN-13, EAN-8, UPC-A,
  UPC-E). Il s'appuie sur `@zxing/library` 0.23.0, servie en local depuis `web/static/vendor/zxing/`
  (provenance, empreintes et procédure de mise à jour dans `PROVENANCE.md`) ; pas encore branché dans
  `app.js`. Le manifeste lu par OSV-Scanner et `failles` est dans `web/dependances-js/` (verrou npm). Pour
  le régénérer : `npm install --package-lock-only --ignore-scripts`. Jamais de `npm install` complet dans
  ce dossier.
- Retour : bouton « ‹ Retour », balayage depuis le bord gauche, ou retour du système (historique).
- Tout ce qui est saisi est écrit côté serveur (profil, brouillon du réglage, pesées, journal) et relu
  au lancement. Moi → Mes infos pour modifier son profil ; Moi → Exporter pour un CSV (Excel français)
  ou un classeur `.xlsx`, filtrés.
- Compte Google (facultatif) : poser l'identifiant client OAuth (public, aucun secret client) **et**
  l'adresse du propriétaire (`MERLIN_GOOGLE_PROPRIETAIRE`, obligatoire : le serveur refuse de démarrer
  sans elle). C'est la seule adresse qui reprend les données saisies sans compte (utilisateur 1) ;
  `MERLIN_GOOGLE_EMAILS` (virgules) permet d'autres adresses, chacune sur un compte neuf ; toute autre
  adresse est refusée, même vérifiée par Google. Lancer avec le venv qui porte PyJWT et cryptography :

  ```bash
  /usr/bin/python3 -m venv /opt/data/venvs/merlin
  /opt/data/venvs/merlin/bin/pip install --require-hashes -r web/requirements.txt
  set -a; . /opt/data/.config/merlin/web.env; set +a        # MERLIN_GOOGLE_CLIENT_ID, MERLIN_GOOGLE_PROPRIETAIRE
  /opt/data/venvs/merlin/bin/python -m merlin_web …
  ```

  Dans la console Google Cloud, le client OAuth doit avoir l'origine `https://merlin-vps.tailcb3ca1.ts.net`
  **et** l'URI de redirection `https://merlin-vps.tailcb3ca1.ts.net/connexion/google` (mode redirect de
  Google Identity Services). Sans identifiant, l'appli reste sans compte (utilisateur 1, réseau privé).
- Base de données d'une version plus récente que le code (retour arrière après une mise à jour) : le
  serveur refuse de l'ouvrir (code 2) au lieu de la remettre à sa version.

Tests :

```bash
cd web
python3 -m unittest discover -s tests -t .           # unitaires (le test navigateur est sauté sans Playwright)
/opt/data/venvs/merlin/bin/python -m unittest discover -s tests -t .     # + vérification des jetons Google
PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \
  /opt/data/venvs/scrapling/bin/python -m unittest discover -s tests -t .   # tout, navigateur compris
```

Les tests Google n'appellent jamais Google : un faux émetteur local (`web/tests/emetteur.py`) signe de
vrais jetons RS256 et publie sa clé (JWK). Seul `web/tests/test_gis_reel.py` charge la vraie bibliothèque
`https://accounts.google.com/gsi/client` (identifiant client factice, aucun compte, aucune connexion)
pour vérifier qu'elle passe la CSP, page ouverte hors session et chemins qui mènent à l'écran de
connexion depuis une page ouverte en session (session perdue pendant le réglage, lancement hors ligne) :
il ne tourne que sur demande, avec `MERLIN_GIS_REEL=1`, et se saute, avec sa raison, quand le script de
Google ne se charge pas (pas de réseau).

Icônes de l'appli, rendues du logo sans retouche :
`PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright /opt/data/venvs/scrapling/bin/python web/outils/icones.py`.
