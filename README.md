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
| `web/` | web app (PWA) : serveur Python standard, direction artistique v3 (couleurs sémantiques, traits faits main, moments), tests unitaires et Playwright |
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
2000 g ou ml. Libellé « mesure (quantité unité) », 60 caractères au plus, sans caractère de contrôle ni
chevron (`<`, `>` : un texte de la source qui n'est pas une mesure est écarté) ; les mesures USDA
courantes sont traduites (cup → tasse, tbsp → c. à soupe…), le reste garde le texte d'origine. La table
`meta` donne la date de construction, le nom, la taille et la version de chaque fichier brut. Ciqual ne
donne pas de portions. Côté web, `merlin_web.portions.Portions(chemin).lire(cle)` lit ce fichier en
lecture seule ; s'il manque, la liste est vide. L'appli ne montre que les portions dans l'unité de la
fiche : le catalogue étant tout en base `100g`, les portions en ml (boissons surtout, « 1 verre
(330 ml) » ; 11 % de `portions.db` au 26/11) ne s'affichent pas tant que le catalogue n'a pas de fiches
en base `100ml`. Le garde-fou des chevrons vaut à la prochaine construction de `portions.db` (celle du
26/11 en garde un libellé).

## Web app (PWA)

En service : `web/scripts/lancer.sh` (même options), qui fait lire au serveur ses réglages
`/opt/data/.config/merlin/web.env` (ou `MERLIN_ENV`) : lignes `MERLIN_…=valeur`, lues comme du texte, jamais
exécutées ; une variable déjà posée garde sa valeur. Sans ce fichier, le serveur démarre « sans compte », et
le dit sur stderr (« fichier de réglages --env … introuvable »).
Avec `MERLIN_GOOGLE_CLIENT_ID` mais sans `MERLIN_GOOGLE_PROPRIETAIRE`, il refuse de démarrer (code 2) ;
depuis le 26/11 au soir, `web.env` porte les deux (propriétaire choisi par Meddy) : lancé par ce script, le
service passe en mode Google. Python : `/opt/data/venvs/merlin/bin/python` par défaut, ou `MERLIN_PYTHON`.
Vérifié par `web/tests/test_lancer.py` (fichier lu au démarrage, rien d'exécuté, sans fichier « sans compte »).

```bash
web/scripts/lancer.sh --catalogue /opt/data/merlin_data/db/catalogue.db \
  --donnees /opt/data/merlin_data/db/merlin.db --port 8740 --hote-public merlin-vps.tailcb3ca1.ts.net
```

À la main (Python 3.13, bibliothèque standard seulement) :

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
- Scan de code-barres par la caméra arrière : `BarcodeDetector` s'il existe, sinon (Safari iOS) le décodeur
  local, chargé à l'ouverture du scan ; cadre de visée, éclair et vibration (là où elle existe) à la
  lecture, repli sur la saisie du code si la caméra est refusée.
- Décodeur pour les navigateurs sans `BarcodeDetector` : `web/static/lecteur-code.js`
  (`MerlinCode.pret`, `MerlinCode.lire(canvas ou vidéo)` → chiffres ou `null`, EAN-13, EAN-8, UPC-A,
  UPC-E). Il s'appuie sur `@zxing/library` 0.23.0, servie en local depuis `web/static/vendor/zxing/`
  (provenance, empreintes et procédure de mise à jour dans `PROVENANCE.md`). Le manifeste lu par OSV-Scanner et `failles` est dans `web/dependances-js/` (verrou npm). Pour
  le régénérer : `npm install --package-lock-only --ignore-scripts`. Jamais de `npm install` complet dans
  ce dossier.
- Retour : bouton « ‹ Retour » sur chaque écran (caché seulement sur le premier écran de la session),
  balayage depuis le bord gauche, ou retour du système (historique) ; il ferme aussi une bulle, un moment
  ou la feuille, ne fait jamais sortir de l'appli et ne perd aucune saisie. Après « C'est noté », il mène
  à l'écran d'où l'ajout est parti ; « + Ajouter un autre aliment au … » continue le même repas.
  L'historique est borné : 40 écrans empilés au plus au-dessus du premier (les navigateurs en gardent 50,
  ou 100 dans Safari) ; au-delà, le retour garde le premier écran et les 20 derniers. Un réglage fini
  qu'on retraverse par le retour n'écrit pas de brouillon ; une valeur changée en chemin, si.
- Repas vide : « Merlin a faim… », dessin original `web/static/illustrations/merlin_faim.svg` (le logo
  n'est jamais retouché ni repris).
- Direction artistique v3 (Meddy, 26/11) : jetons de couleur uniques dans `:root` de `app.css` (nuit, crème,
  violet pour l'action ; menthe, doré, corail, bleu clair pour le signal), contrastes WCAG recalculés par
  `tests/test_couleurs.py` et mesurés sur chaque texte affiché par `tests/test_parcours_v3.py` ; traits faits
  main (`static/traits/`), texture de papier (`static/papier.png`, `web/outils/papier.py`), une illustration
  originale par question du réglage. Le cercle autour de la cible du jour et de la moyenne de la semaine
  reste dans l'écran : sous 380 px de large, le nombre rapetisse (à 375 px, 87 px au lieu de 88). Huit
  moments décidés par le serveur (`merlin_web/moments.py`) : cible révélée, bien commencé, protéines,
  cible du jour (± 5 %), dépassement sans reproche, pesée et jalon, série de jours, bilan du lundi ;
  < 2 s, toucher pour passer, coupés par « réduire les animations ».
- Pour guider (test d'interface du 26/11) : réglage sans valeur inventée (« Suivant » attend une valeur),
  texte d'aide sous les champs, bouton « Effacer » (×) dans chaque champ (dates de l'export comprises,
  l'une sous l'autre sous 426 px d'écran pour que l'année reste entière),
  invitation et flèche vers le « + » quand la journée est vide, « + ajouter » sur les repas vides, trois
  bulles à la première ouverture (vues une fois, clé `merlin.bulles-vues` du stockage local ; un toucher,
  Entrée, Échap ou Espace passe à la suivante ; lues par VoiceOver), lignes fantômes pendant la recherche
  (retirées si elle échoue), portions usuelles de la source (`portions.db`, à côté du catalogue) et
  dernière quantité notée.
- Recherche d'un seul mot : parmi les génériques d'un même aliment, le cuit d'abord (« saumon », « riz »,
  « poulet »), sauf pour les fruits et légumes, cru d'abord (« pomme », « carotte », « champignon »). La
  règle suit le groupe de chaque fiche : « lentils » garde les lentilles cuites en tête, même si la
  lentille germée crue est un légume.
- Tout ce qui est saisi est écrit côté serveur (profil, brouillon du réglage, pesées, journal) et relu
  au lancement. Moi → Mes infos pour modifier son profil : un champ s'enregistre quand on le quitte ;
  vidé puis quitté, il reprend la valeur enregistrée. Moi → Exporter pour un CSV (Excel français) ou un
  classeur `.xlsx`, filtrés.
- Compte Google (facultatif) : poser l'identifiant client OAuth (public, aucun secret client) **et**
  l'adresse du propriétaire (`MERLIN_GOOGLE_PROPRIETAIRE`, obligatoire : le serveur refuse de démarrer
  sans elle). C'est la seule adresse qui reprend les données saisies sans compte (utilisateur 1) ;
  `MERLIN_GOOGLE_EMAILS` (virgules) permet d'autres adresses, chacune sur un compte neuf ; toute autre
  adresse est refusée, même vérifiée par Google. Lancer avec le venv qui porte PyJWT et cryptography :

  ```bash
  /usr/bin/python3 -m venv /opt/data/venvs/merlin
  /opt/data/venvs/merlin/bin/pip install --require-hashes -r web/requirements.txt
  web/scripts/lancer.sh …        # lit /opt/data/.config/merlin/web.env : MERLIN_GOOGLE_CLIENT_ID, MERLIN_GOOGLE_PROPRIETAIRE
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
Google ne se charge pas (pas de réseau, réponse de Google autre que 200). Un script refusé par la CSP de
Merlin, lui, fait échouer l'essai : c'est ce qu'il vérifie.

Icônes de l'appli, rendues du logo sans retouche :
`PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright /opt/data/venvs/scrapling/bin/python web/outils/icones.py`.
