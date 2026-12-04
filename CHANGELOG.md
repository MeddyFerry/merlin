# Changelog

## [Non publié]

### Corrigé
- 2026-12-04 — **Correctifs du lot web v7** (ordre de Meddy du 04/12 midi, « Livre Merlin » ; carte `t_9244313a`,
  branche `lot-web-v7`) : relecture en aveugle `t_8494e6fb` (refusée : I1, I2, m1 à m8). Les sondes du relecteur
  reprises comme tests, écrits avant le code (`93fe167` : `web/tests/test_v7_correctifs.py`,
  `test_parcours_v7_correctifs.py`, horloge de `test_parcours_retour.ApresCestNote.test_1`), rouges sur le code de
  `aa2d6ba` : 7 échecs et 4 erreurs sur 18 tests serveur, 51 échecs et 4 erreurs aux parcours (preuves
  `preuves/lot-web-v7/correctifs_t_9244313a/`) :
  - **I1, un double toucher décidait le lundi** : après un geste sur la carte de rattrapage, la carte du lundi ne
    prend plus sa place sous le doigt ; elle revient au prochain affichage du jour, et ses boutons ne répondent à
    rien pendant 600 ms à son arrivée. Une carte de décision qui part rend le contenu du jour inerte 600 ms (le
    bandeau et son « Annuler » restent touchables). Dans Moi → Objectif, le bandeau de « Revenir à … » se pose à la
    place du bouton, sous l'interrupteur « Bonus d'activité », qui ne bouge plus : un second toucher ne le coupe plus.
    Les 32 doubles touchers de la sonde (2 formats, 2 boutons, 150 à 800 ms, latence 0 et 150 ms) : aucune décision
    du lundi.
  - **I2, l'amorce de 14 jours** se compte depuis le premier repas saisi : des pesées d'Apple Santé plus anciennes ne
    la raccourcissent plus (cas P6 : « disponible à partir du 21/12 »). Préparation des anciens tests du lundi
    (`RecalageLundi`, `PropositionDuLundi`) : un premier repas 200 jours avant, à côté de la pesée du réglage ;
    `test_10` fait l'amorce en retirant ce repas et garde la vieille pesée.
  - **m1** : « Annuler » juste après un niveau accepté rend le plan de rattrapage entamé tel qu'il était (objectifs et
    jours identiques), sans recalcul. **m2** : un seul envoi pour « Passer à … » ou « Garder … » sur un réseau lent
    (plus de « pas de proposition » sous « C'est fait »), de même pour « Revenir à … ». **m3** : « Revenir à … » a son
    « Annuler » (5 s) : niveau accepté, décision, gel et plan reviennent ; « Niveau « Modérément actif » gardé.
    Objectif : … kcal. ». **m4** : une journée devenue « très active » après coup retire le plan (note « retiré »).
    **m5** : un plan écrit par la v6 garde ses chiffres à la première lecture en v7 ; il ne se recalcule que si ses
    propres entrées changent (le commentaire dit maintenant ce que fait le code). **m6** : un plan vidé par le nouveau
    niveau le dit : « Ton rattrapage du 06/12 s'arrête : tes objectifs sont déjà au plus bas raisonnable. » **m7** :
    des pesées assez nombreuses mais groupées disent « Bilan des 4 semaines : tes pesées doivent s'étaler sur au moins
    3 semaines. » (le texte de Fable disait « il manque des pesées (10 sur 8 …) »). Textes de m3, m6 et m7 : du
    codeur, pas de Fable.
  - **m8, hors lot** : `ApresCestNote.test_1` fixe l'horloge du navigateur à 9 h 50 (heure de Paris) ; il comptait
    les lignes de midi et rougissait de 10 h 30 à 15 h, quand l'appli propose « midi ». Comportement inchangé.
  - Coquille hors ligne `merlin-coquille-v12`. Aucune dépendance ajoutée.
  - Vérifié sur l'export `git archive` de `c939998`, horloge réelle du serveur entre 12 h 53 et 14 h 02, heure de
    Paris (le créneau où m8 rougissait) : unitaires venv merlin `-I` 694 OK, `/usr/bin/python3` 694 OK, catalogue
    31 OK ; Playwright `MERLIN_GIS_REEL=1`, passe 1 : 694 tests, 1 échec sur `test_navigateur.Parcours.
    test_1_parcours_complet` ligne 149 (focus après Échap ; instable d'avant le lot : seul, 1 sur 8 sur le code de
    `aa2d6ba`, 3 sur 8 sur `c939998`), passe 2 entière : 694 OK, aucun saut. Sonde 5 du relecteur rejouée sans
    modification : B1, 0 décision du lundi sur 32 doubles touchers ; B2, un seul POST sur 36 ; B4, bonus allumé 12
    fois sur 12. 10 planches maquette/appli (430 × 932 et 375 × 812). Preuves :
    `preuves/lot-web-v7/correctifs_t_9244313a/LISEZMOI.md`. Non vérifié : Safari iOS, un vrai iPhone.
- 2026-12-02 — **Correctifs v6, second tour** (ordre de Meddy du 02/12, « Déploie la v6 » ; carte `t_a5591a2e`,
  branche `lot-web-v6`) : relecture en aveugle `t_c8ab9189` (refusée : I4, n1 à n6). Tests d'abord (`a60cdf0` :
  `web/tests/test_v6_correctifs2.py`, `test_parcours_v6_correctifs2.py`, `noms_photo.py` ; `3a10960` pour n1), rouges
  sur le code de `6b9d580` et de `991960a` (preuves `preuves/lot-web-v6/correctifs2_t_a5591a2e/`) :
  - **I4, deux plans de rattrapage empilés** (objectif à 1 260 kcal pour un plancher de 1 530, −540 kcal par jour) :
    un plan court fini gardait sa fenêtre de recalcul ouverte et se rallongeait par-dessus le plan en cours quand son
    jour J était corrigé à la hausse, quand l'objectif de base baissait, ou après avoir été retiré puis ranimé. À
    l'acceptation d'un plan, tout plan accepté plus ancien dont la fenêtre est ouverte est clos (même fini ; l'« Annuler
    » du bandeau le rend) ; un plan ne se recalcule jamais quand un autre a un jour aujourd'hui ou après ; la fin d'un
    plan clos après son dernier jour reste dite. Invariants de Fable vérifiés sur l'état de l'appli, jour par jour (au
    plus un plan, au plus 300 kcal retirées, jamais sous max(1 500, dépense − 1 000), un seul plan avec un jour à
    venir) : B3, la base qui passe de 1 900 à 1 700, le plan retiré puis remplacé, les 400 scénarios de B6 (0
    violation, 6 avant), R4 à l'écran aux deux formats (1 530 à manger, la puce ne nomme qu'un plan : n5 disparaît).
  - **n1, second nom d'une tête « X ou Y »** (« Châtaigne ou marron », « Sandwich grec ou kebab ») : reconnu comme
    l'aliment, après les têtes qui commencent par lui, pour deux noms courts seulement (« Sauce au fromage pour risotto
    ou pâtes » n'en est pas). kebab → « Sandwich grec ou kebab » (232 kcal, plus « Sauce kebab » à 433), crème glacée
    → « Glace ou crème glacée », colin → « Lieu jaune ou colin », pâté impérial → « Nem ou pâté impérial », blettes →
    « Bette ou blette ». Sonde de la relecture (`sonde_ou`, en test) : 21 → 63 sur 76. Jeu neuf du relecteur :
    41 → 43 sur 45 (95,6 %) ; ses deux gains (colin, blettes) étaient cités par la relecture, ce jeu n'est donc plus
    aveugle pour cette règle. NOMS 83/83, CONTROLE 40/40, CONTROLE_2 28/30, CONTROLE_3 29/32, variantes 14/14 :
    inchangés.
  - **n3, menu de l'appui long → « Supprimer » touché deux fois** : le second toucher, dans la seconde et à moins de
    30 px du premier, ne fait plus rien (il ouvrait « + Ajouter à ce repas » et le bandeau « Annuler » se perdait) ;
    un toucher ailleurs répond tout de suite. Sonde de la relecture : 8 cas sur 8 conformes (150 à 700 ms, deux
    formats).
  - **n4** : « Rattrapage annulé. Objectifs revenus à la normale. » s'écrit dans « Comment Merlin calcule », à la
    place du plan, et reste dit au lecteur d'écran.
  - **n6** : deux vérités mal écrites de CONTROLE_3 (« madeleine », « brioche ») corrigées dans `noms_photo.py`, sans
    toucher au code : 29/32, plancher du test relevé d'autant.
  - **Limites connues, non corrigées** (n2 et restes de n1, l'écran de vérification reste la garantie : l'aliment se
    remplace en un toucher) : sans fiche qui ait tous les mots, le repli sur le premier mot peut rendre un autre
    aliment au lieu de « À choisir » (« lait d'amande » → lait de vache, 48 kcal au lieu de 36) ; un état mal dit par
    le modèle n'est pas rattrapé (pâtes dites « autre » → « Pâte de fruits ») ; une tête directe passe devant le
    second nom (« marron » → « Marron glacé », 320 kcal au lieu de 145) ; un ingrédient après la première virgule ne
    pèse pas. Corriger le repli demande de changer le cœur du choix et de remesurer tous les jeux : laissé pour un
    prochain lot.
- 2026-12-01 — **Correctifs du lot web v6** (ordre de Meddy du 01/12 soir, carte `t_80e4c39d`, branche `lot-web-v6`) :
  relecture en aveugle `t_ca680d84` et règle du rattrapage tranchée par Fable (`t_09b2930e`). Tests d'abord
  (`15d57bd` : `web/tests/test_v6_correctifs.py`, `test_parcours_v6_correctifs.py`, `noms_photo.py` ; `test_v6_calcul`,
  `test_v6_serveur` et `test_parcours_v6` suivent la règle de Fable), rouges sur le code de `61031a5` (preuves
  `preuves/lot-web-v6/correctifs_t_80e4c39d/`) :
  - **I1, la clé du fournisseur au journal** : un fichier de clé à deux lignes (clé collée deux fois, commentaire,
    CRLF) faisait lever `http.client` avec l'en-tête entier, rattrapé par le filet du serveur qui écrivait la trace,
    clé comprise. Le fichier est lu en retirant BOM et blancs de fin ; une clé qui n'est pas une seule suite de
    caractères ASCII imprimables sans blanc est refusée (« clé du fournisseur illisible ») sans être citée ni
    envoyée ; toute autre panne de l'appel (réponse coupée, statut mal formé, en-tête refusé) devient un 502 qui ne
    porte que le nom du type, levé hors du `except` ; une redirection n'est plus suivie (urllib gardait
    `Authorization` vers l'autre hôte). Test : aucun morceau de 8 caractères de la clé dans le journal ni dans la
    réponse, de bout en bout (fausse clé, port local fermé, aucun appel à OpenAI).
  - **I2, rapprochement photo → catalogue** (environ un sur deux juste sur le vrai catalogue) : nouveau module
    `merlin_web/rapprochement.py` : aliment simple (l'aliment reconnu est l'aliment principal de la fiche, jamais un
    ingrédient d'un plat : « carottes » → « Carotte, cuite (aliment moyen) », plus « Boeuf aux carottes »), singulier
    et pluriel comparés, état de préparation demandé au modèle (`etat` : cuit, cru, boisson, autre ; consigne : le
    nom de l'aliment principal, au singulier, comme une table de composition) et utilisé (« café » boisson → « Café,
    instantané, … prêt à boire », plus « Café, moulu »), Ciqual générique d'abord, règle du catalogue sans état dit
    (cuit d'abord sauf fruits et légumes), rien de sûr : « À choisir » (jamais Open Food Facts pour un aliment dit
    cru). Mesure sur le vrai catalogue en lecture seule, vérités écrites avant chaque mesure : 83 noms courants (les
    71 de la relecture et d'autres) **100 %** avec l'état ; trois jeux de contrôle, chacun mesuré une fois avant
    d'être utilisé : 35/40 (87,5 % ; trois des cinq échecs étaient des vérités mal écrites), 26/30 (86,7 %), puis,
    jamais réglé, **27/32 (84,4 %)** ; l'ancien rapprochement : 50,6 %, 67,5 %, 56,7 % et 56,2 %. **Objectif de 90 %
    atteint sur les noms de réglage, pas sur des noms neufs** (84 à 87 %) : reste connu, un ingrédient écrit après la
    première virgule ne pèse pas (« Galette de riz soufflé, nappée de chocolat », « Riz au lait, au caramel »), et
    « vin blanc » donne le mousseux. L'écran de vérification reste la garantie (remplacer en un toucher).
    Règles générales du module (`Rapprocheur`, construit une fois par serveur, sous verrou, à la première photo) :
    - mots comparés au singulier et au masculin (« yaourt grec » = « Yaourt à la grecque ») ;
    - « filet de cabillaud », « escalope de dinde » : repli sur l'aliment quand le morceau n'a pas de fiche ;
    - le mot après « ou » est un synonyme (« Yaourt ou lait fermenté ») ;
    - « pâté » reste distinct de « pâte » ;
    - « chips » = chips de pomme de terre ;
    - exemples entre parenthèses comptés seulement dans la tête de la fiche : « Biscuit…, fourré aux fruits (ex :
      orange, cerise…) » n'est plus une cerise ;
    - une forme entre parenthèses n'est pas la forme de l'aliment : « Pain complet (à la farine T150) » n'est pas
      une farine.

    `merlin_web/recherche.py` : `Catalogue.noms_generiques`, les noms bruts (français, anglais) des génériques dans
    l'ordre de `generiques`, chargés avec eux ; le rapprochement lit leurs segments. La recherche ne change pas.
  - **I3, double toucher sur « Supprimer »** (deux aliments supprimés, un seul rendu) : une suppression à la fois ;
    après elle, la liste est inerte et ni « Supprimer » ni « Annuler » ne répondent pendant 600 ms (la garde de
    l'écran Santé) ; « Annuler » rend tout ce qui a été supprimé pendant que le bandeau est là (« 2 aliments
    supprimés » → « 2 aliments sont revenus. »). Vérifié aux lignes 1, 2 et dernière, à 150, 300 et 500 ms, sur le
    bouton de la ligne et sur le rouge révélé, aux deux formats.
  - **Mineurs** : m1, « 1 jours » (la règle de Fable donne au moins 2 jours, et le texte accorde le nombre) ; m2,
    l'excès se mesure toujours sur l'objectif de base (décision de Fable) ; m3, la corbeille se vide aussi à la
    lecture d'un jour et à l'ouverture de la base ; m4, « Annuler » après la modification d'une ligne prévue la rend
    prévue (`PATCH … {prevu: true}`, jamais pour un jour passé) ; m5, l'URL locale de la photo est révoquée même après
    « Enregistrer » ; m6, après « Enregistrer au … », l'écran d'arrivée ne répond pas pendant 600 ms (un double
    toucher n'ouvre plus « + Ajouter », « Annuler » reste) ; m7, un nom reconnu long et sans espace passe à la ligne.

### Modifié
- 2026-12-01 — **Rattraper un excès : règle tranchée par Fable** (carte `t_09b2930e`, décision finale ; carte
  `t_80e4c39d`), qui remplace la règle provisoire du lot v6 : `calcul.plan_rattrapage` est sa fonction de référence
  (`rattrapage_ref.py`, sha256 `6da23f8a…29f7`) reprise mot pour mot ; seuil 300 kcal sur l'objectif de base ; au
  plus 300 kcal de moins par jour sur 2 à 4 jours ; plancher max(1 500, dépense − 1 000) (plus le métabolisme de
  base : le profil « perdre » des tests, 1 812 kcal, se rattrape désormais à 282 kcal par jour) ; plafond de 1 % du
  poids sur les 7 jours qui commencent au premier jour du plan ; moins de 200 kcal : pas de plan ; 3e excès en 14
  jours : pas de rattrapage et « Revoir mon objectif » ; premier jour du plan aujourd'hui ou demain (T11) ; un seul
  plan, un nouveau remplace l'ancien ; annulation : les jours passés gardent leur objectif ; jour J corrigé :
  recalcul (`deja_rattrape`, `jours_max`), plan retiré sous le seuil ; protéines inchangées. Ses 14 cas, ses quatre
  invariants (et 5 000 cas tirés au hasard) et ses 5 cas d'état de l'appli (T7a, T7b, T8, T10, T11) sont des tests.
  Libellés et texte de « Comment Merlin calcule » de Fable, mot pour mot (« Rattraper en douceur » · « Reprendre
  normalement », « Rattrapage en place jusqu'au … », « Objectif 1 530 kcal · rattrapage du 28/11 (−270), jour 2 sur
  4 », « Rattrapage du 28/11 : 540 sur 1 080 kcal » sur la Semaine, « Annuler le rattrapage ? … » · « Garder le
  plan », fin, refus, jour corrigé, plan remplacé), ses sources dans la feuille. Seul écart : quand les réductions
  diffèrent d'un jour à l'autre (273 et 272), la phrase du plan dit « 272 à 273 kcal de moins par jour » (la sienne
  suppose une réduction égale). Table `rattrapage` : le plan gardé jour par jour et ce qui l'a calculé (`plan`,
  `entrees`), `coupe_au`, `remplace`, `note`, `note_le` (base du lot v6 : colonnes ajoutées à l'ouverture).

### Ajouté
- 2026-12-03 — **Lot web v7 : la dépense réelle dans l'objectif** (demande de Meddy sur Telegram du 03/12 : « on ne
  peut pas imaginer un double mécanisme journalier et hebdo ? », puis « oui lance-le » ; carte `t_69142737`, branche
  `lot-web-v7` partie de `d71c341`). Règle, paramètres, libellés, infobulle et cas de test tranchés par Fable (carte
  `t_a6f5023b`) : sa fonction de référence `depense_ref.py` (sha256 `b7d124d9…8328bd`) reprise mot pour mot dans
  `calcul.py`. Tests d'abord (`e31b56d`, puis `fe77507` sur la règle de Fable ; parcours `f7fae1e`), rouges sur le
  code d'avant (preuves `preuves/lot-web-v7/`) :
  - **Chaque jour, le bonus d'activité** (`calcul.bonus_du_jour`, crédit seulement) : la moitié de l'énergie active
    d'Apple Santé au-dessus de la référence (moyenne des 28 jours d'avant, sans les 10 % les plus hauts ni les plus
    bas, jamais sous l'activité que le coefficient paie déjà : 437 kcal à « Légèrement actif »), de 50 à 300 kcal,
    arrondi à la dizaine inférieure ; rien un jour calme, ni avant 14 jours d'historique, ni sans réception depuis
    48 h, ni sur une valeur aberrante (> 6 000 kcal) ; les pas ne comptent pas à part. Budget du jour = objectif du
    jour (de base ou réduit par un rattrapage) + bonus ; le bonus va aux glucides, les protéines ne bougent pas.
    À l'écran : la puce « +110 activité » sous l'anneau (« +300 activité (max) »), le budget dans l'anneau,
    l'objectif de base au niveau « objectif » de l'anneau (« 2 530 + 110 activité »), le détail dans « Comment Merlin
    calcule » ; une ligne grise pour « en attente de ta montre », « Merlin apprend ton rythme, encore 6 jours », « Pas
    de données Santé depuis 2 jours » ; un jour de plan, une seule puce (« … jour 1 sur 2 · +110 activité »).
  - **Rattrapage (v6) bonus compris** (`calcul.exces_du_jour`) : l'excès se mesure sur l'objectif de base + le bonus
    du jour ; une journée exceptionnelle (bonus plafonné, activité qui couvre l'écart) ne propose rien et le dit ; la
    garde des 3 excès compte les mêmes excès ; un bonus arrivé après coup recalcule le plan (« jour J modifié ») ; le
    plan reste sur les objectifs de base. Carte : « … : 340 kcal au-dessus de l'objectif (bonus d'activité compris) ».
  - **Chaque lundi, le niveau d'activité** (`calcul.bilan_observe`, `proposition_hebdo`) : le bilan observé
    (calories saisies + pente du poids × 7 700), pas la montre, sur la plus longue fenêtre complète de 28 à 56 jours
    avant le lundi (`calcul.fenetre_max` : 28 jours à 6 semaines de suivi, 56 jours dès 10 semaines ; repli sur 49,
    42, 35 puis 28 jours s'il manque des journées ou des pesées ; la fenêtre court par-dessus un changement de
    niveau) ; le palier voisin est proposé si l'écart à la dépense comptée (métabolisme × coefficient + bonus moyen
    sur les jours du bilan) atteint 2/3 du pas vers le haut (215 kcal pour Meddy) ou 0,55 du pas vers le bas
    (177 kcal), et 2 erreurs types ; 2 pesées et 6 journées saisies par semaine, pesées étalées sur la fenêtre moins
    7 jours, 14 jours d'amorce ; un changement par 28 jours, un refus gèle ce sens 28 jours. Carte non bloquante sur
    le jour (jamais avec celle du rattrapage), en-tête « Bilan des {n} semaines » : « Passer à « Modérément actif » »
    · « Garder « Légèrement actif » », « Sans réponse, rien ne change. », « Annuler » 5 s ; « Revenir à … » pendant
    4 semaines (Semaine, Moi → Objectif), qui vaut un refus.
  - **Révision de Fable du 04/12** (carte `t_e3d4d2c9`, critère de Meddy du 03/12 à 22 h : « atteindre l'objectif »,
    87 → 77 kg, pas la santé ; référence `depense_ref_v2.py`, sha256 `8ce864fc…5d`) : la fenêtre de 28 à 56 jours et
    le seuil de baisse à 0,55 ci-dessus (avec des pesées bruitées, 28 jours fixes proposaient un changement de niveau
    à tort dans 61 à 69 % des cas simulés, 12 à 18 % après révision) ; le bonus du jour est confirmé tel quel.
    Constantes remplacées : `JOURS_REPAS_MIN` → `PART_JOURS_REPAS` (6/7), `PESEES_MIN` → `PESEES_PAR_SEMAINE_MIN`
    (2), `ETENDUE_PESEES_MIN` → `MARGE_ETENDUE_PESEES` (7), `PART_SEUIL_PALIER` → `PART_SEUIL_HAUSSE` (2/3) et
    `PART_SEUIL_BAISSE` (0,55) ; ajoutée : `FENETRE_BILAN_MAX` (56). Cinq libellés : « Si tu as faim, mange. »
    retiré du bonus plafonné ; « Sur {n} semaines » (4 à 8) pour un bilan réussi et les deux propositions ; un gel ou
    le dernier niveau disent « Sur {n} semaines : dépense réelle d'environ … kcal par jour. Merlin compte … » (+ « Il
    n'y a pas de niveau plus bas/haut. ») au lieu de rien (`calcul.texte_bilan`) ; infobulle : coût du bonus en jours
    (25 à 55 kcal par jour, 4 à 9 jours de plus pour 10 kg), lundi en trois phrases (4 à 8 semaines, deux seuils, 2
    pesées et 6 journées par semaine). Ajout du codeur : l'en-tête de la carte suit la fenêtre (« Bilan des 8
    semaines »), pour ne pas dire « 4 semaines » au-dessus de « Sur 8 semaines ». Tests d'abord (`fb14727` : F0 à F8,
    B1 à B5, état de l'appli, parcours), rouges sur `1045034` ; code `ebd2b6c` ; mes fonctions rendent exactement
    celles de Fable sur 20 000 cas tirés au hasard (`preuves/lot-web-v7/fable_v2/equivalence_v2.py`).
  - **Coefficient par jour** (table `activite_jour`, schéma 8) : un changement de niveau (réglage refait, lundi
    accepté) vaut à partir de son jour ; un jour passé garde son objectif de base. Un seul calcul
    (`Donnees.objectifs_jours`) pour le jour, la Semaine, le journal (`service.journal`, API, export, futur MCP).
  - **Interrupteur « Bonus d'activité »** (Moi → Objectif, allumé par défaut ; table `bonus_jour`) : coupé, plus de
    bonus à partir d'aujourd'hui, les jours passés gardent le leur.
  - **Semaine** : « Bonus d'activité cette semaine : +420 kcal sur 3 jours » et le bilan du lundi (palier adapté,
    écart incertain, gel, dernier niveau, pesées ou journées qui manquent, date de disponibilité).
  - **API** : `GET /api/jour`, `/api/semaine`, `/api/journal` rendent `objectif_kcal`, `bonus_kcal`, `bonus`
    (cause, référence, énergie active), `budget_kcal` (= `cible_kcal`), `coefficient`, `activite_textes`,
    `journee_exceptionnelle` ; `GET /api/recalage?lundi=` (proposition, bilan, décision, `annulable`, bonus de la
    semaine, `seuil_hausse_kcal`, `seuil_baisse_kcal`) ; `POST /api/recalage {lundi, decision: accepte|refuse}` ;
    `POST /api/recalage/annuler {lundi, defaire?}` ; `PUT /api/bonus {actif}`. Export des jours : « Objectif de base
    (kcal) », « Rattrapage (kcal) », « Bonus activité (kcal) », « Coefficient d'activité ».
  - Coquille hors ligne `merlin-coquille-v11`. Aucune dépendance ajoutée.
  - Vérifié avant la révision, sur l'export `git archive` de `a0fcd00` : 647 tests aux quatre suites ; 20 planches
    maquette/appli (430 × 932 et 375 × 812).
  - Vérifié après la révision de Fable : Playwright `MERLIN_GIS_REEL=1` sur l'export de `8b40805`, 670 tests OK sans
    aucun saut ; unitaires, venv merlin `-I` et catalogue sur l'export du dernier commit (doc seule depuis
    `8b40805`) : voir `preuves/lot-web-v7/LISEZMOI.md` ; 8 planches de plus (`captures/revision/` : carte « Bilan des
    8 semaines », Semaine après « Garder », Semaine au dernier niveau, infobulle du lundi, aux deux formats). La passe
    Playwright sur `e49cf7c` avait un échec : `BonusDuJour.test_1` lisait l'infobulle avant l'arrivée des deux seuils
    (`GET /api/recalage`) ; le test les attend maintenant (`8b40805`), assertion inchangée, journal gardé. Non
    vérifié : Safari iOS, un vrai envoi de Health Auto Export. Relecture en aveugle demandée à `expert`.
