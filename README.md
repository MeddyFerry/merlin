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
- Lot web v4 (Meddy, 27/11) :
  - **Reprendre un repas** : sur un repas vide, en tête de la recherche, « Reprendre le midi d'hier », les
    5 derniers repas distincts (contenu résumé, total kcal) et « Tes habituels » (même ensemble d'aliments au
    moins 2 fois sur 30 jours, quantités moyennes). Un toucher : l'aperçu, quantités modifiables ligne par
    ligne ; un second : tout le repas ajouté. Après le premier aliment d'un repas qui ressemble à un habituel,
    « Comme d'habitude ? » le complète. Sur un repas rempli, « Copier ce repas vers… » : un autre repas,
    demain, ou plusieurs jours d'un coup (cases Lun → Dim, cette semaine et la suivante) pour le meal prep.
    Les copies recopient les valeurs enregistrées dans le journal ; « Annuler » juste après (sur « C'est
    noté », ou dans le bandeau d'une copie, posé sous le titre de l'écran : il ne couvre jamais « ‹ Retour » ;
    quand il s'en va, sa place reste jusqu'au changement d'écran, les lignes ne bougent pas sous le doigt).
    « ‹ Retour » touché pendant qu'une copie est en route : on reste sur l'écran choisi, le bandeau s'y pose.
    Un geste = une copie : un double toucher ne copie pas deux fois, « Copier » reste coupé jusqu'à ce que
    l'écran change ; si le réseau coupe pendant une copie,
    l'écran dit qu'elle est peut-être faite, et toucher à nouveau ne la double pas. Le résumé de « Copier
    vers… » nomme les jours cochés (« du … au … » seulement pour des jours qui se suivent) ; « Demain »,
    coché par défaut, laisse la place au premier jour coché à la main.
  - **Hub du jour** : sous l'anneau, six pastilles (protéines, lipides, glucides consommés / visés, dépense
    active, pas, poids du jour). Cibles des lipides et des glucides : voir le lot v5 ci-dessous.
  - **Écran Poids** (pastille du poids, ou Moi → Poids) : poids actuel, moyenne 7 jours, courbe 30 ou
    90 jours, progression vers l'objectif, pesée d'aujourd'hui en un geste (− et + de 100 g, « Noter ma
    pesée ») ; une valeur tapée pendant le chargement reste. Sur un jour passé, la pastille vide du poids dit
    « voir mon poids » : la pesée se note toujours pour aujourd'hui.
  - **Apple Santé** (Moi → Apple Santé) : voir la procédure ci-dessous.
