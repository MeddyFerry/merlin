/* Merlin — web app (PWA). Aucune bibliothèque : DOM, fetch, service worker.
   Les textes venus du catalogue (noms de produits) passent toujours par textContent.
   Navigation : une entrée d'historique par écran (pushState/popstate), onglets compris, donc le retour du
   système, le bouton « ‹ Retour » et le balayage depuis le bord gauche suivent le même chemin ; une entrée
   « garde » sous le premier écran : le retour n'y fait pas sortir de l'appli (demande de Meddy du 27/11) ;
   40 écrans empilés au plus au-dessus du premier, sous le plafond d'historique des navigateurs (relecture
   t_b8039a3d, I1). */
"use strict";
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const REPAS = ["matin", "midi", "soir", "collation"];
  const NOMS_REPAS = { matin: "Matin", midi: "Midi", soir: "Soir", collation: "Collation" };
  const ETAPES = ["poids", "taille", "activite", "objectif", "cible"];
  // écrans qui peuvent ouvrir une session : au fond de la pile, rien n'est derrière eux (pas de « ‹ »)
  const PREMIERS = ["jour", "ouverture", "connexion", "horsligne"];
  const AU_REPAS = { matin: "au matin", midi: "au midi", soir: "au soir", collation: "à la collation" };
  const LE_REPAS = { matin: "le matin", midi: "le midi", soir: "le soir", collation: "la collation" };
  const BORNES = { poids_kg: [30, 300], taille_cm: [120, 230], age: [18, 100], poids_vise_kg: [30, 300] };
  const TYPES_EXPORT = { csv: "text/csv", xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" };
  const RAISONS = {
    jeton: "Google n'a pas pu confirmer ton identité (jeton refusé).",
    expire: "La connexion a expiré : recommence.",
    email: "Ton adresse e-mail n'est pas vérifiée par Google.",
    compte: "Ce compte Google n'est pas autorisé sur ce Merlin.",
    cles: "Les clés de Google sont injoignables pour l'instant : réessaie.",
    nonce: "Cette connexion a déjà servi ou vient d'une autre page : recommence.",
    csrf: "La connexion n'est pas partie de Merlin : recommence depuis le bouton.",
  };
  const CIRC = 704;
  const reduit = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  const nf0 = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 0 });
  const nf1 = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 });
  const nf2 = new Intl.NumberFormat("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 3 });
  const ent = (v) => (v == null ? "—" : nf0.format(Math.round(v)));
  const dec = (v) => (v == null ? "—" : nf1.format(v));
  const attente = (ms) => new Promise((ok) => setTimeout(ok, ms));
  // Champs texte à clavier décimal : la virgule française est acceptée (Safari iOS).
  const lire = (input) => {
    const t = String(input.value || "").replace(/\s/g, "").replace(",", ".");
    return /^\d+(\.\d+)?$/.test(t) ? parseFloat(t) : NaN;
  };
  // bouton « Effacer » (×) d'un champ : visible dès qu'il y a quelque chose à effacer (test d'interface du 26/11)
  const majEffacer = (input) => {
    const b = input && input.id ? document.querySelector(`[data-efface="${input.id}"]`) : null;
    if (b) b.hidden = !input.value;
  };
  // curseur d'un grand champ du réglage : champ vide, sa position n'est qu'un repère, pas une valeur à annoncer
  // (relecture t_7c6e5b36, m6 : le lecteur d'écran disait « 80 » sans rien de saisi)
  const CURSEURS = { poids: ["poids-curseur", "aucun poids saisi"], vise: ["vise-curseur", "aucun poids visé saisi"] };
  const majCurseur = (input) => {
    const [id, vide] = (input && CURSEURS[input.id]) || [];
    const c = id && document.getElementById(id);
    if (!c) return;
    if (input.value.trim()) c.removeAttribute("aria-valuetext");
    else c.setAttribute("aria-valuetext", vide);
  };
  const ecrit = (input, v) => {
    input.value = v == null ? "" : String(v).replace(".", ",");
    majEffacer(input);
    majCurseur(input);
    majReglage();
  };
  const dansBornes = (cle, v) => Number.isFinite(v) && v >= BORNES[cle][0] && v <= BORNES[cle][1];

  const etat = {
    session: { mode: "sans_compte", connecte: true },
    profil: null,
    // aucune valeur inventée (test d'interface du 26/11) : les champs restent vides tant que rien n'est tapé ;
    // le poids n'est pré-rempli que par une vraie pesée (profil) ou par ce que l'utilisateur a déjà tapé (brouillon)
    reglage: { poids_kg: null, taille_cm: null, age: null, sexe: "homme", activite: null, objectif: null, poids_vise_kg: null },
    apercu: null, // calcul affiché avant enregistrement
    date: null, // jour affiché, AAAA-MM-JJ (heure locale du téléphone)
    jour: null,
    aliment: null,
    quantite: 100,
    repas: null,
    repasForce: null,
    derniere: null,
    animerDe: null,
    repasOuvert: null,
    ecran: null,
    sortieGoogle: false,
    rechargee: false, // page déjà rechargée pour l'écran de connexion (pas de boucle quand le réseau manque)
    exportPret: false,
    suitAujourdhui: true, // le jour affiché suit la date du téléphone tant qu'on n'a pas choisi un autre jour
    repasChoisi: false,
    idAjout: null, // clé d'idempotence de l'ajout en cours (un réessai ne double pas la ligne)
    scintilleVu: null,
    fichier: null,
    revelation: false, // moment 1 en cours de lancement (fin du réglage)
    bilan: null, // moment 8 : { lundi } une fois la carte du lundi demandée dans ce lancement
    bilanFerme: null, // lundi dont la carte a été fermée
    quantiteTouchee: false, // quantité choisie à la main : la dernière quantité arrivée après ne l'écrase pas
    derniereQuantite: null,
    // retour en arrière (demande de Meddy du 27/11) : rien de ce qui est en cours de saisie ne se perd
    avantAjout: null, // position, dans l'historique, de l'écran d'où l'ajout est parti (jour ou repas)
    saisiePortion: null, // quantité et repas choisis pour un aliment, repris si on y revient pendant l'ajout
    saisies: {}, // texte tapé dans un champ du réglage, même pas encore valable (« 250 » cm), repris au retour
    // réglage en cours (refait depuis Moi, repris, ou une valeur changée) : ses questions s'écrivent au brouillon ;
    // un réglage fini qu'on ne fait que retraverser par le retour n'en écrit pas (relecture t_b8039a3d, m1)
    reglageOuvert: false,
    // lot web v4
    hub: null, // dernières valeurs et remplissages du hub montrés (les chiffres montent depuis elles)
    hubScintille: new Set(), // « jour:pastille » qui ont déjà scintillé dans ce lancement
    annulables: [], // ce que « Annuler » de « C'est noté » retire, du plus récent au plus ancien
    habitude: null, // « Comme d'habitude ? » proposé après le premier aliment d'un repas
    copie: null, // « Copier ce repas vers… » en cours : source, repas visé, jours cochés, semaine affichée
    poidsPeriode: 30, // courbe du poids : 30 ou 90 jours
    // lot web v5
    points: new Map(), // lundi → { jour: point } du bandeau semaine (vide, rempli, atteinte, prevu), relu à chaque passage
    semaineLundi: null, // semaine affichée par l'onglet Semaine (null : celle d'aujourd'hui)
    calendrierMois: null, // mois affiché par le calendrier (AAAA-MM-01)
    toast: null, // copie qu'on peut encore annuler : { ids }
    lotCopie: null, // clé de lot de la copie en cours, gardée jusqu'à sa réussite : { cle, lot } (relecture v4, I2)
  };

  // ---------- outils
  const deuxChiffres = (n) => String(n).padStart(2, "0");
  const local = (d = new Date()) => `${d.getFullYear()}-${deuxChiffres(d.getMonth() + 1)}-${deuxChiffres(d.getDate())}`;
  const aujourdhui = () => local();
  const ilYa = (jours) => { const d = new Date(); d.setDate(d.getDate() - jours); return local(d); };
  const dateFr = (iso, opts) => new Date(`${iso}T12:00:00`).toLocaleDateString("fr-FR", opts);
  const majuscule = (s) => s.charAt(0).toUpperCase() + s.slice(1);
  const plusJours = (iso, n) => { const d = new Date(`${iso}T12:00:00`); d.setDate(d.getDate() + n); return local(d); };
  const lundiDe = (iso) => plusJours(iso, -((new Date(`${iso}T12:00:00`).getDay() + 6) % 7));
  // comme le serveur : on planifie jusqu'au dimanche de la semaine prochaine, vu d'un lundi (13 jours devant)
  const JOURS_DEVANT = 13;
  const dernierJour = () => plusJours(aujourdhui(), JOURS_DEVANT);
  const LETTRES = ["L", "M", "M", "J", "V", "S", "D"];
  const dateLongue = (iso) => dateFr(iso, { weekday: "long", day: "numeric", month: "long" });
  // Jour affiché. « Aujourd'hui » posé reste aujourd'hui même si l'appli dort par-dessus minuit (relecture I1).
  const poseDate = (d) => { etat.date = d; etat.suitAujourdhui = d === aujourdhui(); };
  function suitLeJour() {
    if (!etat.suitAujourdhui || etat.date === aujourdhui()) return false;
    etat.date = aujourdhui();
    etat.repasForce = null; // repas choisi depuis l'écran d'un repas : c'était celui de la veille (relecture v2, m10)
    return true;
  }
  const nouvelId = () => (crypto.randomUUID ? crypto.randomUUID()
    : [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, "0")).join(""));
  const el = (tag, attrs = {}, ...enfants) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === "class") e.className = v;
      else if (k === "texte") e.textContent = v;
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v);
    }
    for (const x of enfants) if (x != null) e.append(x);
    return e;
  };
  const erreur = (nom, texte) => { const e = $(`[data-erreur="${nom}"]`); if (e) e.textContent = texte || ""; };

  class HorsLigne extends Error {}
  class NonConnecte extends Error {}

  async function requete(methode, chemin, corps, signal) {
    const opts = { method: methode, headers: { Accept: "application/json" }, cache: "no-store", signal };
    if (corps !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(corps);
    }
    let r;
    try {
      r = await fetch(chemin, opts);
    } catch (e) {
      if (e.name === "AbortError") throw e;
      throw new HorsLigne("réseau");
    }
    if (r.status === 401) { etat.session.connecte = false; throw new NonConnecte("connexion requise"); }
    return r;
  }
  async function api(methode, chemin, corps, signal) {
    const r = await requete(methode, chemin, corps, signal);
    let data = null;
    try { data = await r.json(); } catch { /* corps vide */ }
    if (!r.ok) {
      const err = new Error((data && data.erreur) || `erreur ${r.status}`);
      err.statut = r.status;
      throw err;
    }
    return data;
  }

  // Exécute une action ; réseau absent → écran hors ligne ; session perdue → connexion ;
  // autre erreur → message dans l'écran.
  const action = (fn, zone) => async (...a) => {
    try {
      if (zone) erreur(zone, "");
      await fn(...a);
    } catch (e) {
      if (e instanceof HorsLigne) montre("horsligne");
      else if (e instanceof NonConnecte) demarre();
      else if (e.name !== "AbortError" && zone) erreur(zone, e.message);
    }
  };

  // ---------- navigation : une entrée d'historique par écran
  // Retour partout (demande de Meddy du 27/11) : chaque écran s'empile, onglets compris ; « ‹ », le balayage depuis
  // le bord gauche et le retour du système suivent le même chemin (history.back). Chaque entrée garde le jour et le
  // repas affichés. Sous le premier écran, une entrée « garde » : y revenir ramène au premier écran, l'appli ne se
  // quitte pas par le retour. La feuille « Comment Merlin calcule » a son entrée : le retour la ferme sans toucher à
  // l'écran dessous (ni rechargement ni saisie perdue).
  const ENTREES = {};
  // chaque écran s'ouvre en haut ; sans cela, le navigateur remet après coup la position de défilement de
  // l'entrée et le « ‹ » de l'écran retrouvé peut être hors de l'écran
  if ("scrollRestoration" in history) history.scrollRestoration = "manual";
  // Borne (relecture t_b8039a3d, I1) : un onglet garde au plus 50 entrées d'historique dans Chromium et Firefox, 100
  // dans WebKit, et le navigateur élague les plus vieilles, la garde d'abord ; au-delà, la position notée dépasse
  // l'historique réel et rechargement, minuit et « ‹ » ne mènent plus nulle part. Merlin n'empile donc jamais plus
  // de PROFONDEUR écrans au-dessus du premier (au plus 43 entrées à lui : la garde, 41 écrans, la feuille). À la
  // borne, la pile est refaite sur-le-champ, sans traversée, au-dessus d'une nouvelle garde : le premier écran, puis
  // les DERNIERS derniers écrans, le nouveau compris. Les entrées d'avant restent sous cette garde, hors de portée du
  // retour, et sont les premières élaguées par le navigateur.
  const PROFONDEUR = 40, DERNIERS = 20;
  // pile : entrée de chaque position (miroir de l'historique de cette page) ; ancre : marque de la pile vivante,
  // portée par chacune de ses entrées ; interne : traversée lancée par Merlin ; couche : la feuille est ouverte,
  // avec son entrée ; attendu : traversée en route (versRacine, « C'est noté »)
  const nav = { pos: 0, attendu: null, pile: [], ancre: nouvelId(), couche: false, retireCouche: false,
    depuisGarde: false, interne: false };
  const garde = () => ({ merlin: 1, garde: 1, pos: -1, ancre: nav.ancre });
  let gardeArrivee = 0; // jusqu'à quand l'écran qui arrive reste inerte (afficher ; relecture t_ca680d84, m6)
  const entree = (id, plus = {}) => ({ merlin: 1, ancre: nav.ancre, pos: nav.pos, ecran: id,
    date: etat.suitAujourdhui ? null : etat.date, repas: etat.repasOuvert, ...plus });
  // une entrée de plus au-dessus de l'écran affiché ; l'entrée courante remplacée ; le miroir suit l'historique
  function pousse(id, plus) {
    nav.pos += 1;
    const e = entree(id, plus);
    history.pushState(e, "");
    nav.pile.length = nav.pos;
    nav.pile[nav.pos] = e;
  }
  function remplace(id, url) {
    const e = entree(id);
    history.replaceState(e, "", url);
    nav.pile[nav.pos] = e;
  }
  // À la borne : nouvelle garde sur l'entrée courante, puis le premier écran et les écrans les plus récents,
  // renumérotés (la feuille, posée sur un écran gardé, ne l'est pas) ; l'écran d'où l'ajout en cours est parti suit.
  function refaitPile() {
    const gardees = [[0, nav.pile[0] || { merlin: 1, ecran: racine(), date: null, repas: null }]];
    for (let i = Math.max(1, nav.pos - (DERNIERS - 2)); i <= nav.pos; i++) {
      if (nav.pile[i] && !nav.pile[i].couche) gardees.push([i, nav.pile[i]]);
    }
    const depart = etat.avantAjout;
    etat.avantAjout = null;
    nav.ancre = nouvelId();
    history.replaceState(garde(), "", "/");
    nav.pile = [];
    gardees.forEach(([i, e], n) => {
      const c = { ...e, ancre: nav.ancre, pos: n };
      history.pushState(c, "", "/");
      nav.pile[n] = c;
      if (i === depart) etat.avantAjout = n;
    });
    nav.pos = gardees.length - 1;
  }
  // Entrée d'une pile laissée derrière (sous la garde d'une pile refaite, ou écrite par une version d'avant),
  // atteinte par la liste de l'historique du navigateur : elle devient la garde d'une pile neuve, dont le premier
  // écran est celui qu'elle montrait, s'il peut l'être (sinon le premier écran de la session).
  function reancre(s, interne) {
    nav.attendu = null;
    nav.couche = false;
    nav.retireCouche = false;
    nav.depuisGarde = false;
    if (!interne) fermeCouches();
    if ($("#infobulle").open) cacheFeuille();
    nav.ancre = nouvelId();
    history.replaceState(garde(), "", "/");
    if (s && s.ecran) {
      poseDate(s.date || aujourdhui());
      if (s.repas) etat.repasOuvert = s.repas;
    }
    const id = ecranValide(s && s.ecran ? s.ecran : racine());
    nav.pos = -1;
    nav.pile = [];
    pousse(id);
    afficher(id);
  }
  const racine = () => {
    if (etat.session.mode === "google" && !etat.session.connecte) return "connexion";
    return etat.profil ? "jour" : "ouverture";
  };
  // Écran qu'on peut vraiment montrer (après un rechargement, le contexte en mémoire a disparu).
  function ecranValide(id) {
    if (!$(`.screen[data-id="${id}"]`) || id === "horsligne") return racine();
    if (etat.session.mode === "google" && !etat.session.connecte) return "connexion";
    if (id === "connexion" || id === "ouverture") return racine();
    if (ETAPES.includes(id)) return id;
    if (!etat.profil) return racine();
    if (id === "portion" && !etat.aliment) return "ajout";
    if (id === "ajoute" && !etat.derniere) return "jour";
    if (id === "repas" && !etat.repasOuvert) return "jour";
    if (id === "copie" && !etat.copie) return "jour"; // après un rechargement, la copie en cours est perdue
    if (id === "aliment" && !etat.fiche) return etat.repasOuvert ? "repas" : "jour"; // lot web v6
    if (id === "photo" && !etat.photo) return "jour"; // la photo n'est jamais gardée : rien à reprendre
    return id;
  }
  // « ‹ » : partout où un écran est derrière ; au fond de la pile, sur un écran qui n'ouvre pas une session (Semaine,
  // Moi…), il ramène au premier écran ; la connexion n'a rien derrière elle (sans compte, tout y ramène)
  const peutRevenir = () => etat.ecran !== "connexion" && (nav.pos > 0 || !PREMIERS.includes(etat.ecran));
  function majRetour() {
    const b = $(`.screen[data-id="${etat.ecran}"] > .retour`);
    if (b) b.hidden = !peutRevenir();
    if (etat.ecran === "jour") poseTete(); // la date garde (ou rend) la place du « ‹ »
  }
  const couchesOuvertes = () => !!(bulle || groupe || $("#infobulle").open);
  // le retour ferme ce qui est posé sur l'écran : bulle d'aide (comptée vue, comme un toucher), moments
  function fermeCouches() {
    passeBulle();
    finGroupe(groupe);
  }
  function afficher(id) {
    // champ quitté par un changement d'écran (retour sans « OK ») : sa sortie se fait ici, avant que l'écran ne se
    // cache, quel que soit le navigateur (Mes infos enregistre la valeur tapée ; rien ne se perd)
    const actif = document.activeElement;
    const ecranActif = actif && actif.closest && actif.closest(".screen");
    if (ecranActif && ecranActif.dataset.id !== id && actif.matches("input, select")) actif.blur();
    // la feuille ne reste pas sur l'écran suivant (relecture v2, m8) ; son entrée d'historique reste derrière
    const info = $("#infobulle");
    if (info && info.open) { ouvreur = null; nav.couche = false; cacheFeuille(); }
    if (etat.ecran === "portion" && id !== "portion" && id !== "ajoute") noteSaisiePortion();
    // lot web v4 : le bandeau d'une copie reste sur l'écran où il est posé ; le jeton Santé, montré une fois, ne
    // reste pas dans la page quand on quitte son écran
    const bandeau = $("#toast");
    if (!bandeau.hidden && bandeau.dataset.ecran !== id) retireToast();
    if (id !== "sante") cacheJeton();
    finCopieQuitte(id);
    // lot web v6 : le menu d'un aliment et la recherche du scan ne restent pas sur un autre écran ; la photo quitte
    // la page quand on quitte son écran
    for (const d of [$("#menu-aliment"), $("#photo-cherche")]) if (d && d.open) d.close();
    if (id !== "photo") oubliePhoto();
    if (id !== "aliment" && etat.ecran === "aliment" && id !== "repas") etat.fiche = null;
    for (const s of $$(".screen")) {
      const on = s.dataset.id === id;
      s.classList.toggle("on", on);
      s.style.transform = "";
      if (on && s.dataset.id === "calcul") {
        // moment 1 : la révélation se joue à la fin du réglage seulement ; revenir sur l'écran montre le chiffre posé
        s.classList.remove("calcul");
        s.classList.toggle("fini", !etat.revelation);
        void s.offsetWidth;
        s.classList.add("calcul");
      }
    }
    etat.ecran = id;
    // un écran qui arrive sous le doigt juste après un geste (« Enregistrer au … ») ne répond pas tout de suite
    // (relecture t_ca680d84, m6 ; même garde que l'écran Santé, relecture t_465fa83e, I2)
    const reste = gardeArrivee - performance.now();
    if (reste > 0) {
      const s = $(`.screen[data-id="${id}"]`);
      s.inert = true;
      setTimeout(() => { s.inert = false; }, reste);
    }
    majRetour();
    if (id !== "jour") retireBulle();
    for (const i of $$(`.screen[data-id="${id}"] input`)) majEffacer(i);
    if (id !== "scan") arreteCamera();
    // l'étape atteinte s'écrit au brouillon pendant un réglage en cours, pas pendant la traversée d'un réglage fini
    if (ETAPES.includes(id) && (!etat.profil || etat.reglageOuvert)) noteBrouillon();
    window.scrollTo(0, 0);
    const t = $(`.screen[data-id="${id}"] [tabindex="-1"]`);
    if (t) t.focus({ preventScroll: true });
    const fn = ENTREES[id];
    if (fn) action(fn, id)();
  }
  // mode : « pousser » (nouvelle entrée), « remplacer » (même entrée)
  function montre(id, { mode = "pousser" } = {}) {
    if (mode === "pousser" && etat.ecran === id) {
      remplace(id); // même écran, autre date (onglet Jour) : l'entrée suit
      return afficher(id);
    }
    if (mode === "pousser" && etat.ecran) {
      if (nav.pos >= PROFONDEUR) refaitPile(); // borne : jamais plus de PROFONDEUR écrans au-dessus du premier
      pousse(id);
    } else {
      remplace(id, location.pathname === "/" ? undefined : "/");
    }
    afficher(id);
  }
  const va = (delta) => { nav.interne = true; history.go(delta); };
  // Revient au fond de la pile en effaçant les écrans traversés (rechargement, passage de minuit).
  function versRacine(id) {
    if (nav.pos <= 0) { nav.pos = 0; return montre(id, { mode: "remplacer" }); }
    nav.attendu = { id };
    va(-nav.pos);
  }
  function retour() {
    if (nav.attendu) return; // un retour est déjà en route
    if ($("#infobulle").open) return cacheFeuille(); // la feuille d'abord : son entrée part avec elle
    fermeCouches();
    if (nav.pos > 0) va(-1);
    else if (peutRevenir()) montre(racine(), { mode: "remplacer" });
  }
  // « C'est noté » s'affiche tout de suite ; puis l'historique reprend juste au-dessus de l'écran d'où l'ajout est
  // parti : le retour y mène (demande de Meddy du 27/11, point 4), la recherche et la quantité ne sont plus derrière
  function noteAjoute() {
    const p0 = etat.avantAjout;
    if (p0 == null || p0 >= nav.pos) return montre("ajoute", { mode: "remplacer" });
    afficher("ajoute");
    nav.attendu = { pousser: "ajoute" };
    va(p0 - nav.pos);
  }
  window.addEventListener("popstate", (e) => {
    const s = e.state && e.state.merlin ? e.state : null;
    const interne = nav.interne;
    nav.interne = false;
    if (!s || s.ancre !== nav.ancre) return reancre(s, interne); // pile laissée derrière (borne, version d'avant)
    if (s.garde) {
      // sous le premier écran : le retour ferme ce qui est posé dessus, et l'appli reste ouverte
      if (!interne) { fermeCouches(); if ($("#infobulle").open) { nav.couche = false; cacheFeuille(); } }
      nav.depuisGarde = true;
      nav.pos = 0;
      history.forward();
      return;
    }
    const avant = nav.pos;
    nav.pos = s.pos;
    if (nav.depuisGarde) {
      nav.depuisGarde = false;
      if (s.ecran === etat.ecran && !s.couche) { nav.pile[nav.pos] = s; return majRetour(); }
    }
    if (nav.retireCouche) { // feuille fermée (« Fermer », voile, Échap) : son entrée est partie, l'écran reste
      nav.retireCouche = false;
      if (s.ecran === etat.ecran) return majRetour();
    }
    if (nav.attendu) {
      const a = nav.attendu;
      nav.attendu = null;
      if (a.pousser) { // l'écran est déjà affiché : son entrée remplace celles qu'on vient de quitter
        pousse(a.pousser);
        return majRetour();
      }
      return montre(ecranValide(a.id), { mode: "remplacer" });
    }
    if (nav.couche) {
      // retour du système, feuille ouverte : elle se ferme ; l'écran dessous ne se recharge pas (saisie gardée)
      nav.couche = false;
      cacheFeuille();
      if (s.ecran === etat.ecran && s.pos === avant - 1) return majRetour();
    }
    if (s.couche && s.ecran === etat.ecran) { // en avant, vers la feuille : elle se rouvre
      nav.couche = true;
      montreFeuille();
      return majRetour();
    }
    if (!interne) fermeCouches();
    poseDate(s.date || aujourdhui());
    if (s.repas) etat.repasOuvert = s.repas;
    const id = ecranValide(s.ecran);
    if (id !== s.ecran || s.couche) remplace(id);
    else nav.pile[nav.pos] = s;
    afficher(id);
  });

  // Balayage depuis le bord gauche (la PWA plein écran d'iOS n'a pas de bouton retour) : partout où « ‹ » mène
  // quelque part, et pour fermer ce qui est posé sur l'écran ; jamais depuis un curseur (glisser n'est pas revenir).
  let geste = null;
  const BORD = 24, SEUIL = 70;
  document.addEventListener("touchstart", (e) => {
    const t = e.touches[0];
    const surCurseur = e.target && e.target.closest && e.target.closest('input[type="range"]');
    geste = e.touches.length === 1 && t.clientX <= BORD && !surCurseur && (peutRevenir() || couchesOuvertes())
      ? { x: t.clientX, y: t.clientY, dx: 0, dy: 0, pos: nav.pos } : null;
  }, { passive: true });
  document.addEventListener("touchmove", (e) => {
    if (!geste) return;
    const t = e.touches[0];
    geste.dx = t.clientX - geste.x;
    geste.dy = t.clientY - geste.y;
    const ecran = $(".screen.on");
    if (Math.abs(geste.dy) > 60 && Math.abs(geste.dy) > geste.dx) { geste = null; if (ecran) ecran.style.transform = ""; return; }
    if (ecran && !reduit() && geste.dx > 0 && !$("#infobulle").open) ecran.style.transform = `translateX(${Math.min(geste.dx, 160) * 0.4}px)`;
  }, { passive: true });
  const finGeste = (valide) => () => {
    const g = geste;
    geste = null;
    const ecran = $(".screen.on");
    if (ecran) ecran.style.transform = "";
    if (valide && g && g.dx > SEUIL && Math.abs(g.dy) < 60 && g.pos === nav.pos) retour();
  };
  document.addEventListener("touchend", finGeste(true), { passive: true });
  document.addEventListener("touchcancel", finGeste(false), { passive: true });

  // ---------- magie
  function poussiere() {
    for (const c of $$("[data-poussiere]")) {
      if (c.dataset.ok) continue;
      c.dataset.ok = "1";
      for (let i = 0; i < +c.dataset.poussiere; i++) {
        const d = document.createElement("i");
        d.style.left = `${Math.random() * 100}%`;
        d.style.top = `${40 + Math.random() * 55}%`;
        d.style.animationDelay = `${Math.random() * 2.6}s`;
        c.append(d);
      }
    }
  }
  // ---------- effets (demande de Meddy du 26/11) : courts (< 1 s), couleurs lues dans les jetons CSS, transform et
  // opacity seulement ; aucun avec « réduire les animations », aucun sur un écran qui montre le logo ;
  // l'action n'attend jamais l'effet (les particules vivent dans <body>, par-dessus l'écran suivant).
  const jeton = (nom) => getComputedStyle(document.documentElement).getPropertyValue(nom).trim();
  const couleurs = (...noms) => noms.map(jeton);
  const VIOLETS = () => couleurs("--violet", "--violet-nuit", "--creme", "--info", "--violet-nuit");
  const DORES = () => couleurs("--dore", "--creme", "--dore", "--violet-nuit", "--dore");
  const MENTHES = () => couleurs("--menthe", "--creme", "--dore", "--menthe", "--info");
  // app.css est chargé avant ce script (feuille bloquante, script « defer ») : les jetons sont lisibles ici
  let PALETTE = VIOLETS();
  const palette = () => (PALETTE.every(Boolean) ? PALETTE : (PALETTE = VIOLETS()));
  const effetsPermis = () => !reduit() && !$(".screen.on .medaillon");
  function particule(classe, x, y, vars, couleur, parent = document.body) {
    const s = document.createElement("span");
    s.className = `effet ${classe}`;
    s.setAttribute("aria-hidden", "true");
    s.style.left = `${x}px`;
    s.style.top = `${y}px`;
    if (couleur) s.style.background = couleur;
    for (const [k, v] of Object.entries(vars)) s.style.setProperty(k, v);
    parent.append(s);
    setTimeout(() => s.remove(), 950);
    return s;
  }
  const hasard = (a, b) => a + Math.random() * (b - a);
  function etincelles(x, y, teintes = palette(), n = 22) {
    if (!effetsPermis()) return;
    for (let i = 0; i < n; i++) {
      const a = Math.random() * Math.PI * 2, d = hasard(40, 130);
      particule("etincelle", x, y, { "--dx": `${Math.cos(a) * d}px`, "--dy": `${Math.sin(a) * d - 30}px` },
        teintes[i % teintes.length]);
    }
  }
  // poussière qui s'échappe du « + » (ou du chapeau, à la fin du réglage)
  function poudre(bouton, n = 16, haut = false, teintes = palette()) {
    if (!effetsPermis()) return;
    const r = bouton.getBoundingClientRect();
    const y0 = haut ? r.top + r.height * 0.3 : r.top + r.height / 2;
    for (let i = 0; i < n; i++) {
      const a = hasard(-Math.PI * 0.95, -Math.PI * 0.05), d = hasard(30, haut ? 140 : 90);
      particule("poudre", r.left + r.width / 2 + hasard(-r.width * 0.25, r.width * 0.25), y0 + hasard(-8, 8),
        { "--dx": `${Math.cos(a) * d}px`, "--dy": `${Math.sin(a) * d}px` }, teintes[i % teintes.length]);
    }
  }
  // traînée d'étoiles derrière le pouce du curseur des grammes
  let derniereEtoile = 0;
  function trainee(curseur) {
    const t = performance.now();
    if (!effetsPermis() || t - derniereEtoile < 45) return;
    derniereEtoile = t;
    const r = curseur.getBoundingClientRect();
    const min = +curseur.min || 0, max = +curseur.max || 100;
    const x = r.left + ((curseur.valueAsNumber - min) / (max - min)) * r.width;
    particule("trainee", x + hasard(-6, 6), r.top + r.height / 2 + hasard(-6, 6),
      { "--dx": `${hasard(-14, 14)}px`, "--dy": `${hasard(-26, -12)}px` }, palette()[Math.floor(hasard(0, palette().length))]);
  }
  // pluie d'étoiles : violette à la fin du réglage, dorée pour une pesée, un jalon ou une série
  function pluie(teintes = palette(), n = 18) {
    if (!effetsPermis()) return;
    const l = window.innerWidth;
    for (let i = 0; i < n; i++) {
      const s = particule("pluie", hasard(0.06, 0.94) * l, hasard(-10, 40),
        { "--dy": `${hasard(120, 260)}px`, "--r": `${hasard(-90, 90)}deg` }, teintes[i % teintes.length]);
      s.style.animationDelay = `${hasard(0, 0.06).toFixed(2)}s`;
    }
  }
  // moment 4 : l'anneau passe en menthe et scintille quand la cible est atteinte (± 5 %, calculé par le
  // serveur), une fois par jour et par lancement
  function scintilleAnneau(j, delai) {
    if (j.etat !== "atteinte" || etat.scintilleVu === j.date || !effetsPermis()) return;
    etat.scintilleVu = j.date;
    const anneau = $("#anneau");
    const teintes = MENTHES();
    setTimeout(() => {
      if (etat.ecran !== "jour") return;
      anneau.classList.add("scintille");
      const r = anneau.getBoundingClientRect();
      const cx = r.left + r.width / 2, cy = r.top + r.height / 2, rayon = r.width / 2 - 8;
      for (let i = 0; i < 12; i++) {
        const a = (i / 12) * Math.PI * 2 + hasard(-0.15, 0.15);
        particule("etoile-anneau", cx + Math.cos(a) * rayon, cy + Math.sin(a) * rayon,
          { "--dx": `${Math.cos(a) * 18}px`, "--dy": `${Math.sin(a) * 18}px` }, teintes[i % teintes.length]);
      }
      setTimeout(() => anneau.classList.remove("scintille"), 950);
    }, delai);
  }

  // ---------- moments (lot web v3) : le serveur décide (merlin_web/moments.py), l'appli montre.
  // Carte qui se pose en haut de l'écran, part seule avant 2 s, toucher pour passer ; ne bloque rien.
  // Lecteur d'écran : la même phrase dans #annonce. « Réduire les animations » : pas de carte ni de particule.
  const NS = "http://www.w3.org/2000/svg";
  const PICTOS = {
    etoile: ["M12 2.5 C 12.7 7.8, 15.6 10.8, 21.5 12 C 15.6 13.2, 12.8 16.2, 12 21.5 C 11.1 16.2, 8.3 13.2, 2.5 12 C 8.3 10.8, 11.2 7.8, 12 2.5 Z", true],
    coche: ["M5 12.5 L 10 17 L 19 7", false],
    anneau: ["M12 3.5 C 17 3.5, 20.5 7.2, 20.5 12 C 20.5 16.8, 16.8 20.5, 12 20.5 C 7.2 20.5, 3.5 16.8, 3.5 12 C 3.5 8.5, 5.3 5.8, 8 4.4 M8.2 12.2 L 11 15 L 16 9", false],
    calendrier: ["M4.5 6.5 L 19.5 6.5 L 19.5 20 L 4.5 20 Z M4.5 10.5 L 19.5 10.5 M8.5 4 L 8.5 8 M15.5 4 L 15.5 8 M9 15.3 L 11.2 17.4 L 15.3 13", false],
    vague: ["M3 15 C 6 11, 8 11, 10.5 13.5 C 13 16, 15 15.5 17 12 L 20.5 7.5 M15.8 7.2 L 20.7 7.3 L 20.4 12", false],
    balance: ["M5.5 5.5 L 18.5 5.5 C 19.6 5.5, 20 6, 20 7 L 20 19 C 20 19.8, 19.6 20.2, 18.8 20.2 L 5.2 20.2 C 4.4 20.2, 4 19.8, 4 19 L 4 7 C 4 6, 4.5 5.5, 5.5 5.5 Z M8 11 C 8.5 8, 15.5 8, 16 11 M12 11 L 14 8.8", false],
  };
  const PICTO_DE = { premier: "etoile", serie: "calendrier", cible: "anneau", proteines: "coche", depassement: "vague",
    pesee: "balance", jalon: "etoile" };
  function picto(nom) {
    const [d, plein] = PICTOS[nom] || PICTOS.etoile;
    const s = document.createElementNS(NS, "svg");
    s.setAttribute("viewBox", "0 0 24 24");
    s.setAttribute("class", plein ? "picto plein" : "picto");
    s.setAttribute("aria-hidden", "true");
    const p = document.createElementNS(NS, "path");
    p.setAttribute("d", d);
    s.append(p);
    return s;
  }
  // Les moments d'une même action arrivent ensemble (deux cartes au plus, la plus importante en haut ; le
  // serveur les trie) et repartent ensemble : jamais plus de 2 s d'écran, quelle que soit l'action.
  const MAX_CARTES = 2;
  let groupe = null;
  function annonce(liste) {
    $("#annonce").textContent = liste.map((m) => `${m.titre}.${m.texte ? ` ${m.texte}` : ""}`).join(" ");
  }
  function effetsDuMoment(m, carte) {
    const r = carte.getBoundingClientRect();
    const x = r.left + 32, y = r.top + r.height / 2;
    if (m.type === "premier") etincelles(x, y, VIOLETS(), 18);
    else if (m.type === "proteines" || m.type === "cible") etincelles(x, y, MENTHES(), 14);
    else if (m.type === "serie" || m.type === "jalon") pluie(DORES(), 26);
    else if (m.type === "pesee") pluie(DORES(), 12);
  }
  function finGroupe(g) {
    if (!g || g.fini) return;
    g.fini = true;
    clearTimeout(g.minute);
    for (const c of g.cartes) c.remove();
    if (groupe === g) groupe = null;
  }
  function joueMoments(liste) {
    if (!liste || !liste.length) return;
    annonce(liste); // lecteur d'écran : tous les moments, même ceux qui n'ont pas de carte
    if (reduit()) return; // coupés : l'information reste à l'écran (anneau, badge, bandeau) et dans #annonce
    finGroupe(groupe); // une nouvelle action remplace les cartes encore posées
    const g = { cartes: [], fini: false, minute: null };
    liste.slice(0, MAX_CARTES).forEach((m, i) => {
      const carte = el("div", { class: i ? "moment second" : "moment", "data-moment": m.type, "data-ton": m.ton },
        el("span", { class: "disque" }, picto(PICTO_DE[m.type])),
        el("div", {}, el("p", { class: "moment-titre", texte: m.titre }), m.texte ? el("p", { class: "moment-texte", texte: m.texte }) : null));
      carte.addEventListener("animationend", (e) => { if (e.animationName === "envol" && i === 0) finGroupe(g); });
      carte.addEventListener("click", () => { // toucher pour passer
        for (const c of g.cartes) c.classList.add("passe");
        clearTimeout(g.minute);
        g.minute = setTimeout(() => finGroupe(g), 200);
      });
      g.cartes.push(carte);
      $("#moments").append(carte);
    });
    g.minute = setTimeout(() => finGroupe(g), 1950); // garde-fou : jamais plus de 2 s à l'écran
    groupe = g;
    effetsDuMoment(liste[0], g.cartes[0]); // les effets du plus important seulement : un seul élément qui bouge
  }
  // légère lueur sous le doigt, sur les boutons principaux seulement
  document.addEventListener("pointerdown", (e) => {
    const b = e.target.closest(".bouton.plein, .bouton.magie, .plus");
    if (!b || b.disabled || !effetsPermis()) return;
    const r = b.getBoundingClientRect();
    particule("lueur", e.clientX - r.left, e.clientY - r.top, {}, null, b);
  }, { passive: true });
  // Le chiffre du reste redescend en comptant (désactivé si « réduire les animations »).
  function compte(elt, de, a) {
    const n = (elt.compteEnCours = (elt.compteEnCours || 0) + 1); // le dernier compte parti gagne (lot web v6)
    if (a == null) { elt.textContent = "—"; return; }
    if (reduit() || de == null || de === a) { elt.textContent = ent(Math.abs(a)); return; }
    const t0 = performance.now();
    const pas = (t) => {
      if (elt.compteEnCours !== n) return;
      const p = Math.min(1, (t - t0) / 1100);
      elt.textContent = ent(Math.abs(de + (a - de) * (1 - Math.pow(1 - p, 3))));
      if (p < 1) requestAnimationFrame(pas);
    };
    requestAnimationFrame(pas);
  }

  // ---------- réglage (5 questions) ; le brouillon est écrit côté serveur à chaque changement
  // (une valeur changée rouvre le réglage : la suite de ses questions s'écrit aussi)
  let minuteBrouillon = null;
  function noteBrouillon() {
    etat.reglageOuvert = true;
    clearTimeout(minuteBrouillon);
    minuteBrouillon = setTimeout(async () => {
      const reglage = {};
      for (const [k, v] of Object.entries(etat.reglage)) {
        if (v == null) continue;
        if (k in BORNES ? dansBornes(k, v) : true) reglage[k] = v;
      }
      const etape = ETAPES.includes(etat.ecran) ? etat.ecran : null;
      try {
        await api("PUT", "/api/brouillon", { reglage, etape });
      } catch { /* réseau coupé : réécrit au prochain changement, le réglage continue */ }
    }, 250);
  }
  function lieGrand(idNombre, idCurseur, cle) {
    const n = $(idNombre), c = $(idCurseur);
    n.addEventListener("input", () => {
      const v = lire(n);
      if (Number.isFinite(v)) {
        c.value = String(v);
        if (dansBornes(cle, v)) { etat.reglage[cle] = v; noteBrouillon(); }
        if (cle === "poids_vise_kg") apercuDiffere();
      }
    });
    c.addEventListener("input", () => {
      const v = c.valueAsNumber;
      etat.reglage[cle] = v;
      ecrit(n, v);
      noteSaisie(n);
      noteBrouillon();
      if (cle === "poids_vise_kg") apercuDiffere();
    });
  }
  // texte tapé dans un champ du réglage : repris tel quel au retour sur sa question, même pas encore valable
  // (« 250 » cm, « 7 » pour 79 kg), pour ne rien perdre (27/11) ; le poids visé, tant que l'objectif est le même
  const CHAMPS_REGLAGE = ["poids", "taille", "age", "vise"];
  const noteSaisie = (input) => { etat.saisies[input.id] = { texte: input.value, objectif: etat.reglage.objectif }; };
  const saisie = (id, v) => (etat.saisies[id] ? etat.saisies[id].texte : v);
  ENTREES.poids = () => {
    ecrit($("#poids"), saisie("poids", etat.reglage.poids_kg));
    $("#poids-curseur").value = String(etat.reglage.poids_kg ?? 80); // position du curseur seulement, pas une valeur
  };
  ENTREES.taille = () => {
    ecrit($("#taille"), saisie("taille", etat.reglage.taille_cm));
    ecrit($("#age"), saisie("age", etat.reglage.age));
    for (const b of $$("[data-sexe]")) b.setAttribute("aria-pressed", String(b.dataset.sexe === etat.reglage.sexe));
  };
  ENTREES.activite = () => { for (const b of $$("[data-activite]")) b.classList.toggle("on", b.dataset.activite === etat.reglage.activite); };
  ENTREES.objectif = () => { for (const b of $$("[data-objectif]")) b.classList.toggle("on", b.dataset.objectif === etat.reglage.objectif); };
  ENTREES.cible = async () => {
    const r = etat.reglage;
    const ok = r.poids_vise_kg != null && (r.objectif === "perdre" ? r.poids_vise_kg < r.poids_kg : r.poids_vise_kg > r.poids_kg);
    if (!ok) r.poids_vise_kg = null; // pas de poids visé proposé d'office : l'utilisateur le tape
    const tape = etat.saisies.vise;
    ecrit($("#vise"), tape && tape.objectif === r.objectif ? tape.texte : r.poids_vise_kg);
    $("#vise-curseur").value = String(r.poids_vise_kg ?? Math.round(r.objectif === "perdre" ? r.poids_kg - 5 : r.poids_kg + 3));
    $("#vise-date").textContent = "\u00a0";
    erreur("cible", "");
    if (r.poids_vise_kg != null) await apercu();
  };
  ENTREES.calcul = () => {
    if (etat.profil) { $("#calcul-kcal").textContent = ent(etat.profil.calcul.cible_kcal); phraseCible(etat.profil.calcul); }
  };
  // « par jour pour atteindre 77 kg vers le 9 mars » (test d'interface du 26/11, point 8)
  function phraseCible(c) {
    const z = $("#calcul-phrase");
    z.textContent = "";
    if (c.objectif === "garder" || c.poids_vise_kg == null) { z.textContent = "par jour pour garder ton poids"; return; }
    z.append(`par jour pour atteindre ${dec(c.poids_vise_kg)} kg`);
    if (c.date_visee) {
      const an = c.date_visee.slice(0, 4) !== aujourdhui().slice(0, 4) ? ` ${c.date_visee.slice(0, 4)}` : "";
      z.append(" vers le ", el("b", { texte: dateFr(c.date_visee, { day: "numeric", month: "long" }) + an }));
    }
  }
  // « Suivant » et « Que Merlin calcule » attendent une valeur tapée
  function majReglage() {
    const plein = (sel) => !!$(sel).value.trim();
    $('[data-suivant="poids"]').disabled = !plein("#poids");
    $('[data-suivant="taille"]').disabled = !(plein("#taille") && plein("#age"));
    $("#calculer").disabled = !plein("#vise");
  }

  function valideNombre(v, lo, hi, texte) {
    if (!Number.isFinite(v) || v < lo || v > hi) throw new Error(`${texte} : entre ${lo} et ${hi}.`);
    return v;
  }
  const suivants = {
    poids: () => {
      etat.reglage.poids_kg = valideNombre(lire($("#poids")), 30, 300, "Poids");
      montre("taille");
    },
    taille: () => {
      etat.reglage.taille_cm = valideNombre(lire($("#taille")), 120, 230, "Taille");
      etat.reglage.age = valideNombre(lire($("#age")), 18, 100, "Âge");
      montre("activite");
    },
  };

  let minuteApercu = null;
  const apercuDiffere = () => { clearTimeout(minuteApercu); minuteApercu = setTimeout(action(apercu, "cible"), 300); };
  async function apercu() {
    const p = $("#vise-date");
    try {
      const r = await api("POST", "/api/calcul", etat.reglage);
      etat.apercu = r.calcul;
      erreur("cible", "");
      p.textContent = "";
      if (r.calcul.date_visee) {
        const d = r.calcul.date_visee;
        const an = d.slice(0, 4) !== aujourdhui().slice(0, 4) ? ` ${d.slice(0, 4)}` : "";
        p.append("vers le ", el("b", { texte: dateFr(d, { day: "numeric", month: "long" }) + an }), ", sans forcer");
      } else p.textContent = "\u00a0";
    } catch (e) {
      if (e.statut === 400) { erreur("cible", e.message); p.textContent = "\u00a0"; } else throw e;
    }
  }

  async function enregistre() {
    clearTimeout(minuteBrouillon); // le réglage terminé remplace le brouillon (effacé par le serveur)
    etat.saisies = {};
    if (etat.reglage.objectif !== "garder") etat.reglage.poids_vise_kg = valideNombre(lire($("#vise")), 30, 300, "Poids visé");
    const r = await api("PUT", "/api/profil", etat.reglage);
    etat.profil = r.profil;
    etat.reglageOuvert = false; // réglage fini : le retraverser n'écrit plus de brouillon (m1)
    $("#calcul-kcal").textContent = ent(r.profil.calcul.cible_kcal);
    phraseCible(r.profil.calcul);
    poseDate(aujourdhui());
    etat.revelation = true;
    montre("calcul");
    etat.revelation = false;
    revelation();
  }
  // moment 1 (lot web v3) : le chiffre sort du chapeau (CSS, 1,4 s), dans une poussière violette ;
  // toucher l'écran passe la révélation (classe « fini »). Rien si « réduire les animations ».
  let minutesRevelation = [];
  function revelation() {
    for (const m of minutesRevelation) clearTimeout(m);
    const chapeau = $('.screen[data-id="calcul"] .chapeau-calcul');
    const souffle = () => { if (etat.ecran === "calcul" && !$('.screen[data-id="calcul"]').classList.contains("fini")) poudre(chapeau, 14, true, VIOLETS()); };
    souffle();
    if (etat.ecran === "calcul") pluie(VIOLETS(), 14); // pluie d'étoiles violette : le réglage est fini
    minutesRevelation = [setTimeout(souffle, 350), setTimeout(souffle, 700)];
  }
  function passeRevelation() {
    for (const m of minutesRevelation) clearTimeout(m);
    $('.screen[data-id="calcul"]').classList.add("fini");
    for (const p of $$(".effet.poudre")) p.remove();
  }

  // ---------- voir le calcul
  ENTREES.calculdetail = () => {
    const c = (etat.profil && etat.profil.calcul) || etat.apercu;
    const z = $("#detail-calcul");
    z.textContent = "";
    if (!c) return;
    const ligne = (g, d, gras) => z.append(el("div", { class: "ligne" }, gras ? el("b", { texte: g }) : el("span", { texte: g }), el("b", { class: "num", texte: d })));
    ligne("Ton corps au repos", `${ent(c.mb)} kcal`);
    ligne(`Activité : ${c.activite_libelle.toLowerCase()}`, `× ${nf2.format(c.coefficient)}`);
    ligne("Avec ta journée", `${ent(c.dej)} kcal`);
    if (c.sous_plancher) ligne(`Ta journée est déjà sous ${ent(c.plancher_kcal)} kcal`, "pas de déficit");
    else if (c.objectif === "perdre") ligne(`Pour perdre ${dec(-c.variation_kg_semaine)} kg / sem.`, `− ${ent(-c.ajustement)}`);
    if (c.objectif === "muscle") ligne(`Pour prendre ${dec(c.variation_kg_semaine)} kg / sem.`, `+ ${ent(c.ajustement)}`);
    if (c.plancher_applique) ligne(`Plancher : jamais sous ${ent(c.plancher_kcal)} kcal`, "appliqué");
    ligne("Chaque jour", `${ent(c.cible_kcal)} kcal`, true);
    ligne("Protéines", `${ent(c.proteines_g)} g`);
    if (c.date_visee) ligne(`${dec(c.poids_vise_kg)} kg`, `vers le ${dateFr(c.date_visee, { day: "numeric", month: "long", year: "numeric" })}`);
    rendMacros();
    rendBonusReglage();
  };
  // lot web v5 (Q2, décision Jarvis : la meilleure expérience) : lipides et glucides visés, en automatique (lipides
  // 1 g par kg de poids visé, glucides le reste), en grammes ou en % de la cible ; les protéines passent d'abord.
  // Le chiffre suit la frappe tout de suite (calcul local, même règle que calcul.macros_cibles) ; l'écriture part
  // à « OK », à la sortie du champ ou 0,7 s après la dernière frappe.
  const MACROS = ["lipides", "glucides"];
  const KCAL_G = { lipides: 9, glucides: 4 };
  let minuteMacros = null;
  function prefsMacros() { return (etat.profil && etat.profil.macros) || { lipides: { mode: "auto" }, glucides: { mode: "auto" } }; }
  // Réglages affichés (relecture t_465fa83e, I4) : le mode touché s'affiche avant le retour de son écriture ; la
  // saisie, son message et le mode suivant partent de ce qui est affiché, pas du dernier réglage enregistré (une valeur
  // tapée aussitôt était lue dans l'ancien mode et refusée). Les écritures partent l'une après l'autre, dans l'ordre
  // des gestes, et seule la réponse de la dernière demandée s'affiche.
  let macrosAffichees = null, fileMacros = Promise.resolve(), ecritureMacros = 0;
  const prefsAffichees = () => macrosAffichees || prefsMacros();
  function calculeMacros(prefs) {
    const p = etat.profil;
    const cible = p.cible_kcal, prot = p.cible_proteines_g;
    const vise = p.reglage.poids_vise_kg || p.reglage.poids_kg;
    const reste = Math.max(0, cible - 4 * prot);
    const voulu = (m, auto) => {
      const x = prefs[m] || { mode: "auto" };
      if (x.mode === "g") return x.valeur;
      if (x.mode === "pct") return (cible * x.valeur) / 100 / KCAL_G[m];
      return auto;
    };
    const lip = Math.min(voulu("lipides", vise ? vise : (cible * 0.35) / 9), reste / 9);
    const resteG = Math.max(0, (reste - 9 * lip) / 4);
    return { lipides: lip, glucides: Math.min(voulu("glucides", resteG), resteG) };
  }
  function rendMacros(prefs = prefsMacros(), garderSaisie = null) {
    macrosAffichees = prefs;
    const bloc = $("#macros-bloc");
    bloc.hidden = !etat.profil;
    if (!etat.profil) return;
    const g = calculeMacros(prefs);
    const p = etat.profil, vise = p.reglage.poids_vise_kg || p.reglage.poids_kg;
    for (const m of MACROS) {
      const x = prefs[m] || { mode: "auto" };
      $(`#macro-${m}-g`).textContent = `${ent(g[m])} g`;
      for (const b of $$(`[data-macro-mode^="${m}:"]`)) b.setAttribute("aria-pressed", String(b.dataset.macroMode === `${m}:${x.mode}`));
      const champ = $(`#macro-${m}`);
      champ.closest(".macro-saisie").hidden = x.mode === "auto";
      $(`#macro-${m}-unite`).textContent = x.mode === "pct" ? "% de la cible" : "g par jour";
      if (x.mode !== "auto" && garderSaisie !== m) ecrit(champ, x.valeur);
      $(`#macro-${m}-aide`).textContent = x.mode !== "auto" ? (x.mode === "pct" ? "De 1 à 100 %." : "De 1 à 1 000 g.")
        : m === "lipides" ? `1 g par kg de poids visé (${dec(vise)} kg).` : "Le reste, après protéines et lipides.";
    }
  }
  // l'écran montre la valeur tapée tout de suite ; il dit « Enregistrement… » tant qu'une écriture est en route et
  // « Enregistré » quand la dernière est revenue (la base a alors ce qui est affiché)
  const MACROS_REPOS = "Les protéines passent d'abord ; lipides et glucides se partagent le reste.";
  async function sauveMacros(prefs) {
    clearTimeout(minuteMacros);
    const n = ++ecritureMacros;
    $("#macros-etat").textContent = "Enregistrement…";
    const envoi = fileMacros.then(() => api("PUT", "/api/macros", prefs));
    fileMacros = envoi.catch(() => {});
    let r;
    try {
      r = await envoi;
    } catch (e) {
      if (n === ecritureMacros) $("#macros-etat").textContent = MACROS_REPOS; // le message d'erreur dit le reste
      throw e;
    }
    etat.profil = r.profil;
    if (n !== ecritureMacros) return; // un geste plus récent a son écriture en route : c'est elle qui s'affichera
    $("#macros-etat").textContent = `Enregistré. ${MACROS_REPOS}`;
    rendMacros(r.profil.macros, document.activeElement && document.activeElement.id && document.activeElement.id.startsWith("macro-")
      ? document.activeElement.id.slice(6) : null);
  }
  for (const b of $$("[data-macro-mode]")) {
    b.addEventListener("click", action(async () => {
      const [m, mode] = b.dataset.macroMode.split(":");
      const prefs = structuredClone(prefsAffichees());
      if (mode === "auto") prefs[m] = { mode: "auto" };
      else {
        // la valeur de départ est celle d'aujourd'hui, dans la nouvelle unité : rien ne change tant qu'on ne la touche pas
        const g = calculeMacros(prefs)[m];
        const v = mode === "g" ? Math.round(g) : Math.round((g * KCAL_G[m] * 100) / etat.profil.cible_kcal);
        prefs[m] = { mode, valeur: Math.min(mode === "g" ? 1000 : 100, Math.max(1, v)) };
      }
      rendMacros(prefs);
      await sauveMacros(prefs);
    }, "calculdetail"));
  }
  for (const m of MACROS) {
    const champ = $(`#macro-${m}`);
    const lu = () => {
      const prefs = structuredClone(prefsAffichees());
      const mode = prefs[m] && prefs[m].mode;
      const v = lire(champ);
      const [lo, hi] = mode === "pct" ? [1, 100] : [1, 1000];
      if (!(mode === "g" || mode === "pct") || !(v >= lo && v <= hi)) return null;
      prefs[m] = { mode, valeur: v };
      return prefs;
    };
    champ.addEventListener("input", () => {
      const prefs = lu();
      clearTimeout(minuteMacros);
      if (!prefs) { $(`#macro-${m}-g`).textContent = "—"; return; }
      rendMacros(prefs, m);
      minuteMacros = setTimeout(action(() => sauveMacros(prefs), "calculdetail"), 700);
    });
    const valide = action(async () => {
      const prefs = lu();
      if (!prefs) throw new Error(`${m === "lipides" ? "Lipides" : "Glucides"} : ${prefsAffichees()[m].mode === "pct" ? "de 1 à 100 %" : "de 1 à 1 000 g"}.`);
      await sauveMacros(prefs);
    }, "calculdetail");
    champ.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); valide(); } });
    champ.addEventListener("change", valide);
  }

  // ---------- aujourd'hui, et les autres jours (lot web v5, demande de Meddy du 27/11 : « retourner sur les jours
  // précédents pour voir ce que j'ai mangé », « ajouter des repas pour le lundi, le mardi… »). Le jour affiché change
  // par le bandeau semaine, les flèches autour de l'anneau, le balayage du jour ou le calendrier ; changer de jour
  // remplace l'entrée d'historique (le retour ne repasse pas par chaque jour vu). La date et le bandeau suivent le
  // doigt tout de suite (< 100 ms) ; les données suivent, et seule la réponse de la dernière lecture partie s'affiche.
  let lectureJour = 0, lectureSemainier = 0;
  ENTREES.jour = async () => {
    etat.recalageApres = false; // relecture t_8494e6fb, I1 : la carte du lundi peut revenir (prochain affichage du jour)
    if (!etat.date) poseDate(aujourdhui());
    suitLeJour();
    majTeteJour(etat.date);
    const n = ++lectureJour;
    const points = chargeSemainier(etat.date);
    if (etat.animerDe != null && etat.jour && etat.jour.date === etat.date) {
      const de = etat.animerDe;
      etat.animerDe = null;
      rendJour(etat.jour, de);
    } else {
      $("#jour-contenu").classList.add("charge");
      let j;
      try {
        j = await api("GET", `/api/jour?date=${etat.date}`);
      } catch (e) {
        if (n !== lectureJour) return; // un autre jour a été demandé depuis : sa lecture dira
        if (e instanceof HorsLigne || e instanceof NonConnecte || e.name === "AbortError") throw e;
        jourEnPanne();
        throw new Error("Ce jour n'a pas pu être lu. Touche-le dans la semaine pour réessayer.");
      } finally {
        if (n === lectureJour) $("#jour-contenu").classList.remove("charge");
      }
      if (n !== lectureJour || etat.ecran !== "jour") return; // un autre jour a été demandé depuis
      rendJour(j);
    }
    await points;
    await bilanDuLundi();
    if (n === lectureJour) await chargeRattrapage(); // lot web v6 : « Rattraper sur les prochains jours ? »
    if (n === lectureJour) await chargeRecalage(); // lot web v7 : la proposition du lundi (Fable)
    setTimeout(montreBulle, 450); // première utilisation : trois bulles, une fois
  };
  // tête du jour : date, « Aujourd'hui », flèches, bandeau ; posée avant l'arrivée des données
  function majTeteJour(iso) {
    $("#t-jour-texte").textContent = majuscule(dateLongue(iso));
    $("#t-jour").dataset.date = iso;
    $("#vers-aujourdhui").hidden = iso === aujourdhui();
    $("#jour-suivant").disabled = iso >= dernierJour();
    poseTete();
    rendSemainier(iso);
  }
  // Tête du jour (relecture t_465fa83e, I3) : la date sur une ligne, sans rien qui la recouvre. Les colonnes de côté
  // de son titre gardent la place de « ‹ Retour » et d'« Aujourd'hui » quand ils sont affichés (app.css) : la date
  // reste au centre tant qu'elle tient, se décale entre les deux sinon (comme le titre d'une barre de navigation
  // iOS), et prend la première forme qui tient sur la ligne : « Mercredi 30 septembre », « Mer. 30 septembre »,
  // « Mer. 30 sept. » (375 px, « ‹ Retour » et « Aujourd'hui » affichés). Le nom du bouton reste la date entière
  // (VoiceOver). Mesures sur l'écran affiché seulement ; refaites quand le « ‹ » change ou que la fenêtre tourne.
  const FORMES_DATE = [{ weekday: "long", day: "numeric", month: "long" }, { weekday: "short", day: "numeric", month: "long" },
    { weekday: "short", day: "numeric", month: "short" }];
  function poseTete() {
    const s = $('.screen[data-id="jour"]'), h = $("#t-jour"), iso = h.dataset.date;
    if (!iso || !s.classList.contains("on")) return;
    const t = $("#t-jour-texte"), ret = $(":scope > .retour", s), auj = $("#vers-aujourdhui");
    const cadre = h.getBoundingClientRect();
    const g = ret && !ret.hidden ? Math.max(0, ret.getBoundingClientRect().right - cadre.left + 4) : 0;
    const d = !auj.hidden ? Math.max(0, cadre.right - auj.getBoundingClientRect().left + 4) : 0;
    h.style.setProperty("--tete-g", `${Math.ceil(g)}px`);
    h.style.setProperty("--tete-d", `${Math.ceil(d)}px`);
    const b = $("#ouvre-calendrier");
    b.setAttribute("aria-label", majuscule(dateLongue(iso)));
    // place de la date : la ligne moins les deux colonnes de côté (le bouton ne passe pas à la ligne : sa largeur est
    // celle de la date ; le débordement des colonnes vides ne se lit pas dans scrollWidth)
    const place = h.clientWidth - Math.ceil(g) - Math.ceil(d);
    for (const forme of FORMES_DATE) {
      t.textContent = majuscule(dateFr(iso, forme));
      if (b.getBoundingClientRect().width <= place + 0.5) break;
    }
  }
  window.addEventListener("resize", poseTete);
  const POINTS_DITS = { vide: "rien de noté", rempli: "noté", atteinte: "cible atteinte", prevu: "repas prévu" };
  // point d'un jour : sa forme dit l'état autant que sa couleur (WCAG 1.4.1) : • noté, ✓ cible atteinte, ○ prévu
  const point = () => el("i", { class: "point", "aria-hidden": "true" }, svgHub("M5 12.5 L 10 17 L 19 7", "coche-point"));
  function rendSemainier(iso) {
    const z = $("#semainier-jours");
    const lundi = lundiDe(iso), auj = aujourdhui(), fin = dernierJour();
    if (z.dataset.lundi !== lundi) {
      z.dataset.lundi = lundi;
      z.textContent = "";
      for (let i = 0; i < 7; i++) {
        const d = plusJours(lundi, i);
        z.append(el("button", { type: "button", "data-jour-bandeau": d, onclick: () => changeJour(d, d === etat.date ? 0 : d < etat.date ? -1 : 1) },
          el("span", { class: "lettre", texte: LETTRES[i] }), el("b", { class: "num", texte: String(Number(d.slice(8))) }), point()));
      }
      z.setAttribute("aria-label", `Semaine du ${dateFr(lundi, { day: "numeric", month: "long" })} au ${dateFr(plusJours(lundi, 6), { day: "numeric", month: "long" })}`);
    }
    const points = etat.points.get(lundi) || {};
    for (const b of $$("[data-jour-bandeau]", z)) {
      const d = b.dataset.jourBandeau, p = points[d] || "";
      b.setAttribute("aria-pressed", String(d === iso));
      if (d === auj) b.setAttribute("aria-current", "date"); else b.removeAttribute("aria-current");
      b.disabled = d > fin;
      b.dataset.point = p;
      b.setAttribute("aria-label", [majuscule(dateLongue(d)), d === auj ? "aujourd'hui" : null, p ? POINTS_DITS[p] : null]
        .filter(Boolean).join(", "));
    }
  }
  // points de la semaine (une lecture par passage, la dernière partie gagne) ; leur échec ne gêne pas le jour
  async function chargeSemainier(iso) {
    const lundi = lundiDe(iso), n = ++lectureSemainier;
    let r;
    try {
      r = await api("GET", `/api/semaine?lundi=${lundi}`);
    } catch (e) {
      if (e instanceof HorsLigne || e instanceof NonConnecte) throw e;
      return;
    }
    etat.points.set(lundi, Object.fromEntries(r.jours.map((j) => [j.date, j.point])));
    if (n === lectureSemainier && etat.ecran === "jour") rendSemainier(etat.date);
  }
  const jourPossible = (iso) => !!iso && iso >= "2000-01-01" && iso <= dernierJour();
  // sens : −1 vers le passé, +1 vers l'avenir (le contenu glisse du bon côté)
  function changeJour(iso, sens = 0) {
    if (!jourPossible(iso)) { refuseGlisse(sens); return; }
    if (iso === etat.date && etat.jour && etat.jour.date === iso) return;
    // le bandeau « Oui … [Annuler] » d'un jour ne reste pas sous un autre jour (relecture t_465fa83e, m6)
    const bandeau = $("#toast");
    if (!bandeau.hidden && bandeau.dataset.jour && bandeau.dataset.jour !== iso) retireToast();
    poseDate(iso);
    etat.repasForce = null;
    remplace("jour");
    glisseContenu(sens);
    action(ENTREES.jour, "jour")();
  }
  function glisseContenu(sens) {
    const z = $("#jour-contenu");
    z.classList.remove("glisse-avant", "glisse-arriere", "bute");
    if (!sens || reduit()) return;
    void z.offsetWidth;
    z.classList.add(sens > 0 ? "glisse-avant" : "glisse-arriere");
  }
  function refuseGlisse(sens) { // au bout de ce qu'on peut prévoir : le contenu bute, rien ne change
    const z = $("#jour-contenu");
    z.classList.remove("glisse-avant", "glisse-arriere", "bute");
    if (!sens || reduit()) return;
    void z.offsetWidth;
    z.classList.add("bute");
  }
  // semaine d'à côté, même jour de la semaine (ramené au dernier jour qu'on peut prévoir)
  function changeSemaine(sens) {
    let d = plusJours(etat.date, 7 * sens);
    if (sens > 0 && d > dernierJour()) d = lundiDe(d) <= dernierJour() ? dernierJour() : null;
    changeJour(d, sens);
  }
  // balayage horizontal d'une zone (jour, bandeau, semaine, calendrier) : le doigt la fait suivre ; au-delà de 50 px,
  // plus en largeur qu'en hauteur, « fn(+1) » vers la gauche (la suite), « fn(−1) » vers la droite. Le bord gauche
  // reste au geste du retour.
  // Un geste commencé va au bout quel que soit le rendu (relecture t_465fa83e, I1) : si les données arrivent pendant
  // le geste, le rendu remplace l'élément touché (pastilles, repas, cartes, jours du mois). La suite du toucher reste
  // adressée à cet élément, même sorti de la page, mais ne remonte plus jusqu'à la zone (Touch Events, « target » ;
  // MDN, Touch.target : « attach the touch listeners directly to the target ») : la suite et la fin s'écoutent donc
  // sur l'élément touché lui-même, le temps du geste, et le contenu revient toujours à sa place.
  function balayable(zone, fn) {
    let g = null;
    const remet = () => { zone.style.transform = ""; };
    const bouge = (e) => {
      if (!g) return;
      const t = e.touches[0];
      if (!t) return;
      g.dx = t.clientX - g.x;
      g.dy = t.clientY - g.y;
      if (Math.abs(g.dy) > 40 && Math.abs(g.dy) > Math.abs(g.dx)) { lache(); return; }
      // le contenu suit le doigt (retour visible tout de suite), freiné ; rien avec « réduire les animations »
      if (!reduit() && Math.abs(g.dx) > 8 && Math.abs(g.dx) > Math.abs(g.dy)) zone.style.transform = `translateX(${Math.max(-60, Math.min(60, g.dx * 0.35))}px)`;
    };
    const finit = () => {
      const x = lache();
      if (x && Math.abs(x.dx) > 50 && Math.abs(x.dx) > 1.5 * Math.abs(x.dy)) setTimeout(() => fn(x.dx < 0 ? 1 : -1), 0);
    };
    // fin du geste (levé, annulé, abandonné) : l'écoute quitte l'élément touché, le contenu revient à sa place
    function lache() {
      const x = g;
      g = null;
      if (x) {
        x.cible.removeEventListener("touchmove", bouge);
        x.cible.removeEventListener("touchend", finit);
        x.cible.removeEventListener("touchcancel", lache);
      }
      remet();
      return x;
    }
    zone.addEventListener("touchstart", (e) => {
      lache(); // un geste d'avant jamais fini (ou un second doigt) : il s'arrête là
      const t = e.touches[0];
      if (e.touches.length !== 1 || t.clientX <= BORD || !e.target) return;
      g = { x: t.clientX, y: t.clientY, dx: 0, dy: 0, cible: e.target };
      e.target.addEventListener("touchmove", bouge, { passive: true });
      e.target.addEventListener("touchend", finit, { passive: true });
      e.target.addEventListener("touchcancel", lache, { passive: true });
    }, { passive: true });
  }
  // Lecture d'un jour en panne (relecture t_465fa83e, m2) : la date dit le jour demandé et rien d'un autre jour ne
  // reste dessous (anneau à « — », pastilles, repas et invitation cachés, place gardée) ; le message est en haut ;
  // toucher le jour dans le bandeau le relit (aucun jour n'est rendu)
  function jourEnPanne() {
    etat.jour = null;
    $("#jour-contenu").classList.add("panne");
    $("#reste").compteEnCours = ($("#reste").compteEnCours || 0) + 1;
    $("#reste").textContent = "—";
    $("#puce-ajuste").hidden = true;
    $("#puce-activite").hidden = $("#etat-activite").hidden = true; // lot web v7
    $("#rattrapage").hidden = $("#recalage").hidden = true;
    $("#arc").style.strokeDashoffset = String(CIRC);
    $("#anneau").classList.remove("atteinte", "depasse");
    delete $('.screen[data-id="jour"]').dataset.date;
  }
  function rendJour(j, de = null) {
    etat.jour = j;
    $("#jour-contenu").classList.remove("panne");
    majTeteJour(j.date);
    const futur = !!j.futur;
    const reste = j.reste_kcal;
    const dessus = reste != null && reste < 0;
    // état du jour calculé par le serveur (moments.py) : menthe dans la cible à ± 5 %, corail en accent au-delà ;
    // chaque couleur a son mot (WCAG 1.4.1). Un jour à venir se prévoit : rien ne s'y fête (lot web v5)
    const anneau = $("#anneau");
    anneau.classList.toggle("atteinte", j.etat === "atteinte");
    anneau.classList.toggle("depasse", j.etat === "depasse");
    anneau.classList.toggle("futur", futur);
    $("#reste-libelle").textContent = futur ? (dessus ? "au-dessus" : "à prévoir") : dessus ? "au-dessus" : "à manger";
    $("#etat-anneau").hidden = futur || j.etat !== "atteinte";
    $("#badge-proteines").hidden = futur || !j.proteines_atteintes;
    $("#puce-prevu").hidden = !futur;
    rendAConfirmer(j);
    montreBandeau($("#bandeau-depassement"), j, de != null);
    const frac = j.cible_kcal ? Math.min(1, Math.max(0, j.mange_kcal / j.cible_kcal)) : 0;
    const arc = $("#arc");
    const pose = () => { arc.style.strokeDashoffset = String(CIRC * (1 - frac)); };
    if (de != null && !reduit()) setTimeout(pose, 250); else pose();
    if (anneauJour !== j.date) { anneauJour = j.date; niveauAnneau = 0; } // un autre jour : l'anneau revient à l'écart
    if (niveauAnneau === 0 && de != null) setTimeout(() => { if (niveauAnneau === 0) compte($("#reste"), de, reste); }, reduit() ? 0 : 250);
    else if (niveauAnneau === 0) compte($("#reste"), null, reste);
    poseNiveauAnneau(j);
    rendAjuste(j);
    rendActivite(j);
    if (!futur) scintilleAnneau(j, de != null ? 1100 : 150); // après le remplissage de l'arc
    rendHub(j, de != null);
    // lignes visiblement touchables (test d'interface du 26/11) : chevron, et « + ajouter » sur un repas vide ; un
    // repas prévu (lot web v5) : trait pointillé et le mot « prévu »
    const z = $("#repas-liste");
    z.textContent = "";
    for (const r of REPAS) {
      const info = j.repas[r];
      const vide = !info.lignes.length;
      const prevu = !vide && info.prevu;
      z.append(el("button", { class: `ligne${vide ? " vide" : ""}${prevu ? " prevu" : ""}`, "data-ouvre-repas": r,
        onclick: () => { etat.repasOuvert = r; montre("repas"); } },
        el("span", { texte: NOMS_REPAS[r] }),
        prevu ? el("span", { class: "etiquette-prevu", texte: "prévu" }) : null,
        vide ? el("span", { class: "ajouter-repas", texte: futur ? "+ prévoir" : "+ ajouter" }) : el("span", { class: "gris num", texte: ent(info.energie_kcal) }),
        el("span", { class: "chevron", "aria-hidden": "true", texte: "›" })));
    }
    // journée vide : une invitation et une flèche vers le « + » ; un jour à venir se prévoit, un jour passé se complète
    const inv = $("#invitation-texte");
    inv.textContent = "";
    if (futur) inv.append("Rien de prévu ce jour-là. Prévois un repas : touche le ", el("b", { texte: "+" }), ".");
    else if (j.date < aujourdhui()) inv.append("Rien de noté ce jour-là. Pour le compléter : touche le ", el("b", { texte: "+" }), ".");
    else inv.append("Rien de noté aujourd'hui. Note ton premier repas : touche le ", el("b", { texte: "+" }), ".");
    $("#invitation").hidden = !!j.nb_lignes;
    $('.screen[data-id="jour"]').dataset.date = j.date; // jour rendu (les essais l'attendent)
  }
  // Anneau, dévoilement progressif (lot web v6, demande de Meddy du 01/12) : l'écart à l'objectif d'abord (« à manger »,
  // « au-dessus »), puis, à chaque toucher, ce qui est mangé, l'objectif du jour, et l'écart de nouveau. Trois points
  // disent le niveau ; le nom du bouton et la zone vivante le disent à VoiceOver ; un fondu court, coupé avec « réduire
  // les animations ». Le niveau reste tant que le jour affiché ne change pas.
  let niveauAnneau = 0, anneauJour = null;
  function niveauxAnneau(j) {
    const reste = j.reste_kcal, dessus = reste != null && reste < 0, futur = !!j.futur;
    const ajuste = j.ajustement_kcal != null && j.ajustement_kcal < -0.5;
    const t = j.activite_textes || {}, bonus = j.bonus_kcal > 0 && !!t.ligne && j.objectif_kcal != null;
    const ecart = reste == null ? null : Math.abs(reste);
    return [
      { n: ecart, libelle: futur && !dessus ? "à prévoir" : dessus ? "au-dessus" : "à manger",
        dit: ecart == null ? "Pas d'objectif" : dessus ? `${ent(ecart)} kcal au-dessus de ton objectif` : `${ent(ecart)} kcal ${futur ? "à prévoir" : "à manger"}` },
      { n: j.mange_kcal, libelle: futur ? "prévues" : "mangées",
        dit: `${ent(j.mange_kcal)} kcal ${futur ? "prévues" : "mangées"}${j.cible_kcal ? ` sur ${ent(j.cible_kcal)}` : ""}` },
      // lot web v7 : avec un bonus d'activité, le budget du jour, et l'objectif de base reste lisible dessous
      // (« 2 530 + 110 activité ») ; VoiceOver entend la ligne d'objectif de Fable
      bonus ? { n: j.cible_kcal, libelle: `${ent(j.objectif_kcal)} + ${ent(j.bonus_kcal)} activité`,
        dit: `Ton budget du jour : ${t.ligne}${ajuste ? `, objectif ajusté de −${ent(-j.ajustement_kcal)}` : ""}` }
        : { n: j.cible_kcal, libelle: ajuste ? "objectif ajusté" : "objectif du jour",
          dit: `Ton objectif du jour : ${ent(j.cible_kcal)} kcal${ajuste ? `, ajusté de −${ent(-j.ajustement_kcal)}` : ""}` },
    ];
  }
  function poseNiveauAnneau(j, change = false) {
    const b = $("#anneau"), v = niveauxAnneau(j)[niveauAnneau];
    if (niveauAnneau !== 0 || change) {
      const r = $("#reste");
      r.compteEnCours = (r.compteEnCours || 0) + 1; // un compte en route s'arrête
      r.textContent = v.n == null ? "—" : ent(v.n);
    }
    $("#reste-libelle").textContent = v.libelle;
    b.dataset.niveau = String(niveauAnneau);
    $$(".niveaux i", b).forEach((i, k) => i.classList.toggle("on", k === niveauAnneau));
    const suite = ["Touche pour voir ce que tu as mangé.", "Touche pour voir ton objectif du jour.", "Touche pour revenir à ce qu'il reste."][niveauAnneau];
    b.setAttribute("aria-label", `${v.dit}. ${suite}`);
    return v;
  }
  $("#anneau").addEventListener("click", () => {
    const j = etat.jour;
    if (!j || etat.ecran !== "jour" || $("#jour-contenu").classList.contains("panne")) return;
    niveauAnneau = (niveauAnneau + 1) % 3;
    const c = $("#anneau .centre");
    c.classList.remove("change");
    if (!reduit()) { void c.offsetWidth; c.classList.add("change"); }
    const v = poseNiveauAnneau(j, true);
    $("#annonce").textContent = `${v.dit}.`;
  });
  // Objectif ajusté par un rattrapage accepté (lot web v6) : visible sous l'anneau ; il ouvre « Comment Merlin calcule ».
  // Libellé de Fable (t_09b2930e) : « Objectif 1 530 kcal · rattrapage du 28/11 (−270), jour 2 sur 4 »
  function rendAjuste(j) {
    const b = $("#puce-ajuste"), a = j.ajustement_kcal || 0, x = (j.rattrapages || [])[0];
    b.hidden = !(a < -0.5);
    if (b.hidden) return;
    // lot web v7 : l'objectif du plan (sans le bonus), et le bonus au bout de la même puce (Fable : « … jour 2 sur 4 ·
    // +110 activité ») : une seule puce sous l'anneau
    const o = j.objectif_kcal != null ? j.objectif_kcal : j.cible_kcal, puce = (j.activite_textes || {}).puce;
    $("#puce-ajuste-texte").textContent = (x
      ? `Objectif ${ent(o)} kcal · rattrapage du ${dateFr(x.jour_exces, { day: "2-digit", month: "2-digit" })} (−${ent(x.kcal)}), jour ${x.jour_n} sur ${x.jours_total}`
      : `Objectif ${ent(o)} kcal (−${ent(-a)})`) + (puce ? ` · ${puce}` : "");
  }
  // Bonus d'activité du jour (lot web v7, règle et libellés de Fable, carte t_a6f5023b, textes faits par le serveur) :
  // la puce « +110 activité » ouvre « Comment Merlin calcule » sur l'activité ; un jour de plan, la puce du rattrapage
  // la porte ; un jour calme, coupé ou sans Apple Santé : rien (ni zéro ni signe moins) ; historique court, donnée en
  // attente ou périmée, valeur illisible : une ligne grise, discrète, le jour même.
  function rendActivite(j) {
    const t = j.activite_textes || {}, ajuste = (j.ajustement_kcal || 0) < -0.5;
    const b = $("#puce-activite");
    $("#puce-activite-texte").textContent = t.puce || "";
    b.hidden = !t.puce || ajuste || !!j.futur;
    b.setAttribute("aria-label", t.ligne ? `${t.ligne}. Comment Merlin calcule` : "Comment Merlin calcule");
    const e = $("#etat-activite");
    e.textContent = t.etat || "";
    e.hidden = !t.etat || !!j.futur;
  }

  // « Tu as bien mangé ça ? » (lot web v5) : le jour venu, chaque repas prévu demande sa confirmation ; « Oui » la
  // donne, « Modifier » ouvre le repas (quantités modifiables). Le repas compte déjà : c'est le journal du jour.
  function rendAConfirmer(j) {
    const carte = $("#a-confirmer"), z = $("#a-confirmer-liste");
    const liste = j.a_confirmer || [];
    carte.hidden = !liste.length;
    z.textContent = "";
    for (const a of liste) {
      // le repas et ses calories sur la première ligne, toujours lisibles ; le résumé dessous, sur deux lignes au plus
      // (relecture t_465fa83e, m3 : « Saumon, Riz basm… », calories masquées)
      z.append(el("li", {},
        el("span", { class: "nom" }, el("b", {}, NOMS_REPAS[a.repas], el("span", { class: "kcal num", texte: ` · ${ent(a.energie_kcal)} kcal` })),
          el("small", { texte: a.resume })),
        el("button", { class: "pastille", type: "button", "data-confirmer": a.repas, "aria-label": `Oui, ${LE_REPAS[a.repas]} est bien mangé`,
          onclick: action(async (ev) => {
            const bouton = ev.currentTarget;
            bouton.disabled = true;
            let r;
            try {
              r = await api("POST", "/api/journal/confirmer", { ids: a.ids, jour: j.date });
            } catch (e) {
              bouton.disabled = false; // en panne : « Oui » se touche de nouveau (relecture t_465fa83e, m1)
              throw e;
            }
            if (etat.ecran === "jour" && etat.date === j.date) rendJour(r.jour);
            // annulation possible : « Annuler » juste après « Oui », comme après une copie ; les lignes redeviennent
            // prévues. Le bandeau est celui de ce jour : changer de jour le retire (m6)
            montreToast(`Oui pour ${LE_REPAS[a.repas]} : c'est noté.`, null, "jour", async () => {
              const x = await api("POST", "/api/journal/confirmer", { ids: a.ids, jour: j.date, annuler: true });
              montreToast("Confirmation annulée", null, etat.ecran);
              if (etat.ecran === "jour" && etat.date === j.date) rendJour(x.jour);
            });
            $("#toast").dataset.jour = j.date;
          }, "jour"), texte: "Oui" }),
        el("button", { class: "pastille", type: "button", "data-modifier": a.repas, "aria-label": `Modifier ${LE_REPAS[a.repas]}`,
          onclick: () => { etat.repasOuvert = a.repas; montre("repas"); }, texte: "Modifier" })));
    }
  }

  // ---------- hub du jour (lot web v4, demande de Meddy du 27/11) : six pastilles arrondies sous l'anneau, chacune
  // avec son pictogramme dessiné (pas d'emoji) : protéines, lipides, glucides (consommé / cible), dépense active et
  // pas (Apple Santé), poids du jour. Une pastille vide reste discrète (« — ») et invite à la remplir. Au premier
  // affichage d'un jour, les chiffres montent et les pastilles se remplissent (< 1 s) ; une cible atteinte
  // scintille une fois ; rien de cela avec « réduire les animations ».
  const PICTOS_HUB = {
    proteines: "M7.2 15.6 C 4.6 13.3, 5.6 8.1, 9.8 6.3 C 13.8 4.6, 18 7.1, 17.6 10.9 C 17.3 14.1, 14.5 15.6, 12 16.2 L 9.3 19.3 C 8.7 20, 7.6 19.8, 7.4 19 C 7.2 18.2, 7.7 17.4, 7.2 15.6 Z M11 9.6 C 12 8.8, 13.6 8.8, 14.4 9.7",
    lipides: "M12 3.3 C 10 6.9, 6.3 10.3, 6.4 14.1 C 6.5 17.5, 9 20.3, 12.1 20.2 C 15.3 20.1, 17.7 17.3, 17.6 13.9 C 17.5 10.3, 13.9 6.8, 12 3.3 Z M9.4 14.5 C 9.6 16.1, 10.6 17.2, 12 17.5",
    glucides: "M12 20.6 C 12.1 16.4, 11.9 11.6, 12 7.4 M12 9.6 C 9.7 9.4, 8.5 7.7, 8.7 5.5 C 10.9 5.7, 12 7.3, 12 9.6 C 12.1 7.3, 13.3 5.6, 15.4 5.5 C 15.6 7.7, 14.3 9.4, 12 9.6 Z M12 13.6 C 9.6 13.5, 8.5 11.8, 8.6 9.7 M12 13.6 C 14.4 13.4, 15.5 11.8, 15.4 9.7 M12 17.4 C 9.7 17.3, 8.6 15.7, 8.7 13.7 M12 17.4 C 14.3 17.2, 15.4 15.6, 15.3 13.7",
    energie: "M12.5 3.3 C 13.1 6.8, 17.6 8.9, 17.4 13.8 C 17.2 17.6, 14.8 20.4, 11.8 20.5 C 8.6 20.6, 6.4 18, 6.5 14.9 C 6.6 12.4, 8 10.9, 9.4 9.6 C 9.6 11.6, 10.2 12.7, 11.3 13.1 C 10.8 9.6, 11.5 6.2, 12.5 3.3 Z",
    pas: "M8.6 12.6 C 7 12.7, 5.8 11, 5.9 8.6 C 6 6.3, 7.1 4.4, 8.6 4.5 C 10.1 4.6, 10.8 6.6, 10.6 8.8 C 10.4 11, 9.9 12.5, 8.6 12.6 Z M6.4 14.8 C 7.6 15.3, 9.3 15.2, 10.4 14.6 C 10.6 16.1, 9.7 17.2, 8.4 17.2 C 7.2 17.2, 6.4 16.2, 6.4 14.8 Z M15.4 15.6 C 14 15.6, 13.4 14.1, 13.5 12.2 C 13.7 10.1, 14.6 8.5, 16 8.6 C 17.4 8.8, 18.2 10.6, 18 12.6 C 17.8 14.5, 16.8 15.6, 15.4 15.6 Z M13.6 17.6 C 14.7 18.2, 16.4 18.2, 17.6 17.6 C 17.6 19.1, 16.7 20.1, 15.5 20.1 C 14.3 20, 13.6 19, 13.6 17.6 Z",
    poids: "M5.5 5.5 L 18.5 5.5 C 19.6 5.5, 20 6, 20 7 L 20 19 C 20 19.8, 19.6 20.2, 18.8 20.2 L 5.2 20.2 C 4.4 20.2, 4 19.8, 4 19 L 4 7 C 4 6, 4.5 5.5, 5.5 5.5 Z M8 11 C 8.5 8, 15.5 8, 16 11 M12 11 L 14 8.8",
  };
  const svgHub = (d, classe) => {
    const s = document.createElementNS(NS, "svg");
    s.setAttribute("viewBox", "0 0 24 24");
    s.setAttribute("class", classe);
    s.setAttribute("aria-hidden", "true");
    const p = document.createElementNS(NS, "path");
    p.setAttribute("d", d);
    s.append(p);
    return s;
  };
  const FIN = "\u202f"; // espace fine insécable entre un nombre et « / »
  function metriquesHub(j) {
    const s = j.sante || {};
    const santeInvite = j.futur ? "à venir" : j.sante_reliee ? "rien reçu ce jour" : "relier Apple Santé";
    const macro = (k, nom) => {
      const c = j[`${k}_g`] || 0, cible = j[`cible_${k}_g`];
      const e = (j.macros && j.macros[k]) || "en_cours";
      return { k, nom, etat: e === "sans_cible" ? "en_cours" : e, n: c, cible, unite: "g", fmt: ent,
        part: cible ? Math.min(1, c / cible) : 0 };
    };
    const mesure = (k, nom, v, unite, fmt, invite, go) => (v == null
      ? { k, nom, etat: "vide", n: null, unite, fmt, part: 0, invite, go }
      : { k, nom, etat: "plein", n: v, unite, fmt, part: 1, go });
    return [
      macro("proteines", "protéines"), macro("lipides", "lipides"), macro("glucides", "glucides"),
      mesure("energie", "dépense", s.energie_active_kcal, "kcal", ent, santeInvite, "sante"),
      mesure("pas", "pas", s.pas, "", ent, santeInvite, "sante"),
      // jour passé : la pesée se note pour aujourd'hui ; l'invitation ne promet pas une pesée de ce jour-là
      // (relecture v4, m6)
      mesure("poids", "poids", j.poids ? j.poids.jour_kg : null, "kg", dec,
        j.date !== aujourdhui() ? "voir mon poids" : "touche pour peser", "balance"),
    ];
  }
  // un nombre qui monte de « de » à « a » en 0,6 s (requestAnimationFrame), puis s'arrête
  function monte(elt, de, a, fmt) {
    if (reduit() || de === a) { elt.textContent = fmt(a); return; }
    const t0 = performance.now();
    const pas = (t) => {
      const p = Math.min(1, (t - t0) / 600);
      elt.textContent = fmt(p < 1 ? de + (a - de) * (1 - Math.pow(1 - p, 3)) : a);
      if (p < 1) requestAnimationFrame(pas);
    };
    requestAnimationFrame(pas);
  }
  let hubAnime = null; // jour dont le hub a déjà été montré dans ce lancement
  function rendHub(j, apresAjout) {
    const z = $("#hub");
    const avant = etat.hub && etat.hub.date === j.date ? etat.hub : null;
    const premier = hubAnime !== j.date;
    hubAnime = j.date;
    // premier affichage du jour : tout part de zéro ; après un ajout : de la valeur d'avant ; sinon rien ne bouge
    const anime = !reduit() && (premier || !!(apresAjout && avant));
    z.textContent = "";
    const valeurs = {}, remplis = {}, parts = [];
    for (const m of metriquesHub(j)) {
      const attrs = { class: "pastille-hub", "data-metrique": m.k, "data-etat": m.etat };
      if (m.go) Object.assign(attrs, { type: "button", "data-go": m.go });
      const p = el(m.go ? "button" : "div", attrs);
      const valeur = el("b", { class: "pastille-valeur num" });
      const n = el("span", { class: "hub-n" });
      if (m.n == null) n.textContent = "—";
      if (m.cible !== undefined) {
        const cible = el("span", { class: "hub-cible", texte: m.cible == null ? "—" : ent(m.cible) });
        if (m.k === "proteines") { n.id = "prot"; cible.id = "prot-cible"; }
        valeur.append(n, `${FIN}/${FIN}`, cible, "\u00a0g");
      } else valeur.append(n, m.unite && m.n != null ? `\u00a0${m.unite}` : "");
      const nom = el("span", { class: "pastille-nom" }, svgHub(PICTOS_HUB[m.k], "picto-hub"), m.nom);
      if (m.etat === "atteinte") nom.append(svgHub("M5 12.5 L 10 17 L 19 7", "coche-hub"));
      if (m.etat === "vide") {
        p.append(el("span", { class: "pastille-nom" }, svgHub(PICTOS_HUB[m.k], "picto-hub"), valeur, el("span", { texte: m.nom })),
          el("span", { class: "pastille-invite", texte: m.invite }));
        p.setAttribute("aria-label", `${majuscule(m.nom)} : rien ${j.date !== aujourdhui() ? "ce jour-là" : "pour l'instant"}, ${m.invite}`);
      } else {
        p.append(valeur, nom);
        if (m.go) p.setAttribute("aria-label", `${majuscule(m.nom)} : ${m.fmt(m.n)}${m.unite ? ` ${m.unite}` : ""}`);
      }
      z.append(p);
      if (m.n != null) {
        valeurs[m.k] = m.n;
        const de = anime ? (premier ? 0 : (avant && avant.valeurs[m.k]) || 0) : m.n;
        if (anime && de !== m.n) monte(n, de, m.n, m.fmt); else n.textContent = m.fmt(m.n);
      }
      remplis[m.k] = m.part;
      const depart = !anime ? m.part : premier ? 0 : avant && avant.remplis[m.k] != null ? avant.remplis[m.k] : 0;
      parts.push([p, m, depart]);
    }
    etat.hub = { date: j.date, valeurs, remplis };
    for (const [p, , part] of parts) p.style.setProperty("--part", String(part));
    if (anime) {
      void z.offsetWidth; // départ posé : la transition du remplissage part de là
      for (const [p, m] of parts) p.style.setProperty("--part", String(m.part));
    }
    // une cible atteinte scintille une fois (par jour et par lancement), après le remplissage
    for (const [p, m] of parts) {
      const cle = `${j.date}:${m.k}`;
      if (m.etat !== "atteinte" || etat.hubScintille.has(cle)) continue;
      etat.hubScintille.add(cle);
      if (!effetsPermis()) continue;
      setTimeout(() => {
        if (!p.isConnected || etat.ecran !== "jour") return;
        p.classList.add("scintille");
        setTimeout(() => p.classList.remove("scintille"), 850);
      }, anime ? 650 : 120);
    }
  }

  // ---------- première utilisation : trois bulles successives (le +, un repas, l'anneau), passées d'un toucher
  // n'importe où (elles ne bloquent rien : le toucher fait aussi son effet), vues une fois sur ce téléphone
  const CLE_BULLES = "merlin.bulles-vues";
  const BULLES = [
    ["plus", ".screen.on .plus", "Touche le + pour noter ce que tu manges.", "dessus"],
    ["repas", ".screen.on [data-ouvre-repas]", "Touche un repas pour voir, ajouter ou retirer ce qu'il contient.", "dessous"],
    ["anneau", "#anneau", "L'anneau se remplit au fil du jour. Au centre : ce qu'il te reste.", "dessous"],
  ];
  let bulle = null;
  const bullesVues = () => { try { return Number(localStorage.getItem(CLE_BULLES)) || 0; } catch { return BULLES.length; } };
  function retireBulle() { if (bulle) { bulle.remove(); bulle = null; } document.body.classList.remove("bulle-plus"); }
  function montreBulle() {
    const i = bullesVues();
    if (bulle || etat.ecran !== "jour" || i >= BULLES.length || $("#infobulle").open) return;
    if (geste) { setTimeout(montreBulle, 300); return; } // balayage en cours : la bulle attend sa fin
    const [nom, sel, texte, cote] = BULLES[i];
    const cible = $(sel);
    if (!cible) return;
    bulle = el("div", { class: `bulle ${cote}`, "data-bulle": nom, role: "note" },
      el("p", { texte }), el("small", { texte: `${i + 1} sur ${BULLES.length} · touche pour continuer` }));
    document.body.append(bulle);
    // lecteur d'écran : la bulle est lue dans la zone vivante polie (relecture t_7c6e5b36, m6)
    $("#annonce").textContent = `${texte} Astuce ${i + 1} sur ${BULLES.length}.`;
    document.body.classList.toggle("bulle-plus", nom === "plus"); // elle dit la même chose que l'invitation
    const r = cible.getBoundingClientRect(), b = bulle.getBoundingClientRect();
    const x = Math.min(innerWidth - b.width - 12, Math.max(12, r.left + r.width / 2 - b.width / 2));
    const y = cote === "dessus" ? r.top - b.height - 16 : r.bottom + 16;
    bulle.style.left = `${x + scrollX}px`;
    bulle.style.top = `${Math.max(8, y) + scrollY}px`;
    bulle.style.setProperty("--pointe", `${Math.round(r.left + r.width / 2 - x)}px`);
  }
  function passeBulle() {
    if (!bulle) return;
    retireBulle();
    try { localStorage.setItem(CLE_BULLES, String(bullesVues() + 1)); } catch { /* stockage refusé */ }
    setTimeout(montreBulle, 260);
  }
  document.addEventListener("pointerdown", passeBulle, { capture: true, passive: true });
  // au clavier, Entrée, Échap ou Espace font comme un toucher (relecture t_7c6e5b36, m6) : la touche garde son effet
  document.addEventListener("keydown", (e) => { if (["Enter", "Escape", " "].includes(e.key)) passeBulle(); }, { capture: true });

  // moment 5 : dépassement signalé sans reproche, un bandeau à bord corail (jamais un fond plein)
  function montreBandeau(b, j, arrive) {
    const dessus = j.etat === "depasse" && j.ecart_kcal != null;
    const etaitCache = b.hidden;
    b.hidden = !dessus;
    if (!dessus) return;
    $(".bandeau-titre", b).textContent = `${ent(j.ecart_kcal)} kcal au-dessus de ta cible`;
    b.classList.toggle("arrive", arrive && etaitCache && !reduit());
  }

  // ---------- moment 8 : le lundi, la semaine écoulée en une carte, vue une fois
  const CLE_BILAN = "merlin.bilan-vu";
  const lireVu = () => { try { return localStorage.getItem(CLE_BILAN); } catch { return null; } };
  const noteVu = (d) => { try { localStorage.setItem(CLE_BILAN, d); } catch { /* stockage refusé : la carte reviendra */ } };
  const estLundi = (iso) => new Date(`${iso}T12:00:00`).getDay() === 1;
  async function bilanDuLundi() {
    const carte = $("#bilan");
    const auj = aujourdhui();
    if (etat.date !== auj || !estLundi(auj) || etat.bilanFerme === auj) { carte.hidden = true; return; }
    if (etat.bilan && etat.bilan.lundi === auj) return; // déjà posé dans ce lancement : il reste jusqu'à « Fermer »
    if (lireVu() === auj) { carte.hidden = true; return; } // vu lors d'un lancement précédent
    let r;
    try {
      r = await api("GET", `/api/bilan?lundi=${auj}`);
    } catch (e) {
      if (e instanceof HorsLigne || e instanceof NonConnecte) throw e;
      carte.hidden = true; // une carte bonus : son échec n'affiche pas d'erreur sur le jour
      return;
    }
    if (etat.ecran !== "jour" || aujourdhui() !== auj) return;
    etat.bilan = { lundi: auj };
    if (!r.bilan) { carte.hidden = true; return; }
    rendBilan(r.bilan);
    noteVu(auj);
    carte.hidden = false;
    carte.classList.toggle("arrive", !reduit());
  }
  function rendBilan(b) {
    const court = (iso) => dateFr(iso, { weekday: "long", day: "numeric", month: "long" });
    $("#bilan-dates").textContent = `Du ${court(b.du)} au ${court(b.au)}`;
    const z = $("#bilan-liste");
    z.textContent = "";
    const pluriel = (n, mot) => `${mot}${n > 1 ? "s" : ""}`;
    const li = (...enfants) => z.append(el("li", {}, ...enfants));
    li(el("b", { class: "num", texte: String(b.jours_notes) }), ` ${pluriel(b.jours_notes, "jour")} ${pluriel(b.jours_notes, "noté")} sur 7`);
    li(el("b", { class: "num", texte: ent(b.moyenne_kcal) }), " kcal par jour en moyenne",
      b.cible_kcal ? el("span", { class: "encre-douce", texte: `(cible ${ent(b.cible_kcal)})` }) : null);
    // menthe et coche pour ce qui est atteint ; un zéro reste neutre
    const compteur = (n) => el("b", { class: n > 0 ? "num ok" : "num", texte: n > 0 ? `✓ ${n}` : "0" });
    if (b.cible_kcal) li(compteur(b.jours_dans_cible), ` ${pluriel(b.jours_dans_cible, "jour")} dans la cible`);
    li(compteur(b.jours_proteines), ` ${pluriel(b.jours_proteines, "jour")} avec tes protéines`);
    if (b.variation_kg != null) {
      const v = b.variation_kg;
      li(el("b", { class: "num poids", texte: `${v > 0 ? "+" : v < 0 ? "−" : ""}${dec(Math.abs(v))} kg` }), " sur la semaine");
    }
  }

  // ---------- détail d'un repas
  ENTREES.repas = async () => {
    lirePhotoActive().catch(() => {});
    const j = etat.jour && etat.jour.date === etat.date ? etat.jour : await api("GET", `/api/jour?date=${etat.date}`);
    etat.jour = j;
    const r = etat.repasOuvert;
    $("#t-repas").textContent = NOMS_REPAS[r];
    const z = $("#repas-lignes");
    z.textContent = "";
    const lignes = j.repas[r].lignes;
    // repas prévu, jour venu (lot web v5) : « Tu as bien mangé ça ? », quantités modifiables, un bouton
    const aConfirmer = j.futur ? [] : lignes.filter((l) => l.prevu);
    const carte = $("#repas-confirmer");
    carte.hidden = !aConfirmer.length;
    // une seule action principale par écran : tant que la question est posée, c'est « C'est bien ça »
    $("#ajouter-au-repas").classList.toggle("plein", !aConfirmer.length);
    $("#ajouter-au-repas").classList.toggle("second", !!aConfirmer.length);
    etat.confirmation = aConfirmer.length ? { jour: j.date, lignes: aConfirmer,
      champs: lignesModifiables($("#confirmer-lignes"), aConfirmer, () => {}) } : null;
    // repas vide : Merlin a faim, et un seul bouton, sous lui (ajout de Meddy du 27/11)
    const vide = !lignes.length;
    $("#repas-faim").hidden = !vide;
    z.hidden = vide;
    $("#repas-bas").hidden = vide;
    $("#aide-gestes").hidden = vide;
    if (vide) dessineFaim();
    ligneOuverte = null;
    for (const l of lignes) z.append(ligneAliment(l, j));
  };

  // ---------- un aliment d'un repas (lot web v6, demande de Meddy du 01/12) : conventions établies, rien d'inventé
  // (Apple HIG : Gestures, Lists and tables, Swipe actions, menus contextuels ; WWDC 2018 « Designing Fluid
  // Interfaces » : le contenu suit le doigt, on peut changer d'avis en cours de geste ; Material 3 : Gestures, Swipe to
  // dismiss). Toucher → la fiche. Balayer vers la gauche → « Supprimer » révélé en rouge, comme Mail et Rappels ; un
  // balayage complet supprime. Appui long → menu (Modifier, Dupliquer, Déplacer vers…, Supprimer). Chaque geste a son
  // alternative visible : la ligne se touche (fiche, qui fait tout ce que fait le menu) et « Supprimer » est sur chaque
  // ligne (VoiceOver). Un geste commencé sur une ligne appartient à la ligne : il ne change pas de jour. Glisser-déposer
  // vers un autre repas : non (un seul repas par écran sur un téléphone, rien de fiable où déposer) ; « Déplacer
  // vers… » le fait.
  const REVELE = 92, APPUI_LONG = 500, BOUGE = 10;
  let ligneOuverte = null;
  function fermeLigne(ligne, anime = true) {
    if (!ligne) return;
    const g = $(".ligne-glisse", ligne);
    g.style.transition = anime && !reduit() ? "" : "none";
    g.style.transform = "";
    ligne.classList.remove("ouverte", "revele");
    const r = $(".supprimer-revele", ligne);
    r.hidden = true;
    r.setAttribute("aria-hidden", "true");
    r.tabIndex = -1;
    if (ligneOuverte === ligne) ligneOuverte = null;
  }
  document.addEventListener("touchstart", (e) => {
    if (ligneOuverte && !(e.target.closest && e.target.closest(".ligne.aliment") === ligneOuverte)) fermeLigne(ligneOuverte);
  }, { passive: true, capture: true });
  function ligneAliment(l, j) {
    const sous = `${dec(l.quantite)} ${l.unite}${l.marque ? ` · ${l.marque}` : ""}${l.prevu ? " · prévu" : ""}`;
    const revele = el("button", { type: "button", class: "supprimer-revele", tabindex: "-1", "aria-hidden": "true", texte: "Supprimer",
      onclick: action(() => supprimeLigne(l), "repas") });
    revele.hidden = true;
    const ouvre = el("button", { type: "button", class: "ouvre-aliment", "aria-label": `${l.nom}, ${dec(l.quantite)} ${l.unite}, ${ent(l.energie_kcal)} kcal. Ouvrir la fiche`,
      onclick: () => {
        if (ligne.dataset.sansClic === "1") { delete ligne.dataset.sansClic; return; } // l'appui long a ouvert le menu
        if (ligne.classList.contains("ouverte")) return fermeLigne(ligne); // « Supprimer » révélé : toucher le referme
        ouvreFiche(l);
      } },
    el("span", { class: "nom" }, l.nom, el("small", { texte: sous })),
    el("span", { class: "gris num", texte: ent(l.energie_kcal) }));
    const glisse = el("div", { class: "ligne-glisse" }, ouvre,
      el("button", { type: "button", class: "retirer", "aria-label": `Supprimer ${l.nom}`, texte: "Supprimer",
        onclick: action(() => supprimeLigne(l), "repas") }));
    const ligne = el("div", { class: l.prevu ? "ligne aliment prevu" : "ligne aliment", "data-ligne": String(l.id) }, revele, glisse);
    gesteLigne(ligne, glisse, revele, l);
    ligne.addEventListener("contextmenu", (e) => { e.preventDefault(); if (!$("#menu-aliment").open) ouvreMenu(l); });
    return ligne;
  }
  // geste sur une ligne : décidé après 10 px (horizontal : balayage ; vertical : la liste défile) ; immobile 500 ms :
  // appui long. La suite du toucher s'écoute sur l'élément touché (MDN, Touch.target), comme `balayable`.
  function gesteLigne(ligne, glisse, revele, l) {
    let g = null;
    const pose = (x) => { glisse.style.transform = x ? `translateX(${x}px)` : ""; };
    const lache = () => {
      const x = g;
      g = null;
      if (x) {
        clearTimeout(x.minute);
        x.cible.removeEventListener("touchmove", bouge);
        x.cible.removeEventListener("touchend", finit);
        x.cible.removeEventListener("touchcancel", annule);
        ligne.classList.remove("touchee");
      }
      return x;
    };
    const bouge = (e) => {
      if (!g) return;
      const t = e.touches[0];
      if (!t) return;
      const dx = t.clientX - g.x, dy = t.clientY - g.y;
      if (!g.mode) {
        if (Math.abs(dx) < BOUGE && Math.abs(dy) < BOUGE) return;
        clearTimeout(g.minute);
        ligne.classList.remove("touchee");
        if (Math.abs(dy) >= Math.abs(dx)) { lache(); return; } // la liste défile
        g.mode = "glisse";
        glisse.style.transition = "none";
        revele.hidden = false;
        ligne.classList.add("revele"); // le « Supprimer » de la ligne s'efface : un seul à la fois
      }
      if (e.cancelable) e.preventDefault(); // la page ne défile pas pendant le balayage
      g.dx = dx;
      const x = Math.min(0, g.depart + dx);
      pose(reduit() ? Math.min(0, Math.max(-REVELE, x)) : x > -REVELE ? x : -REVELE + (x + REVELE) * 0.9);
    };
    const finit = (e) => {
      const x = lache();
      if (!x) return;
      if (x.long) { // pas de « clic » après l'appui long : le menu est ouvert, la fiche ne s'ouvre pas
        if (e.cancelable) e.preventDefault();
        ligne.dataset.sansClic = "1";
        setTimeout(() => { delete ligne.dataset.sansClic; }, 600);
        return;
      }
      if (x.mode !== "glisse") return;
      const fin = x.depart + x.dx, largeur = ligne.getBoundingClientRect().width;
      glisse.style.transition = reduit() ? "none" : "";
      if (fin < -largeur * 0.55) { // balayage complet : supprimé (comme Mail)
        pose(-largeur);
        action(() => supprimeLigne(l), "repas")();
      } else if (fin < -REVELE / 2) {
        pose(-REVELE);
        ligne.classList.add("ouverte");
        revele.removeAttribute("aria-hidden"); // ouvert : c'est lui, le « Supprimer » de la ligne
        revele.tabIndex = 0;
        if (ligneOuverte && ligneOuverte !== ligne) fermeLigne(ligneOuverte);
        ligneOuverte = ligne;
      } else fermeLigne(ligne);
    };
    const annule = () => { const x = lache(); if (x && x.mode === "glisse") fermeLigne(ligne); };
    ligne.addEventListener("touchstart", (e) => {
      lache();
      const t = e.touches[0];
      if (e.touches.length !== 1 || t.clientX <= BORD || !e.target) return; // le bord gauche reste au retour
      const ouverte = ligne.classList.contains("ouverte");
      g = { x: t.clientX, y: t.clientY, dx: 0, mode: null, long: false, cible: e.target, depart: ouverte ? -REVELE : 0 };
      ligne.classList.add("touchee"); // retour visible tout de suite (< 100 ms)
      g.minute = ouverte ? null : setTimeout(() => {
        if (!g || g.mode) return;
        g.long = true;
        ligne.classList.remove("touchee");
        ouvreMenu(l);
      }, APPUI_LONG);
      e.target.addEventListener("touchmove", bouge, { passive: false });
      e.target.addEventListener("touchend", finit, { passive: false });
      e.target.addEventListener("touchcancel", annule, { passive: true });
    }, { passive: true });
  }
  // supprimer : la ligne passe par la corbeille du serveur ; « Supprimé · Annuler » 5 s la remet telle quelle.
  // Une suppression à la fois (relecture t_ca680d84, I3) : un toucher pendant qu'une suppression est en route est
  // ignoré ; la liste vient de bouger (la ligne du dessus arrive sous le doigt, le bandeau pousse la liste) : ni
  // « Supprimer » ni « Annuler » ne répondent pendant GARDE_TOUCHER ms, et la liste est inerte ; « Annuler » rend
  // tout ce qui a été supprimé pendant que le bandeau est là.
  const suppression = { enRoute: false, garde: 0, lignes: [], minute: null };
  function gardeSuppression(ecran) {
    suppression.garde = performance.now() + GARDE_TOUCHER;
    const liste = $(`.screen[data-id="${ecran}"] #repas-lignes`) || $(`.screen[data-id="${ecran}"]`);
    if (!liste) return;
    liste.inert = true;
    clearTimeout(suppression.minute);
    suppression.minute = setTimeout(() => { liste.inert = false; }, GARDE_TOUCHER);
  }
  async function supprimeLigne(l, ecran = "repas") {
    if (suppression.enRoute || performance.now() < suppression.garde) return;
    suppression.enRoute = true;
    let r;
    try {
      try {
        r = await api("DELETE", `/api/journal/${l.id}`);
      } catch (e) {
        if (e.statut !== 404) { if (etat.ecran === "repas") await ENTREES.repas(); throw e; }
        r = { jour: null }; // déjà supprimée (réponse perdue puis réessai)
      }
      etat.jour = r.jour && r.jour.date === etat.date ? r.jour : null;
      // le bandeau encore là : cette suppression s'ajoute aux siennes
      const t = $("#toast");
      if (!(etat.toast && etat.toast.suppression && !t.hidden && t.dataset.ecran === ecran)) suppression.lignes = [];
      suppression.lignes.push(l);
      const ls = suppression.lignes.slice();
      if (etat.ecran === "repas") await ENTREES.repas();
      montreToast(ls.length > 1 ? `${ls.length} aliments supprimés` : `Supprimé : ${l.nom}`, null, ecran, async () => {
        suppression.lignes = [];
        const x = await api("POST", "/api/journal/restaurer", { ids: ls.map((y) => y.id) });
        etat.jour = x.jour && x.jour.date === etat.date ? x.jour : null;
        const n = x.lignes.length;
        montreToast(!n ? "Trop tard pour annuler." : n > 1 ? `${n} aliments sont revenus.` : `${x.lignes[0].nom} est revenu.`, null, etat.ecran);
        if (etat.ecran === "repas") await ENTREES.repas();
      }, 5000);
      etat.toast.suppression = true;
      gardeSuppression(ecran);
    } finally {
      suppression.enRoute = false;
    }
  }
  // modifier (fiche, déplacer) : « Annuler » remet la ligne comme avant
  async function modifieLigne(l, champs, texte, ecran = "repas") {
    const r = await api("PATCH", `/api/journal/${l.id}`, champs);
    etat.jour = r.jour.date === etat.date ? r.jour : null;
    if (etat.ecran === "repas") await ENTREES.repas();
    const avant = r.avant;
    montreToast(texte, null, ecran, async () => {
      // relecture t_ca680d84, m4 : une ligne prévue redevient prévue
      const x = await api("PATCH", `/api/journal/${l.id}`, { quantite: avant.quantite, repas: avant.repas, jour: avant.jour,
        ...(avant.prevu ? { prevu: true } : {}) });
      etat.jour = x.jour.date === etat.date ? x.jour : null;
      montreToast("Modification annulée", null, etat.ecran);
      if (etat.ecran === "repas") await ENTREES.repas();
    }, 5000);
  }
  async function dupliqueLigne(l, ecran = "repas") {
    const r = await api("POST", `/api/journal/${l.id}/dupliquer`, { id_client: nouvelId() });
    etat.jour = r.jour.date === etat.date ? r.jour : null;
    if (etat.ecran === "repas") await ENTREES.repas();
    montreToast(`Dupliqué : ${l.nom}`, [r.ligne.id], ecran, null, 5000);
  }

  // menu d'un aliment (appui long) : une feuille du bas, comme les autres couches de Merlin
  const menu = $("#menu-aliment");
  let menuLigne = null;
  function ouvreMenu(l) {
    menuLigne = l;
    $("#t-menu-aliment").textContent = l.nom;
    $("#menu-principal").hidden = false;
    $("#menu-deplacer").hidden = true;
    if (!menu.open) { if (typeof menu.showModal === "function") menu.showModal(); else menu.setAttribute("open", ""); }
    $("#t-menu-aliment").focus({ preventScroll: true });
  }
  function fermeMenu() {
    if (menu.open) { if (typeof menu.close === "function") menu.close(); else menu.removeAttribute("open"); }
  }
  menu.addEventListener("click", (e) => { if (e.target === menu) fermeMenu(); }); // toucher le voile ferme
  $("#fermer-menu").addEventListener("click", fermeMenu);
  // relecture t_c8ab9189, n3 : le menu se ferme dès le premier toucher (« Supprimer », « Dupliquer »…) ; le second
  // toucher d'un double toucher tombe alors sur l'écran dessous (« + Ajouter à ce repas »), qui partait et emportait
  // le bandeau « Annuler ». Ce second toucher ne fait rien s'il arrive dans la seconde, à moins de 30 px du premier ;
  // un toucher ailleurs (« Annuler » du bandeau) répond tout de suite. Clavier (detail 0) : rien ne change.
  const DOUBLE_MENU = { ms: 1000, px: 30 };
  let toucherMenu = null, gardeMenu = null;
  menu.addEventListener("click", (e) => { if (e.detail > 0) toucherMenu = { x: e.clientX, y: e.clientY }; }, true);
  menu.addEventListener("close", () => {
    gardeMenu = toucherMenu ? { ...toucherMenu, fin: performance.now() + DOUBLE_MENU.ms } : null;
    toucherMenu = null;
  });
  window.addEventListener("click", (e) => {
    const g = gardeMenu;
    if (!g || menu.open || e.detail === 0) return;
    if (performance.now() > g.fin) { gardeMenu = null; return; }
    if (Math.hypot(e.clientX - g.x, e.clientY - g.y) > DOUBLE_MENU.px) return;
    e.preventDefault();
    e.stopImmediatePropagation();
  }, true);
  menu.addEventListener("close", () => { const x = ligneDe(menuLigne); if (x) $(".ouvre-aliment", x).focus({ preventScroll: true }); });
  const ligneDe = (l) => (l ? $(`#repas-lignes [data-ligne="${l.id}"]`) : null);
  $("[data-menu=\"modifier\"]", menu).addEventListener("click", () => { const l = menuLigne; fermeMenu(); if (l) ouvreFiche(l); });
  $("[data-menu=\"dupliquer\"]", menu).addEventListener("click", action(async () => { const l = menuLigne; fermeMenu(); if (l) await dupliqueLigne(l); }, "repas"));
  $("[data-menu=\"supprimer\"]", menu).addEventListener("click", action(async () => { const l = menuLigne; fermeMenu(); if (l) await supprimeLigne(l); }, "repas"));
  $("[data-menu=\"deplacer\"]", menu).addEventListener("click", () => {
    const l = menuLigne;
    if (!l) return;
    const z = $("#menu-deplacer");
    z.textContent = "";
    for (const r of REPAS) {
      if (r === l.repas) continue;
      z.append(el("button", { type: "button", class: "menu-ligne", "data-deplacer": r, texte: `Vers ${LE_REPAS[r]}`,
        onclick: action(async () => {
          fermeMenu();
          await modifieLigne(l, { repas: r }, `Déplacé vers ${LE_REPAS[r]}`);
        }, "repas") }));
    }
    z.append(el("button", { type: "button", class: "menu-ligne", texte: "Un autre jour…",
      onclick: () => { fermeMenu(); ouvreFiche(l, true); } }));
    $("#menu-principal").hidden = true;
    z.hidden = false;
    $("button", z).focus({ preventScroll: true });
  });

  // ---------- fiche d'un aliment (lot web v6) : quantité, kcal, P/L/G et source enregistrés ; quantité, repas et jour
  // modifiables ; « Enregistrer » met à jour le repas et l'anneau ; « Annuler » sur le bandeau qui suit
  function ouvreFiche(l, jourDabord = false) {
    etat.fiche = { ligne: l, repas: l.repas, jourDabord };
    montre("aliment");
  }
  const parCent = (l, n) => (l[`${n}_100g`] == null ? null : (l[`${n}_100g`] * lire($("#aliment-quantite"))) / 100);
  function majFiche() {
    const f = etat.fiche;
    if (!f) return;
    const q = lire($("#aliment-quantite"));
    const ok = q > 0 && q <= 5000;
    for (const [id, n, fmt] of [["#aliment-kcal", "energie_kcal", ent], ["#aliment-prot", "proteines_g", dec],
      ["#aliment-lip", "lipides_g", dec], ["#aliment-gluc", "glucides_g", dec]]) {
      const v = ok ? parCent(f.ligne, n) : null;
      $(id).textContent = v == null ? "—" : fmt(v);
    }
  }
  const SOURCES = { ciqual: "Ciqual (Anses)", usda: "USDA FoodData Central", off: "Open Food Facts" };
  ENTREES.aliment = () => {
    const f = etat.fiche;
    if (!f) return;
    const l = f.ligne;
    $("#t-aliment").textContent = l.nom;
    $("#aliment-marque").textContent = l.marque || "";
    $("#aliment-unite").textContent = l.unite || "g";
    ecrit($("#aliment-quantite"), l.quantite);
    $("#aliment-source").textContent = ["source " + (SOURCES[l.source] || l.source), l.licence, l.version_source].filter(Boolean).join(" · ");
    for (const b of $$("[data-aliment-repas]")) b.setAttribute("aria-pressed", String(b.dataset.alimentRepas === f.repas));
    const jour = $("#aliment-jour");
    jour.max = dernierJour();
    jour.min = "2000-01-01";
    jour.value = l.jour;
    majFiche();
    if (f.jourDabord) jour.focus();
  };
  $("#aliment-quantite").addEventListener("input", majFiche);
  $("#aliment-quantite").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $("#aliment-enregistrer").click(); } });
  for (const b of $$("[data-aliment-repas]")) b.addEventListener("click", () => {
    if (!etat.fiche) return;
    etat.fiche.repas = b.dataset.alimentRepas;
    for (const x of $$("[data-aliment-repas]")) x.setAttribute("aria-pressed", String(x === b));
  });
  $("#aliment-enregistrer").addEventListener("click", action(async () => {
    const f = etat.fiche;
    if (!f) return;
    const l = f.ligne, q = lire($("#aliment-quantite")), jour = $("#aliment-jour").value;
    if (!(q > 0 && q <= 5000)) throw new Error("Quantité : entre 1 et 5 000.");
    if (!jour || jour < "2000-01-01" || jour > dernierJour()) throw new Error("Jour : jusqu'à la fin de la semaine prochaine.");
    const champs = {};
    if (Math.abs(q - l.quantite) > 1e-9) champs.quantite = q;
    if (f.repas !== l.repas) champs.repas = f.repas;
    if (jour !== l.jour) champs.jour = jour;
    const b = $("#aliment-enregistrer");
    if (!Object.keys(champs).length) { etat.fiche = null; return retour(); } // rien n'a changé
    b.disabled = true; // un seul envoi par toucher
    try {
      const deplace = champs.repas || champs.jour;
      const ou = deplace ? `${champs.repas ? LE_REPAS[f.repas] : LE_REPAS[l.repas]}${champs.jour ? `, ${dateLongue(jour)}` : ""}` : "";
      await modifieLigne(l, champs, deplace ? `Déplacé vers ${ou}` : `Enregistré : ${l.nom}`);
    } finally {
      b.disabled = false;
    }
    etat.fiche = null;
    retour(); // le repas, à jour, avec « Annuler »
  }, "aliment"));
  // depuis la fiche : l'action se fait, puis le repas revient, avec son bandeau « Annuler »
  for (const [sel, fn] of [["#aliment-dupliquer", dupliqueLigne], ["#aliment-supprimer", supprimeLigne]]) {
    $(sel).addEventListener("click", action(async () => {
      const f = etat.fiche;
      if (!f) return;
      $(sel).disabled = true;
      try { await fn(f.ligne); } finally { $(sel).disabled = false; }
      etat.fiche = null;
      retour();
    }, "aliment"));
  }

  // « C'est bien ça » : une quantité corrigée s'écrit (et confirme sa ligne), les autres se confirment telles quelles
  $("#confirmer-repas").addEventListener("click", action(async () => {
    const c = etat.confirmation;
    if (!c) return;
    const b = $("#confirmer-repas");
    b.disabled = true;
    try {
      const qs = c.lignes.map((l, i) => lire(c.champs[i]));
      if (qs.some((q) => !(q > 0 && q <= 5000))) throw new Error("Quantité : entre 1 et 5 000.");
      let jour = null;
      const tels = [];
      for (let i = 0; i < c.lignes.length; i++) {
        if (Math.abs(qs[i] - c.lignes[i].quantite) > 1e-9) jour = (await api("PATCH", `/api/journal/${c.lignes[i].id}`, { quantite: qs[i] })).jour;
        else tels.push(c.lignes[i].id);
      }
      if (tels.length) jour = (await api("POST", "/api/journal/confirmer", { ids: tels, jour: c.jour })).jour;
      etat.jour = jour;
      etat.confirmation = null;
      if (etat.ecran === "repas") await ENTREES.repas();
    } finally {
      b.disabled = false;
    }
  }, "repas"));

  // Merlin a faim : dessin original servi à part (/illustrations/merlin_faim.svg), posé dans la page pour prendre
  // les couleurs des jetons ; le chapeau s'affaisse à chaque arrivée (CSS, une fois, coupé si « réduire »)
  let dessinFaim = null;
  function chargeDessinFaim() {
    if (!dessinFaim) {
      dessinFaim = fetch("/illustrations/merlin_faim.svg")
        .then((r) => { if (!r.ok) throw new Error(`dessin : ${r.status}`); return r.text(); })
        .then((texte) => {
          const doc = new DOMParser().parseFromString(texte, "image/svg+xml");
          const svg = doc.documentElement;
          if (svg.localName !== "svg" || doc.getElementsByTagName("parsererror").length) throw new Error("dessin illisible");
          for (const x of svg.querySelectorAll("script, style, foreignObject, image, a")) x.remove();
          for (const x of [svg, ...svg.querySelectorAll("*")]) {
            for (const at of [...x.attributes]) if (/^on|^style$|href$/i.test(at.name)) x.removeAttribute(at.name);
          }
          svg.setAttribute("aria-hidden", "true"); // le texte alternatif est sur son cadre (role="img")
          return svg;
        })
        .catch((e) => { dessinFaim = null; throw e; });
    }
    return dessinFaim;
  }
  async function dessineFaim() {
    let svg;
    try { svg = await chargeDessinFaim(); } catch { return; } // sans le dessin : le texte et le bouton restent
    if (etat.ecran !== "repas" || $("#repas-faim").hidden) return;
    const z = $(".dessin-faim");
    z.textContent = "";
    z.append(document.importNode(svg, true));
  }

  // ---------- ajouter : recherche, récents
  let minuteRecherche = null;
  let enCours = null;
  function rendResultats(liste) {
    const z = $("#resultats");
    z.textContent = "";
    for (const a of liste) {
      const sous = [a.marque, a.source_libelle].filter(Boolean).join(" · ");
      z.append(el("button", { class: "ligne", "data-cle": a.cle, onclick: () => ouvrePortion(a, quantiteHabituelle(a.cle)) },
        el("span", { class: "nom" }, a.nom || a.cle, el("small", { texte: sous })),
        el("span", { class: "gris num", texte: `${ent(a.energie_kcal)} / 100 ${a.unite}` })));
    }
  }
  async function cherche() {
    const q = $("#recherche").value.trim();
    const info = $("#etat-recherche");
    if (enCours) enCours.abort();
    if (q.length < 2) { rendResultats([]); info.textContent = ""; return; }
    enCours = new AbortController();
    info.textContent = "Recherche…";
    let r;
    try {
      r = await api("GET", `/api/chercher?q=${encodeURIComponent(q)}`, undefined, enCours.signal);
    } catch (e) {
      // recherche en erreur : ni lignes fantômes ni « Recherche… » à côté du message (relecture t_7c6e5b36, m2) ;
      // remplacée par une recherche plus récente (AbortError) : c'est elle qui affiche
      if (e.name !== "AbortError") { rendResultats([]); info.textContent = ""; }
      throw e;
    }
    rendResultats(r.resultats);
    info.textContent = r.resultats.length ? (r.partiel ? "Résultats partiels : précise ta recherche." : "")
      : r.partiel ? "Recherche trop longue : précise ta recherche." : "Aucun aliment trouvé.";
  }
  // lignes fantômes dès la frappe (test d'interface du 26/11) : on voit tout de suite que la recherche part
  function rendFantomes() {
    const z = $("#resultats");
    z.textContent = "";
    for (let i = 0; i < 5; i++) {
      z.append(el("div", { class: "ligne fantome", "aria-hidden": "true" }, el("span", { class: "os long" }), el("span", { class: "os court" })));
    }
  }
  function videRecherche() {
    if (enCours) enCours.abort();
    clearTimeout(minuteRecherche);
    $("#recherche").value = "";
    majEffacer($("#recherche"));
    $("#etat-recherche").textContent = "";
    rendResultats([]);
  }
  let recents = [];
  const quantiteHabituelle = (cle) => { const r = recents.find((x) => x.cle === cle); return r ? r.quantite : 100; };
  const repasVise = () => etat.repasForce || repasParDefaut();
  ENTREES.ajout = async () => {
    lirePhotoActive().catch(() => {});
    const repas = repasVise();
    // raccourcis du repas (lot web v4) : en option, leur échec ne bloque pas la recherche
    const sugg = api("GET", `/api/repas/suggestions?jour=${etat.date}&repas=${repas}`).catch((e) => {
      if (e instanceof HorsLigne || e instanceof NonConnecte) throw e;
      return null;
    });
    const [r, s] = await Promise.all([api("GET", "/api/recents"), sugg]);
    if (etat.ecran === "ajout") rendRaccourcis(s, repas);
    recents = r.recents;
    const z = $("#recents");
    z.textContent = "";
    $("#recents-bloc").hidden = !recents.length;
    for (const x of recents) {
      z.append(el("button", { class: "pastille", texte: x.nom,
        onclick: action(async () => { const f = await api("GET", `/api/aliment?cle=${encodeURIComponent(x.cle)}`); ouvrePortion(f.aliment, x.quantite, f); }) }));
    }
  };

  // ---------- repas à reprendre (lot web v4, demande de Meddy du 27/11) : « réduire au maximum la saisie ».
  // Sur un repas vide, en tête de la recherche : le même repas d'hier, les 5 derniers repas, les habituels (calculés
  // par le serveur, merlin_web/repas.py). Un toucher : l'aperçu, quantités modifiables ligne par ligne ; un second :
  // tout le repas ajouté. Les copies recopient les valeurs enregistrées dans le journal (règle du journal).
  const versTexte = (q) => String(Math.round(q * 10) / 10).replace(".", ",");
  const totalLignes = (lignes, champs) => {
    let t = 0;
    for (let i = 0; i < lignes.length; i++) {
      const q = lire(champs[i]);
      if (!(q > 0 && q <= 5000)) return null;
      t += ((lignes[i].energie_kcal_100g || 0) * q) / 100;
    }
    return t;
  };
  // lignes d'un repas à copier, une quantité modifiable par ligne ; « change » : appelé à chaque frappe
  function lignesModifiables(z, lignes, change) {
    z.textContent = "";
    const champs = [];
    for (const l of lignes) {
      const kcal = el("span", { class: "kcal-ligne num" });
      const champ = el("input", { class: "quantite-ligne num", type: "text", inputmode: "decimal", autocomplete: "off",
        enterkeyhint: "done", "aria-label": `Quantité de ${l.nom}, en ${l.unite || "g"}` });
      champ.value = versTexte(l.quantite);
      const maj = () => {
        const q = lire(champ);
        kcal.textContent = q > 0 && l.energie_kcal_100g != null ? `${ent((l.energie_kcal_100g * q) / 100)} kcal` : "—";
      };
      champ.addEventListener("input", () => { maj(); change(); });
      maj();
      champs.push(champ);
      z.append(el("li", {}, el("span", { class: "nom", texte: l.nom }), champ,
        el("span", { class: "unite-ligne", texte: l.unite || "g" }), kcal));
    }
    return champs;
  }
  const lignesAEnvoyer = (lignes, champs) => {
    const out = lignes.map((l, i) => ({ id: l.source_id != null ? l.source_id : l.id, quantite: lire(champs[i]) }));
    if (out.some((x) => !(x.quantite > 0 && x.quantite <= 5000))) throw new Error("Quantité : entre 1 et 5 000.");
    return out;
  };
  const dateCourte = (iso) => dateFr(iso, { weekday: "short", day: "numeric", month: "short" });
  let raccourcisPleins = false;
  const majRaccourcis = () => { $("#raccourcis").hidden = !raccourcisPleins || !!$("#recherche").value.trim(); };
  function rendRaccourcis(s, repas) {
    const z = $("#raccourcis");
    z.textContent = "";
    raccourcisPleins = !!(s && s.vide && (s.hier || s.recents.length || s.habituels.length));
    majRaccourcis();
    if (!raccourcisPleins) return;
    const cartes = [];
    const carte = (sug, titre) => {
      const tete = el("button", { class: "suggestion-tete", type: "button", "aria-expanded": "false" },
        el("span", { class: "suggestion-titre" }, titre,
          sug.fois ? el("span", { class: "suggestion-fois", texte: `×${sug.fois} en 30 jours` }) : null),
        el("span", { class: "suggestion-resume", texte: sug.resume }),
        el("b", { class: "suggestion-kcal num", texte: `${ent(sug.energie_kcal)} kcal` }));
      const liste = el("ul", { class: "lignes-copie" });
      const ajouter = el("button", { class: "bouton plein suggestion-ajouter", type: "button" });
      const detail = el("div", { class: "suggestion-detail", hidden: "" }, liste, ajouter);
      const c = el("article", { class: "carte suggestion", "data-suggestion": sug.type }, tete, detail);
      let champs = [];
      const majTotal = () => {
        const t = totalLignes(sug.lignes, champs);
        ajouter.textContent = `Ajouter ${AU_REPAS[repas]} · ${t == null ? "—" : ent(t)} kcal`;
        ajouter.disabled = t == null;
      };
      // un geste = une copie (relecture v4, I1) : la carte et son bouton sont coupés pendant l'appel
      const toutAjouter = uneCopie(async () => {
        const lignes = lignesAEnvoyer(sug.lignes, champs);
        await reprendRepas(lignes, repas, c, ajouter);
      }, "ajout", () => [ajouter, tete], majTotal);
      tete.addEventListener("click", () => {
        if (tete.getAttribute("aria-expanded") === "true") return toutAjouter(); // second toucher : tout le repas
        for (const x of cartes) { x.tete.setAttribute("aria-expanded", "false"); x.detail.hidden = true; }
        champs = lignesModifiables(liste, sug.lignes, majTotal);
        majTotal();
        tete.setAttribute("aria-expanded", "true");
        detail.hidden = false;
      });
      ajouter.addEventListener("click", toutAjouter);
      cartes.push({ tete, detail });
      return c;
    };
    if (s.hier) z.append(carte(s.hier, `Reprendre ${LE_REPAS[repas]} d'hier`));
    if (s.recents.length) {
      z.append(el("h2", { texte: "Repas récents" }));
      for (const x of s.recents) z.append(carte(x, `${NOMS_REPAS[x.repas]} · ${dateCourte(x.jour)}`));
    }
    if (s.habituels.length) {
      z.append(el("h2", { texte: "Tes habituels" }));
      for (const x of s.habituels) z.append(carte(x, `${NOMS_REPAS[x.repas]} habituel`));
    }
  }
  // moment doux de la copie : la carte se dédouble et un peu de poussière violette s'échappe du bouton
  function dedouble(carte, bouton) {
    if (!effetsPermis()) return;
    if (carte && carte.isConnected) {
      const r = carte.getBoundingClientRect();
      const s = particule("dedouble", r.left, r.top, {}, null);
      s.style.width = `${r.width}px`;
      s.style.height = `${Math.min(r.height, 180)}px`;
    }
    if (bouton && bouton.isConnected) poudre(bouton, 16, false, VIOLETS());
  }
  // Une copie (relecture v4, I1 et I2) : un geste = une copie. Pendant l'appel, le bouton touché est coupé et tout
  // autre geste de copie est ignoré (double toucher). La clé de lot reste celle de la copie en cours (mêmes lignes,
  // mêmes repas visés) jusqu'à sa réussite, comme `etat.idAjout` pour un aliment : après une réponse perdue, le
  // nouvel essai porte le même lot et le serveur rend les lignes déjà copiées (200), sans doublon. Une quantité
  // corrigée entre-temps ne change pas le lot : si la copie était arrivée, ce sont ses lignes qui s'affichent.
  // boutons : ceux du geste, coupés pendant l'appel ; maj : remet leur état ensuite (jours ou quantités changés
  // pendant l'appel compris). Un geste réussi qui quitte son écran (« Copier » revient au repas) rend l'écran qu'il
  // quitte : le verrou et ses boutons coupés tiennent jusqu'au changement d'écran (`afficher`), car le retour se fait
  // au popstate, quelques ms après la réponse, et un second toucher dans cet intervalle copiait une seconde fois
  // (relecture t_1a4091cb, n1).
  let copieEnCours = false, copieQuitte = null;
  const uneCopie = (fn, zone, boutons, maj) => action(async (...a) => {
    if (copieEnCours) return;
    copieEnCours = true;
    const bs = boutons();
    for (const b of bs) b.disabled = true;
    const libere = () => { copieEnCours = false; for (const b of bs) b.disabled = false; maj(); };
    let quitte = null;
    try {
      quitte = await fn(...a);
    } finally {
      if (quitte && etat.ecran === quitte) copieQuitte = { ecran: quitte, libere };
      else libere();
    }
  }, zone);
  // changement d'écran : le geste de copie qui le quittait rend son verrou (n1)
  function finCopieQuitte(id) {
    if (!copieQuitte || id === copieQuitte.ecran) return;
    const q = copieQuitte;
    copieQuitte = null;
    q.libere();
  }
  async function copie(lignes, vers) {
    const cle = JSON.stringify([lignes.map((l) => l.id), vers]);
    if (!etat.lotCopie || etat.lotCopie.cle !== cle) etat.lotCopie = { cle, lot: nouvelId() };
    let r;
    try {
      r = await api("POST", "/api/repas/copier", { lignes, vers, lot: etat.lotCopie.lot });
    } catch (e) {
      // réseau coupé : la requête a pu arriver ; on ne sait pas, on ne dit donc pas « rien n'est copié »
      if (e instanceof HorsLigne) {
        throw new Error("Pas de réseau : la copie est peut-être faite. Touche à nouveau quand le réseau est là : "
          + "rien ne sera copié deux fois.");
      }
      if (e.statut >= 400 && e.statut < 500) etat.lotCopie = null; // refusée par le serveur : rien d'écrit
      throw e;
    }
    etat.lotCopie = null;
    return r;
  }
  // un repas récent ou habituel repris dans le repas qu'on remplit : « C'est noté », comme pour un aliment
  async function reprendRepas(lignes, repas, carte, bouton) {
    suitLeJour();
    const de = etat.jour && etat.jour.date === etat.date ? etat.jour.reste_kcal : null;
    dedouble(carte, bouton);
    const r = await copie(lignes, [{ jour: etat.date, repas }]);
    etat.derniere = r.lignes[0];
    etat.annulables = [{ type: "copie", ids: r.lignes.map((l) => l.id) }];
    rendHabitude(null);
    afficheNote(r.jour, repas, de, r.moments);
  }

  // « Comme d'habitude ? » (lot web v4) : après le premier aliment d'un repas qui ressemble à un habituel, discrète ;
  // elle se déplie (quantités modifiables) et complète le repas d'un toucher ; « Annuler » retire le complément seul
  function rendHabitude(h) {
    etat.habitude = h;
    const b = $("#habitude");
    b.hidden = !h;
    $(".habitude-tete", b).setAttribute("aria-expanded", "false");
    $("#habitude-detail").hidden = true;
    if (!h) return;
    $("#habitude-resume").textContent = h.resume;
    $("#habitude-kcal").textContent = `+${FIN}${ent(h.energie_kcal)} kcal`;
  }
  let champsHabitude = [];
  function majCompleter() {
    const h = etat.habitude, b = $("#completer");
    if (!h || !etat.derniere) return;
    const t = totalLignes(h.lignes, champsHabitude);
    b.textContent = `Compléter ${LE_REPAS[etat.derniere.repas]} · +${FIN}${t == null ? "—" : ent(t)} kcal`;
    b.disabled = t == null;
  }
  $(".habitude-tete").addEventListener("click", () => {
    const h = etat.habitude, tete = $(".habitude-tete");
    if (!h) return;
    const ouvert = tete.getAttribute("aria-expanded") === "true";
    tete.setAttribute("aria-expanded", String(!ouvert));
    $("#habitude-detail").hidden = ouvert;
    if (!ouvert) { champsHabitude = lignesModifiables($("#habitude-lignes"), h.lignes, majCompleter); majCompleter(); }
  });
  $("#completer").addEventListener("click", uneCopie(async () => {
    const h = etat.habitude, d = etat.derniere;
    if (!h || !d) return;
    const lignes = lignesAEnvoyer(h.lignes, champsHabitude);
    dedouble($("#habitude"), $("#completer"));
    const r = await copie(lignes, [{ jour: d.jour, repas: d.repas }]);
    etat.annulables.push({ type: "complement", ids: r.lignes.map((l) => l.id), habitude: h });
    rendHabitude(null);
    etat.jour = r.jour;
    texteReste(r.jour);
    rendResume(r.jour, d.repas);
    joueMoments(r.moments);
  }, "ajoute", () => [$("#completer")], majCompleter));

  // ---------- « Copier ce repas vers… » (lot web v4) : autre repas d'aujourd'hui, demain, ou plusieurs jours d'un coup
  // pour le meal prep (cases Lun → Dim, cette semaine et la suivante) ; quantités modifiables ligne par ligne ;
  // bandeau « Annuler » juste après
  const JOURS_COURTS = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"];
  $("#copier-repas").addEventListener("click", () => {
    const j = etat.jour, r = etat.repasOuvert;
    if (!j || !r || !j.repas[r].lignes.length) return;
    // « Demain » est coché par défaut ; le premier jour coché à la main le remplace (relecture v4, m7)
    ouvreCopie(j.date, r, j.repas[r].lignes, "repas");
  });
  // « Copier ce repas vers… » (repas) ou « Copier… » (vue Semaine, lot web v5) : « Demain » coché par défaut
  function ouvreCopie(jour, repas, lignes, depuis) {
    etat.copie = { source: { jour, repas }, lignes: lignes.map((l) => ({ ...l })), repas,
      jours: new Set([plusJours(aujourdhui(), 1)]), defaut: true, semaine: 0, champs: [], depuis };
    montre("copie");
  }
  const jourPermis = (c, iso) => {
    const auj = aujourdhui();
    return iso >= auj && iso <= plusJours(auj, JOURS_DEVANT) && !(iso === c.source.jour && c.repas === c.source.repas);
  };
  ENTREES.copie = () => {
    const c = etat.copie;
    $("#t-copie").textContent = `Copier ${LE_REPAS[c.source.repas]}`;
    const total = c.lignes.reduce((t, l) => t + (l.energie_kcal || 0), 0);
    const quand = c.source.jour === aujourdhui() ? "d'aujourd'hui" : `du ${dateFr(c.source.jour, { weekday: "long", day: "numeric", month: "long" })}`;
    $("#copie-source").textContent = `${NOMS_REPAS[c.source.repas]} ${quand} · ${c.lignes.length} aliment${c.lignes.length > 1 ? "s" : ""} · ${ent(total)} kcal`;
    c.champs = lignesModifiables($("#copie-lignes"), c.lignes, majCopie);
    rendCopie();
  };
  function rendCopie() {
    const c = etat.copie, auj = aujourdhui();
    for (const iso of [...c.jours]) if (!jourPermis(c, iso)) c.jours.delete(iso);
    for (const b of $$("[data-copie-repas]")) b.setAttribute("aria-pressed", String(b.dataset.copieRepas === c.repas));
    const rapides = { aujourdhui: auj, demain: plusJours(auj, 1) };
    for (const b of $$("[data-copie-rapide]")) {
      const iso = rapides[b.dataset.copieRapide];
      b.disabled = !jourPermis(c, iso);
      b.setAttribute("aria-pressed", String(c.jours.has(iso)));
    }
    const lundi = plusJours(lundiDe(auj), 7 * c.semaine);
    $("#copie-semaine-titre").textContent = c.semaine ? "La semaine prochaine" : "Cette semaine";
    $("#copie-semaine-avant").disabled = c.semaine === 0;
    $("#copie-semaine-apres").disabled = c.semaine === 1;
    const z = $("#copie-jours");
    z.textContent = "";
    for (let i = 0; i < 7; i++) {
      const iso = plusJours(lundi, i);
      const b = el("button", { type: "button", "data-copie-jour": iso, "aria-pressed": String(c.jours.has(iso)),
        "aria-label": dateFr(iso, { weekday: "long", day: "numeric", month: "long" }) },
        el("span", { texte: JOURS_COURTS[i] }), el("b", { class: "num", texte: String(Number(iso.slice(8))) }));
      b.disabled = !jourPermis(c, iso);
      b.addEventListener("click", () => { basculeJour(c, iso); rendCopie(); });
      z.append(b);
    }
    majCopie();
  }
  // un jour coché ou décoché à la main ; le premier remplace « Demain », coché par défaut (relecture v4, m7)
  function basculeJour(c, iso) {
    const demain = plusJours(aujourdhui(), 1);
    if (c.defaut && iso !== demain) c.jours.delete(demain);
    c.defaut = false;
    if (c.jours.has(iso)) c.jours.delete(iso); else c.jours.add(iso);
  }
  // jours cochés, dans l'ordre : une suite d'au moins trois jours qui se suivent se dit « du … au … », le reste un
  // par un ; jamais un « du … au … » qui couvre un jour non coché (relecture v4, m7)
  function resumeJours(jours) {
    const suites = [];
    for (const d of jours) {
      const s = suites[suites.length - 1];
      if (s && plusJours(s[s.length - 1], 1) === d) s.push(d); else suites.push([d]);
    }
    return suites.map((s) => (s.length >= 3 ? `du ${dateCourte(s[0])} au ${dateCourte(s[s.length - 1])}`
      : s.map(dateCourte).join(", "))).join(", ");
  }
  function majCopie() {
    const c = etat.copie, auj = aujourdhui();
    if (!c) return;
    const jours = [...c.jours].sort();
    const n = jours.length, b = $("#copier");
    const t = totalLignes(c.lignes, c.champs);
    let texte = "Copier";
    if (n === 1) {
      const d = jours[0];
      const quand = d === auj ? "d'aujourd'hui" : d === plusJours(auj, 1) ? "de demain"
        : `du ${dateFr(d, { weekday: "long", day: "numeric", month: "long" })}`;
      texte = `Copier vers ${LE_REPAS[c.repas]} ${quand}`;
    } else if (n > 1) texte = `Copier sur ${n} jours`;
    b.textContent = texte;
    b.disabled = !n || t == null;
    const quels = resumeJours(jours);
    $("#copie-resume").textContent = n
      ? `${n} jour${n > 1 ? "s" : ""} : ${quels} · ${t == null ? "—" : ent(t)} kcal ${n > 1 ? "chaque jour" : ""}`.trim()
      : "Choisis au moins un jour.";
  }
  for (const b of $$("[data-copie-repas]")) b.addEventListener("click", () => { etat.copie.repas = b.dataset.copieRepas; rendCopie(); });
  for (const b of $$("[data-copie-rapide]")) b.addEventListener("click", () => {
    const c = etat.copie, auj = aujourdhui();
    basculeJour(c, b.dataset.copieRapide === "demain" ? plusJours(auj, 1) : auj);
    rendCopie();
  });
  $("#copie-semaine-avant").addEventListener("click", () => { etat.copie.semaine = 0; rendCopie(); });
  $("#copie-semaine-apres").addEventListener("click", () => { etat.copie.semaine = 1; rendCopie(); });
  $("#copier").addEventListener("click", uneCopie(async () => {
    const c = etat.copie;
    const lignes = lignesAEnvoyer(c.lignes, c.champs);
    const jours = [...c.jours].sort();
    if (!jours.length) throw new Error("Choisis au moins un jour.");
    dedouble($("#copie-lignes"), $("#copier"));
    const r = await copie(lignes, jours.map((jour) => ({ jour, repas: c.repas })));
    const accord = c.source.repas === "collation" ? "copiée" : "copié";
    const auj = aujourdhui();
    const vers = jours.length > 1 ? `sur ${jours.length} jours`
      : `vers ${LE_REPAS[c.repas]} ${jours[0] === auj ? "d'aujourd'hui" : jours[0] === plusJours(auj, 1) ? "de demain" : `du ${dateCourte(jours[0])}`}`;
    etat.jour = null; // le jour affiché se relit (une copie peut tomber dedans)
    const texte = `${NOMS_REPAS[c.source.repas]} ${accord} ${vers}`, ids = r.lignes.map((l) => l.id);
    // « ‹ Retour » touché pendant l'appel (relecture t_1a4091cb, n2) : on est déjà où l'on voulait aller, pas de
    // retour de plus ; le bandeau se pose sur l'écran affiché, et le jour se relit (la copie peut tomber dedans)
    // vue Semaine (lot web v5) : elle montre ensuite la semaine du premier jour copié, pour voir la copie
    if (c.depuis === "semaine") etat.semaineLundi = lundiDe(jours[0]);
    if (etat.ecran !== "copie") {
      montreToast(texte, ids, etat.ecran);
      joueMoments(r.moments);
      if (etat.ecran === "jour") await ENTREES.jour();
      else if (etat.ecran === "semaine") await ENTREES.semaine();
      return null;
    }
    montreToast(texte, ids, c.depuis || "repas"); // l'écran sous « Copier vers… » : le repas copié, ou la semaine
    joueMoments(r.moments);
    if (!nav.interne) retour(); // un retour lancé par « ‹ » et pas encore arrivé (popstate) suffit (n2)
    return "copie"; // « Copier » reste coupé jusqu'au changement d'écran (n1)
  }, "copie", () => [$("#copier")], majCopie));

  // bandeau d'une copie : « Annuler » pendant quelques secondes, puis il s'en va. Il se pose dans l'écran, sous le
  // titre (relecture v4, I3) : il ne couvre ni « ‹ Retour » ni le titre, ni une action du bas. Quand il s'en va, sa
  // place reste tant que l'écran reste affiché : les lignes ne remontent pas sous le doigt ; « Copie annulée », moins
  // haut, garde la hauteur du bandeau qu'il remplace ; bandeau et place partent au changement d'écran (relecture
  // t_1a4091cb, n3)
  let minuteToast = null;
  // ids : lignes d'une copie, retirées par « Annuler » ; defaire : autre geste à défaire (« Oui » d'un repas prévu) ;
  // place : le bandeau se pose juste avant cet élément au lieu du haut de l'écran (relecture t_8494e6fb, I1 : à la
  // place du bouton touché, il ne pousse pas sous le doigt ce qui est au-dessus)
  function montreToast(texte, ids, ecran, defaire, duree, place) {
    const t = $("#toast");
    const memePlace = !t.hidden && t.dataset.ecran === ecran;
    const haut = memePlace ? t.offsetHeight : 0; // hauteur de mise en page (sans la transformation de l'arrivée)
    const s = $(`.screen[data-id="${ecran}"]`), h = s && $("h1", s);
    if (place) {
      if (place.previousElementSibling !== t) place.before(t);
    } else if (h) {
      let ancre = h;
      while (ancre.parentElement && ancre.parentElement !== s) ancre = ancre.parentElement;
      if (ancre.nextElementSibling !== t) ancre.after(t);
    }
    $("#toast-texte").textContent = texte;
    $("#toast-annuler").hidden = !ids && !defaire;
    etat.toast = defaire ? { defaire } : ids ? { ids } : null;
    t.dataset.ecran = ecran;
    delete t.dataset.jour; // posé par qui le lie à un jour (« Oui »)
    t.style.minHeight = haut ? `${haut}px` : "";
    t.classList.remove("parti");
    t.hidden = false;
    t.classList.remove("arrive");
    void t.offsetWidth;
    t.classList.toggle("arrive", !reduit());
    clearTimeout(minuteToast);
    minuteToast = setTimeout(cacheToast, duree || (ids || defaire ? 8000 : 2500));
  }
  // fin du délai : le bandeau s'efface ; sur l'écran affiché, sa place reste (n3)
  function cacheToast() {
    const t = $("#toast");
    if (t.hidden || t.dataset.ecran !== etat.ecran) return retireToast();
    clearTimeout(minuteToast);
    etat.toast = null;
    t.classList.remove("arrive");
    t.classList.add("parti");
  }
  // changement d'écran : bandeau et place partent
  function retireToast() {
    clearTimeout(minuteToast);
    const t = $("#toast");
    t.hidden = true;
    t.classList.remove("arrive", "parti");
    t.style.minHeight = "";
    delete t.dataset.jour;
    etat.toast = null;
  }
  $("#toast-annuler").addEventListener("click", async (ev) => {
    const x = etat.toast;
    if (!x) return;
    if (performance.now() < suppression.garde) return; // relecture t_ca680d84, I3 : le second toucher d'un double
    if (x.defaire) { etat.toast = null; return action(x.defaire, etat.ecran)(ev); } // une seule fois
    return annuleCopie(ev);
  });
  const annuleCopie = action(async () => {
    const x = etat.toast;
    if (!x) return;
    await api("POST", "/api/journal/retirer", { ids: x.ids });
    etat.jour = null;
    montreToast("Copie annulée", null, etat.ecran);
    if (etat.ecran === "repas") await ENTREES.repas();
    else if (etat.ecran === "jour") await ENTREES.jour();
    else if (etat.ecran === "semaine") await ENTREES.semaine();
  }, "repas");

  // ---------- quantité et ajout
  // un ajout commence (« + » du jour, ou depuis un repas) : on note d'où il part, pour y revenir après « C'est noté »
  function debutAjout(repas) {
    etat.repasForce = repas;
    videRecherche();
    etat.avantAjout = nav.pos;
    etat.saisiePortion = null;
  }
  // quantité et repas choisis, gardés quand on quitte l'écran de la quantité sans ajouter (retour, scan…)
  function noteSaisiePortion() {
    if (!etat.aliment) return;
    etat.saisiePortion = { cle: etat.aliment.cle, texte: $("#quantite").value, quantite: etat.quantite, repas: etat.repas,
      repasChoisi: etat.repasChoisi, idAjout: etat.idAjout };
  }
  function repasParDefaut() {
    const h = new Date().getHours() + new Date().getMinutes() / 60;
    if (etat.date && etat.date !== aujourdhui()) return "soir";
    return h < 10.5 ? "matin" : h < 15 ? "midi" : h < 18 ? "collation" : "soir";
  }
  // fiche = réponse de /api/aliment ou /api/code (portions de la source, dernière quantité notée) ; sans elle,
  // l'écran s'ouvre tout de suite et la fiche arrive ensuite
  function ouvrePortion(a, q, fiche = null) {
    suitLeJour();
    // même aliment rouvert pendant l'ajout, après un retour : la quantité et le repas choisis reviennent (27/11) ;
    // même clé d'ajout aussi (un envoi perdu puis refait ne double pas la ligne)
    const s = etat.saisiePortion && etat.saisiePortion.cle === a.cle ? etat.saisiePortion : null;
    etat.idAjout = (s && s.idAjout) || nouvelId();
    etat.repasChoisi = s ? s.repasChoisi : false;
    etat.aliment = a;
    etat.quantiteTouchee = !!s;
    etat.derniereQuantite = fiche ? fiche.derniere_quantite : null;
    etat.quantite = s ? s.quantite : (fiche && fiche.derniere_quantite) || q || 100;
    rendPortions();
    if (!fiche) chargeFiche(a.cle);
    etat.repas = s && s.repasChoisi ? s.repas : etat.repasForce || repasParDefaut();
    $("#t-portion").textContent = a.nom || a.cle;
    $("#portion-marque").textContent = a.marque || "";
    $("#portion-unite").textContent = a.unite;
    $("#portion-source").textContent = `source ${a.source_libelle}`;
    ecrit($("#quantite"), s ? s.texte : etat.quantite);
    $("#quantite-curseur").value = String(Math.min(600, etat.quantite));
    for (const b of $$("[data-repas]")) b.setAttribute("aria-pressed", String(b.dataset.repas === etat.repas));
    erreur("portion", "");
    majPortion();
    if (!(lire($("#quantite")) > 0)) { $("#portion-kcal").textContent = "—"; $("#portion-prot").textContent = "—"; }
    montre("portion");
  }
  async function chargeFiche(cle) {
    let f;
    try { f = await api("GET", `/api/aliment?cle=${encodeURIComponent(cle)}`); } catch { return; } // bonus : sans elle, l'écran marche
    if (!etat.aliment || etat.aliment.cle !== cle) return;
    etat.aliment = Object.assign({}, etat.aliment, { portions: f.aliment.portions || [] });
    etat.derniereQuantite = f.derniere_quantite;
    if (f.derniere_quantite && !etat.quantiteTouchee && etat.ecran === "portion") choisitQuantite(f.derniere_quantite, false);
    rendPortions();
  }
  // portions usuelles données par la source (pot, tranche, c. à soupe) et dernière quantité notée
  function rendPortions() {
    const a = etat.aliment, z = $("#portions-usuelles");
    z.textContent = "";
    const choix = (a.portions || []).map((p) => [p.libelle, p.quantite]);
    const d = etat.derniereQuantite;
    if (d && !choix.some(([, q]) => q === d)) choix.unshift([`${dec(d)} ${a.unite} la dernière fois`, d]);
    for (const [libelle, q] of choix) {
      z.append(el("button", { type: "button", class: "pastille", "data-quantite": String(q), "aria-pressed": String(etat.quantite === q),
        texte: libelle, onclick: () => choisitQuantite(q) }));
    }
    z.hidden = !choix.length;
  }
  function choisitQuantite(q, main = true) {
    etat.quantite = q;
    if (main) etat.quantiteTouchee = true;
    ecrit($("#quantite"), q);
    $("#quantite-curseur").value = String(Math.min(600, q));
    majPortion();
  }
  function majPortion() {
    const a = etat.aliment, q = etat.quantite;
    for (const b of $$("#portions-usuelles [data-quantite]")) b.setAttribute("aria-pressed", String(Number(b.dataset.quantite) === q));
    $("#portion-kcal").textContent = ent(a.energie_kcal * q / 100);
    $("#portion-prot").textContent = a.proteines_g == null ? "—" : ent(a.proteines_g * q / 100);
  }
  async function ajoute(ev) {
    const b = $("#ajouter");
    const q = lire($("#quantite"));
    if (!Number.isFinite(q) || q <= 0 || q > 5000) throw new Error("Quantité : entre 1 et 5 000.");
    if (suitLeJour() && !etat.repasChoisi && !etat.repasForce) etat.repas = repasParDefaut();
    const de = etat.jour && etat.jour.date === etat.date ? etat.jour.reste_kcal : null;
    if (!etat.idAjout) etat.idAjout = nouvelId();
    b.disabled = true;
    try {
      if (ev && ev.clientX) etincelles(ev.clientX, ev.clientY);
      else { const r = b.getBoundingClientRect(); etincelles(r.left + r.width / 2, r.top + r.height / 2); }
      let r;
      try {
        [r] = await Promise.all([
          api("POST", "/api/journal", { cle: etat.aliment.cle, quantite: q, repas: etat.repas, jour: etat.date,
            id_client: etat.idAjout }),
          attente(reduit() ? 0 : 200), // les étincelles se voient ; l'action n'attend pas plus de 300 ms
        ]);
      } catch (e) {
        // réseau coupé : on reste sur la quantité, rien n'est perdu ; le réessai garde la même clé (relecture M8) ;
        // la quantité ou le repas corrigés entre-temps remplacent ceux du premier envoi (relecture v2, m3)
        if (e instanceof HorsLigne) throw new Error("Pas de réseau : rien n'est perdu. Touche « Ajouter » pour réessayer.");
        if (e.statut === 409) { etat.idAjout = null; throw new Error("Cet ajout n'a pas pu être noté : touche « Ajouter » à nouveau."); }
        throw e;
      }
      etat.idAjout = null;
      etat.derniere = r.ligne;
      etat.annulables = [{ type: "ajout", ligne: r.ligne }];
      rendHabitude(r.habitude || null); // « Comme d'habitude ? » (lot web v4) : le serveur le propose s'il y a lieu
      afficheNote(r.jour, r.ligne.repas, de, r.moments);
    } finally {
      b.disabled = false;
    }
  }
  // ce qu'il reste à manger, sur « C'est noté »
  function texteReste(j) {
    const reste = j.reste_kcal;
    const p = $("#ajoute-texte");
    p.textContent = "";
    // jour à venir (lot web v5) : le repas est prévu ; le jour venu, Merlin demandera s'il a bien été mangé
    $("#t-ajoute").textContent = j.futur ? "C'est prévu." : "C'est noté.";
    if (j.futur) {
      p.append(`${majuscule(dateLongue(j.date))} : `);
      if (reste != null && reste >= 0) p.append("il restera ", el("b", { class: "num", texte: ent(reste) }), " calories. ");
      p.append("Merlin te le demandera le jour venu.");
      return;
    }
    if (reste == null) p.textContent = "Fais le réglage pour voir ce qu'il te reste.";
    else if (reste >= 0) p.append("Il te reste ", el("b", { class: "num", texte: ent(reste) }), " calories.");
    else if (j.etat === "atteinte") p.append("Pile dans ta cible, à ", el("b", { class: "num", texte: ent(-reste) }), " calories près.");
    else p.append("Ta journée en est à ", el("b", { class: "num", texte: ent(j.mange_kcal) }), " calories.");
  }
  // « C'est noté » après un aliment ou un repas repris (lot web v4) : même écran, même retour, mêmes moments
  function afficheNote(j, repas, de, moments) {
    etat.jour = j;
    etat.animerDe = de;
    texteReste(j);
    montreBandeau($("#ajoute-bandeau"), j, true); // moment 5, sans reproche
    rendResume(j, repas);
    etat.saisiePortion = null;
    noteAjoute(); // le retour mène à l'écran d'où l'ajout est parti
    inviteEncore();
    joueMoments(moments); // moments 2 à 5 et 7, décidés par le serveur au passage d'un seuil
  }

  // « C'est noté » (ajout de Meddy du 27/11) : le repas en cours (ce qui est déjà noté, son total), l'action
  // principale « + Ajouter un autre aliment au midi », la secondaire « Terminer le midi »
  function rendResume(j, repas) {
    const info = j.repas[repas];
    $("#t-resume").textContent = NOMS_REPAS[repas];
    const z = $("#resume-lignes");
    z.textContent = "";
    for (const l of info.lignes) {
      z.append(el("li", {}, el("span", { class: "nom", texte: l.nom }),
        el("span", { class: "num", texte: `${dec(l.quantite)} ${l.unite} · ${ent(l.energie_kcal)} kcal` })));
    }
    $("#resume-total").textContent = `${ent(info.energie_kcal)} kcal`;
    $("#encore-texte").textContent = `Ajouter un autre aliment ${AU_REPAS[repas]}`;
    $("#apres-ajout").textContent = `Terminer ${LE_REPAS[repas]}`;
  }
  // invitation : léger rebond du bouton et poussière qui s'échappe du « + », une fois ; rien si « réduire les
  // animations »
  function inviteEncore() {
    const b = $("#encore");
    b.classList.remove("invite");
    if (reduit()) return;
    void b.offsetWidth;
    b.classList.add("invite");
    // tout de suite : chaque grain se montre en fondu (CSS) et tout est parti en moins d'une seconde (règle des
    // effets du lot v3)
    if (etat.ecran === "ajoute") poudre($("#encore .signe"), 12);
  }

  // ---------- code-barres : caméra arrière ; BarcodeDetector s'il existe, sinon le décodeur ZXing servi par Merlin
  // (Safari iOS n'a pas BarcodeDetector ; test d'interface du 26/11), chargé seulement à l'ouverture du scan ;
  // repli sur la saisie du code si la caméra ou le lecteur manquent
  let flux = null, boucle = null, lecteurJs = null;
  function arreteCamera() {
    clearTimeout(boucle);
    boucle = null;
    if (flux) { for (const t of flux.getTracks()) t.stop(); flux = null; }
    const v = $("#video");
    if (v) v.srcObject = null;
    const c = $("#camera");
    if (c) { c.hidden = true; c.classList.remove("lu"); }
  }
  function chargeLecteurCode() {
    if (window.MerlinCode) return window.MerlinCode.pret;
    if (!lecteurJs) {
      lecteurJs = new Promise((ok, ko) => {
        const s = document.createElement("script");
        s.src = "/lecteur-code.js";
        s.onload = () => window.MerlinCode.pret.then(ok, ko);
        s.onerror = () => ko(new Error("lecteur de codes-barres indisponible"));
        document.head.append(s);
      }).catch((e) => { lecteurJs = null; throw e; });
    }
    return lecteurJs;
  }
  async function lecteurNatif() {
    if (!("BarcodeDetector" in window)) return null;
    try {
      const formats = await window.BarcodeDetector.getSupportedFormats();
      const voulus = ["ean_13", "ean_8", "upc_a", "upc_e"].filter((f) => formats.includes(f));
      if (!voulus.length) return null;
      const det = new window.BarcodeDetector({ formats: voulus });
      return async (v) => { const codes = await det.detect(v); return codes.length ? codes[0].rawValue : null; };
    } catch { return null; }
  }
  // code lu : éclair sur le cadre, vibration là où le téléphone sait le faire (pas Safari iOS), puis le produit
  async function codeLu(code) {
    $("#camera").classList.add("lu");
    if (typeof navigator.vibrate === "function") { try { navigator.vibrate(60); } catch { /* refusé */ } }
    await attente(reduit() ? 0 : 220);
    arreteCamera();
    await action(() => chercheCode(code), "scan")();
  }
  ENTREES.scan = async () => {
    const msg = $("#scan-message");
    const saisie = "Tape le code imprimé sous les barres.";
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      msg.textContent = `Ce navigateur n'ouvre pas la caméra. ${saisie}`;
      return;
    }
    msg.textContent = "Ouverture de la caméra…";
    let lire = await lecteurNatif();
    if (!lire) {
      try {
        await chargeLecteurCode();
        lire = async (v) => window.MerlinCode.lire(v);
      } catch {
        msg.textContent = `Le lecteur de codes-barres ne se charge pas. ${saisie}`;
        return;
      }
    }
    if (etat.ecran !== "scan") return;
    try {
      flux = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" } }, audio: false });
      if (etat.ecran !== "scan") { arreteCamera(); return; }
      const v = $("#video");
      v.srcObject = flux;
      await v.play();
      $("#camera").hidden = false;
      msg.textContent = `Vise le code-barres dans le cadre, ou ${saisie.charAt(0).toLowerCase()}${saisie.slice(1)}`;
      const tour = async () => {
        if (!flux) return;
        let code = null;
        try { code = await lire(v); } catch { /* image pas prête */ }
        if (code && flux) { await codeLu(code); return; }
        boucle = setTimeout(tour, 200);
      };
      tour();
    } catch {
      arreteCamera();
      msg.textContent = `Caméra indisponible. ${saisie}`;
    }
  };
  async function chercheCode(brut) {
    const code = String(brut || "").replace(/\D/g, "");
    if (code.length < 8) throw new Error("Un code-barres compte 8 à 14 chiffres.");
    try {
      const r = await api("GET", `/api/code?code=${code}`);
      ouvrePortion(r.aliment, quantiteHabituelle(r.aliment.cle), r);
    } catch (e) {
      if (e.statut === 404) throw new Error(`Code ${code} inconnu du catalogue (ou clé de contrôle fausse).`);
      throw e;
    }
  }

  // ---------- Semaine (lot web v5, demande de Meddy du 27/11 : « voir les repas qui se sont succédés la semaine
  // d'avant et voir les repas qui peuvent arriver la semaine d'après »). Du lundi au dimanche ; ‹ ›, ou le balayage,
  // pour la semaine d'avant et d'après ; les barres, la moyenne des jours passés notés, puis sept cartes : les repas
  // de chaque jour, prévus en pointillé, « Copier… » pour en reprendre un un autre jour. Toucher un jour l'ouvre.
  let lectureSemaine = 0;
  const lundiMax = () => lundiDe(dernierJour());
  function titreSemaine(lundi) {
    const ici = lundiDe(aujourdhui());
    if (lundi === ici) return "Cette semaine";
    if (lundi === plusJours(ici, -7)) return "La semaine dernière";
    if (lundi === plusJours(ici, 7)) return "La semaine prochaine";
    return `Semaine du ${dateFr(lundi, { day: "numeric", month: "short" })}`;
  }
  function majTeteSemaine(lundi) {
    $("#t-semaine").textContent = titreSemaine(lundi);
    const fin = plusJours(lundi, 6);
    $("#semaine-dates").textContent = `du ${dateFr(lundi, { weekday: "long", day: "numeric", month: "long" })} au ${dateFr(fin, { weekday: "long", day: "numeric", month: "long" })}`;
    $("#semaine-apres").disabled = lundi >= lundiMax();
  }
  ENTREES.semaine = async () => {
    const lundi = etat.semaineLundi || lundiDe(aujourdhui());
    etat.semaineLundi = lundi;
    majTeteSemaine(lundi);
    const n = ++lectureSemaine;
    const zone = $("#semaine-contenu");
    zone.classList.add("charge");
    let r;
    try {
      r = await api("GET", `/api/semaine?lundi=${lundi}`);
    } finally {
      if (n === lectureSemaine) zone.classList.remove("charge");
    }
    if (n !== lectureSemaine || etat.ecran !== "semaine") return;
    rendSemaine(r.jours);
    await majSemaineRattrapage(lundi); // lot web v6 : le rattrapage en cours (Fable)
    await majSemaineActivite(lundi); // lot web v7 : bonus de la semaine, bilan des 4 semaines, « Revenir à … »
  };
  function changeSemaineVue(sens) {
    const lundi = plusJours(etat.semaineLundi || lundiDe(aujourdhui()), 7 * sens);
    if (lundi > lundiMax()) return;
    etat.semaineLundi = lundi;
    const z = $("#semaine-contenu");
    z.classList.remove("glisse-avant", "glisse-arriere");
    if (!reduit()) { void z.offsetWidth; z.classList.add(sens > 0 ? "glisse-avant" : "glisse-arriere"); }
    action(ENTREES.semaine, "semaine")();
  }
  function rendSemaine(jours) {
    const svg = $("#barres");
    svg.textContent = "";
    const NS = "http://www.w3.org/2000/svg";
    const cible = jours[0].cible_kcal;
    const max = Math.max(cible || 0, ...jours.map((j) => j.mange_kcal), 1) * 1.1;
    const largeur = 330 / jours.length;
    const classes = { vide: "b vide", atteinte: "b atteinte", prevu: "b prevu", rempli: "b" };
    jours.forEach((j, i) => {
      const h = Math.max(3, (j.mange_kcal / max) * 140);
      const rect = document.createElementNS(NS, "rect");
      rect.setAttribute("x", String(i * largeur + 10));
      rect.setAttribute("y", String(148 - h));
      rect.setAttribute("width", String(largeur - 20));
      rect.setAttribute("height", String(h));
      rect.setAttribute("rx", "6");
      rect.setAttribute("class", classes[j.point] || "b");
      rect.setAttribute("data-jour-barre", j.date);
      svg.append(rect);
    });
    if (cible) {
      const y = 148 - (cible / max) * 140;
      const l = document.createElementNS(NS, "line");
      for (const [k, v] of Object.entries({ x1: 0, x2: 330, y1: y, y2: y, class: "cible" })) l.setAttribute(k, String(v));
      svg.append(l);
    }
    svg.setAttribute("aria-label", `Calories ${$("#semaine-dates").textContent}`);
    // la moyenne : jours passés (aujourd'hui compris) où quelque chose est noté ; les jours à venir se comptent à part
    const notes = jours.filter((j) => j.nb_lignes && !j.futur);
    const prevus = jours.filter((j) => j.nb_lignes && j.futur);
    const moy = notes.length ? notes.reduce((t, j) => t + j.mange_kcal, 0) / notes.length : null;
    $("#moyenne").textContent = "";
    $("#moyenne").append(moy == null ? "—" : ent(moy), el("small", { texte: " kcal" }));
    // 5 chiffres : nombre plus petit, pour que le cercle tienne dans l'écran (relecture t_51495c29, N1)
    $("#moyenne").classList.toggle("long", moy != null && Math.round(moy) >= 10000);
    const pl = (n, mot) => `${n} ${mot}${n > 1 ? "s" : ""}`;
    let phrase = notes.length
      ? `par jour en moyenne, sur ${pl(notes.length, "jour")} noté${notes.length > 1 ? "s" : ""}${cible ? ` (cible ${ent(cible)})` : ""}`
      : jours.every((j) => j.futur) ? "Rien de mangé : cette semaine est à venir." : "Rien de noté cette semaine.";
    if (prevus.length) phrase += ` · ${pl(prevus.length, "jour")} prévu${prevus.length > 1 ? "s" : ""}`;
    $("#moyenne-texte").textContent = phrase;
    const z = $("#semaine-liste");
    z.textContent = "";
    const auj = aujourdhui();
    for (const j of jours) {
      const carte = el("article", { class: `ligne jour-carte carte${j.futur ? " futur" : ""}`, "data-jour-carte": j.date });
      if (j.date === auj) carte.setAttribute("aria-current", "date");
      const nom = majuscule(dateFr(j.date, { weekday: "long", day: "numeric", month: "short" }));
      const atteint = j.point === "atteinte";
      const chiffre = j.nb_lignes ? `${ent(j.mange_kcal)}${j.cible_kcal ? ` / ${ent(j.cible_kcal)}` : ""}` : "—";
      const dit = [nom, j.date === auj ? "aujourd'hui" : null, j.nb_lignes ? `${chiffre} kcal` : j.futur ? "rien de prévu" : "rien de noté",
        atteint ? "cible atteinte" : null, j.point === "prevu" ? "prévu" : null].filter(Boolean).join(", ");
      const tete = el("button", { class: "jour-carte-tete", type: "button", "data-jour": j.date, "aria-label": `${dit}. Ouvrir le jour`,
        onclick: () => { poseDate(j.date); montre("jour"); } },
        el("span", { class: "jour-carte-nom", texte: nom }),
        j.point === "prevu" ? el("span", { class: "etiquette-prevu", texte: "prévu" }) : null,
        atteint ? el("span", { class: "ok", texte: "✓ cible" }) : null,
        el("span", { class: "gris num", texte: chiffre }),
        el("span", { class: "chevron", "aria-hidden": "true", texte: "›" }));
      carte.append(tete);
      const repas = REPAS.filter((r) => j.repas[r].lignes.length);
      if (!repas.length) {
        carte.append(el("p", { class: "jour-carte-vide", texte: j.futur ? "Rien de prévu : touche le jour pour prévoir." : j.date === auj ? "Rien de noté pour l'instant." : "Rien de noté." }));
      } else {
        const ul = el("ul", { class: "jour-carte-repas" });
        for (const r of repas) {
          const info = j.repas[r];
          ul.append(el("li", { class: info.prevu ? "prevu" : "" },
            el("span", { class: "nom" }, el("b", { texte: NOMS_REPAS[r] }), el("small", { texte: `${info.resume}${info.prevu ? " · prévu" : ""}` })),
            el("span", { class: "gris num", texte: ent(info.energie_kcal) }),
            el("button", { class: "copier-vers", type: "button", "aria-label": `Copier ${LE_REPAS[r]} du ${dateLongue(j.date)} vers…`,
              onclick: () => ouvreCopie(j.date, r, info.lignes, "semaine"), texte: "Copier…" })));
        }
        carte.append(ul);
      }
      z.append(carte);
    }
  }
  $("#semaine-avant").addEventListener("click", () => changeSemaineVue(-1));
  $("#semaine-apres").addEventListener("click", () => changeSemaineVue(1));
  balayable($("#semaine-contenu"), changeSemaineVue);
  $("#semaine-contenu").addEventListener("animationend", (e) => { if (e.target === e.currentTarget) e.currentTarget.classList.remove("glisse-avant", "glisse-arriere"); });

  // ---------- calendrier du mois (lot web v5) : en touchant la date du jour. Un jour touché s'ouvre, et le calendrier
  // ne reste pas derrière lui (le retour mène à l'écran d'avant le jour) ; les jours au-delà de ce qu'on peut prévoir
  // sont coupés
  let lectureCalendrier = 0;
  const premierDuMois = (iso) => `${iso.slice(0, 7)}-01`;
  const moisVoisin = (mois, n) => { const d = new Date(`${mois}T12:00:00`); d.setMonth(d.getMonth() + n); return premierDuMois(local(d)); };
  ENTREES.calendrier = async () => {
    const mois = etat.calendrierMois || premierDuMois(etat.date || aujourdhui());
    etat.calendrierMois = mois;
    rendCalendrier(mois, {});
    const fin = plusJours(moisVoisin(mois, 1), -1);
    const n = ++lectureCalendrier;
    const z = $("#calendrier");
    z.classList.add("charge");
    let r;
    try {
      r = await api("GET", `/api/journal?du=${mois}&au=${fin}`);
    } finally {
      if (n === lectureCalendrier) z.classList.remove("charge");
    }
    if (n !== lectureCalendrier || etat.ecran !== "calendrier") return;
    rendCalendrier(mois, Object.fromEntries(r.jours.map((j) => [j.date, j.point])));
  };
  function rendCalendrier(mois, points) {
    $("#calendrier-titre").textContent = majuscule(dateFr(mois, { month: "long", year: "numeric" }));
    $("#calendrier-suivant").disabled = moisVoisin(mois, 1) > dernierJour();
    const z = $("#calendrier");
    z.textContent = "";
    const decalage = (new Date(`${mois}T12:00:00`).getDay() + 6) % 7;
    for (let i = 0; i < decalage; i++) z.append(el("span", { class: "case-vide", "aria-hidden": "true" }));
    const auj = aujourdhui(), fin = dernierJour();
    for (let d = mois; d.slice(0, 7) === mois.slice(0, 7); d = plusJours(d, 1)) {
      const p = points[d] || "";
      const jour = d;
      const b = el("button", { type: "button", "data-jour-calendrier": d, "data-point": p,
        "aria-pressed": String(d === etat.date),
        "aria-label": [majuscule(dateLongue(d)), d === auj ? "aujourd'hui" : null, p ? POINTS_DITS[p] : null].filter(Boolean).join(", "),
        onclick: () => choisitJour(jour) },
        el("b", { class: "num", texte: String(Number(d.slice(8))) }), point());
      if (d === auj) b.setAttribute("aria-current", "date");
      b.disabled = d > fin;
      z.append(b);
    }
  }
  // le jour choisi remplace le jour affiché sous le calendrier ; le calendrier part de l'historique
  function choisitJour(iso) {
    if (!jourPossible(iso)) return;
    poseDate(iso);
    etat.repasForce = null;
    const sous = nav.pos > 0 ? nav.pile[nav.pos - 1] : null;
    if (sous && sous.ecran === "jour") { nav.attendu = { id: "jour" }; va(-1); } else montre("jour", { mode: "remplacer" });
  }
  $("#calendrier-precedent").addEventListener("click", () => { etat.calendrierMois = moisVoisin(etat.calendrierMois, -1); action(ENTREES.calendrier, "calendrier")(); });
  $("#calendrier-suivant").addEventListener("click", () => { etat.calendrierMois = moisVoisin(etat.calendrierMois, 1); action(ENTREES.calendrier, "calendrier")(); });
  $("#calendrier-aujourdhui").addEventListener("click", () => choisitJour(aujourdhui()));
  balayable($("#calendrier"), (sens) => {
    const m = moisVoisin(etat.calendrierMois, sens);
    if (sens > 0 && m > dernierJour()) return;
    etat.calendrierMois = m;
    action(ENTREES.calendrier, "calendrier")();
  });

  // même règle que le serveur (moments.etat_jour) : cible du jour à ± 5 %
  const dansCible = (j) => !!j.cible_kcal && Math.abs(j.mange_kcal - j.cible_kcal) <= 0.05 * j.cible_kcal + 1e-9;

  // ---------- moi
  ENTREES.moi = () => {
    const p = etat.profil;
    $("#moi-objectif").textContent = p ? `${ent(p.cible_kcal)} kcal` : "—";
    $("#moi-poids").textContent = p ? `${dec(p.reglage.poids_kg)} kg` : "—";
    const s = etat.session;
    $("#moi-compte").hidden = !(s.mode === "google" && s.connecte);
    $("#moi-email").textContent = (s.utilisateur && (s.utilisateur.email || s.utilisateur.nom)) || "";
  };

  // ---------- écran Poids (lot web v4) : poids actuel, moyenne des 7 derniers jours (tendance), courbe dessinée à la
  // main sur 30 ou 90 jours, progression vers l'objectif (« −3,4 kg sur −10 »), pesée du jour en un geste ; le moment
  // doré de chaque kilo franchi est celui de la v3 (le serveur le décide)
  const MOINS = "\u2212";
  const signe = (v) => (v < -1e-9 ? MOINS : v > 1e-9 ? "+" : "");
  const kgSigne = (v) => `${signe(v)}${dec(Math.abs(v))}`;
  // pesée tapée (ou changée par − et +) depuis l'arrivée sur l'écran : les données qui arrivent ensuite ne la
  // remplacent pas (saisie perdue, vue en corrigeant la relecture v4, m6) ; « garder » : relecture sur place (période)
  // lecturePoids : numéro de la dernière lecture partie ; seule sa réponse s'affiche (une lecture plus ancienne, servie
  // avant « Noter » et arrivée après la relecture, remettait l'ancien poids ; vu en jouant la suite, carte t_d4dd7ad8)
  let peseeTouchee = false, lecturePoids = 0;
  ENTREES.balance = async (garder = false) => {
    if (garder !== true) peseeTouchee = false;
    for (const b of $$("[data-periode-poids]")) b.setAttribute("aria-pressed", String(Number(b.dataset.periodePoids) === etat.poidsPeriode));
    const n = ++lecturePoids;
    const r = await api("GET", `/api/poids?jours=${etat.poidsPeriode}`);
    if (etat.ecran === "balance" && n === lecturePoids) rendPoids(r);
  };
  function rendPoids(r) {
    const a = r.actuel;
    $("#poids-actuel").textContent = a ? dec(a.poids_kg) : "—";
    $("#poids-date").textContent = !a ? "Aucune pesée pour l'instant." : a.jour === aujourdhui() ? "Pesé aujourd'hui"
      : `Dernière pesée : ${dateFr(a.jour, { weekday: "long", day: "numeric", month: "long" })}`;
    $("#poids-moyenne").textContent = r.moyenne_7j == null ? "—" : `${dec(r.moyenne_7j)} kg`;
    $("#poids-tendance-sous").textContent = r.tendance_kg == null ? "pas encore de tendance (deux semaines de pesées)"
      : `${kgSigne(r.tendance_kg)} kg par rapport à la semaine d'avant`;
    const p = r.progression, barre = $("#poids-barre i");
    if (p && p.total_kg) {
      $("#poids-progres").textContent = `${kgSigne(p.fait_kg)} kg sur ${kgSigne(p.total_kg)}`;
      $("#poids-progression-sous").textContent = `départ ${dec(r.depart.poids_kg)} kg · visé ${dec(r.poids_vise_kg)} kg`;
      barre.style.setProperty("--part", String(Math.max(0, Math.min(1, p.fait_kg / p.total_kg))));
    } else {
      $("#poids-progres").textContent = r.objectif === "garder" ? "garder" : "—";
      $("#poids-progression-sous").textContent = r.objectif === "garder" ? "ton objectif : garder ton poids" : "";
      barre.style.setProperty("--part", "0");
    }
    $("#poids-barre").hidden = !(p && p.total_kg);
    dessineCourbe(r);
    const depart = (r.aujourdhui || a) ? (r.aujourdhui || a).poids_kg : etat.profil && etat.profil.reglage.poids_kg;
    if (!peseeTouchee) $("#pesee-jour").value = depart ? versTexte(depart) : "";
    majEffacer($("#pesee-jour"));
  }
  // courbe « à main levée » : lissée, avec un tremblé léger et toujours le même pour les mêmes pesées
  function dessineCourbe(r) {
    const svg = $("#courbe");
    svg.textContent = "";
    const pts = r.points;
    $("#courbe-vide").hidden = !!pts.length;
    svg.hidden = !pts.length;
    if (!pts.length) return;
    const W = 330, H = 150, G = 34, D = 10, Hh = 14, B = 22;
    const fin = new Date(`${aujourdhui()}T12:00:00`).getTime(), jour = 86400000;
    const debut = fin - (r.periode - 1) * jour;
    const valeurs = pts.map((x) => x.poids_kg);
    if (r.poids_vise_kg != null) valeurs.push(r.poids_vise_kg);
    let min = Math.min(...valeurs), max = Math.max(...valeurs);
    if (max - min < 2) { const m = (max + min) / 2; min = m - 1; max = m + 1; }
    const x = (iso) => G + ((new Date(`${iso}T12:00:00`).getTime() - debut) / (fin - debut || 1)) * (W - G - D);
    const y = (kg) => Hh + (1 - (kg - min) / (max - min)) * (H - Hh - B);
    const tremble = (i) => Math.sin(i * 12.9898) * 0.9; // pseudo-hasard fixe
    const xy = pts.map((p, i) => [x(p.jour), y(p.poids_kg) + tremble(i)]);
    let d = `M ${xy[0][0].toFixed(1)} ${xy[0][1].toFixed(1)}`;
    if (xy.length === 1) d += ` l 0.1 0`;
    for (let i = 1; i < xy.length; i++) {
      const [x0, y0] = xy[i - 1], [x1, y1] = xy[i];
      const mx = (x0 + x1) / 2;
      d += ` C ${(mx + tremble(i + 7)).toFixed(1)} ${y0.toFixed(1)}, ${(mx - tremble(i + 3)).toFixed(1)} ${y1.toFixed(1)}, ${x1.toFixed(1)} ${y1.toFixed(1)}`;
    }
    const svgEl = (tag, attrs) => { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); return e; };
    if (r.poids_vise_kg != null && r.objectif !== "garder") {
      const yv = y(r.poids_vise_kg).toFixed(1);
      svg.append(svgEl("path", { class: "courbe-vise", d: `M ${G} ${yv} L ${W - D} ${yv}` }));
      const t = svgEl("text", { x: String(W - D), y: String(Number(yv) - 4), "text-anchor": "end" });
      t.textContent = `visé ${dec(r.poids_vise_kg)} kg`;
      svg.append(t);
    }
    svg.append(svgEl("path", { class: "courbe-poids", d, "data-points": String(pts.length) }));
    xy.forEach(([px, py]) => svg.append(svgEl("circle", { class: "courbe-point", cx: px.toFixed(1), cy: py.toFixed(1), r: "3" })));
    for (const [kg, yy] of [[max, Hh + 4], [min, H - B]]) {
      const t = svgEl("text", { x: "0", y: String(yy) });
      t.textContent = dec(kg);
      svg.append(t);
    }
    const t0 = svgEl("text", { x: String(G), y: String(H - 4) });
    t0.textContent = dateFr(local(new Date(debut)), { day: "numeric", month: "short" });
    const t1 = svgEl("text", { x: String(W - D), y: String(H - 4), "text-anchor": "end" });
    t1.textContent = "aujourd'hui";
    svg.append(t0, t1);
    svg.setAttribute("aria-label", `Courbe du poids sur ${r.periode} jours : ${pts.length} pesée${pts.length > 1 ? "s" : ""}, de ${dec(pts[0].poids_kg)} à ${dec(pts[pts.length - 1].poids_kg)} kg`);
  }
  for (const b of $$("[data-periode-poids]")) b.addEventListener("click", action(async () => {
    etat.poidsPeriode = Number(b.dataset.periodePoids);
    await ENTREES.balance(true);
  }, "balance"));
  $("#pesee-jour").addEventListener("input", () => { peseeTouchee = true; });
  const pasPesee = (delta) => () => {
    peseeTouchee = true;
    const v = lire($("#pesee-jour"));
    const base = Number.isFinite(v) ? v : (etat.profil && etat.profil.reglage.poids_kg) || 70;
    $("#pesee-jour").value = versTexte(Math.min(300, Math.max(30, Math.round((base + delta) * 10) / 10)));
    majEffacer($("#pesee-jour"));
  };
  $("#pesee-moins").addEventListener("click", pasPesee(-0.1));
  $("#pesee-plus").addEventListener("click", pasPesee(0.1));
  $("#pesee-noter").addEventListener("click", action(async () => {
    const v = lire($("#pesee-jour"));
    const poids = valideNombre(v, BORNES.poids_kg[0], BORNES.poids_kg[1], "Poids");
    const x = await api("POST", "/api/pesees", { poids_kg: poids, jour: aujourdhui() });
    if (x.profil) etat.profil = x.profil;
    etat.jour = null;
    $("#balance-etat").textContent = x.alerte || "Pesée notée.";
    joueMoments(x.moments); // moment 6 de la v3 : pesée notée, jalon doré à chaque kilo franchi
    await ENTREES.balance();
  }, "balance"));
  $("#pesee-jour").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $("#pesee-noter").click(); } });

  // ---------- Apple Santé (lot web v4) : le jeton du pont, montré une seule fois, révocable ; l'état de la réception
  const quandFr = (iso) => {
    const d = new Date(iso);
    return `${d.toLocaleDateString("fr-FR", { day: "numeric", month: "long" })} à ${deuxChiffres(d.getHours())}:${deuxChiffres(d.getMinutes())}`;
  };
  function cacheJeton() {
    const b = $("#sante-jeton-bloc");
    if (!b) return;
    $("#sante-jeton").textContent = "";
    b.hidden = true;
  }
  ENTREES.sante = async () => {
    cacheJeton();
    santeAConfirmer = null;
    $("#sante-confirmation").hidden = true;
    rendSante(await api("GET", "/api/sante"));
  };
  function rendSante(e) {
    const r = e.reception;
    const recu = r ? ` Dernière réception : ${quandFr(r.le)} (${r.jours} jour${r.jours > 1 ? "s" : ""}${r.pesees ? `, ${r.pesees} pesée${r.pesees > 1 ? "s" : ""}` : ""}).` : "";
    let texte = "Pas encore relié.";
    if (e.jeton && r) texte = `Relié.${recu}`;
    else if (e.jeton) texte = `Jeton créé le ${quandFr(e.jeton.cree_le)} : rien reçu pour l'instant.`;
    else if (r) texte = `Aucun jeton actif : plus rien n'est reçu.${recu}`;
    $("#sante-etat").textContent = texte;
    $("#sante-creer").hidden = !!e.jeton;
    $("#sante-remplacer").hidden = !e.jeton;
    $("#sante-revoquer").hidden = !e.jeton;
    $("#sante-confirmation").hidden = true;
    santeAConfirmer = null;
  }
  // lot web v5 (Q3, décision Jarvis) : « Remplacer » et « Révoquer » coupent le jeton que l'iPhone utilise ; une
  // confirmation dit la conséquence avant, « Garder le jeton » (l'action principale) ne change rien
  let santeAConfirmer = null;
  const CONSEQUENCES = {
    remplacer: ["Remplacer le jeton ? L'ancien cesse de marcher tout de suite : l'iPhone n'enverra plus rien tant que tu n'auras pas mis le nouveau jeton dans Health Auto Export ou Raccourcis.", "Remplacer le jeton"],
    revoquer: ["Révoquer le jeton ? Il cesse de marcher tout de suite : l'iPhone n'enverra plus rien tant que tu n'auras pas créé un nouveau jeton et ne l'auras pas mis sur l'iPhone. Les données déjà reçues restent.", "Révoquer le jeton"],
  };
  function demandeSante(quoi) {
    cacheJeton(); // l'ancien jeton ne reste pas affiché pendant qu'on décide
    santeAConfirmer = quoi;
    const [texte, bouton] = CONSEQUENCES[quoi];
    $("#sante-confirmation-texte").textContent = texte;
    $("#sante-confirmer").textContent = bouton;
    for (const id of ["#sante-remplacer", "#sante-revoquer"]) $(id).hidden = true;
    $("#sante-confirmation").hidden = false;
    $("#sante-confirmation-texte").focus({ preventScroll: true });
    $("#sante-confirmation").scrollIntoView({ block: "nearest" });
  }
  function fermeDemandeSante() {
    santeAConfirmer = null;
    $("#sante-confirmation").hidden = true;
    for (const id of ["#sante-remplacer", "#sante-revoquer"]) $(id).hidden = false;
  }
  // Un geste = une action (relecture t_465fa83e, I2) : après « Créer », « Remplacer » ou « Révoquer », un autre
  // bouton prend la place de celui touché (« Révoquer » cachait le nouveau jeton, montré une seule fois ; « Créer » en
  // recréait un juste après « Révoquer »). Le bas de l'écran ne répond donc à rien pendant GARDE_TOUCHER ms après la
  // réponse (attribut inert : ni toucher, ni focus), au-delà d'un double toucher (de 50 à 300 ms mesurés, 500 ms
  // pour un double clic par défaut) ; une création déjà en route n'en lance pas une seconde.
  const GARDE_TOUCHER = 600;
  let minuteGardeSante = null, jetonEnRoute = false;
  function gardeSante() {
    const bas = $('.screen[data-id="sante"] .bas.collant');
    bas.inert = true;
    clearTimeout(minuteGardeSante);
    minuteGardeSante = setTimeout(() => { bas.inert = false; }, GARDE_TOUCHER);
  }
  const nouveauJeton = action(async () => {
    if (jetonEnRoute) return;
    jetonEnRoute = true;
    let r;
    try {
      r = await api("POST", "/api/sante/jeton", {});
    } finally {
      jetonEnRoute = false;
    }
    rendSante(r.etat);
    gardeSante();
    $("#sante-jeton").textContent = r.jeton; // montré cette fois-ci seulement : ni stocké, ni gardé dans la page après
    $("#sante-url").textContent = `${location.origin}/api/sante`;
    $("#sante-copier").textContent = "Copier le jeton";
    $("#sante-jeton-bloc").hidden = false;
    $("#sante-jeton-bloc").scrollIntoView({ block: "nearest" });
  }, "sante");
  $("#sante-creer").addEventListener("click", nouveauJeton);
  $("#sante-remplacer").addEventListener("click", () => demandeSante("remplacer"));
  $("#sante-revoquer").addEventListener("click", () => demandeSante("revoquer"));
  $("#sante-garder").addEventListener("click", () => { fermeDemandeSante(); $("#sante-remplacer").focus(); });
  $("#sante-confirmer").addEventListener("click", action(async () => {
    const quoi = santeAConfirmer;
    if (!quoi) return;
    $("#sante-confirmer").disabled = true;
    try {
      if (quoi === "remplacer") await nouveauJeton();
      else {
        rendSante((await api("DELETE", "/api/sante/jeton")).etat);
        gardeSante();
      }
    } finally {
      $("#sante-confirmer").disabled = false;
    }
  }, "sante"));
  $("#sante-copier").addEventListener("click", action(async () => {
    try { await navigator.clipboard.writeText($("#sante-jeton").textContent); } catch {
      throw new Error("Copie refusée par le téléphone : touche le jeton pour le sélectionner, puis copie-le.");
    }
    $("#sante-copier").textContent = "Jeton copié";
  }, "sante"));

  // ---------- mes infos : chaque changement est écrit côté serveur, la cible se recalcule
  const INFOS = { taille_cm: "#infos-taille", age: "#infos-age", poids_vise_kg: "#infos-vise" };
  // valeur enregistrée, telle qu'affichée : ce que la sortie d'un champ remet s'il est laissé vide, et ce à quoi elle
  // compare la saisie (relecture t_7c6e5b36, I1)
  const poseInfo = (input, v) => { ecrit(input, v); input.dataset.enregistre = input.value; };
  function remplitInfos(p, poidsAffiche) {
    const r = p.reglage;
    poseInfo($("#infos-poids"), poidsAffiche != null ? poidsAffiche : r.poids_kg);
    poseInfo($("#infos-taille"), r.taille_cm);
    poseInfo($("#infos-age"), r.age);
    poseInfo($("#infos-vise"), r.objectif === "garder" ? null : r.poids_vise_kg);
    for (const b of $$("[data-infos-sexe]")) b.setAttribute("aria-pressed", String(b.dataset.infosSexe === r.sexe));
    $("#infos-activite").value = r.activite;
    $("#infos-objectif").value = r.objectif;
    $("#ligne-vise").hidden = r.objectif === "garder";
    $("#infos-cible").textContent = ent(p.cible_kcal);
  }
  function rendPesees(liste) {
    const z = $("#pesees");
    z.textContent = "";
    for (const p of [...liste].reverse().slice(0, 60)) {
      const h = new Date(p.cree_le);
      const quand = `${dateFr(p.jour, { day: "numeric", month: "short", year: "numeric" })} · ${deuxChiffres(h.getHours())}:${deuxChiffres(h.getMinutes())}`;
      z.append(el("li", {}, el("span", { class: "gris", texte: quand }), el("b", { class: "num", texte: `${dec(p.poids_kg)} kg` })));
    }
    if (!liste.length) z.append(el("li", { class: "gris", texte: "Aucune pesée pour l'instant." }));
  }
  // champs bloqués tant que le profil n'est pas arrivé : une saisie faite avant serait écrasée (relecture v2, m6)
  const bloqueInfos = (oui) => {
    for (const e of $$('.screen[data-id="infos"] .champs input, .screen[data-id="infos"] .champs select, [data-infos-sexe]')) e.disabled = oui;
  };
  ENTREES.infos = async () => {
    const info = $("#infos-etat");
    bloqueInfos(true);
    info.textContent = "Chargement…";
    try {
      const [p, ps] = await Promise.all([api("GET", "/api/profil"), api("GET", "/api/pesees")]);
      etat.profil = p.profil;
      if (!p.profil) return versRacine(racine());
      remplitInfos(p.profil);
      rendPesees(ps.pesees);
      info.textContent = "";
      bloqueInfos(false);
    } finally {
      if (info.textContent === "Chargement…") info.textContent = "";
    }
  };
  // edite : sélecteur du champ qu'on enregistre (null pour sexe, activité, objectif)
  function lireInfos(edite) {
    const r = { ...etat.profil.reglage };
    const champs = { poids_kg: "#infos-poids", ...INFOS };
    const noms = { poids_kg: "Poids", taille_cm: "Taille", age: "Âge", poids_vise_kg: "Poids visé" };
    r.activite = $("#infos-activite").value;
    r.objectif = $("#infos-objectif").value;
    const b = $("[data-infos-sexe][aria-pressed=true]");
    if (b) r.sexe = b.dataset.infosSexe;
    for (const [cle, sel] of Object.entries(champs)) {
      if (cle === "poids_vise_kg" && r.objectif === "garder") { r.poids_vise_kg = null; continue; }
      // un autre champ laissé vide (« × » touché, champ pas encore quitté) garde sa valeur enregistrée : il ne bloque
      // pas l'enregistrement de celui-ci (relecture t_7c6e5b36, I1) ; sauf le poids visé d'un objectif qui change
      const objectifChange = r.objectif !== etat.profil.reglage.objectif;
      if (sel !== edite && !$(sel).value.trim() && !(cle === "poids_vise_kg" && objectifChange)) continue;
      const v = lire($(sel));
      if (cle === "poids_vise_kg") {
        // objectif changé : un poids visé du mauvais côté est remplacé par une proposition raisonnable
        const incoherent = r.objectif === "perdre" ? !(v < r.poids_kg) : !(v > r.poids_kg);
        if (!Number.isFinite(v) || (r.objectif !== etat.profil.reglage.objectif && incoherent)) {
          r.poids_vise_kg = r.objectif === "perdre" ? Math.round(r.poids_kg * 0.9) : Math.round(r.poids_kg + 3);
          continue;
        }
      }
      r[cle] = valideNombre(v, BORNES[cle][0], BORNES[cle][1], noms[cle]);
    }
    return r;
  }
  async function sauveInfos(champ) {
    if (!etat.profil) return;
    const r = lireInfos(["poids", "taille", "age", "vise"].includes(champ) ? `#infos-${champ}` : null);
    const info = $("#infos-etat");
    info.textContent = "Enregistrement…";
    if (champ === "poids") {
      // une pesée, même au poids d'hier, datée du jour du téléphone comme le journal (relecture v2, m6) ;
      // le même poids le même jour ne fait pas de doublon (le serveur rend la pesée déjà notée)
      const x = await api("POST", "/api/pesees", { poids_kg: r.poids_kg, jour: aujourdhui() });
      if (x.profil) etat.profil = x.profil;
      remplitInfos(etat.profil, x.alerte ? r.poids_kg : null);
      rendPesees((await api("GET", "/api/pesees")).pesees);
      info.textContent = x.alerte || "Enregistré";
      joueMoments(x.moments); // moment 6 : pesée notée, jalon à chaque kilo perdu (doré, pluie d'étoiles)
      return;
    }
    const x = await api("PUT", "/api/profil", r);
    etat.profil = x.profil;
    remplitInfos(etat.profil);
    rendPesees((await api("GET", "/api/pesees")).pesees);
    info.textContent = "Enregistré";
  }
  const sauve = (champ) => action(async () => {
    try { await sauveInfos(champ); } catch (e) { $("#infos-etat").textContent = ""; throw e; }
  }, "infos");

  // ---------- exporter (filtres, CSV pour Excel ou classeur Excel, feuille de partage)
  const presses = (attr) => $$(`[${attr}][aria-pressed=true]`).map((b) => b.getAttribute(attr));
  function parametresExport(format) {
    const p = new URLSearchParams({ format });
    const du = $("#export-du").value, au = $("#export-au").value;
    if (du) p.set("du", du);
    if (au) p.set("au", au);
    const repas = presses("data-export-repas"), sources = presses("data-export-source");
    if (repas.length < 4) p.set("repas", repas.join(","));
    if (sources.length < 3) p.set("source", sources.join(","));
    const texte = $("#export-texte").value.trim();
    if (texte) p.set("texte", texte.slice(0, 80));
    if ($("#export-totaux").checked) p.set("totaux", "1");
    if (format === "csv" && presses("data-export-quoi")[0] === "jours") p.set("quoi", "jours");
    return p;
  }
  const formatExport = () => presses("data-format")[0] || "xlsx";
  function periode(code) {
    for (const b of $$("[data-periode]")) b.setAttribute("aria-pressed", String(b.dataset.periode === code));
    $("#export-du").value = code === "tout" ? "" : ilYa(Number(code) - 1);
    $("#export-au").value = code === "tout" ? "" : aujourdhui();
    majEffacer($("#export-du")); // valeurs posées par script : « × » suit (relecture t_7c6e5b36, m5)
    majEffacer($("#export-au"));
  }
  function exportImpossible() {
    if (!presses("data-export-repas").length) return "Choisis au moins un repas.";
    if (!presses("data-export-source").length) return "Choisis au moins une source.";
    const du = $("#export-du").value, au = $("#export-au").value;
    if (du && au && du > au) return "La date « du » est après la date « au ».";
    return "";
  }
  let minuteExport = null;
  const apercuExportDiffere = () => { clearTimeout(minuteExport); minuteExport = setTimeout(action(apercuExport, "export"), 250); };
  async function apercuExport() {
    $("#partager").hidden = true;
    const z = $("#export-apercu");
    const non = exportImpossible();
    $("#exporter").disabled = !!non;
    if (non) { z.textContent = non; return; }
    const r = await api("GET", "/api/export?" + parametresExport("apercu"));
    const n = r.lignes, m = r.pesees, pv = r.prevues || 0, d = r.jours || 0;
    const format = formatExport(), jours = format === "csv" && presses("data-export-quoi")[0] === "jours";
    // lot web v5 : passé et futur ; les repas prévus se comptent, les jours aussi
    let t = jours ? `${d} jour${d > 1 ? "s" : ""}` : `${n} ligne${n > 1 ? "s" : ""} de journal${pv ? `, dont ${pv} prévue${pv > 1 ? "s" : ""}` : ""}`;
    if (format === "xlsx") t += ` · ${d} jour${d > 1 ? "s" : ""} · ${m} pesée${m > 1 ? "s" : ""}`;
    z.textContent = t;
  }
  function majFormatExport() {
    const csv = formatExport() === "csv";
    $("#export-quoi-bloc").hidden = !csv;
    $("#export-feuilles").hidden = csv;
  }
  ENTREES.export = () => {
    if (!etat.exportPret) { periode("30"); etat.exportPret = true; }
    majFormatExport();
    return apercuExport();
  };
  for (const b of $$("[data-export-quoi]")) b.addEventListener("click", () => {
    for (const x of $$("[data-export-quoi]")) x.setAttribute("aria-pressed", String(x === b));
    apercuExportDiffere();
  });
  function telecharge(fichier) {
    const u = URL.createObjectURL(fichier);
    const a = el("a", { href: u, download: fichier.name, hidden: "" });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(u), 30000);
  }
  async function partage(fichier) {
    await navigator.share({ files: [fichier], title: "Merlin : export" });
  }
  async function exporte() {
    const non = exportImpossible();
    if (non) throw new Error(non);
    const format = formatExport();
    const b = $("#exporter");
    b.disabled = true;
    try {
      const r = await requete("GET", "/api/export?" + parametresExport(format));
      if (!r.ok) {
        let m = `erreur ${r.status}`;
        try { m = (await r.json()).erreur || m; } catch { /* corps vide */ }
        throw new Error(m);
      }
      const nom = (/filename="([^"]+)"/.exec(r.headers.get("Content-Disposition") || "") || [])[1] || `merlin.${format}`;
      const fichier = new File([await r.blob()], nom, { type: TYPES_EXPORT[format] });
      etat.fichier = fichier;
      if (navigator.canShare && navigator.share && navigator.canShare({ files: [fichier] })) {
        try {
          await partage(fichier); // iPhone : feuille de partage (Fichiers, Mail…)
        } catch (e) {
          if (e.name !== "AbortError") $("#partager").hidden = false; // geste expiré : un second toucher partage
        }
        return;
      }
      telecharge(fichier);
    } finally {
      b.disabled = false;
    }
  }

  // ---------- compte Google (Google Identity Services, bouton officiel, mode redirect)
  let gis = null;
  function chargeGoogle() {
    if (window.google && window.google.accounts && window.google.accounts.id) return Promise.resolve();
    if (!gis) {
      gis = new Promise((ok, ko) => {
        const s = document.createElement("script");
        s.src = "https://accounts.google.com/gsi/client";
        s.async = true;
        s.onload = () => ok();
        s.onerror = () => { gis = null; ko(new Error("Le bouton Google ne se charge pas : vérifie le réseau et réessaie.")); };
        document.head.append(s);
      });
    }
    return gis;
  }
  // Le bouton de Google pose des styles en ligne (balise <style>, attributs style) : seule la page servie hors
  // session les laisse passer (relecture v2, N3). La décision se prend ici, à l'entrée de l'écran, quel que soit
  // le chemin qui y mène (retour du système après une session perdue, « Réessayer » sur la copie hors ligne du
  // service worker…), et non d'après la session (relecture v2, suite R1). Sonde : un attribut style posé par
  // setAttribute est bloqué par la CSP stricte (element.style, lui, ne l'est pas) ; sur une page stricte, la
  // sonde laisse une violation dans la console, juste avant le rechargement.
  function stylesEnLignePermis() {
    const e = document.createElement("i");
    e.setAttribute("style", "width: 7px");
    return e.style.width === "7px";
  }
  ENTREES.connexion = async () => {
    const s = etat.session;
    if (s.mode !== "google" || s.connecte) return;
    const recharger = $("#connexion-recharger");
    recharger.hidden = true;
    if (!stylesEnLignePermis()) {
      // page servie en session : rechargée hors session (nouvelle CSP, nouveau nonce), une seule fois ; encore
      // stricte après (copie du service worker quand le réseau flanche) : pas de bouton déformé, pas de boucle
      if (!etat.rechargee) { location.replace("/?recharge=1"); return; }
      recharger.hidden = false;
      return;
    }
    await chargeGoogle();
    const id = window.google.accounts.id;
    if (etat.sortieGoogle) { id.disableAutoSelect(); etat.sortieGoogle = false; }
    // mode redirect : Google poste le jeton sur /connexion/google (le popup ne revient pas dans une PWA iOS)
    id.initialize({ client_id: s.google_client_id, ux_mode: "redirect", login_uri: `${location.origin}/connexion/google`,
      nonce: s.nonce, auto_select: false, context: "signin" });
    const zone = $("#bouton-google");
    zone.textContent = "";
    id.renderButton(zone, { type: "standard", theme: "outline", size: "large", text: "continue_with", shape: "pill",
      logo_alignment: "left", locale: "fr", width: Math.min(320, Math.max(220, zone.clientWidth || 300)) });
  };

  // ---------- tirer pour actualiser (lot web v6 ; Apple HIG « Refresh content controls », Material 3 « pull to
  // refresh ») : en haut du jour, tirer vers le bas relit le jour et sa semaine ; l'indicateur suit le doigt (rien ne
  // bouge avec « réduire les animations ») ; au-delà de 80 px, relâcher actualise. Un geste plus large que haut reste
  // au balayage du jour ; le bord gauche reste au retour. Alternative visible : l'onglet « Jour », touché sur le jour.
  const TIRER = 80;
  let tir = null;
  function finTir() {
    const t = $("#tirer");
    t.classList.remove("tire", "pret");
    t.style.transform = "";
  }
  async function actualiseJour() {
    const t = $("#tirer");
    t.classList.add("charge");
    $("#tirer-texte").textContent = "Actualisation…";
    try {
      etat.jour = null;
      etat.animerDe = null;
      await action(ENTREES.jour, "jour")();
      $("#annonce").textContent = "Jour actualisé.";
    } finally {
      t.classList.remove("charge");
      finTir();
      $("#tirer-texte").textContent = "Tire pour actualiser";
    }
  }
  {
    const bouge = (e) => {
      if (!tir) return;
      const t = e.touches[0];
      if (!t) return;
      const dx = t.clientX - tir.x, dy = t.clientY - tir.y;
      if (!tir.parti) {
        if (Math.abs(dx) > 10 && Math.abs(dx) > Math.abs(dy)) { lacheTir(); return; } // balayage du jour
        if (dy < -6 || window.scrollY > 0) { lacheTir(); return; }
        if (dy > 10) tir.parti = true; else return;
      }
      tir.dy = dy;
      const ind = $("#tirer");
      ind.classList.add("tire");
      ind.classList.toggle("pret", dy >= TIRER);
      $("#tirer-texte").textContent = dy >= TIRER ? "Relâche pour actualiser" : "Tire pour actualiser";
      if (!reduit()) ind.style.transform = `translateY(${Math.min(70, dy * 0.45)}px)`;
    };
    const finit = () => {
      const x = lacheTir();
      if (!x || !x.parti) return;
      if (x.dy >= TIRER && etat.ecran === "jour") actualiseJour(); else finTir();
    };
    function lacheTir() {
      const x = tir;
      tir = null;
      if (x) {
        x.cible.removeEventListener("touchmove", bouge);
        x.cible.removeEventListener("touchend", finit);
        x.cible.removeEventListener("touchcancel", annuleTir);
        if (!x.parti) finTir();
      }
      return x;
    }
    const annuleTir = () => { lacheTir(); finTir(); };
    $('.screen[data-id="jour"]').addEventListener("touchstart", (e) => {
      lacheTir();
      const t = e.touches[0];
      if (e.touches.length !== 1 || t.clientX <= BORD || window.scrollY > 0 || etat.ecran !== "jour" || !e.target) return;
      if (e.target.closest && e.target.closest("input, .bas, [data-ligne]")) return;
      if ($("#tirer").classList.contains("charge")) return;
      tir = { x: t.clientX, y: t.clientY, dy: 0, parti: false, cible: e.target };
      e.target.addEventListener("touchmove", bouge, { passive: true });
      e.target.addEventListener("touchend", finit, { passive: true });
      e.target.addEventListener("touchcancel", annuleTir, { passive: true });
    }, { passive: true });
  }

  // ---------- rattraper un excès (lot web v6, demande de Meddy du 01/12). Règle et libellés tranchés par Fable (carte
  // t_09b2930e, commentaires 1/3 et 2/3 ; correctifs v6, carte t_80e4c39d), mot pour mot : un jour passé au moins
  // 300 kcal au-dessus de son objectif de base, de J+1 à J+3, une carte non bloquante, une seule fois ; le plan chiffré
  // se voit avant de choisir ; « Rattraper en douceur » · « Reprendre normalement », à égalité ; sans réponse, rien ne
  // change. Pas de marge : « OK ». Troisième excès en 14 jours : pas de plan, « Revoir mon objectif » · « OK ». Mots
  // à ne pas employer : dette, punition, écart de conduite, craquage, brûler, mériter, attention (HAS 2011).
  const jourCourt = (iso) => dateFr(iso, { day: "2-digit", month: "2-digit" }); // « 28/11 »
  const jourNomme = (iso, maj = true) => { // « Samedi 28/11 »
    const j = dateFr(iso, { weekday: "long" });
    return `${maj ? majuscule(j) : j} ${jourCourt(iso)}`;
  };
  const nbJours = (n) => `${n} jour${n > 1 ? "s" : ""}`; // relecture t_ca680d84, m1 : jamais « 1 jours »
  const kgFr = (x) => Number(x).toLocaleString("fr-FR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const joursEntre = (a, b) => Math.round((new Date(`${b}T12:00:00`) - new Date(`${a}T12:00:00`)) / 86400000);
  async function chargeRattrapage() {
    if (etat.date !== aujourdhui()) { rendRattrapage(null); return; }
    let r;
    try {
      r = await api("GET", "/api/rattrapage");
    } catch (e) {
      if (e instanceof HorsLigne || e instanceof NonConnecte) throw e;
      rendRattrapage(null); // une proposition en plus : son échec ne gêne pas le jour
      return;
    }
    rendRattrapage(r.proposition);
    montreNotesRattrapage(r.notes || []);
  }
  // ce qui est arrivé aujourd'hui à un plan (fin, jour J corrigé) : dit une fois, dans le bandeau
  const TEXTES_NOTE = {
    fin: (j) => `Rattrapage du ${jourCourt(j)} terminé. Objectifs revenus à la normale.`,
    mis_a_jour: (j) => `Le ${jourCourt(j)} a été corrigé : plan mis à jour.`,
    retire: (j) => `Le ${jourCourt(j)} a été corrigé : plus rien à rattraper, objectifs revenus à la normale.`,
  };
  function montreNotesRattrapage(notes) {
    if (etat.ecran !== "jour") return;
    let vues = [];
    try { vues = JSON.parse(localStorage.getItem("merlin.rattrapage.notes") || "[]"); } catch { vues = []; }
    const neuves = notes.filter((n) => TEXTES_NOTE[n.type] && !vues.includes(`${aujourdhui()}|${n.type}|${n.jour_exces}`));
    if (!neuves.length) return;
    montreToast(neuves.map((n) => TEXTES_NOTE[n.type](n.jour_exces)).join(" "), null, "jour");
    vues = vues.filter((v) => v.startsWith(aujourdhui())).concat(neuves.map((n) => `${aujourdhui()}|${n.type}|${n.jour_exces}`));
    try { localStorage.setItem("merlin.rattrapage.notes", JSON.stringify(vues)); } catch { /* navigation privée */ }
  }
  function textePlan(p) {
    const r = p.jours.map((j) => j.reduction), mini = Math.min(...r), maxi = Math.max(...r), n = p.jours.length;
    const fin = `${ent(p.rattrape)} kcal rattrapées sur ${ent(p.exces_kcal)}.`;
    if (mini === maxi) {
      return `Rattrapage proposé : ${ent(maxi)} kcal de moins par jour pendant ${nbJours(n)} (objectif ${ent(p.objectif_base - maxi)} au lieu de ${ent(p.objectif_base)}). ${fin}`;
    }
    return `Rattrapage proposé : ${ent(mini)} à ${ent(maxi)} kcal de moins par jour pendant ${nbJours(n)} (objectif ${ent(p.objectif_base - maxi)} à ${ent(p.objectif_base - mini)} au lieu de ${ent(p.objectif_base)}). ${fin}`;
  }
  function rendRattrapage(p) {
    const carte = $("#rattrapage");
    etat.rattrapage = p;
    if (!p || etat.ecran !== "jour" || etat.date !== aujourdhui()) { carte.hidden = true; rendRecalage(etat.recalage); return; }
    const ecart = joursEntre(p.jour_exces, aujourdhui());
    $("#rattrapage-quand").textContent = ecart === 1 ? "Hier" : ecart === 2 ? "Avant-hier" : `Il y a ${ecart} jours`;
    const pire = `Ça arrive, et ça pèse peu : au pire ${kgFr(p.kg)} kg`;
    const plan = $("#rattrapage-plan"), abandon = $("#rattrapage-abandon"), remplace = $("#rattrapage-remplace");
    plan.hidden = abandon.hidden = remplace.hidden = true;
    if (p.type === "garde") {
      $("#t-rattrapage").textContent = "3 jours au-dessus de l'objectif en 2 semaines";
      $("#rattrapage-texte").textContent = "Pas de rattrapage proposé cette fois : enchaîner excès et restriction entretient le cycle. Ton objectif est peut-être trop serré ; un déficit plus petit, tenu tous les jours, avance plus vite.";
    } else {
      $("#t-rattrapage").textContent = `${jourNomme(p.jour_exces)} : ${ent(p.exces_kcal)} kcal au-dessus de l'objectif${p.mention_bonus || ""}`;
      if (p.type === "pas_de_marge") {
        $("#rattrapage-texte").textContent = `${pire}. Tes objectifs des prochains jours sont déjà au plus bas raisonnable : rien à rattraper, tu reprends comme d'habitude.`;
      } else {
        const parcours = p.jours_parcours ? `, soit environ ${nbJours(p.jours_parcours)} de plus sur ton parcours` : "";
        $("#rattrapage-texte").textContent = `${pire}${parcours}. Tu peux reprendre comme d'habitude, ou en rattraper une partie en douceur.`;
        plan.textContent = textePlan(p);
        plan.hidden = false;
        if (p.abandonne >= 50) {
          abandon.textContent = `Le reste (${ent(p.abandonne)} kcal) n'est pas rattrapé : aller plus loin te ferait manger trop peu.`;
          abandon.hidden = false;
        }
        if (p.remplace) {
          remplace.textContent = `Ce plan remplace le rattrapage du ${jourCourt(p.remplace)}.`;
          remplace.hidden = false;
        }
      }
    }
    $('[data-rattrapage="accepte"]').hidden = p.type !== "plan";
    $('[data-rattrapage="refuse"]').hidden = p.type !== "plan";
    $('[data-rattrapage="vu"]').hidden = p.type === "plan";
    $('[data-rattrapage="revoir"]').hidden = p.type !== "garde";
    const etaitCache = carte.hidden;
    carte.hidden = false;
    carte.classList.toggle("arrive", etaitCache && !reduit());
    rendRecalage(etat.recalage); // lot web v7 : une carte à la fois, le rattrapage d'abord
  }
  for (const b of $$("[data-rattrapage]")) b.addEventListener("click", action(async () => {
    const p = etat.rattrapage;
    if (!p) return;
    const geste = b.dataset.rattrapage, decision = geste === "revoir" ? "vu" : geste;
    let r;
    b.disabled = true; // un seul envoi par toucher
    try {
      r = await api("POST", "/api/rattrapage", { jour_exces: p.jour_exces, decision });
    } finally {
      b.disabled = false;
    }
    // relecture t_8494e6fb, I1 : la carte du lundi ne prend pas la place de celle-ci, boutons sous le doigt (un double
    // toucher la décidait) ; elle attend le prochain affichage du jour. Ce qui remonte à la place de la carte ne
    // répond pas tout de suite (gardeJour)
    etat.recalageApres = true;
    gardeJour();
    rendRattrapage(null);
    if (geste === "revoir") { montre("calculdetail"); return; } // Moi → Objectif
    if (etat.ecran === "jour" && etat.date === r.jour.date) { etat.jour = r.jour; rendJour(r.jour); }
    $("#t-jour").focus({ preventScroll: true });
    if (decision === "vu") return;
    const texte = decision === "accepte" ? `Rattrapage en place jusqu'au ${jourNomme(r.rattrapage.fin, false)}.` : "C'est noté : objectifs inchangés.";
    $("#annonce").textContent = texte;
    montreToast(texte, null, "jour", async () => { // chaque geste se défait : la proposition revient
      const x = await api("POST", "/api/rattrapage/annuler", { jour_exces: p.jour_exces, defaire: true });
      if (etat.ecran === "jour" && etat.date === x.jour.date) { etat.jour = x.jour; rendJour(x.jour); }
      rendRattrapage(x.proposition);
      montreToast(decision === "accepte" ? "Objectifs remis comme avant." : "La proposition est revenue.", null, "jour");
    }, 5000);
  }, "jour"));
  // dans « Comment Merlin calcule » : le plancher de l'utilisateur, le plan en cours et « Annuler le rattrapage »,
  // après une question (« Annuler le rattrapage ? Tes objectifs reviennent à la normale dès aujourd'hui. »)
  let rattrapageAAnnuler = null;
  async function majInfoRattrapage() {
    const z = $("#infobulle-rattrapage");
    $("#rattrapage-question").hidden = true;
    let r;
    try {
      r = await api("GET", "/api/rattrapage");
    } catch {
      z.hidden = true;
      return;
    }
    $("#info-plancher").hidden = r.plancher == null;
    if (r.plancher != null) $("#info-plancher-kcal").textContent = ent(r.plancher);
    z.textContent = "";
    const a = r.actif;
    z.hidden = !a;
    if (!a) return;
    const de = jourCourt(a.jour_exces);
    const auj = a.jours.find((j) => j.date === aujourdhui());
    z.append(el("h3", { texte: "Ton rattrapage en cours" }),
      el("p", { class: "petit", texte: `Rattrapage du ${de} : ${ent(a.fait)} sur ${ent(a.rattrape)} kcal, jusqu'au ${jourNomme(a.fin, false)}.${auj ? ` Aujourd'hui : objectif ${ent(auj.objectif)} kcal (−${ent(auj.reduction)}).` : ""}` }),
      el("button", { type: "button", class: "bouton-carte", "aria-label": `Annuler le rattrapage du ${de}`, texte: "Annuler le rattrapage",
        onclick: () => {
          rattrapageAAnnuler = a.jour_exces;
          $("#rattrapage-question").hidden = false;
          $("#rattrapage-garder").focus();
        } }));
  }
  $("#rattrapage-garder").addEventListener("click", () => { rattrapageAAnnuler = null; $("#rattrapage-question").hidden = true; });
  $("#rattrapage-annuler").addEventListener("click", action(async () => {
    const j = rattrapageAAnnuler;
    if (!j) return;
    rattrapageAAnnuler = null;
    const x = await api("POST", "/api/rattrapage/annuler", { jour_exces: j });
    if (etat.ecran === "jour" && etat.date === x.jour.date) { etat.jour = x.jour; rendJour(x.jour); }
    await majInfoRattrapage();
    // relecture t_c8ab9189, n4 : le message se voit, à la place du plan qui vient de partir (et reste lu)
    const texte = "Rattrapage annulé. Objectifs revenus à la normale.";
    const z = $("#infobulle-rattrapage");
    if (z.hidden) {
      z.textContent = "";
      z.append(el("p", { class: "petit", id: "rattrapage-annule", tabindex: "-1", texte }));
      z.hidden = false;
      $("#rattrapage-annule").focus({ preventScroll: true });
    }
    $("#annonce").textContent = texte;
  }));
  // écran Semaine : « Rattrapage du 28/11 : 540 sur 1 080 kcal », quand un jour du plan est dans la semaine affichée
  async function majSemaineRattrapage(lundi) {
    const z = $("#semaine-rattrapage");
    let r;
    try {
      r = await api("GET", "/api/rattrapage");
    } catch (e) {
      if (e instanceof HorsLigne || e instanceof NonConnecte) throw e;
      z.hidden = true;
      return;
    }
    const a = r.actif, fin = plusJours(lundi, 6);
    z.hidden = !(a && a.jours.some((j) => j.date >= lundi && j.date <= fin));
    if (!z.hidden) z.textContent = `Rattrapage du ${jourCourt(a.jour_exces)} : ${ent(a.fait)} sur ${ent(a.rattrape)} kcal`;
  }

  // ---------- dépense réelle (lot web v7, Meddy, Telegram du 03/12 : « un double mécanisme journalier et hebdo »).
  // Règle, libellés et infobulle de Fable (carte t_a6f5023b), textes faits par le serveur (calcul.LIBELLES_V7).
  // Dans « Comment Merlin calcule » : la ligne d'objectif et le détail du jour affiché, la référence, le seuil du lundi.
  async function majInfoActivite() {
    const j = etat.jour, t = (j && j.activite_textes) || {}, z = $("#infobulle-activite");
    z.textContent = "";
    if (t.ligne) z.append(el("p", { class: "gras", texte: t.ligne }));
    if (t.detail) z.append(el("p", { class: "petit", texte: t.detail }));
    z.hidden = !z.childNodes.length;
    const ref = j && j.bonus ? j.bonus.reference : null;
    $("#info-reference").hidden = ref == null;
    if (ref != null) $("#info-reference-kcal").textContent = ent(ref);
    let r;
    try {
      r = await api("GET", "/api/recalage");
    } catch (e) {
      if (e instanceof HorsLigne || e instanceof NonConnecte) throw e;
      return; // le texte générique reste
    }
    // deux seuils depuis la révision de Fable du 04/12 : vers le haut (215 kcal pour Meddy), vers le bas (177)
    if (r.seuil_hausse_kcal != null) $("#info-seuil-hausse").textContent = `${ent(r.seuil_hausse_kcal)}\u00a0kcal`;
    if (r.seuil_baisse_kcal != null) $("#info-seuil-baisse").textContent = `${ent(r.seuil_baisse_kcal)}\u00a0kcal`;
  }
  // Proposition du lundi : le palier voisin, d'après le bilan observé de 4 à 8 semaines (repas + pesées) ; une carte non
  // bloquante sur le jour, visible la semaine tant que rien n'est décidé, jamais en même temps que celle du
  // rattrapage ; « Passer à … » · « Garder … », à égalité ; chaque geste se défait (« Annuler », 5 s).
  async function chargeRecalage() {
    if (etat.date !== aujourdhui()) { etat.recalage = null; rendRecalage(null); return; }
    let r;
    try {
      r = await api("GET", "/api/recalage");
    } catch (e) {
      if (e instanceof HorsLigne || e instanceof NonConnecte) throw e;
      rendRecalage(null); // une proposition en plus : son échec ne gêne pas le jour
      return;
    }
    etat.recalage = r.proposition;
    rendRecalage(r.proposition);
  }
  // Relecture t_8494e6fb, I1 : deux cartes de décision ne se remplacent jamais sous le doigt. Après un geste sur la
  // carte de rattrapage, celle du lundi attend le prochain affichage du jour (etat.recalageApres) ; et quand elle
  // arrive (lecture, retour par « Annuler »), ses boutons ne répondent à rien pendant GARDE_TOUCHER ms.
  let minuteGardeRecalage = null, minuteGardeJour = null;
  function gardeRecalage(carte) {
    const z = $(".rattrapage-actions", carte);
    z.inert = true;
    clearTimeout(minuteGardeRecalage);
    minuteGardeRecalage = setTimeout(() => { z.inert = false; }, GARDE_TOUCHER);
  }
  // une carte de décision part : ce qui remonte sous le doigt (anneau, pastilles du jour) ne répond à rien pendant
  // GARDE_TOUCHER ms ; le bandeau et son « Annuler », posés sous la date, hors de cette zone, restent touchables
  function gardeJour() {
    const c = $("#jour-contenu");
    c.inert = true;
    clearTimeout(minuteGardeJour);
    minuteGardeJour = setTimeout(() => { c.inert = false; }, GARDE_TOUCHER);
  }
  function rendRecalage(p) {
    const carte = $("#recalage");
    if (!p || etat.ecran !== "jour" || etat.date !== aujourdhui() || !$("#rattrapage").hidden || etat.recalageApres) {
      carte.hidden = true;
      return;
    }
    $("#recalage-puce").textContent = p.textes.puce || "Bilan des 4 semaines"; // la fenêtre du bilan, 4 à 8 semaines
    $("#t-recalage").textContent = p.textes.titre;
    $("#recalage-texte").textContent = p.textes.texte;
    $('[data-recalage="accepte"]').textContent = p.textes.accepter;
    $('[data-recalage="refuse"]').textContent = p.textes.refuser;
    $("#recalage-sans").textContent = p.textes.sans_reponse;
    const etaitCache = carte.hidden;
    carte.hidden = false;
    carte.classList.toggle("arrive", etaitCache && !reduit());
    if (etaitCache) gardeRecalage(carte);
  }
  function suisLeJour(x) {
    if (x.profil) etat.profil = x.profil;
    if (x.jour && etat.ecran === "jour" && etat.date === x.jour.date) { etat.jour = x.jour; rendJour(x.jour); }
  }
  // relecture t_8494e6fb, m2 : une décision à la fois ; un second toucher pendant l'envoi (réseau lent) n'en envoie
  // pas une autre (le serveur la refusait, « pas de proposition » s'affichait sous « C'est fait »)
  let recalageEnRoute = false;
  for (const b of $$("[data-recalage]")) b.addEventListener("click", action(async () => {
    const p = etat.recalage;
    if (!p || recalageEnRoute) return;
    const decision = b.dataset.recalage;
    let r;
    recalageEnRoute = true;
    try {
      r = await api("POST", "/api/recalage", { lundi: p.lundi, decision });
    } finally {
      recalageEnRoute = false;
    }
    etat.recalage = null;
    gardeJour();
    rendRecalage(null);
    suisLeJour(r);
    $("#t-jour").focus({ preventScroll: true });
    $("#annonce").textContent = r.texte;
    montreToast(r.texte, null, "jour", async () => { // défait : comme si rien n'avait été touché, la carte revient
      const x = await api("POST", "/api/recalage/annuler", { lundi: p.lundi, defaire: true });
      suisLeJour(x);
      etat.recalage = x.proposition;
      rendRecalage(x.proposition);
      montreToast(decision === "accepte" ? p.textes.annule : "La proposition est revenue.", null, "jour");
    }, 5000);
  }, "jour"));
  // écran Semaine : « Bonus d'activité cette semaine : +420 kcal sur 3 jours », le bilan du lundi (4 à 8 semaines ;
  // aucun pour une semaine à venir ; un gel ou le dernier niveau disent la dépense réelle et la dépense comptée), et
  // « Revenir à … » pendant 4 semaines après un niveau accepté
  let annulable = null;
  async function majSemaineActivite(lundi) {
    const z = $("#semaine-activite");
    let r;
    try {
      r = await api("GET", `/api/recalage?lundi=${lundi}`);
    } catch (e) {
      if (e instanceof HorsLigne || e instanceof NonConnecte) throw e;
      z.hidden = true;
      return;
    }
    if (etat.ecran !== "semaine" || (etat.semaineLundi || lundiDe(aujourdhui())) !== lundi) return;
    const tb = r.semaine_bonus && r.semaine_bonus.texte, tl = r.bilan && r.bilan.texte;
    $("#semaine-bonus").textContent = tb || "";
    $("#semaine-bonus").hidden = !tb;
    $("#semaine-bilan").textContent = tl || "";
    $("#semaine-bilan").hidden = !tl;
    rendRevenir($("#semaine-revenir"), r.annulable);
    z.hidden = !tb && !tl && !r.annulable;
  }
  function rendRevenir(b, a) {
    annulable = a || null;
    b.textContent = a ? a.texte : "";
    b.hidden = !a;
  }
  // Relecture t_8494e6fb : un envoi à la fois (m2) ; « Annuler » pendant 5 s, comme partout (m3 : le niveau accepté, la
  // décision et le plan de rattrapage reviennent) ; dans Moi → Objectif, le bandeau se pose à la place du bouton, sous
  // l'interrupteur « Bonus d'activité », qui ne bouge donc pas sous le doigt (I1)
  let revenirEnRoute = false;
  for (const [b, zone] of [[$("#semaine-revenir"), "semaine"], [$("#reglage-revenir"), "calculdetail"]]) b.addEventListener("click", action(async () => {
    const a = annulable;
    if (!a || revenirEnRoute) return;
    const ecran = etat.ecran, place = ecran === "calculdetail" ? b : null;
    const relis = async () => {
      if (etat.ecran !== ecran) return;
      if (ecran === "semaine") await ENTREES.semaine();
      else if (ecran === "calculdetail") ENTREES.calculdetail();
    };
    let x;
    revenirEnRoute = true;
    try {
      x = await api("POST", "/api/recalage/annuler", { lundi: a.lundi });
    } finally {
      revenirEnRoute = false;
    }
    if (x.profil) etat.profil = x.profil;
    rendRevenir(b, x.annulable);
    $("#annonce").textContent = x.texte;
    montreToast(x.texte, null, ecran, async () => {
      const y = await api("POST", "/api/recalage/annuler", { lundi: a.lundi, defaire: true });
      if (y.profil) etat.profil = y.profil;
      if (etat.ecran === ecran) rendRevenir(b, y.annulable);
      $("#annonce").textContent = y.texte;
      montreToast(y.texte, null, ecran, null, null, place);
      await relis();
    }, 5000, place);
    await relis();
  }, zone));
  // Moi → Objectif : l'interrupteur « Bonus d'activité » (allumé par défaut) ; il bascule tout de suite, l'écriture
  // suit (en cas d'échec, il revient et l'erreur se dit) ; coupé, plus de bonus à partir d'aujourd'hui
  function rendBonusReglage() {
    const p = etat.profil, z = $("#bonus-reglage");
    z.hidden = !p;
    if (!p) return;
    $("#bonus-actif").setAttribute("aria-checked", String(p.bonus_actif !== false));
    action(async () => {
      const r = await api("GET", "/api/recalage");
      if (etat.ecran === "calculdetail") rendRevenir($("#reglage-revenir"), r.annulable);
    }, "calculdetail")();
  }
  $("#bonus-actif").addEventListener("click", action(async () => {
    const b = $("#bonus-actif"), voulu = b.getAttribute("aria-checked") !== "true";
    b.setAttribute("aria-checked", String(voulu));
    let r;
    try {
      r = await api("PUT", "/api/bonus", { actif: voulu });
    } catch (e) {
      b.setAttribute("aria-checked", String(!voulu));
      throw e;
    }
    etat.profil = r.profil;
    if (etat.jour && r.jour && etat.jour.date === r.jour.date) etat.jour = r.jour;
    $("#annonce").textContent = voulu ? "Bonus d'activité allumé." : "Bonus d'activité coupé.";
  }, "calculdetail"));

  // ---------- photo d'un plat (lot web v6, maquette v3 écran 14) : l'IA reconnaît, le moteur calcule. Bouton appareil
  // photo dans l'ajout et dans le repas : l'appareil photo s'ouvre tout de suite (capture=environment) ; la galerie
  // reste possible. La photo est réduite ici (1 600 px, JPEG) avant l'envoi, analysée une fois, jamais gardée. Écran de
  // vérification : quantité modifiable, aliment remplaçable, retiré, ajouté, total en direct ; rien n'est écrit avant
  // « Enregistrer au … » ; « Annuler » ensuite. Sans fournisseur : « Scan photo pas encore activé » et la recherche.
  let photoActive = null; // lu à l'avance : le toucher ouvre l'appareil photo dans son geste (Safari l'exige)
  async function lirePhotoActive() {
    try {
      photoActive = !!(await api("GET", "/api/photo")).active;
    } catch (e) {
      if (e instanceof HorsLigne || e instanceof NonConnecte) throw e;
    }
    $("#ouvre-galerie").hidden = photoActive !== true;
    return photoActive;
  }
  let photoEnAttente = null; // d'où part la photo qu'on prend : { depart, repas }
  function lancePhoto(depart, repas, galerie = false) {
    photoEnAttente = { depart, repas, jour: etat.date };
    if (photoActive === true) {
      const i = galerie ? $("#photo-fichier") : $("#photo-camera");
      i.value = "";
      i.click();
      return;
    }
    // pas encore activé (ou pas encore su) : l'écran le dit, et propose la recherche
    etat.photo = { ...photoEnAttente, elements: null, lot: nouvelId() };
    montre("photo");
    etatPhoto(photoActive === false ? "inactif" : "attente");
    if (photoActive == null) lirePhotoActive().then((a) => { if (etat.ecran === "photo" && !etat.photo.elements) etatPhoto(a ? "pret" : "inactif"); }).catch(() => etatPhoto("inactif"));
  }
  $("#ouvre-photo").addEventListener("click", () => lancePhoto(etat.avantAjout, etat.repasForce));
  $("#ouvre-galerie").addEventListener("click", () => lancePhoto(etat.avantAjout, etat.repasForce, true));
  for (const sel of ["#photo-repas", "#faim-photo"]) $(sel).addEventListener("click", () => lancePhoto(nav.pos, etat.repasOuvert));
  $("#photo-galerie").addEventListener("click", () => { $("#photo-fichier").value = ""; $("#photo-fichier").click(); });
  $("#photo-reprendre").addEventListener("click", () => { $("#photo-camera").value = ""; $("#photo-camera").click(); });
  $("#photo-chercher").addEventListener("click", () => {
    const p = etat.photo;
    oubliePhoto();
    etat.photo = null;
    debutAjout(p ? p.repas : null);
    if (p && p.depart != null) etat.avantAjout = p.depart;
    etat.repasForce = p ? p.repas : null;
    montre("ajout");
    $("#recherche").focus();
  });
  for (const i of [$("#photo-camera"), $("#photo-fichier")]) {
    i.addEventListener("change", action(async () => {
      const f = i.files && i.files[0];
      i.value = "";
      if (!f) return;
      const d = photoEnAttente || { depart: etat.photo ? etat.photo.depart : nav.pos, repas: etat.photo ? etat.photo.repas : null, jour: etat.date };
      etat.photo = { ...d, elements: null, lot: nouvelId() };
      if (etat.ecran !== "photo") montre("photo");
      await analysePhoto(f);
    }, "photo"));
  }
  function etatPhoto(nom) {
    const p = etat.photo;
    $("#photo-attente").hidden = nom !== "attente";
    $("#photo-inactif").hidden = nom !== "inactif";
    $("#photo-panne").hidden = nom !== "panne";
    $("#photo-verif").hidden = nom !== "verif";
    $("#photo-enregistrer").hidden = nom !== "verif";
    if (nom !== "verif") $("#photo-manque").hidden = true; // la raison d'un « Enregistrer » coupé : vérification seule
    $("#photo-chercher").hidden = !["inactif", "panne"].includes(nom);
    $("#photo-galerie").hidden = !["panne", "pret", "verif"].includes(nom);
    $("#photo-galerie").textContent = nom === "verif" ? "Prendre une autre photo (galerie)" : "Choisir une photo de la galerie";
    $("#photo-cadre").hidden = !(p && p.url);
    if (nom === "pret") { // activé, su trop tard pour ouvrir l'appareil dans le geste : un toucher de plus
      $("#photo-panne").hidden = false;
      $("#photo-panne-texte").textContent = "Prends ton plat en photo : Merlin reconnaît les aliments, le catalogue compte.";
      $("#photo-reprendre").textContent = "Prendre une photo";
    } else $("#photo-reprendre").textContent = "Reprendre une photo";
  }
  // l'URL locale de la photo est gardée à part : quitter l'écran la révoque même quand etat.photo n'est plus là
  // (relecture t_ca680d84, m5)
  let urlPhoto = null;
  function oubliePhoto() {
    const p = etat.photo;
    if (urlPhoto) { URL.revokeObjectURL(urlPhoto); urlPhoto = null; }
    if (p && p.url) { URL.revokeObjectURL(p.url); p.url = null; }
    $("#photo-image").removeAttribute("src");
  }
  // réduite ici : 1 600 px de côté au plus, JPEG ; l'orientation de l'appareil est appliquée par createImageBitmap
  async function reduitPhoto(fichier) {
    let bmp = null;
    try { bmp = await createImageBitmap(fichier); } catch { bmp = null; }
    if (!bmp) {
      if (["image/jpeg", "image/png", "image/webp"].includes(fichier.type) && fichier.size <= 4 * 1024 * 1024) return fichier;
      throw new Error("Cette photo ne se lit pas ici. Prends-la avec l'appareil photo, ou cherche l'aliment.");
    }
    const k = Math.min(1, 1600 / Math.max(bmp.width, bmp.height));
    const c = document.createElement("canvas");
    c.width = Math.max(1, Math.round(bmp.width * k));
    c.height = Math.max(1, Math.round(bmp.height * k));
    c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
    if (bmp.close) bmp.close();
    const blob = await new Promise((ok) => c.toBlob(ok, "image/jpeg", 0.82));
    if (!blob) throw new Error("Cette photo ne se lit pas ici. Prends-la avec l'appareil photo, ou cherche l'aliment.");
    return blob;
  }
  async function analysePhoto(fichier) {
    const p = etat.photo;
    oubliePhoto();
    etatPhoto("attente");
    let image;
    try {
      image = await reduitPhoto(fichier);
    } catch (e) {
      etatPhoto("panne");
      $("#photo-panne-texte").textContent = e.message;
      return;
    }
    if (etat.photo !== p) return;
    p.url = urlPhoto = URL.createObjectURL(image);
    $("#photo-image").src = p.url;
    $("#photo-cadre").hidden = false;
    let r, data = null;
    try {
      r = await fetch("/api/photo", { method: "POST", headers: { Accept: "application/json", "Content-Type": image.type || "image/jpeg" },
        body: image, cache: "no-store" });
    } catch {
      throw new HorsLigne("réseau");
    }
    if (r.status === 401) { etat.session.connecte = false; throw new NonConnecte("connexion requise"); }
    try { data = await r.json(); } catch { /* corps vide */ }
    if (etat.photo !== p || etat.ecran !== "photo") return;
    if (r.status === 503 && data && data.active === false) { photoActive = false; etatPhoto("inactif"); return; }
    if (!r.ok) {
      etatPhoto("panne");
      $("#photo-panne-texte").textContent = (data && data.erreur && r.status !== 500) ? data.erreur : "Merlin n'a pas pu analyser la photo. Réessaie, ou cherche l'aliment.";
      return;
    }
    p.elements = data.elements.map((x) => ({ reconnu: x.reconnu, aliment: x.aliment, quantite: x.quantite, unite: x.unite }));
    if (!p.repas) p.repas = repasParDefaut();
    if (!p.elements.length) {
      etatPhoto("panne");
      $("#photo-panne-texte").textContent = "Merlin ne reconnaît pas d'aliment sur cette photo. Reprends-la, ou cherche l'aliment.";
      return;
    }
    etatPhoto("verif");
    rendPhoto();
    $("#annonce").textContent = `${p.elements.length} ${p.elements.length > 1 ? "aliments reconnus" : "aliment reconnu"} : vérifie, puis enregistre.`;
  }
  const kcalElement = (x) => (x.aliment && x.aliment.energie_kcal != null && x.quantite > 0 && x.quantite <= 5000
    ? (x.aliment.energie_kcal * x.quantite) / 100 : null);
  function majPhoto() {
    const p = etat.photo;
    if (!p || !p.elements) return;
    const ok = p.elements.length > 0 && p.elements.every((x) => kcalElement(x) != null);
    const total = p.elements.reduce((t, x) => t + (kcalElement(x) || 0), 0);
    const b = $("#photo-enregistrer");
    b.textContent = `Enregistrer ${AU_REPAS[p.repas]} · ${ent(total)} kcal`;
    b.disabled = !ok;
    // bouton coupé : la raison est dite juste au-dessus (un aliment à choisir, une quantité hors bornes, plus rien)
    const manque = p.elements.filter((x) => !x.aliment).map((x) => (x.reconnu ? `« ${x.reconnu.nom} »` : "l'aliment ajouté"));
    const aide = $("#photo-manque");
    aide.textContent = !p.elements.length ? "Plus rien dans le plat : ajoute un aliment, ou reprends une photo."
      : manque.length ? `Choisis ${manque.join(" et ")} dans le catalogue, ou retire-le du plat.`
      : !ok ? "Une quantité est à corriger : entre 1 et 5 000." : "";
    aide.hidden = !aide.textContent;
    for (const x of $$("[data-photo-repas]")) x.setAttribute("aria-pressed", String(x.dataset.photoRepas === p.repas));
  }
  function rendPhoto() {
    const p = etat.photo, z = $("#photo-lignes");
    z.textContent = "";
    p.elements.forEach((x, i) => {
      const a = x.aliment, nom = a ? a.nom : x.reconnu ? x.reconnu.nom : "aliment";
      const kcal = el("b", { class: "kcal-ligne num" });
      const champ = el("input", { class: "quantite-photo num", type: "text", inputmode: "decimal", autocomplete: "off", enterkeyhint: "done",
        "aria-label": `Quantité de ${nom}, en ${(a && a.unite) || x.unite || "g"}` });
      champ.value = versTexte(x.quantite);
      const majLigne = () => { const k = kcalElement(x); kcal.textContent = k == null ? "—" : `${ent(k)} kcal`; };
      champ.addEventListener("input", () => { const q = lire(champ); x.quantite = Number.isFinite(q) ? q : NaN; majLigne(); majPhoto(); });
      majLigne();
      const vu = x.reconnu ? `vu : ${x.reconnu.nom}` : "ajouté";
      z.append(el("li", { class: a ? "photo-ligne" : "photo-ligne a-choisir", "data-element": String(i) },
        el("span", { class: "nom" }, a ? a.nom : "À choisir", el("small", { texte: vu })),
        el("span", { class: "saisie-ligne" }, champ, el("span", { class: "unite-ligne", texte: (a && a.unite) || x.unite || "g" })),
        kcal,
        el("button", { type: "button", class: "pastille", "aria-label": `Remplacer ${nom}`, texte: a ? "Remplacer" : "Choisir",
          onclick: () => ouvreChoix(i) }),
        el("button", { type: "button", class: "retirer-element", "aria-label": `Retirer ${nom}`, texte: "×",
          onclick: () => { p.elements.splice(i, 1); rendPhoto(); $("#annonce").textContent = `${nom} retiré du plat.`; } })));
    });
    majPhoto();
  }
  for (const b of $$("[data-photo-repas]")) b.addEventListener("click", () => {
    if (!etat.photo) return;
    etat.photo.repas = b.dataset.photoRepas;
    majPhoto();
  });
  $("#photo-ajouter").addEventListener("click", () => ouvreChoix(null));
  // choisir ou remplacer un aliment : une feuille de recherche (le catalogue, comme l'ajout)
  const choix = $("#photo-cherche");
  let choixPour = null, minuteChoix = null, rechercheChoix = null;
  function ouvreChoix(i) {
    choixPour = i;
    $("#photo-recherche").value = i != null && etat.photo.elements[i].reconnu ? etat.photo.elements[i].reconnu.nom : "";
    $("#photo-resultats").textContent = "";
    $("#photo-recherche-etat").textContent = "";
    if (typeof choix.showModal === "function") choix.showModal(); else choix.setAttribute("open", "");
    $("#photo-recherche").focus();
    if ($("#photo-recherche").value) action(chercheChoix, "photo")();
  }
  async function chercheChoix() {
    const q = $("#photo-recherche").value.trim();
    if (rechercheChoix) rechercheChoix.abort();
    if (q.length < 2) { $("#photo-resultats").textContent = ""; return; }
    rechercheChoix = new AbortController();
    $("#photo-recherche-etat").textContent = "Recherche…";
    const r = await api("GET", `/api/chercher?q=${encodeURIComponent(q)}`, undefined, rechercheChoix.signal);
    const z = $("#photo-resultats");
    z.textContent = "";
    for (const a of r.resultats.filter((x) => x.energie_kcal != null)) {
      z.append(el("button", { type: "button", class: "ligne", "data-cle": a.cle, onclick: () => choisitPourPhoto(a) },
        el("span", { class: "nom" }, a.nom || a.cle, el("small", { texte: [a.marque, a.source_libelle].filter(Boolean).join(" · ") })),
        el("span", { class: "gris num", texte: `${ent(a.energie_kcal)} / 100 ${a.unite}` })));
    }
    $("#photo-recherche-etat").textContent = z.children.length ? "" : "Aucun aliment trouvé.";
  }
  $("#photo-recherche").addEventListener("input", () => { clearTimeout(minuteChoix); minuteChoix = setTimeout(action(chercheChoix, "photo"), 180); });
  $("#fermer-photo-cherche").addEventListener("click", () => choix.close());
  choix.addEventListener("click", (e) => { if (e.target === choix) choix.close(); });
  function choisitPourPhoto(a) {
    const p = etat.photo;
    if (!p || !p.elements) return;
    if (choixPour != null && p.elements[choixPour]) p.elements[choixPour].aliment = a; // la quantité reste
    else p.elements.push({ reconnu: null, aliment: a, quantite: 100, unite: a.unite || "g" });
    choix.close();
    rendPhoto();
    $("#annonce").textContent = `${a.nom} : dans le plat.`;
  }
  // « Enregistrer au … » : le plat entier d'un coup, puis retour d'où la photo est partie, avec « Annuler »
  $("#photo-enregistrer").addEventListener("click", action(async () => {
    const p = etat.photo;
    if (!p || !p.elements || !p.elements.length) return;
    const b = $("#photo-enregistrer");
    b.disabled = true;
    let r;
    try {
      r = await api("POST", "/api/journal/lot", { lignes: p.elements.map((x) => ({ cle: x.aliment.cle, quantite: x.quantite })),
        repas: p.repas, jour: p.jour || etat.date, lot: p.lot, origine: "photo" });
    } catch (e) {
      majPhoto();
      throw e;
    }
    const ids = r.lignes.map((x) => x.id);
    const depart = p.depart != null && p.depart < nav.pos ? p.depart : null;
    const cible = depart != null && nav.pile[depart] ? nav.pile[depart].ecran : "jour";
    etat.jour = r.jour.date === etat.date ? r.jour : null;
    oubliePhoto();
    etat.photo = null;
    gardeArrivee = performance.now() + GARDE_TOUCHER; // relecture t_ca680d84, m6 : le second toucher ne fait rien
    const n = ids.length;
    montreToast(`${NOMS_REPAS[r.lignes[0].repas]} : ${n} ${n > 1 ? "aliments notés" : "aliment noté"}`, null, cible, async () => {
      await api("POST", "/api/journal/retirer", { ids });
      etat.jour = null;
      montreToast("Plat retiré.", null, etat.ecran);
      if (etat.ecran === "repas") await ENTREES.repas();
      else if (etat.ecran === "jour") await ENTREES.jour();
    }, 8000);
    joueMoments(r.moments || []);
    if (depart != null) va(depart - nav.pos); else versRacine("jour");
  }, "photo"));
  ENTREES.photo = () => {
    const p = etat.photo;
    if (!p) return;
    if (p.elements) { etatPhoto("verif"); rendPhoto(); }
  };

  // ---------- infobulle « Comment Merlin calcule » (fermée par défaut)
  // Elle a son entrée d'historique (27/11) : le retour du système, le balayage et history.back la ferment sans
  // quitter l'écran ; « Fermer », le voile et Échap retirent cette entrée.
  let ouvreur = null;
  const dlg = $("#infobulle");
  function montreFeuille() {
    action(majInfoRattrapage)(); // lot web v6 : rattrapages en cours, annulables
    action(majInfoActivite)(); // lot web v7 : la ligne d'objectif et le détail du jour, la référence, le seuil
    if (!dlg.open) { if (typeof dlg.showModal === "function") dlg.showModal(); else dlg.setAttribute("open", ""); }
    dlg.scrollTop = 0;
    $("#t-infobulle").focus({ preventScroll: true }); // lecture depuis le haut
  }
  function cacheFeuille() {
    if (!dlg.open) return;
    if (typeof dlg.close === "function") dlg.close();
    else { dlg.removeAttribute("open"); dlg.dispatchEvent(new Event("close")); }
  }
  function ouvreInfo(ev) {
    ouvreur = ev.currentTarget;
    montreFeuille();
    // lot web v7 : la puce « +N activité » ouvre la feuille sur l'activité (lecture depuis cette partie)
    if (ouvreur && ouvreur.dataset.info === "activite") {
      $("#info-activite").scrollIntoView({ block: "start", behavior: reduit() ? "auto" : "smooth" });
    }
    nav.couche = true;
    pousse(etat.ecran, { couche: "infobulle" }); // au plus une au-dessus de la borne : la feuille ne s'empile pas
  }
  dlg.addEventListener("close", () => {
    if (nav.couche) { nav.couche = false; nav.retireCouche = true; va(-1); } // l'entrée de la feuille part
    if (ouvreur) ouvreur.focus();
  });
  dlg.addEventListener("click", (e) => { if (e.target === dlg) cacheFeuille(); }); // toucher le voile ferme
  $("#fermer-infobulle").addEventListener("click", cacheFeuille);
  for (const b of $$("[data-info]")) b.addEventListener("click", ouvreInfo);

  // ---------- branchements
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-go],[data-retour],[data-onglet]");
    if (!b) return;
    if (b.hasAttribute("data-retour")) return retour();
    if (b.dataset.onglet) {
      if (b.dataset.onglet === "jour") poseDate(aujourdhui());
      if (b.dataset.onglet === "semaine") etat.semaineLundi = null; // l'onglet ouvre la semaine en cours (lot web v5)
      return montre(b.dataset.onglet); // chaque onglet s'empile : « ‹ » ramène à l'écran d'avant (27/11)
    }
    if (b.dataset.go === "ajout") debutAjout(null);
    if (b.classList.contains("plus")) poudre(b);
    montre(b.dataset.go); // « C'est parti » aussi : le jour garde son retour vers la cible du réglage
  });
  for (const [cle, fn] of Object.entries(suivants)) $(`[data-suivant="${cle}"]`).addEventListener("click", action(fn, cle));
  // un choix refait à l'identique ne change rien : pas de brouillon pour lui (réglage fini retraversé, m1)
  const choisit = (cle, v) => { const change = etat.reglage[cle] !== v; etat.reglage[cle] = v; if (change) noteBrouillon(); };
  for (const b of $$("[data-sexe]")) b.addEventListener("click", () => {
    choisit("sexe", b.dataset.sexe);
    for (const x of $$("[data-sexe]")) x.setAttribute("aria-pressed", String(x === b));
  });
  for (const [sel, cle] of [["#taille", "taille_cm"], ["#age", "age"]]) {
    $(sel).addEventListener("input", () => { const v = lire($(sel)); if (dansBornes(cle, v)) { etat.reglage[cle] = v; noteBrouillon(); } });
  }
  for (const b of $$("[data-activite]")) b.addEventListener("click", () => { choisit("activite", b.dataset.activite); montre("objectif"); });
  for (const b of $$("[data-objectif]")) b.addEventListener("click", action(async () => {
    choisit("objectif", b.dataset.objectif);
    if (b.dataset.objectif === "garder") { etat.reglage.poids_vise_kg = null; await enregistre(); } else montre("cible");
  }, "objectif"));
  lieGrand("#poids", "#poids-curseur", "poids_kg");
  lieGrand("#vise", "#vise-curseur", "poids_vise_kg");
  $("#calculer").addEventListener("click", action(enregistre, "cible"));
  for (const id of ["#poids", "#taille", "#age", "#vise", "#quantite"]) {
    $(id).addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); const s = e.target.closest(".screen"); const b = s && s.querySelector(".bas .bouton"); if (b) b.click(); }
    });
  }
  $("#recherche").addEventListener("input", () => {
    majRaccourcis(); // une recherche tapée passe devant les repas à reprendre ; effacée, ils reviennent
    clearTimeout(minuteRecherche);
    if ($("#recherche").value.trim().length >= 2) { rendFantomes(); $("#etat-recherche").textContent = "Recherche…"; }
    minuteRecherche = setTimeout(action(cherche, "ajout"), 180);
  });
  $("#recherche").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); clearTimeout(minuteRecherche); action(cherche, "ajout")(); } });
  $("#quantite").addEventListener("input", () => {
    const v = lire($("#quantite"));
    etat.quantiteTouchee = true;
    if (Number.isFinite(v) && v > 0) { etat.quantite = v; $("#quantite-curseur").value = String(Math.min(600, v)); majPortion(); }
    else { $("#portion-kcal").textContent = "—"; $("#portion-prot").textContent = "—"; } // vide : pas l'ancien compte (m9)
  });
  $("#quantite-curseur").addEventListener("input", () => {
    trainee($("#quantite-curseur"));
    etat.quantiteTouchee = true;
    etat.quantite = $("#quantite-curseur").valueAsNumber;
    ecrit($("#quantite"), etat.quantite);
    majPortion();
  });
  for (const b of $$("[data-repas]")) b.addEventListener("click", () => {
    etat.repas = b.dataset.repas;
    etat.repasChoisi = true;
    for (const x of $$("[data-repas]")) x.setAttribute("aria-pressed", String(x === b));
  });
  $("#ajouter").addEventListener("click", action(ajoute, "portion"));
  // « Terminer le midi » : le jour de l'ajout, plus bas dans la pile (sinon le jour d'aujourd'hui)
  $("#apres-ajout").addEventListener("click", () => {
    const p = nav.pile.slice(0, nav.pos).map((e) => e && e.ecran).lastIndexOf("jour");
    if (p >= 0) va(p - nav.pos); else versRacine("jour");
  });
  // « Annuler » : ce qui vient d'être noté part, retour à l'écran d'avant l'ajout ; juste après « Comme d'habitude ? »,
  // seul le complément part et l'écran reste (lot web v4) ; un repas repris part en entier. Ce qui est à annuler ne
  // quitte la liste qu'une fois retiré : après un échec, le « Annuler » suivant retire la même chose (relecture v4,
  // m9) ; le bouton est coupé pendant l'appel
  let annulationEnCours = false;
  $("#annuler-ajout").addEventListener("click", action(async () => {
    if (annulationEnCours) return;
    annulationEnCours = true;
    $("#annuler-ajout").disabled = true;
    try {
      await annuleAjout();
    } finally {
      annulationEnCours = false;
      $("#annuler-ajout").disabled = false;
    }
  }, "ajoute"));
  async function annuleAjout() {
    const a = etat.annulables[etat.annulables.length - 1];
    if (a && a.type === "complement" && etat.derniere) {
      await api("POST", "/api/journal/retirer", { ids: a.ids });
      etat.annulables.pop();
      const j = await api("GET", `/api/jour?date=${etat.derniere.jour}`);
      etat.jour = j;
      texteReste(j);
      rendResume(j, etat.derniere.repas);
      rendHabitude(a.habitude);
      return;
    }
    if (a && a.type === "copie") {
      await api("POST", "/api/journal/retirer", { ids: a.ids });
      etat.jour = null;
    } else if (etat.derniere) {
      try {
        const r = await api("DELETE", `/api/journal/${etat.derniere.id}`);
        etat.jour = r.jour;
      } catch (e) {
        if (e.statut !== 404) throw e;
        etat.jour = null; // déjà retirée : la réponse du premier essai s'était perdue
      }
    }
    etat.derniere = null;
    etat.animerDe = null;
    etat.annulables = [];
    rendHabitude(null);
    retour();
  }
  // une recherche qui s'ouvre sur un repas : champ vide, clavier ouvert (le focus dans le geste même, pour Safari)
  function chercheDansLeRepas(repas) {
    // écran resté ouvert après minuit : il montrait la veille ; on revient au jour qui commence (relecture v2, m10)
    if (suitLeJour()) return versRacine("jour");
    etat.repasForce = repas; // avant l'écran : ses raccourcis sont ceux de ce repas (lot web v4)
    montre("ajout");
    $("#recherche").focus();
  }
  // depuis le détail d'un repas : « + Ajouter à ce repas », ou « + Ajouter un aliment » sous Merlin qui a faim
  for (const sel of ["#ajouter-au-repas", "#faim-ajouter"]) {
    $(sel).addEventListener("click", () => {
      debutAjout(etat.repasOuvert);
      chercheDansLeRepas(etat.repasOuvert);
    });
  }
  // « + Ajouter un autre aliment au midi » (ajout de Meddy du 27/11) : on reste sur le repas, sans repasser par
  // le jour ; l'écran d'où l'ajout est parti ne change pas (le retour y mène toujours)
  $("#encore").addEventListener("click", () => {
    const repas = etat.derniere ? etat.derniere.repas : etat.repas;
    videRecherche();
    etat.saisiePortion = null;
    chercheDansLeRepas(repas);
  });
  $("#encore").addEventListener("animationend", (e) => { if (e.animationName === "invite") $("#encore").classList.remove("invite"); });
  $("#encore").addEventListener("animationcancel", () => $("#encore").classList.remove("invite"));
  $("#vers-aujourdhui").addEventListener("click", () => {
    changeJour(aujourdhui(), aujourdhui() < etat.date ? -1 : 1);
    $("#t-jour").focus({ preventScroll: true });
  });
  $("#jour-precedent").addEventListener("click", () => changeJour(plusJours(etat.date, -1), -1));
  $("#jour-suivant").addEventListener("click", () => changeJour(plusJours(etat.date, 1), 1));
  $("#ouvre-calendrier").addEventListener("click", () => { etat.calendrierMois = `${etat.date.slice(0, 7)}-01`; montre("calendrier"); });
  balayable($("#jour-contenu"), (sens) => changeJour(plusJours(etat.date, sens), sens));
  balayable($("#semainier-jours"), changeSemaine);
  for (const z of [$("#jour-contenu")]) {
    z.addEventListener("animationend", () => z.classList.remove("glisse-avant", "glisse-arriere", "bute"));
  }
  // moment 1 : toucher l'écran (hors boutons) passe la révélation de la cible
  $('.screen[data-id="calcul"]').addEventListener("click", (e) => { if (!e.target.closest("button")) passeRevelation(); });
  // moment 8 : la carte du lundi se ferme et ne revient pas ce lundi
  $("#fermer-bilan").addEventListener("click", () => {
    etat.bilanFerme = aujourdhui();
    noteVu(etat.bilanFerme);
    $("#bilan").hidden = true;
    $("#t-jour").focus({ preventScroll: true });
  });
  $("#form-code").addEventListener("submit", (e) => { e.preventDefault(); action(() => chercheCode($("#code").value), "scan")(); });
  $("#refaire").addEventListener("click", action(async () => {
    etat.saisies = {};
    if (etat.profil) Object.assign(etat.reglage, etat.profil.reglage);
    const b = (await api("GET", "/api/brouillon")).brouillon; // réglage refait puis interrompu : on le reprend
    if (b && etat.profil && b.maj > etat.profil.maj) Object.assign(etat.reglage, b.reglage);
    etat.reglageOuvert = true; // réglage refait : chaque question atteinte s'écrit au brouillon
    montre("poids");
  }, "moi"));
  $("#reessayer").addEventListener("click", () => demarre());
  // boutons « Effacer » : le champ est vidé, garde le focus (le clavier reste ouvert), et n'enregistre rien.
  // Pendant l'appui (du pointerdown au clic), la sortie du champ de Mes infos attend : si l'appui lui fait perdre le
  // focus, la valeur en cours n'est ni enregistrée ni perdue. Un appui qui ne finit pas en clic (doigt qui glisse,
  // défilement commencé sur « × » : pointercancel ; doigt relevé hors du bouton) lève l'attente, et la sortie
  // différée se fait (relecture t_90b9cb28, H1 : la garde restait posée, les saisies suivantes étaient perdues).
  let effacement = null; // { champ, sortie } : appui en cours sur un « × » ; sortie : le champ a perdu le focus
  const SORTIES = new Map(); // champ de Mes infos → ce que fait sa sortie
  function finEffacement(appui) {
    if (effacement !== appui) return;
    effacement = null;
    const sortie = SORTIES.get(appui.champ);
    if (appui.sortie && sortie && document.activeElement !== appui.champ) sortie();
  }
  for (const b of $$("[data-efface]")) {
    const champ = $(`#${b.dataset.efface}`);
    b.addEventListener("pointerdown", (e) => {
      const appui = { champ, sortie: false };
      effacement = appui;
      e.preventDefault();
      const fin = (ev) => {
        document.removeEventListener("pointerup", fin, true);
        document.removeEventListener("pointercancel", fin, true);
        // relevé : le clic suit s'il y en a un (il pose sa propre garde) ; annulé : plus de clic à attendre
        setTimeout(() => finEffacement(appui), ev.type === "pointercancel" ? 0 : 400);
      };
      document.addEventListener("pointerup", fin, true);
      document.addEventListener("pointercancel", fin, true);
    });
    b.addEventListener("click", () => {
      const appui = { champ, sortie: false };
      effacement = appui;
      champ.value = "";
      champ.dispatchEvent(new Event("input", { bubbles: true }));
      // une date n'a pas d'événement « input » écouté : « change », comme le sélecteur (relecture t_7c6e5b36, m5)
      if (champ.type === "date") champ.dispatchEvent(new Event("change", { bubbles: true }));
      champ.focus();
      setTimeout(() => finEffacement(appui), 0);
    });
  }
  document.addEventListener("input", (e) => {
    if (e.target.matches("input")) { majEffacer(e.target); majCurseur(e.target); majReglage(); }
    if (CHAMPS_REGLAGE.includes(e.target.id)) noteSaisie(e.target);
  });
  $("#connexion-recharger button").addEventListener("click", () => location.replace("/?recharge=1"));
  // mes infos : chaque champ s'enregistre à sa sortie (toucher ailleurs, « OK » au-dessus du clavier, Tab, Entrée),
  // jugée contre la valeur enregistrée (affichée par remplitInfos), pas contre celle du focus ni par l'événement
  // « change » (une valeur posée par script, comme celle de « × », n'en déclenche pas) :
  // - vidé (« × », retour arrière) puis quitté : la valeur enregistrée revient, rien n'est envoyé (relecture
  //   t_7c6e5b36, I1 ; t_90b9cb28, H2 et m1) ;
  // - changé : enregistré, un envoi ;
  // - même poids ressaisi (une frappe depuis le focus : le pavé décimal de l'iPhone n'a pas de touche Entrée,
  //   relecture v2, m6 et R2) ou validé par Entrée, même sans frappe (relecture t_a59a7747, M1) : une pesée du
  //   jour ; taille, âge, poids visé à valeur égale : rien.
  function sortieInfos(input, champ) {
    const frappe = input.dataset.frappe, entree = input.dataset.entree;
    delete input.dataset.frappe;
    delete input.dataset.entree;
    if (!etat.profil) return;
    const avant = input.dataset.enregistre || "";
    if (!input.value.trim()) { input.value = avant; majEffacer(input); return; }
    if (lire(input) !== lire({ value: avant })) sauve(champ)();
    else if (champ === "poids" && (frappe || entree)) sauve(champ)();
  }
  for (const [sel, champ] of [["#infos-poids", "poids"], ["#infos-taille", "taille"], ["#infos-age", "age"], ["#infos-vise", "vise"]]) {
    const input = $(sel);
    SORTIES.set(input, () => sortieInfos(input, champ));
    input.addEventListener("focus", () => { delete input.dataset.frappe; delete input.dataset.entree; });
    input.addEventListener("input", () => {
      if (effacement && effacement.champ === input) return; // vidé par « × » : pas une frappe
      input.dataset.frappe = "1";
    });
    input.addEventListener("blur", () => {
      if (effacement && effacement.champ === input) { effacement.sortie = true; return; } // appui sur « × » : attend
      sortieInfos(input, champ);
    });
    input.addEventListener("keydown", (e) => {
      if (e.key !== "Enter") return;
      e.preventDefault();
      input.dataset.entree = "1";
      input.blur();
    });
  }
  for (const sel of ["#infos-activite", "#infos-objectif"]) $(sel).addEventListener("change", sauve(sel));
  for (const b of $$("[data-infos-sexe]")) b.addEventListener("click", () => {
    for (const x of $$("[data-infos-sexe]")) x.setAttribute("aria-pressed", String(x === b));
    sauve("sexe")();
  });
  // exporter
  for (const b of $$("[data-periode]")) b.addEventListener("click", () => { periode(b.dataset.periode); apercuExportDiffere(); });
  for (const sel of ["#export-du", "#export-au"]) $(sel).addEventListener("change", () => {
    for (const b of $$("[data-periode]")) b.setAttribute("aria-pressed", "false");
    apercuExportDiffere();
  });
  for (const attr of ["data-export-repas", "data-export-source"]) {
    for (const b of $$(`[${attr}]`)) b.addEventListener("click", () => {
      b.setAttribute("aria-pressed", String(b.getAttribute("aria-pressed") !== "true"));
      apercuExportDiffere();
    });
  }
  for (const b of $$("[data-format]")) b.addEventListener("click", () => {
    for (const x of $$("[data-format]")) x.setAttribute("aria-pressed", String(x === b));
    majFormatExport();
    apercuExportDiffere();
  });
  $("#export-texte").addEventListener("input", apercuExportDiffere);
  $("#export-totaux").addEventListener("change", apercuExportDiffere);
  $("#exporter").addEventListener("click", action(exporte, "export"));
  $("#partager").addEventListener("click", action(async () => {
    if (etat.fichier) await partage(etat.fichier);
    $("#partager").hidden = true;
  }, "export"));
  // compte
  $("#deconnexion").addEventListener("click", action(async () => {
    await api("POST", "/api/deconnexion", {});
    // rechargement complet : la page servie en session a la CSP stricte, que le bouton de Google ne passe pas ;
    // la nouvelle page, servie hors session, la laisse passer (relecture v2, N3). « sortie » : plus de
    // sélection automatique du compte (doc de Google, disableAutoSelect à la déconnexion).
    location.replace("/?sortie=1");
  }, "moi"));
  document.addEventListener("visibilitychange", () => {
    // retour sur l'appli un autre jour : « aujourd'hui » avance, quel que soit l'écran (relecture I1)
    if (document.visibilityState !== "visible" || !suitLeJour()) return;
    if (etat.ecran === "repas") return versRacine("jour"); // l'écran montrait un repas de la veille (relecture v2, m10)
    if (etat.ecran === "jour") action(ENTREES.jour, "jour")();
    if (etat.ecran === "portion" && !etat.repasChoisi && !etat.repasForce) {
      etat.repas = repasParDefaut();
      for (const b of $$("[data-repas]")) b.setAttribute("aria-pressed", String(b.dataset.repas === etat.repas));
    }
  });

  // ---------- lancement : session, profil et brouillon relus côté serveur
  // La CSP de cette page dépend de la session au moment où le serveur l'a servie (relecture v2, N3) : en
  // session, stricte ; hors session (mode Google), elle laisse passer les styles du bouton de Google. L'écran
  // de connexion le vérifie lui-même à son entrée (ENTREES.connexion) et recharge la page s'il le faut.
  async function demarre() {
    // entrée relue : la pile reprend avec son ancre ; une entrée sans ancre (version d'avant) ou hors de la borne
    // est traitée comme une page neuve (relecture t_b8039a3d, I1)
    const lu = history.state && history.state.merlin ? history.state : null;
    const etatPage = lu && lu.ancre && (lu.garde || (lu.pos >= 0 && lu.pos <= PROFONDEUR + 1)) ? lu : null;
    const avant = etatPage && !etatPage.garde ? etatPage : null;
    const q = new URLSearchParams(location.search);
    const refus = q.get("connexion") === "refusee" ? (RAISONS[q.get("raison")] || RAISONS.jeton) : "";
    if (q.get("sortie") === "1") etat.sortieGoogle = true;
    if (q.get("recharge") === "1") etat.rechargee = true;
    if (location.search) history.replaceState(history.state, "", "/"); // adresse nettoyée
    if (etatPage) nav.ancre = etatPage.ancre;
    if (!avant) {
      // page neuve : une entrée « garde » sous le premier écran ; le retour du système y arrive et revient
      // aussitôt (popstate) : on ne sort pas de l'appli par le retour (demande de Meddy du 27/11)
      if (!etatPage) history.replaceState(garde(), "", "/");
      history.pushState({ merlin: 1, ancre: nav.ancre, pos: 0, ecran: null }, "", "/");
      nav.pile = [];
    }
    try {
      etat.session = await api("GET", "/api/session");
      if (etat.session.mode === "google" && !etat.session.connecte) {
        etat.profil = null;
        nav.pos = 0;
        etat.ecran = null;
        montre("connexion", { mode: "remplacer" });
        erreur("connexion", refus);
        return;
      }
      const [p, b] = await Promise.all([api("GET", "/api/profil"), api("GET", "/api/brouillon")]);
      lirePhotoActive().catch(() => {}); // lot web v6 : l'appareil photo s'ouvre dans le geste
      etat.profil = p.profil;
      const brouillon = b.brouillon;
      if (p.profil) Object.assign(etat.reglage, p.profil.reglage);
      if (brouillon && (!p.profil || brouillon.maj > p.profil.maj)) Object.assign(etat.reglage, brouillon.reglage);
      poseDate(aujourdhui());
      etat.ecran = null;
      if (avant && ETAPES.includes(avant.ecran) && (brouillon || !p.profil)) {
        // rechargement au milieu du réglage : même écran, même pile ; un brouillon en base : réglage en cours
        etat.reglageOuvert = !!brouillon;
        nav.pos = avant.pos;
        montre(avant.ecran, { mode: "remplacer" });
      } else if (avant && avant.pos > 0) {
        nav.pos = avant.pos;
        etat.ecran = racine();
        versRacine(racine());
      } else if (!p.profil && brouillon && ETAPES.includes(brouillon.etape)) {
        // appli relancée : on reprend le réglage là où il s'était arrêté, questions précédentes dans la pile
        nav.pos = 0;
        montre("ouverture", { mode: "remplacer" });
        for (const e of ETAPES.slice(0, ETAPES.indexOf(brouillon.etape) + 1)) montre(e);
      } else {
        nav.pos = 0;
        montre(racine(), { mode: "remplacer" });
      }
    } catch (e) {
      if (e instanceof NonConnecte) { etat.ecran = null; nav.pos = 0; return demarre(); }
      etat.ecran = null;
      nav.pos = 0;
      montre("horsligne", { mode: "remplacer" });
    }
  }

  poussiere();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  demarre();
})();