- 2026-12-01 — **Lot web v6** (demandes de Meddy du 01/12 sur Telegram, carte `t_c85a5502`, branche `lot-web-v6`
  partie de `5dd215a`). Tests d'abord (`web/tests/test_v6_calcul.py`, `test_v6_serveur.py`, parcours navigateur
  `test_parcours_v6.py` à 430 × 932 et 375 × 812), rouges sur `5dd215a` (preuves `preuves/lot-web-v6/`) :
  - **Gestes sur un aliment d'un repas**, d'après les conventions établies (Apple HIG : Gestures, Lists and tables,
    Swipe actions, menus contextuels ; WWDC 2018 « Designing Fluid Interfaces » ; Material 3 : Gestures, Swipe to
    dismiss) : **toucher** → la fiche de l'aliment (quantité, kcal, protéines, lipides, glucides, source ; quantité,
    repas et jour modifiables ; « Enregistrer » met à jour le repas et l'anneau, « Annuler » sur le bandeau) ;
    **balayer vers la gauche** → « Supprimer » révélé en rouge (balayage complet : supprimé) ; **appui long** → menu
    Modifier, Dupliquer, Déplacer vers…, Supprimer ; **tirer vers le bas** sur le jour → actualisé. Après une
    suppression, « Supprimé · Annuler » 5 s : la ligne revient telle quelle (même identifiant, mêmes valeurs
    enregistrées ; corbeille côté serveur, 10 minutes, puis vidée). Chaque geste a son alternative visible : la ligne
    se touche (la fiche fait tout ce que fait le menu), « Supprimer » est sur chaque ligne (« Retirer » jusqu'ici ;
    effacé le temps que le rouge est révélé, pour qu'il n'y en ait qu'un ; la ligne glisse d'un bord à l'autre de la
    carte),
    l'onglet « Jour » touché sur le jour l'actualise. Le geste commencé sur une ligne appartient à la ligne (le
    balayage du jour l'ignore). Glisser-déposer vers un autre repas : écarté (un repas par écran, rien de fiable où
    déposer sur un téléphone) ; « Déplacer vers… » le fait. Pas de double toucher (zoom de Safari, rien de standard).
  - **Anneau en trois niveaux** : l'écart d'abord (« à manger », « au-dessus » ; maquette v3), puis à chaque toucher
    ce qui est mangé, l'objectif du jour (« objectif ajusté » s'il l'est), et l'écart de nouveau ; trois points
    disent le niveau, le nom du bouton et la zone vivante le disent à VoiceOver ; fondu de 0,22 s, aucun avec
    « réduire les animations » ; le niveau revient à l'écart quand le jour change.
  - **Photo d'un plat** : bouton appareil photo dans l'ajout (maquette v3, écran 12) et dans le repas (à côté de
    « + Ajouter à ce repas », et sous Merlin qui a faim) : l'appareil photo s'ouvre tout de suite
    (`capture=environment`), la galerie reste possible. La photo est réduite sur le téléphone (1 600 px, JPEG) et
    envoyée une fois au module `reconnaissance`, qui ne rend que {nom, quantité en g ou ml, confiance} ; chaque nom
    est rapproché du catalogue (Ciqual, puis USDA, puis OFF ; cuit d'abord sauf fruits et légumes) et les kcal et
    macros viennent du catalogue, jamais du modèle (décision du 26/11). Écran de vérification (maquette v3,
    écran 14) : quantité modifiable, aliment remplaçable ou à choisir, retiré, ajouté, total en direct, une action
    principale « Enregistrer au midi · 542 kcal » (coupée tant qu'un aliment est à choisir : la raison est écrite
    au-dessus, « Choisis « … » dans le catalogue, ou retire-le du plat. ») ; rien n'est écrit avant ; « Annuler » ensuite. Quand tout est
    juste, 3 touchers : le bouton, le déclencheur de l'appareil photo, « Enregistrer au … » (mesuré par le parcours). Sans fournisseur : le bouton reste, l'écran dit
    « Scan photo pas encore activé » et propose la recherche. La photo n'est gardée nulle part (ni fichier, ni base,
    `store: false` chez le fournisseur) ; JPEG, PNG ou WEBP seulement (contenu vérifié), 4 Mio au plus.
  - **Fournisseur de vision : OpenAI** (décision de Meddy du 01/12, transmise sur la carte) : Responses API, image
    en entrée (data URL), sortie structurée JSON Schema `strict` ({nom, quantite, unite g|ml, confiance} seulement),
    une seule requête par photo, 25 s au plus, aucune nouvelle tentative automatique, bibliothèque standard (urllib),
    aucune dépendance ajoutée. Modèle par défaut **`gpt-6-luna`** : d'après la page officielle du modèle (consultée
    le 01/12/2026), « le plus efficace, pour des tâches ciblées en volume », texte et image en entrée, sorties
    structurées, 0,10 $ et 0,50 $ le million de jetons en entrée et en sortie : un modèle multimodal économique pour
    une tâche courte et cadrée ; effort de raisonnement `low` (valeurs admises par la même page). Ce choix ne compare
    pas toute la gamme : le modèle se change par `MERLIN_VISION_MODELE`. Réglages : `MERLIN_VISION_CLE_FICHIER`
    (chemin du fichier de la clé, prévu `/opt/data/.config/merlin/openai_api_key`, droits 600, posé par Meddy ; la clé
    n'est lue qu'au moment d'un appel, jamais affichée ni journalisée), `MERLIN_VISION_MODELE`,
    `MERLIN_VISION_FOURNISSEUR` (`openai` ou `aucun`). Aucun appel réel pendant le lot : tests sur un faux
    fournisseur et sur une fausse ouverture d'URL. Une panne du fournisseur n'écrit au journal du serveur
    (« scan photo : … ») que sa nature : code HTTP, type d'erreur réseau, statut de la réponse coupé à 20 caractères,
    refus, sortie illisible ou absente, clé absente ; jamais la clé, l'image ni le texte de la réponse. L'écran dit
    seulement « Merlin n'a pas pu analyser la photo. Réessaie, ou cherche l'aliment. » (502).
  - **Rattraper un excès** : quand hier ou avant-hier dépasse son objectif (+ 5 %, comme l'anneau), une carte
    propose une fois, sans reproche, « Rattraper sur les prochains jours ? » avec le plan ; `calcul.plan_rattrapage`
    (fonction pure) répartit l'excès sur 2 à 4 jours, au plus 300 kcal de moins par jour, jamais sous le métabolisme
    de base (Mifflin-St Jeor), le déficit de chaque semaine (lundi → dimanche) sous 1 % du poids (7 700 kcal/kg) ; ce
    qui ne tient pas est laissé de côté, et la carte le dit. Accepter : objectifs ajustés (« Objectif ajusté −273 »
    sous l'anneau, dans l'anneau, la Semaine, le journal et l'export), expliqués dans « Comment Merlin calcule », d'où
    chaque rattrapage s'annule ; « Annuler » du bandeau défait la décision ; refuser ne change rien. Le plan suit le
    jour en excès (recalculé à chaque lecture). Aucune dépense adaptative. Quand la cible est déjà sous le
    métabolisme de base (profil « perdre » des tests : cible 1 812 kcal, métabolisme 1 840), rien ne peut se
    rattraper : la carte le dit (« Compris »).
  - API : `PATCH /api/journal/<id>` accepte `repas` et `jour` (et rend `avant`), `DELETE /api/journal/<id>` rend la
    ligne, `POST /api/journal/restaurer`, `POST /api/journal/<id>/dupliquer`, `POST /api/journal/lot`, `GET` et
    `POST /api/photo`, `GET` et `POST /api/rattrapage`, `POST /api/rattrapage/annuler` ; `GET /api/jour` rend
    `cible_base_kcal`, `ajustement_kcal` et `rattrapages`. Schéma de la base : version 7 (`journal_corbeille`,
    `rattrapage`). Coquille hors ligne `merlin-coquille-v10`.
  - Deux anciens tests suivent le nouveau nom du bouton (« Supprimer ») : `test_parcours_retour` et
    `test_parcours_v4_report` ; deux autres attendent le schéma 7 (`test_v4_sante`, `test_v5_service`) ;
    `test_parcours_relecture_v2` (session perdue) attend que la page soit au repos avant de perdre la session : le
    jour lit la proposition de rattrapage après son affichage, et cette lecture (401) rechargeait la page avant le
    toucher du test (3 échecs sur 6 sans l'attente, 8 réussites sur 8 avec ; 6 sur 6 sur `5dd215a`).
- 2026-11-27 — **Lot web v5** (demandes de Meddy du 27/11, carte `t_61c27ccd`, branche `lot-web-v5` partie de
  `bf10ce5`) : « retourner sur les jours précédents pour voir ce que j'ai mangé » et « ajouter des repas pour le
  lundi, le mardi… anticiper sur la semaine ». Tests rouges d'abord (`web/tests/test_v5_service.py`, parcours
  navigateur `test_parcours_v5.py` aux formats 430 × 932 et 375 × 812 : remonter deux semaines, planifier un repas
  jeudi prochain et le voir dans Semaine, exporter une période qui mêle passé et futur) :
  - **Naviguer dans le temps** depuis l'écran du jour : bandeau semaine (L M M J V S D, les jours de « Copier
    vers… ») qu'on fait glisser d'une semaine à l'autre ; flèches ‹ › de part et d'autre de l'anneau ; balayage
    horizontal du jour ; la date ouvre le **calendrier du mois** (nouvel écran) ; « Aujourd'hui » à un toucher.
    Un point par jour : rien, noté (point plein), cible atteinte (coche menthe), prévu (anneau creux), et le mot
    pour les lecteurs d'écran. Changer de jour n'empile rien dans l'historique ; la date et le bandeau suivent le
    doigt tout de suite, les données ensuite (seule la dernière lecture partie s'affiche). Jours passés :
    consultation et modification ; jours à venir (13 jours devant, comme les copies) : planification.
  - **Repas prévus** : un aliment ou une copie pour un jour à venir est prévu (`journal.prevu`) : trait pointillé
    et « prévu », « C'est prévu. » au lieu de « C'est noté. », aucun moment fêté, rien dans la série, les récents
    ni les habituels. Le jour venu, il compte (c'est le journal du jour) et une carte demande doucement « Tu as
    bien mangé ça ? » : « Oui », ou « Modifier » (quantités corrigées dans le repas, « C'est bien ça »). « Oui »
    s'annule juste après (« Annuler » du bandeau, comme une copie) : les lignes redeviennent prévues.
  - **Vue Semaine refaite** : du lundi au dimanche, ‹ › ou balayage pour la semaine d'avant et d'après (jusqu'à
    la fin de la semaine prochaine) ; barres (pointillées pour un jour prévu), moyenne des jours passés notés,
    puis sept cartes avec les repas de chaque jour et « Copier… » pour en reprendre un un autre jour (le bandeau
    « Annuler » se pose sur la Semaine, qui montre la semaine de la copie).
  - **Q2 de la relecture v4** (décision Jarvis, « la meilleure expérience utilisateur ») : lipides 1 g par kg de
    poids visé, glucides pour le reste (avant : lipides à 35 % de la cible) ; réglables dans Moi → Objectif, en
    automatique, en grammes ou en % de la cible ; la protéine passe d'abord (lipides et glucides plafonnés au
    reste) ; l'infobulle « Comment Merlin calcule » l'explique. `PUT /api/macros`.
  - **Q3** : « Remplacer » et « Révoquer » le jeton Apple Santé demandent une confirmation qui dit la conséquence
    (« l'iPhone n'enverra plus rien tant que… ») ; « Garder le jeton » est l'action principale.
  - **Données complètes** : une fonction de service unique, `service.journal(donnees, uid, du, au)`, rend chaque
    jour d'une période (repas et lignes, macros mangées et visées, poids et pesées, énergie active et au repos,
    pas, point du bandeau) ; `GET /api/journal?du=&au=`, `GET /api/semaine?lundi=` et l'export passent par elle (le
    serveur MCP du lot 4 l'appellera aussi). Export : passé et futur, colonne « Prévu », troisième feuille Excel
    « Jours », CSV des jours (`quoi=jours`), aperçu qui compte les lignes prévues et les jours.
  - API : `POST /api/journal/confirmer`, `PATCH /api/journal/<id>` (quantité ; corriger confirme la ligne),
    `POST /api/journal` accepte un jour jusqu'à 13 jours devant (avant : demain au plus). Schéma de la base :
    version 6 (`journal.prevu`, `profil.macros` ; les lignes déjà notées pour un jour à venir deviennent prévues).
    Service worker : coquille `merlin-coquille-v8`.
  - Règle de Meddy du 27/11 (« ne jamais s'éloigner de la maquette ») : captures 430 × 932 de chaque nouvel écran
    posées à côté de l'écran de la maquette v3 (`preuves/lot-web-v5/captures/maquette/`) ; écarts corrigés (texte
    des repas prévus aligné, moyenne de la Semaine centrée, une seule action principale quand « Tu as bien mangé
    ça ? » est posée). Cibles de 44 px au moins sur les écrans touchés : onglets, pastilles, « i » et « Retirer »
    gardent leur dessin et gagnent une zone de toucher ; champs des quantités et des dates, case de l'export à
    44 px ; jours du bandeau et du calendrier à 45 px en 375 de large.
  - Place : la tête du jour (date et bandeau, 92 px) tient avec l'invitation et sa flèche vers le « + » sur
    aujourd'hui et un jour passé vides : l'anneau du jour passe de 250 à 224 px jusqu'à 960 px de haut et de 180
    à 156 px jusqu'à 860 px ; les puces d'état vides ne gardent plus leur marge. La date tient sur une ligne à 375
    px (relecture `t_465fa83e`, I3, voir « Corrigé »). Reste ouvert (m4 de la relecture) : sur un jour à venir
    vide, la puce « Jour à venir : tu prévois » ajoute une ligne et la pointe de la flèche passe sous le bas collé,
    de 13 px à 430 × 932 et de 27 px à 375 × 812 (mesuré, `preuves/lot-web-v5/correctifs_t_62705c22/`).
- 2026-11-27 — **Lot web v4** (demandes de Meddy du 27/11, carte `t_e2bdf0a5`, branche `lot-web-v4` partie de
  `retour-v3`), tests rouges d'abord (`web/tests/test_v4_repas.py`, `test_v4_sante.py`, `test_v4_hub.py`,
  `test_v4_couleurs.py`, et le parcours navigateur `test_parcours_v4.py` aux formats 430 × 932 et 375 × 812) :
  - **Reprendre un repas** (« réduire au maximum la saisie manuelle ») : sur un repas vide, en tête de la
    recherche, « Reprendre le midi d'hier », « Repas récents » (5 derniers repas distincts, contenu résumé,
    total kcal) et « Tes habituels » (même ensemble d'aliments au moins 2 fois sur 30 jours, quantités
    moyennes, « ×3 en 30 jours ») ; un toucher pour l'aperçu, quantités modifiables ligne par ligne, un
    second pour tout ajouter ; « Comme d'habitude ? », discrète, sur « C'est noté » après le premier
    aliment d'un repas qui ressemble à un habituel (« Annuler » retire alors le complément seul) ;
    « Copier ce repas vers… » sur un repas rempli : autre repas d'aujourd'hui, demain, ou plusieurs jours
    d'un coup (cases Lun → Dim, cette semaine et la suivante) pour le meal prep, bandeau « Annuler » juste
    après. Les copies recopient les valeurs enregistrées dans le journal. Carte qui se dédouble et poussière
    violette à la copie (0,7 s, une fois).
  - **Hub du jour** : sous l'anneau, six pastilles arrondies à pictogramme dessiné (protéines, lipides,
    glucides consommés / visés ; dépense active ; pas ; poids du jour) ; vides, discrètes (« — ») et elles
    invitent (« relier Apple Santé », « touche pour peser ») ; doré pour la dépense, orangé doux
    (`--orange` #f4a259, nouveau jeton) pour les pas, lavande (`--lavande` #ddd7fb) pour les macros,
    menthe à l'atteinte ; texte nuit seulement, contrastes vérifiés par test, règles v3 inchangées.
    Chiffres qui montent, pastilles qui se remplissent, scintillement à l'atteinte : < 1 s, une fois,
    coupés par « réduire les animations ». Cibles des lipides (35 % de la cible, Anses) et des glucides
    (le reste) : hypothèse à confirmer par Meddy.
  - **Écran Poids** (depuis la pastille, ou Moi → Poids) : poids actuel, moyenne 7 jours et tendance,
    courbe à main levée sur 30 ou 90 jours, progression vers l'objectif (« −3,4 kg sur −10 »), pesée du
    jour en un geste ; le jalon doré de chaque kilo (v3) est repris.
  - **Pont Apple Santé** : `POST /api/sante` (format « REST API » de Health Auto Export, JSON v2, ou corps
    simple d'un raccourci iOS), jeton propre à l'utilisateur créé dans Moi → Apple Santé (montré une fois,
    gardé haché, remplaçable, révocable ; jamais le cookie de session) ; le poids reçu devient la pesée du
    jour, sans doublon, la saisie manuelle prime. Procédure pas à pas dans le README.
  - Schéma de la base : version 5 (ajouts seulement : `pesee.origine`, `journal.copie_de`, tables
    `sante_jour`, `sante_jeton`, `sante_reception`). Service worker : coquille `merlin-coquille-v5`.
  - Pour que le hub tienne avec l'invitation et sa flèche vers le « + » : jusqu'à 960 px de haut (430 × 932
    compris), les lignes des repas du jour passent de 52 à 44 px ; jusqu'à 860 px (375 × 812, 390 × 844),
    l'anneau du jour passe de 220 à 180 px. La ligne « 0 / 139 g prot. » sous l'anneau devient la pastille
    des protéines (mêmes `#prot` et `#prot-cible`).
- 2026-11-27 — Demandes de Meddy du 27/11 (carte `t_2bfb73d1`), un test rouge d'abord pour chacune
  (`web/tests/test_parcours_retour.py`, aux formats 430 × 932 et 375 × 812) :
  - **Retour en arrière partout** (« j'aimerai pouvoir revenir en arrière à chaque fois ») : un bouton
    « ‹ Retour » sur chaque écran, onglets Jour, Semaine et Moi compris ; il n'est caché que sur le premier
    écran de la session (le jour, l'ouverture avant le réglage, la connexion, l'écran hors ligne au
    lancement), où rien n'est derrière. Les onglets s'empilent : « ‹ » ramène à l'écran d'avant (le jour,
    ou l'onglet quitté) ; sur Semaine ou Moi sans rien derrière, au jour. « C'est parti » à la fin du
    réglage aussi : le jour garde un retour vers la cible. Chaque entrée de l'historique garde le jour et
    le repas affichés (un jour ouvert depuis la semaine revient tel quel).
  - Le balayage depuis le bord gauche et le retour du système (`history.back`) marchent sur tous ces
    écrans, et ferment ce qui est posé dessus : bulle d'aide (comptée vue), moments, feuille « Comment
    Merlin calcule » (qui a maintenant son entrée d'historique : le retour la ferme sans quitter l'écran).
    Un balayage qui part d'un curseur règle la valeur, pas un retour.
  - **Jamais hors de l'appli par le retour** : une entrée « garde » sous le premier écran ; le retour du
    système y arrive, ferme ce qui est ouvert et revient aussitôt. **Aucune saisie perdue** : texte tapé
    dans le réglage (même pas encore valable, « 250 » cm), quantité et repas choisis pour un aliment
    (repris si on y revient pendant l'ajout, même clé d'ajout), filtres de l'export, valeur tapée dans Mes
    infos (enregistrée à la sortie du champ, faite avant de cacher l'écran).
  - **Après « C'est noté »**, le retour mène à l'écran d'où l'ajout est parti (le jour, ou le détail du
    repas), plus à la recherche ni à la quantité ; « Annuler » aussi.
  - **« C'est noté » invite à continuer le repas** (« pas de motion qui m'invite à ajouter un nouvel
    aliment ») : action principale « + Ajouter un autre aliment au midi » (violet, léger rebond et
    poussière qui s'échappe du « + », une fois, moins d'une seconde, coupés par « réduire les
    animations »), qui rouvre la recherche sur le même repas, champ vide et clavier ouvert ; action
    secondaire « Terminer le midi », vers le jour ; au-dessus, le résumé du repas (aliments, quantités,
    total). Trois aliments d'affilée au même repas sans repasser par le jour.
  - **Repas vide : Merlin a faim** : à la place de « Rien pour l'instant. », un dessin original au trait
    (`web/static/illustrations/merlin_faim.svg` : Merlin assis en tailleur, assiette vide, ventre qui
    gargouille, une larme, chapeau qui glisse ; 132 px de haut, texte alternatif), « Merlin a faim… » et
    un seul bouton, « + Ajouter un aliment », qui ouvre la recherche sur ce repas ; le chapeau s'affaisse
    une fois à l'arrivée (0,7 s). Le logo n'est ni touché ni repris (aucun tracé commun, vérifié par le
    test). Le dessin est dans la coquille hors ligne (service worker `merlin-coquille-v4`).
  - Détail d'un repas non vide : « + Ajouter à ce repas » reste visible en bas, même quand la liste défile
    (bas collé à l'écran). Le « + » et les onglets du jour, de la semaine et de Moi aussi : à 375 × 812, les
    onglets du jour sortaient déjà de l'écran avant cette carte.
  - Jour : « ‹ » se place sur la ligne de la date. Sur les écrans de 860 px de haut au plus (375 × 812,
    390 × 844), l'anneau passe de 250 à 220 px (nombre de 68 à 60 px) : la journée vide tient sans défiler
    et la flèche dessinée vers le « + » n'est plus cachée par le bas de l'écran (vu à 375 × 812, test
    rouge d'abord).

### Corrigé
- 2026-11-27 — **Relecture en aveugle du lot web v5** (`t_465fa83e`, carte de correction `t_62705c22`, branche
  `lot-web-v5`), un test rouge d'abord pour chaque point (`web/tests/test_parcours_v5_relecture.py`, aux formats
  430 × 932 et 375 × 812 ; 390 × 844 en plus pour la tête du jour) :
  - **I1, balayage perdu** : un balayage commencé pendant que les données du jour (de la semaine, du mois)
    arrivaient était perdu et laissait le contenu décalé de quelques pixels : le rendu remplaçait l'élément sous le
    doigt (pastilles, repas, cartes, jours du mois), qui, sorti de la page, ne faisait plus remonter la suite du
    toucher jusqu'à la zone balayée. La suite et la fin du geste s'écoutent maintenant sur l'élément touché lui-même
    (MDN, `Touch.target`) : le geste va au bout et le contenu revient à sa place, sur le jour, le bandeau, la
    Semaine et le calendrier.
  - **I2, double toucher du jeton Apple Santé** : après « Créer », « Remplacer » ou « Révoquer », le bas de l'écran
    ne répond à rien pendant 0,6 s (`inert`) : le second toucher ne tombe plus sur « Révoquer » (qui cachait le
    nouveau jeton, montré une seule fois) ni sur « Créer » (qui en recréait un après « Révoquer ») ; une création
    déjà en route n'en lance pas une seconde.
  - **I3, tête du jour à 375 px** : « Aujourd'hui » recouvrait le chevron de la date (le toucher ramenait à
    aujourd'hui) et la date passait sur deux lignes ; à 430 px, le chevron d'une date longue (« Dimanche 13
    septembre ») était aussi couvert de 3 px. La date tient sur une ligne : elle reste au centre tant qu'elle tient,
    se décale entre « ‹ Retour » et « Aujourd'hui » sinon, et prend la première forme qui tient (« Mercredi 30
    septembre », « Mer. 30 septembre », « Mer. 30 sept. » : 375 et 390 px avec les deux boutons) ; le nom du bouton
    reste la date entière (VoiceOver). Vérifié pour la plus longue date de l'année, avec et sans « ‹ Retour ».
  - **I4, cible tapée trop tôt** : « En % », 30, Entrée avant le retour de l'écriture du mode : la valeur était lue
    dans l'ancien mode et refusée (« Lipides : de 1 à 1 000 g. »). La saisie lit le mode affiché ; les écritures
    des macros partent l'une après l'autre, dans l'ordre des gestes, et seule la réponse de la dernière s'affiche.
    La valeur tapée s'affiche tout de suite ; sous les réglages, « Enregistrement… » tant qu'une écriture est en
    route, « Enregistré » quand la dernière est revenue (comme Mes infos). Le parcours
    `test_parcours_v5.CiblesDesMacros` lisait la base dès l'affichage de 60 g, avant le retour de l'écriture (rouge
    dans la seconde passe entière de cette carte) : il attend maintenant « Enregistré ».
  - **m1** : « Oui » de « Tu as bien mangé ça ? » en panne : le bouton se touche de nouveau. **m2** : lecture d'un
    jour en panne : la date dit le jour demandé, rien d'un autre jour ne reste dessous (anneau à « — », pastilles et
    repas cachés), toucher le jour dans le bandeau le relit. Le message d'erreur du jour est en haut, sous le
    bandeau, toujours en vue (il était sous le bas collé), sans place quand il est vide. **m3** : la carte « Tu as
    bien mangé ça ? » met le repas et ses calories en tête, le résumé dessous sur deux lignes au plus (il était
    coupé, les calories masquées). **m6** : changer de jour retire le bandeau « Oui … [Annuler] » d'un autre jour.
  - Restent ouverts : m4 (flèche de l'invitation d'un jour à venir vide sous le bas collé, voir « Place » du lot
    web v5) et m5 (« C'est bien ça » écrit les quantités une à une : une panne au milieu laisse le repas à moitié
    confirmé, un second toucher répare). La question Q1 de la relecture (un repas prévu jamais confirmé compte une
    fois son jour passé) attend Meddy : rien n'a changé là-dessus.
  - Non corrigé, antérieur au lot (vu sur `d61c784`) : `test_navigateur.Parcours.test_1_parcours_complet` s'arrête
    parfois 30 s sur « Que Merlin calcule » (o3 de la relecture) ; rejoué seul sur `a513ec2`, 1 fois sur 8 ; cause
    non établie (preuves `lot-web-v5/correctifs_t_62705c22/`, `LISEZMOI.md`).
  - Coquille hors ligne `merlin-coquille-v9`.
- 2026-11-27 — Report de `retour-v3` (`main` à `52ca668` : borne de l'historique, brouillon d'un réglage fini)
  dans le lot web v4 (carte `t_d4dd7ad8`, branche `lot-web-v4-report` partie de `lot-web-v4` à `f85ad6a`) :
  les deux branches réunies ; l'écran « Copier vers… » s'empile par la borne comme les autres (`pousse`,
  `remplace`, ancre de pile). Coquille hors ligne `merlin-coquille-v7`, au-dessus des deux (v6 du lot web v4,
  v5 de la borne). Dans la même carte, les mineurs n1 à n3 de la relecture en aveugle `t_1a4091cb` (bloc de la
  copie et du bandeau), un test rouge d'abord pour chacun (`web/tests/test_parcours_v4_report.py`, aux formats
  430 × 932 et 375 × 812) :
  - **n1, « Copier » touchable avant le changement d'écran** : le bouton redevenait touchable dès la réponse,
    quelques ms avant le retour au repas (popstate) ; un second toucher à cet instant copiait une seconde fois.
    Après une copie réussie qui quitte l'écran, le verrou et le bouton coupé tiennent jusqu'au changement d'écran.
  - **n2, « ‹ Retour » pendant une copie en route** : la copie se faisait, l'appli reculait d'un écran de plus
    et le bandeau « Annuler » disparaissait. Plus de retour de plus : on reste sur l'écran choisi (repas, ou
    jour), le bandeau s'y pose, le jour se relit. Reste, sur ce chemin seulement : le bandeau arrive sur un
    écran déjà affiché et pousse ses lignes de sa hauteur (72 px, mesuré aux deux formats,
    `sonde_arrivee_n2`) ; sur le chemin ordinaire, il est posé avant que le repas s'affiche.
  - **n3, lignes qui remontaient au départ du bandeau** (72 px, 8 s après une copie ; et quand « Copie
    annulée », moins haut, le remplaçait) : un doigt qui visait « Retirer » d'une ligne retirait la suivante.
    Le bandeau s'efface en gardant sa place tant que l'écran reste affiché ; « Copie annulée » garde la hauteur
    du bandeau qu'il remplace ; tout part au changement d'écran.
  - **Écran Poids, pesée notée qui disparaissait** (vu en jouant la suite sur le correctif : `PoidsUnJourPasse`
    rouge une fois à 375 × 812, verte seule) : la lecture partie à l'arrivée sur l'écran, servie avant « Noter »
    et livrée après la relecture qui le suit, remettait l'ancien poids. Seule la réponse de la dernière lecture
    partie s'affiche (test rouge d'abord, `LectureDuPoidsEnRetard`).