- Lot web v5 (Meddy, 27/11) :
  - **Les autres jours** : sur l'écran du jour, le bandeau semaine (L M M J V S D) ; toucher un jour l'ouvre,
    le faire glisser passe à la semaine d'avant ou d'après ; ‹ › de part et d'autre de l'anneau, ou un balayage
    du jour, pour la veille ou le lendemain ; la date ouvre le calendrier du mois ; « Aujourd'hui » (en haut à
    droite) ramène au jour. Sur un petit écran, avec « ‹ Retour » et « Aujourd'hui », la date se dit en court
    (« Mer. 30 sept. ») pour tenir sur une ligne. Un point sous chaque jour : plein (noté), coche menthe (cible atteinte), anneau creux
    (prévu). Un jour passé se consulte et se complète ; un jour à venir se prévoit, jusqu'au dimanche de la
    semaine prochaine (13 jours devant).
  - **Repas prévus** : ce qu'on ajoute ou copie pour un jour à venir est prévu (pointillé, « prévu », « C'est
    prévu. ») et ne compte nulle part dans le passé (série, récents, habituels, moments). Le jour venu, il compte
    dans la journée, et la carte « Tu as bien mangé ça ? » demande « Oui » ou « Modifier » (quantités) ; « Oui »
    s'annule juste après (« Annuler »).
  - **Semaine** : du lundi au dimanche, ‹ › ou balayage pour la semaine d'avant et d'après ; la moyenne des
    jours passés notés ; sept cartes avec les repas de chaque jour, « Copier… » pour en reprendre un un autre
    jour ; toucher le nom d'un jour l'ouvre.
  - **Lipides et glucides** (Moi → Objectif) : par défaut lipides 1 g par kg de poids visé, glucides pour le
    reste ; réglables en grammes ou en % de la cible ; ils ne prennent jamais la place des protéines.
  - **Jeton Apple Santé** : « Remplacer » et « Révoquer » demandent une confirmation (l'iPhone n'enverra plus
    rien tant que le nouveau jeton n'est pas posé) ; un double toucher n'agit qu'une fois.
  - **Export** : toute la période choisie, passé et futur ; colonne « Prévu », feuille Excel « Jours » (kcal,
    macros, cibles, poids, énergie active et au repos, pas), ou CSV « Jours » ; une même fonction,
    `merlin_web/service.py` (`journal(du, au)`), sert l'export, l'API (`GET /api/journal?du=&au=`,
    `GET /api/semaine?lundi=`) et servira le serveur MCP.
- Lot web v6 (Meddy, 01/12) :
  - **Un aliment d'un repas** : le toucher ouvre sa fiche (quantité, kcal, protéines, lipides, glucides, source ;
    quantité, repas et jour modifiables ; « Enregistrer », puis « Annuler » sur le bandeau). Le balayer vers la
    gauche révèle « Supprimer » (balayage complet : supprimé) ; « Supprimé · Annuler » 5 s le remet tel quel.
    L'appui long ouvre un menu : Modifier, Dupliquer, Déplacer vers…, Supprimer. « Supprimer » est aussi sur chaque
    ligne (VoiceOver). Tirer vers le bas en haut du jour l'actualise.
  - **Anneau** : l'écart à l'objectif d'abord ; le toucher montre ce qui est mangé, puis l'objectif du jour, puis
    l'écart de nouveau ; trois petits points disent où on en est.
  - **Photo d'un plat** : bouton appareil photo dans l'ajout et dans le repas ; Merlin reconnaît les aliments et
    leur quantité, le catalogue donne les calories ; on vérifie (quantités, remplacer, retirer, ajouter, total en
    direct) puis « Enregistrer au … » ; « Annuler » ensuite. La photo n'est gardée nulle part. Pour l'activer, poser
    la clé OpenAI dans un fichier (droits 600) et son chemin dans `web.env`, puis relancer le service :

    ```bash
    # /opt/data/.config/merlin/web.env
    MERLIN_VISION_CLE_FICHIER=/opt/data/.config/merlin/openai_api_key
    # facultatif : MERLIN_VISION_MODELE=gpt-6-luna (défaut) ; MERLIN_VISION_FOURNISSEUR=aucun pour couper
    ```

    Sans ce réglage, ou avec un fichier absent ou vide, l'écran dit « Scan photo pas encore activé » et propose la
    recherche.
  - **Rattraper un excès** (règle tranchée par Fable, carte `t_09b2930e`) : quand un jour passé dépasse son objectif
    de base d'au moins 300 kcal, une carte propose une fois, de J+1 à J+3, d'en reprendre une partie sur 2 à 4 jours
    (300 kcal de moins par jour au plus, jamais sous max(1 500, dépense − 1 000), 1 % du poids sur 7 jours) ; ce
    qui ne tient pas est laissé de côté, et la carte le dit. « Rattraper en douceur » ou « Reprendre normalement » ;
    sans réponse, rien ne change. Accepté, l'objectif de chaque jour du plan le dit (« Objectif 1 530 kcal ·
    rattrapage du 28/11 (−270), jour 2 sur 4 ») ; un seul plan à la fois ; « Annuler le rattrapage » dans « Comment
    Merlin calcule », après une question. Au 3e excès en 14 jours, pas de rattrapage : la carte propose de revoir
    l'objectif.
  - **Photo d'un plat, rapprochement** : chaque aliment reconnu est rapproché de sa fiche simple dans le catalogue
    (l'aliment lui-même, pas un plat qui le contient), dans l'état dit par le modèle (cuit, cru, boisson prête à
    boire), Ciqual d'abord ; rien de sûr : « À choisir ».

## Apple Santé : dépense, pas et poids

Une web app ne peut pas lire HealthKit : c'est l'iPhone qui envoie ses données à Merlin, sur
`POST /api/sante`, avec un jeton à toi. Tant que rien n'est arrivé, les pastilles « dépense » et « pas » du
jour disent « relier Apple Santé ».

1. **Le jeton** : Moi → Apple Santé → « Créer un jeton ». Il s'affiche **une seule fois** (copie-le tout de
   suite) ; Merlin n'en garde que l'empreinte SHA-256. « Remplacer le jeton » en crée un autre (l'ancien
   cesse de marcher), « Révoquer le jeton » coupe la réception. Le cookie de session n'ouvre jamais cette
   adresse : seul le jeton compte.
2. **L'adresse** : `https://merlin-vps.tailcb3ca1.ts.net/api/sante` (celle qu'affiche l'écran). Elle n'est
   joignable que par Tailscale : l'iPhone doit avoir Tailscale connecté au moment de l'envoi.
3. **Avec Health Auto Export** (appli que Meddy possède). Source : documentation officielle de HealthyApps,
   « Sync Apple Health Data to REST API » et « JSON Export Format – Health Metrics »
   (help.healthyapps.dev, mises à jour le 31/10/2026) :
   - Export → Automated → New Automation ; Automation Type : **REST API** ;
   - URL : l'adresse ci-dessus ; HTTP Headers : clé `Authorization`, valeur `Bearer <ton jeton>` ;
   - Data Type : **Health Metrics** ; Select Health Metrics : Active Energy, Basal Energy Burned
     (`basal_energy_burned`, nom de la liste « Supported Data and Metrics » de la doc), Step Count, Weight & Body
     Mass ;
   - Export Format **JSON**, Export Version **Version 2**, Date Range **Default** (hier et aujourd'hui) ou
     **Today**, **Summarize Data** activé, Time Grouping **Day** ; Sync Frequency : par exemple toutes les
     heures ; Enabled, puis Update ;
   - pour reprendre l'historique : Manual Upload, dates de début et de fin, Begin Export.
   La doc rappelle que l'iPhone doit être déverrouillé pour lire Santé et qu'iOS ne garantit pas la
   cadence des envois en arrière-plan.
4. **Ou avec un raccourci iOS** (app Raccourcis ; actions « Rechercher des échantillons de Santé » et
   « Obtenir le contenu de l'URL », guide Apple « Demander une première API dans Raccourcis ») :
   - Rechercher des échantillons de Santé : type « Énergie active », date de début aujourd'hui, regroupés
     par jour ; puis la somme des valeurs (action « Calculer les statistiques », Somme, si ta version
     d'iOS ne regroupe pas). Même chose pour « Pas » ; pour « Poids », le plus récent, une seule valeur ;
   - Obtenir le contenu de l'URL : l'adresse ci-dessus ; « En afficher plus » → méthode **POST** ; en-tête
     `Authorization` = `Bearer <ton jeton>` ; Demander le corps : **JSON**, champs
     `energie_active_kcal`, `pas`, `poids_kg`, et `date` (AAAA-MM-JJ, facultatif : aujourd'hui par défaut).
     Un nombre peut venir en texte : virgule ou point décimal (« 512,5 »), espaces de milliers (« 8 432 »), et
     son unité, lue et convertie : kcal ou kJ pour l'énergie (« 2000 kJ » → 478 kcal), kg, lb ou g pour le
     poids (« 185 lb » → 83,9 kg), rien ou « pas » pour les pas. Une autre unité (« 13 st », « 300 W ») : la
     valeur est écartée et comptée (« unité inconnue » dans `detail_ignores`). Les pas sont un nombre entier :
     « 8,432 » et « 8.432 » s'y lisent 8 432 ; une énergie écrite ainsi (« 2,000 kcal ») est ambiguë, donc
     écartée et comptée ; un poids garde sa virgule (« 84,215 ») ;
   - Automatisation personnelle (onglet Automatisation) : chaque jour à 21 h, exécuter ce raccourci.
5. **Vérifier** depuis le VPS (le jeton n'est jamais écrit dans un fichier ni dans une note) :

   ```bash
   read -rs J   # colle le jeton, rien ne s'affiche
   curl -sS -X POST https://merlin-vps.tailcb3ca1.ts.net/api/sante -H "Authorization: Bearer $J" \
     -H 'Content-Type: application/json' --data '{"pas": 1234}'; unset J
   # → {"jours": 1, "pesees": 0, "ignores": 0, "detail_ignores": []}
   ```

Ce que Merlin fait de ce qu'il reçoit (`merlin_web/sante.py`, `donnees.ecrire_sante`) :

- un jour reçu remplace le même jour reçu avant (chaque envoi porte le total du jour jusqu'à l'heure de
  l'envoi) ; un champ absent garde sa valeur ; les points d'un même jour s'additionnent (dépense, pas) ;
- le poids reçu devient la pesée du jour (origine « sante »), une seule par jour ; une pesée notée à la main
  le même jour prime toujours, avant comme après ; la pesée reçue la plus récente met le profil à jour ;
- unités converties (kJ → kcal, lb → kg, g → kg), dans les deux formats ; une valeur hors bornes (un entier
  géant compris), une date impossible ou à plus d'un jour devant, une mesure ou une unité inconnue sont
  écartées et comptées dans `ignores` ; un corps illisible : 400 ; sans jeton valable : 401 ; plus de 1 Mio :
  413, refusé sur l'en-tête avant toute lecture.
- un réglage refait le jour d'une pesée reçue de Santé, avec un autre poids : la pesée du réglage remplace celle
  de Santé (une seule pesée ce jour-là, la manuelle).

### Ce que Merlin fait de ta dépense réelle (lot web v7)

Depuis le 03/12/2026 (demande de Meddy, règle de Fable, carte `t_a6f5023b`), l'énergie active reçue d'Apple Santé
entre dans l'objectif, de deux façons, et tu gardes la main sur les deux :

- **Chaque jour, un bonus d'activité** : quand ta journée dépasse ton habitude (moyenne de tes 28 derniers jours,
  sans les plus hauts ni les plus bas, jamais sous l'activité déjà comptée dans ton niveau), la moitié de l'écart
  s'ajoute à l'objectif du jour, de 50 à 300 kcal. La puce « +110 activité » s'affiche sous l'anneau, l'anneau
  compte le budget (objectif + bonus) ; touche-la pour le détail. Un jour calme ne retire rien. Pas de bonus avant
  14 jours d'historique, ni sans données Santé depuis 2 jours (une ligne grise le dit). Le bonus va aux glucides.
  Moi → Objectif → « Bonus d'activité » le coupe (à partir d'aujourd'hui ; les jours passés gardent le leur).
- **Chaque lundi, ton niveau d'activité** : Merlin compare ta dépense réelle sur les 4 à 8 dernières semaines
  (calories saisies + poids perdu × 7 700 ; la plus longue période complète, pour que l'eau fasse moins bouger le
  résultat) à celle qu'il compte. Si l'écart est net (215 kcal vers le haut, 177 vers le bas pour Meddy : révision de
  Fable du 04/12, carte `t_e3d4d2c9`, critère « atteindre l'objectif »), une carte propose le niveau voisin : « Passer
  à … » ou « Garder … » ; sans réponse, rien ne change ; « Revenir à … » reste possible 4 semaines (Semaine, Moi →
  Objectif), avec son « Annuler » comme chaque geste. Il faut 2 pesées et 6 journées saisies par semaine, et 2
  semaines de suivi avant, comptées depuis ton premier repas saisi (une pesée plus ancienne ne compte pas) ; la carte
  ne prend jamais la place, sous ton doigt, de celle d'un rattrapage que tu viens de toucher ; l'écran Semaine dit
  le bilan, même quand Merlin attend (après un changement ou un refus) ou qu'il n'y a pas de niveau plus bas.
- Un excès de la veille se mesure bonus compris ; une journée très active ne propose pas de rattrapage.
- Un jour passé garde son objectif : changer de niveau vaut à partir du jour du changement.

Paramètres, libellés et sources : `ARCHITECTURE.md`, « Lot web v7 ».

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