- 2026-11-27 — Relecture en aveugle `t_578495a7` du lot web v4 (3 importants, 9 mineurs ; carte de correction
  `t_9ad0a9e6`), un test rouge d'abord pour chacun (`web/tests/test_parcours_v4_relecture.py` aux formats
  430 × 932 et 375 × 812, `web/tests/test_v4_relecture.py`) :
  - **I1, un double toucher copiait deux fois** (« Ajouter au midi » d'un repas repris, second toucher de sa
    carte, « Compléter », « Copier sur 4 jours » : 4 lignes au lieu de 2, et sur plusieurs jours deux retours
    qui effaçaient le bandeau « Annuler »). Un geste = une copie : le bouton touché est coupé pendant l'appel
    et tout autre geste de copie est ignoré tant qu'il dure.
  - **I2, réponse perdue** : « Pas de réseau : rien n'est copié » alors que la copie était arrivée, puis un
    nouvel essai qui doublait (clé de lot neuve). La clé de lot reste celle de la copie en cours (mêmes lignes,
    mêmes repas visés) jusqu'à sa réussite : le serveur rend les lignes déjà copiées ; le message dit « la
    copie est peut-être faite […] rien ne sera copié deux fois ».
  - **I3, bandeau sur « ‹ Retour »** pendant 8 s (et sur le titre ; toucher refusé). Le bandeau se pose dans
    l'écran, sous le titre : il ne couvre ni le « ‹ », ni le titre, ni une action du bas.
  - **m1** : à 375 px, « 201 / 139… » et la coche des protéines coupée. Jusqu'à 400 px de large, pastilles
    resserrées : trois chiffres de chaque côté et la coche tiennent.
  - **m2** : « Comme d'habitude ? » dépliée montrait deux actions principales ; « Compléter le soir » devient
    secondaire (bordure, texte nuit sur la carte crème).
  - **m3** : un entier géant (400 chiffres, identifiant ≥ 2^63) rendait 500 avec une trace, sur
    `/api/sante`, `/api/repas/copier`, `/api/journal/retirer`, et (vu en corrigeant) `/api/journal`,
    `/api/pesees`, `/api/profil` : 400, ou valeur écartée et comptée (Santé).
  - **m4** : format simple du raccourci, l'unité écrite était ignorée (« 185 lb » lu 185 kg, « 2000 kJ »
    lu 2000 kcal, « 8,432 » lu 8 pas) : unité connue convertie, autre unité écartée et comptée, milliers à
    l'anglaise lus pour les pas, énergie ambiguë écartée ; README et en-tête de `sante.py` accordés.
  - **m5** : un réglage refait le jour d'une pesée reçue de Santé laissait deux pesées : la pesée du réglage
    remplace celle de Santé.
  - **m6** : sur un jour passé, la pastille vide du poids disait « touche pour peser » et la pesée partait sur
    aujourd'hui : elle dit « voir mon poids », et l'écran Poids « Pesée d'aujourd'hui ». Vu en corrigeant :
    une pesée tapée pendant le chargement de l'écran Poids était remplacée à l'arrivée des données ; elle
    reste.
  - **m7** : résumé « 4 jours : du sam. 28 nov. au mer. 2 déc. » avec un dimanche non coché : les jours
    cochés sont nommés, « du … au … » seulement pour trois jours ou plus qui se suivent ; « Demain », coché
    par défaut, laisse la place au premier jour coché à la main.
  - **m8** : « Resting Energy » → « Basal Energy Burned », nom de la doc officielle de Health Auto Export
    (« Supported Data and Metrics »), dans le README et l'écran Apple Santé.
  - **m9** : « Annuler » de « C'est noté » retirait l'entrée à annuler avant l'appel : après un échec, le
    second « Annuler » retirait le premier aliment au lieu du complément, ou une seule ligne d'un repas
    repris. L'entrée ne part qu'une fois retirée ; le bouton est coupé pendant l'appel.
  - Coquille hors ligne `merlin-coquille-v6`.
- 2026-11-27 — Relecture en aveugle `t_b8039a3d` du retour partout ci-dessus (1 important, 1 mineur ; carte
  `t_5c9986a8`), un test rouge d'abord pour chacun (`web/tests/test_parcours_retour_borne.py`) :
  - **I1, historique sans borne** : chaque onglet empilait une entrée, sans limite ; Chromium en garde 50
    par onglet (Firefox aussi, WebKit 100) et élague les plus vieilles, la garde d'abord. Au 50e écran
    empilé, un rechargement laissait l'appli vide, le passage de minuit depuis un repas ne faisait rien
    puis « ‹ » ne répondait plus, et au fond de la pile « ‹ » restait affiché sans effet. Borne retenue :
    40 écrans empilés au plus au-dessus du premier (43 entrées à Merlin au plus, garde et feuille
    comprises). À la borne, la pile est refaite tout de suite, sans traversée, au-dessus d'une nouvelle
    garde : le premier écran puis les 20 derniers, le nouveau compris ; « ‹ » sur Semaine et Moi mène
    toujours à l'écran d'avant, et un ajout commencé sous la borne revient toujours à son écran de départ.
    Chaque entrée porte la marque de sa pile : une entrée laissée derrière (ou écrite par une version
    d'avant), atteinte par la liste de l'historique du navigateur, repart comme une page neuve. Après 60
    changements d'onglet : rechargement et minuit ramènent au jour, chaque « ‹ » affiché mène quelque
    part, le retour ne sort pas de l'appli. Coquille hors ligne `merlin-coquille-v5`.
  - **m1, brouillon réécrit** : après le premier réglage, revenir en arrière depuis le jour à travers les
    questions réécrivait un brouillon en base. Un réglage fini qu'on ne fait que retraverser n'en écrit
    plus ; une valeur changée en chemin s'écrit (et rouvre le réglage) ; « Refaire le réglage » et un
    réglage repris au lancement s'écrivent comme avant.
- 2026-11-27 — Relecture en aveugle `t_51495c29` des correctifs ci-dessous (1 important, 2 mineurs), un
  test rouge d'abord pour chacun (`web/tests/test_parcours_relecture_v3_suite.py`, `test_recherche.py`) :
  - **N1, cercle hors de l'écran** : le cercle de m7 (1,56 fois la largeur du nombre) sortait de l'écran
    dès 2 000 kcal sur les téléphones de 375 à 393 px, et la page devenait plus large que l'écran
    (moyenne « 2 050 kcal » à 390 px : cercle de −5 à 395 px). Le trait étant un ovale, le cercle prend
    sa place en hauteur et serre le nombre en largeur (`inset:-.45em -17% -.5em`, moyenne `-20.5%`) ; la
    taille du nombre suit la largeur de l'écran (`min(88px, …)`, `min(64px, …)`) pour que le plus large à
    4 chiffres et son cercle tiennent jusqu'à 320 px ; une moyenne à 5 chiffres passe plus petite
    (classe `long`). Pleine taille gardée à partir de 380 px de large (à 375 px : 87 px au lieu de 88).
    Mesuré de 320 à 480 px, de 61 à 8 888 (et 88 888 kcal) : cercle dans l'écran, page jamais plus large,
    trait à 2,5 px au moins de chaque chiffre, aucun texte voisin touché.
  - **n1, dates de l'export** : à 375 et 390 px, l'année était coupée (« 10/28/202 »). Chaque date prend
    au moins 180 px : sous 426 px d'écran, « au » passe sous « Du » ; date entière, « × » de 46 px gardé.
    Non vérifié sur Safari iOS (pas de WebKit ici), qui dessine le champ de date à sa façon.
  - **n2, recherche en anglais** : une fiche « fruit ou légume » marquait tout son groupe de même tête,
    et des légumineuses sèches USDA crues passaient en tête (« lentils » : « Lentils, raw », parce que
    « Lentils, sprouted, raw » est classée dans les légumes). Les fruits et légumes d'une tête se classent
    maintenant entre eux (cru d'abord), ses autres fiches entre elles (cuit d'abord) : « lentils » donne
    les lentilles cuites en tête des fiches USDA. Sur le vrai catalogue, des 2 910 mots des têtes où se
    mêlent fruits et légumes et autres fiches, 16 changent dans leurs 6 premiers résultats, tous anglais
    (« beans » : haricots cuisinés au four en tête, comme avant la décision du 26/11, au lieu des haricots
    verts crus) ; aucun mot français.
- 2026-11-26 — Relecture du lot web v3 (`t_7c6e5b36` : I1, m1 à m9), défauts trouvés par la relecture
  `t_90b9cb28` sur les mêmes écouteurs (H1, H2, m1) et décision de Meddy du 26/11 sur l'ordre de la
  recherche. Un test rouge d'abord pour chacun (`web/tests/test_parcours_relecture_v3.py`,
  `test_recherche.py`, `test_lancer.py`, `catalogue/tests/test_portions.py`) :
  - **I1, H2, m1 (`t_90b9cb28`), Mes infos** : « × » puis sortie sans frappe laissait le champ vide, et
    le champ suivant échouait (« Poids : entre 30 et 300. », rien d'enregistré) ; poids vidé au clavier
    puis quitté notait une pesée à l'ancien poids. La sortie de chaque champ est maintenant jugée contre
    la valeur enregistrée, plus par `change` (qu'une valeur posée par script ne déclenche pas) : vidé
    puis quitté, la valeur revient, aucun envoi ; un autre champ vide ne bloque pas l'enregistrement.
    Inchangé : « × » puis nouvelle valeur, un envoi ; focus gardé après « × » ; Entrée sans frappe note
    la pesée ; même poids ressaisi après une frappe aussi.
  - **H1** : un appui sur « × » qui ne finit pas en clic (doigt qui glisse, défilement : `pointercancel`)
    laissait la garde posée, et les saisies suivantes du champ ne s'enregistraient plus. L'appui lève sa
    garde à `pointercancel` (ou 400 ms après un `pointerup` sans clic) et fait la sortie en attente.
  - **Q1, ordre de la recherche** : cuit d'abord, sauf fruits et légumes, cru d'abord. Règle appliquée
    au groupe source : Ciqual « fruits, légumes, légumineuses et oléagineux » (les légumineuses sèches
    y sont « sèches », la règle ne change rien pour elles), USDA « Vegetables and Vegetable Products » et
    « Fruits and Fruit Juices ». « pomme » : pomme crue, puis séchée, puis pommes de terre ; « carotte »
    : crue en tête ; « saumon », « riz », « poulet » inchangés.
  - **m1** : les exemples en gris de la taille et de l'âge (3,91:1, couleur du navigateur) prennent un
    jeton : `--brume` sur nuit, `--encre-douce` sur crème.
  - **m2** : recherche en erreur, plus de lignes fantômes ni de « Recherche… » sous le message.
  - **m3** : classement des marques coupé par le budget avant la lecture des fréquences : ordre par
    longueur seule, maintenant rendu `partiel: true` ; la recherche suivante relit les fréquences.
    Docstring corrigée (l'exception des mots très fréquents vaut aussi pour « cho »).
  - **m4** : un libellé de portion qui contient `<` ou `>` est écarté à la construction ; README : les
    portions en ml ne s'affichent pas tant que le catalogue est tout en base `100g`.
  - **m5** : « × » sur les dates de l'export.
  - **m6** : bulles passées aussi au clavier (Entrée, Échap, Espace) et lues dans la zone vivante polie ;
    curseur du poids et du poids visé : `aria-valuetext` « aucun poids saisi » tant que le champ est vide.
  - **m7** : le cercle dessiné ne coupe plus les chiffres ni le texte voisin (mesuré caractère par
    caractère à 61, 336 et 1 845 kcal et sur la cible du jour).
  - **m8** : `--env` qui nomme un fichier absent : une ligne sur stderr, démarrage « sans compte » gardé.
  - **m9** : quantité vidée, compteur de calories et de protéines à « — ».
- 2026-11-26 — Deux mineurs de la relecture `t_a59a7747` (suite de la relecture v2, approuvée), un test
  rouge d'abord pour chacun (`web/tests/test_parcours_suite_v2.py`, `test_gis_reel.py`) :
  - **M1, Entrée sans frappe** : dans « Mes infos », focus dans le poids puis Entrée sans rien taper ne
    notait plus la pesée du jour (seule la sortie du champ après frappe comptait). Entrée vaut de
    nouveau validation (`web/static/app.js`, écouteur `keydown`) : un envoi, pas de doublon le même jour.
    Inchangé : focus sans frappe puis Tab ou toucher ailleurs, rien ; un seul envoi par sortie, poids
    changé compris ; taille, âge et poids visé à valeur égale n'écrivent rien, même avec Entrée.
  - **M2, essai avec la vraie bibliothèque** : quand la CSP de Merlin refusait `gsi/client`, Chromium
    rend la raison `csp`, rangée avec les pannes de réseau : l'essai se sautait. `bouton_reel` en fait
    maintenant un échec (raison `csp`, ou violation `script-src` qui nomme le script). Le saut reste
    pour le réseau absent et les réponses de Google autres que 200 ; un script jamais demandé reste un
    échec. Tests sans appel extérieur : page servie avec sa CSP privée de `gsi/client`, réponse 500,
    script jamais demandé.
- 2026-11-26 — Recherche d'aliments plus rapide et mieux ordonnée (test d'interface de Jarvis : « saumon »
  1,2 s, « skyr » 0,7 s, « Saumon fumé » avant les saumons cuits), `web/merlin_web/recherche.py` :
  - **Ordre** : pour une requête d'un seul mot, parmi les génériques d'un même aliment (même tête de nom,
    avant la virgule), les cuits passent devant le cru et le fumé, à condition qu'une version crue ou
    fumée existe. « saumon » donne d'abord grillé/poêlé, vapeur, rôti/cuit au four, puis Saumon fumé.
    L'ordre est inchangé pour plusieurs mots. Effet à valider sur les fruits : « pomme » met les pommes
    cuites en tête, puis les pommes de terre cuites.
  - **Vitesse** : à froid, le temps partait en pages lues au hasard dans le fichier de 2,1 Go. bm25 lisait
    la longueur de chaque fiche correspondante, et la jointure par clé lisait 3 pages par fiche.
    Maintenant :
    - les longueurs sont gardées en mémoire (4,8 Mo, chargées en arrière-plan en 3 à 6 s ; bm25 de
      SQLite en attendant) ;
    - la fréquence des mots est lue dans `fts5vocab` (table temporaire d'une connexion `mode=ro`), et
      bm25 est recalculé en Python : même ordre que FTS5 sur 20 requêtes sur 21 ;
    - les fiches sont lues par rowid, avec retour à la clé si l'index et `aliment` sont désalignés ;
    - 6 fils de lecture, utilisés seulement quand le cache du système est froid ;
    - les génériques sont retrouvés par dichotomie.
    `catalogue.db` n'est pas modifié.
  - Mesures sur le catalogue réel, cache du système vidé (médiane de 3) : « saumon » 1 564 → 170 ms,
    « skyr » 953 → 113 ms, « poulet » 2 248 ms (partiel) → 235 ms, les 14 requêtes témoin sous 240 ms.
    Au chaud : médiane 29–116 ms → 8–56 ms. Les produits de marque affichés sont identiques à avant
    (20 requêtes, limites 30 et 60).
  - Tests : `test_recherche.py` (ordre cuit/cru, chemin rapide = bm25 de SQLite, lecture parallèle,
    rowid désalignés) et `test_recherche_vitesse.py` (catalogue réel : médiane au chaud < 300 ms, au plus
    7 000 pages lues ; sauté sans le catalogue). `test_api.test_chercher` attend encore « Saumon fumé »
    (`ciqual:26036`) en tête pour « saumon » : à passer à `ciqual:26037`.
- 2026-11-26 — Suite de la relecture des correctifs du lot web v2 (carte `t_757f96fc`, approuvée, un
  mineur nouveau et un doute), un test qui reproduit chaque point avant son correctif
  (`web/tests/test_parcours_suite_v2.py`, `test_gis_reel.py`) :
  - **R1, écran de connexion sur une page à CSP stricte** : deux chemins y menaient sans rechargement
    (session perdue pendant le réglage puis retour du système ; session expirée, lancement hors ligne
    puis « Réessayer » sur la copie du service worker) ; la vraie bibliothèque y faisait 3 violations
    et un G de 334 px, et la connexion tentée était refusée faute de nonce. L'écran décide maintenant à
    son entrée : page qui bloque les styles en ligne, rechargée hors session une fois ; encore bloquée
    (réseau absent), message et bouton « Recharger », sans boucle ni bouton déformé. Vraie
    bibliothèque sur D et F : 0 violation, bouton de taille normale.
  - **R2, même poids ressaisi un autre jour sur l'iPhone** : le pavé décimal n'a pas de touche Entrée et
    quitter le champ sans changer la valeur ne déclenche pas `change` ; la pesée est notée à la sortie
    du champ dès qu'une frappe a eu lieu depuis le focus. Un focus sans frappe n'écrit rien ; un seul
    envoi par sortie.
  - **R5** : `test_gis_reel.py` se saute avec sa raison quand le script de Google ne se charge pas, au
    lieu d'échouer.
- 2026-11-26 — Relecture en aveugle du lot web v2 (carte `t_df0e01a1`, 3 importants, 12 mineurs), un
  test qui reproduit chaque point avant son correctif (`web/tests/test_relecture_v2.py`,
  `test_parcours_relecture_v2.py`, `test_gis_reel.py`) :
  - **N1, recherche** : les produits réellement à 0 kcal (eau, thé, soda zéro) ne sont plus écartés ;
    une fiche à 0 kcal ne passe derrière que si ses macros manquent ou la contredisent. Catalogue réel :
    « eau » 15 marques à 0 kcal et 0 g sur 15 (0 avant, dont « Eau Cristaline » à 570 kcal), « evian »
    20 sur 28 (0 avant).
  - **N2, compte Google** : `MERLIN_GOOGLE_PROPRIETAIRE` obligatoire (le serveur refuse de démarrer
    sans elle) ; seule cette adresse reprend l'utilisateur 1 ; toute adresse hors de la liste est refusée.
  - **N3, CSP et vraie bibliothèque Google** : la page servie hors session en mode Google laisse passer
    les styles en ligne que `gsi/client` injecte (`style-src 'unsafe-inline'`, cette page seulement ;
    scripts toujours stricts) ; la page ouverte en session garde la CSP stricte, et l'appli recharge
    entièrement la page à la déconnexion et à la session perdue. Essai automatisé avec la vraie
    bibliothèque (`MERLIN_GIS_REEL=1`, identifiant factice) : 0 violation, bouton de taille normale.
  - m1 nonce obligatoire ; m2 nonces signés (HMAC, heure d'émission), plus rien à évincer ; seuls les
    nonces consommés sont gardés jusqu'à leur expiration.
  - m3 un réessai de la même clé avec une quantité, un repas ou un jour modifiés met la ligne à jour ;
    la même clé pour un autre aliment répond 409.
  - m4 CSV : saut de ligne et `＝ ＋ － ＠` pleine chasse neutralisés (liste OWASP actuelle) ; identifiant
    de source en `="…"`, lu en texte par Excel (zéro de tête gardé). Q4 `.xlsx` : valeur exacte au format
    `0.0`, la somme des cellules égale le total.
  - m5 et m11, recherche : regroupement par produit avant la coupe (60 produits distincts, 6 fiches par
    produit) ; budget partagé entre requête classée et requête de secours sans classement, fiches Ciqual
    et USDA écartées dans l'index (`substr(cle,1,4)='off:'`). Mesures à froid (cache vidé) sur le
    catalogue réel : « ice cream » 3,41 s et 0 marque → 2,24 s et 15 marques ; « poulet » 3,30 s,
    0 marque → 2,18 s, 15 ; « cheese » 3,14 s, 0 → 2,20 s, 15 ; « coca cola » 13 → 23 marques ; à chaud
    0,1 à 0,2 s comme avant.
  - m6 Mes infos : même poids ressaisi noté (une pesée par jour au plus pour un même poids), pesée datée
    du jour du téléphone (demain accepté, comme le journal), champs bloqués jusqu'à l'arrivée du profil ;
    schéma en version 4 : le poids déjà au profil devient la première pesée.
  - m7 une pesée ne supprime plus le brouillon d'un réglage en cours. m8 l'infobulle se ferme au retour
    du système. m9 caractères de contrôle échappés dans le journal du serveur. m10 l'écran d'un repas
    resté ouvert après minuit revient au jour qui commence. m12 une base d'une version plus récente est
    refusée (code 2), jamais remise à la version du code.

### Ajouté
- 2026-11-26 — Lot web v3, direction artistique de Meddy (« editorial hand-drawn wellness app », « playful
  minimalism ») : couleurs sémantiques en jetons CSS uniques (nuit, crème, violet ; menthe, doré, corail,
  bleu clair pour le signal), contrastes WCAG recalculés et mesurés sur chaque texte affiché
  (`tests/test_couleurs.py`, `tests/test_parcours_v3.py`) ; titres Kosko soulignés à la main, cercles autour
  des chiffres clés, flèches et coches en SVG (`static/traits/`), texture de papier sur la crème ; une
  illustration originale au trait par question du réglage (balance, mètre, chaussure, cible, chapeau).
  Huit moments décidés par le serveur (`merlin_web/moments.py`) : la cible sort du chapeau, « Bien
  commencé », protéines atteintes, cible du jour à ± 5 % (anneau menthe qui scintille), dépassement en
  bandeau corail sans reproche, pesée et jalon de chaque kilo perdu (pluie d'étoiles dorée), séries de
  3, 7 et 30 jours, bilan du lundi en une carte. Moins de 2 s, toucher pour passer, coupés par « réduire
  les animations ». Logo inchangé.
- 2026-11-26 — Test d'interface de Jarvis et demandes de Meddy (« l'interface doit m'inviter à cliquer ») :
  réglage sans valeur inventée (champs vides avec un exemple, « Suivant » désactivé tant que la valeur
  manque, poids pré-rempli seulement par une vraie pesée), texte d'aide sous les champs, bouton « Effacer »
  (×, 46 px, garde le focus, n'enregistre rien) dans les douze champs, invitation et flèche dessinée vers
  le « + » quand la journée est vide, chevron et « + ajouter » sur les repas, trois bulles à la première
  ouverture (vues une fois, ne bloquent aucun toucher), lignes fantômes dès la frappe, phrase de la cible
  (« par jour pour atteindre 77 kg vers le … ») et étape suivante, portions usuelles de la source et
  dernière quantité notée (`/api/aliment`, `/api/code`), scan par la caméra arrière sur Safari iOS avec le
  décodeur local (cadre de visée, éclair et vibration à la lecture, repli sur la saisie).
- 2026-11-26 — `web/scripts/lancer.sh` (Python `/opt/data/venvs/merlin` ou `MERLIN_PYTHON`, réglages
  `MERLIN_ENV` ; tests `web/tests/test_lancer.py`) : le serveur lit lui-même ses réglages de service
  (`/opt/data/.config/merlin/web.env`, option `--env`), lus comme du texte ; en service, il tournait
  « sans compte » faute d'identifiant Google dans son environnement.
- 2026-11-26 — Portions usuelles (pot, tranche, c. à soupe…) quand la source les donne (demande de
  Meddy) :
  - `catalogue/merlin_catalogue/portions.py` et la sous-commande `python -m merlin_catalogue portions`.
    Elle produit un fichier séparé `portions.db` : tables `portion` (clé du catalogue, libellé, quantité,
    unité g ou ml, source) et `meta` (date, nom, taille et version des fichiers bruts, licences). La
    construction passe par un fichier temporaire du même dossier, puis `os.replace`. En cas d'échec ou
    si aucune portion n'est lue, l'ancien fichier reste. Rien n'est écrit dans `catalogue.db` ni
    `merlin.db`.
  - Sources : Open Food Facts (`serving_size` et `serving_quantity`, ligne gardée seulement si le texte
    contient une quantité en g ou ml égale au nombre, car l'export ne donne pas l'unité), USDA Branded
    (`servingSize`, `householdServingFullText`), SR Legacy et Foundation (`foodPortions`). Ciqual n'en
    donne pas.
  - Garde-fous : quantité de 1 à 2000, au plus 4 portions par aliment sans doublon, libellé nettoyé de
    60 caractères au plus. « 100 g » tout seul et les conversions USDA (oz, lb) sont écartés. Les
    mesures courantes sont traduites (cup → tasse, tbsp → c. à soupe, tsp → c. à café, slice → tranche,
    serving → portion, RACC → portion de référence…) ; le reste garde le texte d'origine.
  - Côté web : `web/merlin_web/portions.py`, `Portions(chemin).lire(cle)` rend au plus 4 portions
    triées par quantité. Lecture seule (`mode=ro`), sûre entre fils, rouverte si le fichier est
    reconstruit, liste vide si le fichier manque ou est illisible. Pas encore branché dans le serveur.
  - Construit sur les données réelles (`/opt/data/merlin_data/db/portions.db`) : 79 Mo, 4 min 17 s,
    1 695 548 portions pour 1 692 315 aliments (OFF 1 264 729, USDA Branded 421 316, SR Legacy 9 130,
    Foundation 373). Exemples : yaourt Nestlé « 1 pot (125 g) », vinaigre de riz « 1 c. à soupe
    (15 ml) », « 1 tranche, épaisse (43 g) ».
  - Tests : `catalogue/tests/test_portions.py` (13) et `web/tests/test_portions.py` (6).
- 2026-11-26 — Lecteur de codes-barres pour Safari iOS (pas de `BarcodeDetector`), sans CDN :
  - `@zxing/library` 0.23.0 (Apache-2.0, module UMD pur JS) servie en local :
    `web/static/vendor/zxing/zxing.min.js`, copie exacte de `umd/index.min.js` de l'archive npm, dont
    l'empreinte `dist.integrity` (sha512) et la signature du registre ont été vérifiées. Ni `eval`, ni
    `new Function`, ni WebAssembly : la CSP reste `script-src 'self'`. Licences (avec `ts-custom-error`
    3.3.1, MIT, inclus dans le module) et provenance dans `web/static/vendor/zxing/PROVENANCE.md`.
  - `web/static/lecteur-code.js` : `window.MerlinCode = { pret, lire(source) }`. Source : canvas ou vidéo ;
    rend les chiffres lus (EAN-13, EAN-8, UPC-A, UPC-E, `TRY_HARDER`) ou `null`, sans erreur quand il n'y a
    pas de code. Il charge ZXing lui-même, avec une empreinte SRI (sha384), s'il est absent. Pas encore
    branché dans `app.js`.
  - Manifeste pour OSV-Scanner et `failles` : `web/dependances-js/package.json` et `package-lock.json`
    (verrou npm produit sans installation ni script). Ils sont hors de `static/`, que le serveur sert.
    OSV-Scanner : 3 paquets, aucune faille ; `failles porte --actif merlin-web` : code 0. Manifeste cité
    à l'inventaire des failles (actif `merlin-web`).
  - Test navigateur `web/tests/test_lecteur_code.py` sous la vraie CSP. Un EAN-13 (3017620422003) dessiné
    selon la norme est lu depuis un canvas, à l'envers et depuis une `<video>`. Un canvas vide ou une
    clé fausse rendent `null`. Le test couvre aussi le chargement paresseux et exige 0 violation de CSP et
    0 erreur de console.
- 2026-11-26 — Lot web v2 (retours de Meddy après son premier essai sur iPhone) :
  - **Retour arrière partout** : une entrée d'historique par écran (`pushState`/`popstate`), bouton
    « ‹ Retour » sur chaque écran hors onglets, balayage depuis le bord gauche (départ ≤ 24 px,
    déplacement > 70 px). Le réglage garde ses valeurs quand on revient à une question.
  - **Données sauvegardées côté serveur** : brouillon du réglage (`/api/brouillon`) écrit à chaque
    changement et relu au lancement (l'appli reprend à la question où elle s'était arrêtée) ; écran
    « Mes infos » (poids, taille, âge, sexe, activité, objectif, poids visé modifiables à tout moment,
    cible recalculée) ; pesées datées (table `pesee`, `/api/pesees`).
  - **Compte Google** (Google Identity Services, bouton officiel, mode redirect) : jeton RS256 vérifié
    côté serveur avec PyJWT + cryptography (`aud`, `iss`, `exp`, `email_verified`, nonce, double cookie
    `g_csrf_token`) ; session par cookie `__Host-merlin` (HttpOnly, Secure, SameSite=Lax) ; le premier
    compte reprend les données de l'utilisateur 1 (corrigé depuis : seule l'adresse du propriétaire) ;
    comptes isolés. Actif seulement si `MERLIN_GOOGLE_CLIENT_ID` est posé ; liste d'adresses permises
    `MERLIN_GOOGLE_EMAILS`. Aucun secret
    client. Dépendances épinglées avec empreintes (`web/requirements.txt`), OSV-Scanner et
    `failles porte` à 0, actif `merlin-web` inscrit à l'inventaire des failles.
  - **Export filtré** (Moi → Exporter) : période (du / au, 7 j, 30 j, tout), repas, texte, source ;
    CSV pour Excel français (UTF-8 avec BOM, `;`, virgule décimale, JJ/MM/AAAA) ou classeur `.xlsx`
    écrit avec la bibliothèque standard (feuilles Journal et Pesées, en-têtes figés, filtre auto) ;
    totaux par jour en option ; feuille de partage de l'iPhone (Fichiers, Mail…).
  - **Effets** (demande de Meddy du 26/11) : poussière qui s'échappe du « + », traînée d'étoiles sur le
    curseur des grammes, anneau qui scintille quand la cible est atteinte (± 5 %), pluie d'étoiles à la
    pesée et à la fin du réglage, lueur sous le doigt sur les boutons principaux. Moins d'une seconde,
    transform et opacity seulement, coupés si « réduire les animations », jamais sur le logo ; l'ajout
    n'attend plus que 200 ms (380 avant).
- 2026-11-26 — Lot web : web app Merlin installable sur l'iPhone (PWA), dossier `web/`, Python standard
  sans dépendance. Écrans de la maquette v3 (palette, police Kosko embarquée, logo servi tel quel depuis
  `design/Merlin_Logo.svg`) : réglage en 5 questions (poids ; taille, âge, sexe ; activité ; objectif ;
  poids visé), calcul magique et « Voir le calcul », aujourd'hui (reste, protéines, matin, midi, soir,
  collation), ajout par recherche ou code-barres (caméra si `BarcodeDetector`, sinon saisie), quantité,
  « C'est noté » avec annulation, détail d'un repas (retirer une ligne), 7 derniers jours, Moi (export
  JSON). Étincelles à l'ajout et chiffre qui redescend, coupés si « réduire les animations ».
  Infobulle « Comment Merlin calcule » (fermée par défaut) avec ses sources, liens vérifiés le 26/11.
- Cible du jour (`web/merlin_web/calcul.py`, consigne de Meddy du 26/11) : métabolisme de base
  Mifflin-St Jeor × coefficient d'activité (1,2 ; 1,375 ; 1,55 ; 1,725 ; 1,9), déficit borné à 1 % du
  poids par semaine (7 700 kcal/kg), arrondi seulement à l'affichage. Réglages à confirmer : rythme par
  défaut 0,75 %/sem., plancher 1 500 kcal (homme) / 1 200 kcal (femme), surplus 0,25 %/sem.,
  protéines 1,8 g/kg, poids visé refusé sous un IMC de 18,5.
- Données de l'utilisateur dans une base séparée (`merlin.db`, WAL), colonne `user_id` partout ; une
  ligne de journal copie nom, source, licence, version et valeurs pour 100 g au moment de l'ajout.
- Recherche de la web app : génériques (Ciqual, USDA Foundation et SR Legacy) en mémoire, produits de
  marque par l'index plein texte ; ordre Ciqual, USDA génériques, OFF vendus en France, USDA Branded,
  autres OFF ; mot entier avant préfixe ; budget de 3 s par requête. Sur la base réelle : 0,2 à 0,4 s
  (la requête du lot 1 prenait 4 à 7 s pour « poulet » ou « lait »).
- Serveur : écoute sur la boucle locale seulement (Tailscale sert le port 8740), hôtes autorisés,
  Origin vérifié et JSON obligatoire en écriture, CSP stricte, journal sans requête ni aliment.
- PWA : manifest, icônes rendues du logo (`web/outils/icones.py`), service worker (coquille hors ligne,
  données jamais en cache).
- Connexions SQLite prêtées par une réserve bornée (un fil par requête ne laisse pas de connexion
  ouverte), délai de 30 s sur les sockets ; après un refus 403 ou 421 la connexion est fermée
  (« Connection: close ») pour qu'un corps non lu ne soit pas relu comme une nouvelle requête.
- Tests : 55 tests unitaires (calcul, données, recherche, API) et 2 parcours Playwright (ajout complet,
  code-barres, hors ligne, animations réduites, zéro erreur de console).
- 2026-11-26 — Lot 1, catalogue : modèle canonique d'aliment (valeurs pour 100 g, absence = `None`),
  lecture des valeurs de table (`traces`, `< x`, virgule décimale), validation des codes-barres
  (clé de contrôle EAN/UPC), connecteurs Ciqual 2025 (XML), USDA FoodData Central (JSON lu en flux)
  et Open Food Facts (CSV), contrôles de cohérence, base locale SQLite FTS5 rechargeable lot par lot,
  recherche sans accents avec Ciqual en tête, ligne de commande, script de chargement complet.
- Architecture cible (ARCHITECTURE.md), maquette v3 et logo (`design/`).

### Corrigé
- 2026-11-26 — Relecture en aveugle du lot web (carte t_0ec388e2), chaque point reproduit par un test :
  - I1 : un ajout fait le lendemain matin partait sur la veille si l'appli dormait sur un autre écran
    que le jour ; le jour « aujourd'hui » suit maintenant minuit sur tous les écrans.
  - I2 : la recherche des marques écartait des produits OFF vendus en France (coupe à 400 par bm25
    avant le classement) et montrait des doublons et des fiches à 0 kcal ; deux requêtes (vendus en
    France avec marque et calories, puis toutes sources), regroupement nom + marque, fiches sans marque
    ou à 0 kcal derrière, mot de 2 lettres cherché en mot entier (« lu »).
  - M1 message sous un poids refusé ; M2 connexion fermée si un corps annoncé n'est pas lu ; M3 400 au
    lieu de 500 (dates hors 2000-2100, date visée au-delà de 10 ans), ajout au plus demain ; M4 réponse
    JSON avec ligne d'état sur une requête mal formée ; M5 « ta journée est déjà sous le plancher » au
    lieu de « plancher appliqué » ; M6 « recherche trop longue » ; M7 `-wal` du catalogue tronqué après
    un chargement, `ouvrir_lecture` n'écrit plus rien ; M8 clé d'idempotence par ajout (réessai sans
    doublon), saisie gardée quand le réseau coupe ; M9 test des animations réduites indépendant.
- Catalogue : « database is locked » pendant un chargement (constat du 26/11 sur la carte du lot 1).
  `stockage.ouvrir` passe la base en WAL avec un délai d'attente de 30 s ; nouvelle connexion de
  lecture seule `stockage.ouvrir_lecture` (`query_only`) ; test qui lit pendant un chargement.
- Contrôle d'énergie : seuil porté à 910 kcal / 100 g (graisses pures à 902 kcal selon l'USDA).
- USDA : glucides « par différence » légèrement négatifs (≥ −1 g) ramenés à 0.
