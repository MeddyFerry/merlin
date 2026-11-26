/* Merlin — web app (PWA). Aucune bibliothèque : DOM, fetch, service worker.
   Les textes venus du catalogue (noms de produits) passent toujours par textContent. */
"use strict";
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const REPAS = ["matin", "midi", "soir", "collation"];
  const NOMS_REPAS = { matin: "Matin", midi: "Midi", soir: "Soir", collation: "Collation" };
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
  const ecrit = (input, v) => { input.value = String(v).replace(".", ","); };

  const etat = {
    profil: null,
    reglage: { poids_kg: 80, taille_cm: 175, age: 35, sexe: "homme", activite: null, objectif: null, poids_vise_kg: null },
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
    pile: [],
    ecran: null,
  };

  // ---------- outils
  const deuxChiffres = (n) => String(n).padStart(2, "0");
  const local = (d = new Date()) => `${d.getFullYear()}-${deuxChiffres(d.getMonth() + 1)}-${deuxChiffres(d.getDate())}`;
  const aujourdhui = () => local();
  const dateFr = (iso, opts) => new Date(`${iso}T12:00:00`).toLocaleDateString("fr-FR", opts);
  const majuscule = (s) => s.charAt(0).toUpperCase() + s.slice(1);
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

  async function api(methode, chemin, corps, signal) {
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
    let data = null;
    try { data = await r.json(); } catch { /* corps vide */ }
    if (!r.ok) {
      const err = new Error((data && data.erreur) || `erreur ${r.status}`);
      err.statut = r.status;
      throw err;
    }
    return data;
  }

  // Exécute une action ; réseau absent → écran hors ligne ; autre erreur → message dans l'écran.
  const action = (fn, zone) => async (...a) => {
    try {
      if (zone) erreur(zone, "");
      await fn(...a);
    } catch (e) {
      if (e instanceof HorsLigne) montre("horsligne");
      else if (e.name !== "AbortError" && zone) erreur(zone, e.message);
    }
  };

  // ---------- navigation
  const ENTREES = {};
  function montre(id, { pousser = true } = {}) {
    if (etat.ecran && pousser && etat.ecran !== id) {
      etat.pile.push(etat.ecran);
      if (etat.pile.length > 30) etat.pile.shift();
    }
    for (const s of $$(".screen")) {
      const on = s.dataset.id === id;
      s.classList.toggle("on", on);
      if (on && s.dataset.id === "calcul") { s.classList.remove("calcul"); void s.offsetWidth; s.classList.add("calcul"); }
    }
    etat.ecran = id;
    if (["jour", "semaine", "moi", "ouverture"].includes(id)) etat.pile = [];
    if (id !== "scan") arreteCamera();
    window.scrollTo(0, 0);
    const t = $(`.screen[data-id="${id}"] [tabindex="-1"]`);
    if (t) t.focus({ preventScroll: true });
    const entree = ENTREES[id];
    if (entree) action(entree, id)();
  }
  const retour = () => montre(etat.pile.pop() || "jour", { pousser: false });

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
  function etincelles(x, y) {
    if (reduit()) return;
    const c = ["#7161ef", "#957fef", "#b79ced", "#dec0f1", "#caf0f8"];
    for (let i = 0; i < 22; i++) {
      const s = document.createElement("span");
      s.className = "etincelle";
      s.style.left = `${x}px`;
      s.style.top = `${y}px`;
      s.style.background = c[i % c.length];
      const a = Math.random() * Math.PI * 2;
      const d = 40 + Math.random() * 90;
      s.style.setProperty("--dx", `${Math.cos(a) * d}px`);
      s.style.setProperty("--dy", `${Math.sin(a) * d - 30}px`);
      document.body.append(s);
      setTimeout(() => s.remove(), 950);
    }
  }
  // Le chiffre du reste redescend en comptant (désactivé si « réduire les animations »).
  function compte(elt, de, a) {
    if (a == null) { elt.textContent = "—"; return; }
    if (reduit() || de == null || de === a) { elt.textContent = ent(Math.abs(a)); return; }
    const t0 = performance.now();
    const pas = (t) => {
      const p = Math.min(1, (t - t0) / 1100);
      elt.textContent = ent(Math.abs(de + (a - de) * (1 - Math.pow(1 - p, 3))));
      if (p < 1) requestAnimationFrame(pas);
    };
    requestAnimationFrame(pas);
  }

  // ---------- réglage (5 questions)
  function lieGrand(idNombre, idCurseur, cle) {
    const n = $(idNombre), c = $(idCurseur);
    n.addEventListener("input", () => {
      const v = lire(n);
      if (Number.isFinite(v)) { etat.reglage[cle] = v; c.value = String(v); if (cle === "poids_vise_kg") apercuDiffere(); }
    });
    c.addEventListener("input", () => {
      const v = c.valueAsNumber;
      etat.reglage[cle] = v;
      ecrit(n, v);
      if (cle === "poids_vise_kg") apercuDiffere();
    });
  }
  ENTREES.poids = () => {
    ecrit($("#poids"), etat.reglage.poids_kg);
    $("#poids-curseur").value = String(etat.reglage.poids_kg);
  };
  ENTREES.taille = () => {
    ecrit($("#taille"), etat.reglage.taille_cm);
    ecrit($("#age"), etat.reglage.age);
    for (const b of $$("[data-sexe]")) b.setAttribute("aria-pressed", String(b.dataset.sexe === etat.reglage.sexe));
  };
  ENTREES.activite = () => { for (const b of $$("[data-activite]")) b.classList.toggle("on", b.dataset.activite === etat.reglage.activite); };
  ENTREES.objectif = () => { for (const b of $$("[data-objectif]")) b.classList.toggle("on", b.dataset.objectif === etat.reglage.objectif); };
  ENTREES.cible = async () => {
    const r = etat.reglage;
    const ok = r.poids_vise_kg != null && (r.objectif === "perdre" ? r.poids_vise_kg < r.poids_kg : r.poids_vise_kg > r.poids_kg);
    if (!ok) r.poids_vise_kg = r.objectif === "perdre" ? Math.round(r.poids_kg * 0.9) : Math.round(r.poids_kg + 3);
    ecrit($("#vise"), r.poids_vise_kg);
    $("#vise-curseur").value = String(r.poids_vise_kg);
    await apercu();
  };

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
    const r = await api("PUT", "/api/profil", etat.reglage);
    etat.profil = r.profil;
    $("#calcul-kcal").textContent = ent(r.profil.calcul.cible_kcal);
    etat.date = aujourdhui();
    montre("calcul");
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
    if (c.objectif === "perdre") ligne(`Pour perdre ${dec(-c.variation_kg_semaine)} kg / sem.`, `− ${ent(-c.ajustement)}`);
    if (c.objectif === "muscle") ligne(`Pour prendre ${dec(c.variation_kg_semaine)} kg / sem.`, `+ ${ent(c.ajustement)}`);
    if (c.plancher_applique) ligne(`Plancher : jamais sous ${ent(c.plancher_kcal)} kcal`, "appliqué");
    ligne("Chaque jour", `${ent(c.cible_kcal)} kcal`, true);
    ligne("Protéines", `${ent(c.proteines_g)} g`);
    if (c.date_visee) ligne(`${dec(c.poids_vise_kg)} kg`, `vers le ${dateFr(c.date_visee, { day: "numeric", month: "long", year: "numeric" })}`);
  };

  // ---------- aujourd'hui
  ENTREES.jour = async () => {
    if (!etat.date) etat.date = aujourdhui();
    if (etat.animerDe != null && etat.jour && etat.jour.date === etat.date) {
      const de = etat.animerDe;
      etat.animerDe = null;
      rendJour(etat.jour, de);
      return;
    }
    rendJour(await api("GET", `/api/jour?date=${etat.date}`));
  };
  function rendJour(j, de = null) {
    etat.jour = j;
    $("#t-jour").textContent = majuscule(dateFr(j.date, { weekday: "long", day: "numeric", month: "long" }));
    $("#vers-aujourdhui").hidden = j.date === aujourdhui();
    const reste = j.reste_kcal;
    const trop = reste != null && reste < 0;
    $("#anneau").classList.toggle("trop", trop);
    $("#reste-libelle").textContent = trop ? "de trop" : "à manger";
    const frac = j.cible_kcal ? Math.min(1, Math.max(0, j.mange_kcal / j.cible_kcal)) : 0;
    const arc = $("#arc");
    const pose = () => { arc.style.strokeDashoffset = String(CIRC * (1 - frac)); };
    if (de != null && !reduit()) setTimeout(pose, 250); else pose();
    if (de != null) setTimeout(() => compte($("#reste"), de, reste), reduit() ? 0 : 250);
    else $("#reste").textContent = reste == null ? "—" : ent(Math.abs(reste));
    $("#prot").textContent = ent(j.proteines_g);
    $("#prot-cible").textContent = ent(j.cible_proteines_g);
    const z = $("#repas-liste");
    z.textContent = "";
    for (const r of REPAS) {
      const info = j.repas[r];
      z.append(el("button", { class: "ligne", "data-ouvre-repas": r, onclick: () => { etat.repasOuvert = r; montre("repas"); } },
        el("span", { texte: NOMS_REPAS[r] }), el("span", { class: "gris num", texte: info.lignes.length ? ent(info.energie_kcal) : "—" })));
    }
  }

  // ---------- détail d'un repas
  ENTREES.repas = async () => {
    const j = etat.jour && etat.jour.date === etat.date ? etat.jour : await api("GET", `/api/jour?date=${etat.date}`);
    etat.jour = j;
    const r = etat.repasOuvert;
    $("#t-repas").textContent = NOMS_REPAS[r];
    const z = $("#repas-lignes");
    z.textContent = "";
    const lignes = j.repas[r].lignes;
    if (!lignes.length) z.append(el("p", { class: "doux", texte: "Rien pour l'instant." }));
    for (const l of lignes) {
      const sous = `${dec(l.quantite)} ${l.unite}${l.marque ? ` · ${l.marque}` : ""}`;
      z.append(el("div", { class: "ligne" },
        el("span", { class: "nom" }, l.nom, el("small", { texte: sous })),
        el("span", { class: "gris num", texte: ent(l.energie_kcal) }),
        el("button", { class: "retirer", "aria-label": `Retirer ${l.nom}`, texte: "Retirer",
          onclick: action(async () => { const x = await api("DELETE", `/api/journal/${l.id}`); etat.jour = x.jour; await ENTREES.repas(); }, "repas") })));
    }
  };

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
    const r = await api("GET", `/api/chercher?q=${encodeURIComponent(q)}`, undefined, enCours.signal);
    rendResultats(r.resultats);
    info.textContent = r.resultats.length ? (r.partiel ? "Résultats partiels : précise ta recherche." : "") : "Aucun aliment trouvé.";
  }
  function videRecherche() {
    if (enCours) enCours.abort();
    clearTimeout(minuteRecherche);
    $("#recherche").value = "";
    $("#etat-recherche").textContent = "";
    rendResultats([]);
  }
  let recents = [];
  const quantiteHabituelle = (cle) => { const r = recents.find((x) => x.cle === cle); return r ? r.quantite : 100; };
  ENTREES.ajout = async () => {
    const r = await api("GET", "/api/recents");
    recents = r.recents;
    const z = $("#recents");
    z.textContent = "";
    $("#recents-bloc").hidden = !recents.length;
    for (const x of recents) {
      z.append(el("button", { class: "pastille", texte: x.nom,
        onclick: action(async () => { const a = await api("GET", `/api/aliment?cle=${encodeURIComponent(x.cle)}`); ouvrePortion(a.aliment, x.quantite); }) }));
    }
  };

  // ---------- quantité et ajout
  function repasParDefaut() {
    const h = new Date().getHours() + new Date().getMinutes() / 60;
    if (etat.date && etat.date !== aujourdhui()) return "soir";
    return h < 10.5 ? "matin" : h < 15 ? "midi" : h < 18 ? "collation" : "soir";
  }
  function ouvrePortion(a, q) {
    etat.aliment = a;
    etat.quantite = q || 100;
    etat.repas = etat.repasForce || repasParDefaut();
    $("#t-portion").textContent = a.nom || a.cle;
    $("#portion-marque").textContent = a.marque || "";
    $("#portion-unite").textContent = a.unite;
    $("#portion-source").textContent = `source ${a.source_libelle}`;
    ecrit($("#quantite"), etat.quantite);
    $("#quantite-curseur").value = String(Math.min(600, etat.quantite));
    for (const b of $$("[data-repas]")) b.setAttribute("aria-pressed", String(b.dataset.repas === etat.repas));
    erreur("portion", "");
    majPortion();
    montre("portion");
  }
  function majPortion() {
    const a = etat.aliment, q = etat.quantite;
    $("#portion-kcal").textContent = ent(a.energie_kcal * q / 100);
    $("#portion-prot").textContent = a.proteines_g == null ? "—" : ent(a.proteines_g * q / 100);
  }
  async function ajoute(ev) {
    const b = $("#ajouter");
    const q = lire($("#quantite"));
    if (!Number.isFinite(q) || q <= 0 || q > 5000) throw new Error("Quantité : entre 1 et 5 000.");
    const de = etat.jour && etat.jour.date === etat.date ? etat.jour.reste_kcal : null;
    b.disabled = true;
    try {
      if (ev && ev.clientX) etincelles(ev.clientX, ev.clientY);
      else { const r = b.getBoundingClientRect(); etincelles(r.left + r.width / 2, r.top + r.height / 2); }
      const [r] = await Promise.all([
        api("POST", "/api/journal", { cle: etat.aliment.cle, quantite: q, repas: etat.repas, jour: etat.date }),
        attente(reduit() ? 0 : 380),
      ]);
      etat.derniere = r.ligne;
      etat.jour = r.jour;
      etat.animerDe = de;
      const reste = r.jour.reste_kcal;
      const p = $("#ajoute-texte");
      p.textContent = "";
      if (reste == null) p.textContent = "Fais le réglage pour voir ce qu'il te reste.";
      else if (reste >= 0) p.append("Il te reste ", el("b", { class: "num", texte: ent(reste) }), " calories.");
      else p.append("Tu as dépassé de ", el("b", { class: "num", texte: ent(-reste) }), " calories.");
      montre("ajoute", { pousser: false });
    } finally {
      b.disabled = false;
    }
  }

  // ---------- code-barres : caméra si BarcodeDetector, sinon saisie
  let flux = null, boucle = null;
  function arreteCamera() {
    clearTimeout(boucle);
    boucle = null;
    if (flux) { for (const t of flux.getTracks()) t.stop(); flux = null; }
    const v = $("#video");
    if (v) v.srcObject = null;
    const c = $("#camera");
    if (c) c.hidden = true;
  }
  ENTREES.scan = async () => {
    const msg = $("#scan-message");
    const saisie = "Tape le code imprimé sous les barres.";
    if (!("BarcodeDetector" in window) || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      msg.textContent = `Ce navigateur ne lit pas les codes-barres avec la caméra. ${saisie}`;
      return;
    }
    try {
      const formats = await window.BarcodeDetector.getSupportedFormats();
      const voulus = ["ean_13", "ean_8", "upc_a", "upc_e"].filter((f) => formats.includes(f));
      if (!voulus.length) { msg.textContent = `La caméra ne lit pas ces codes ici. ${saisie}`; return; }
      const det = new window.BarcodeDetector({ formats: voulus });
      flux = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
      if (etat.ecran !== "scan") { arreteCamera(); return; }
      const v = $("#video");
      v.srcObject = flux;
      await v.play();
      $("#camera").hidden = false;
      msg.textContent = `Vise le code-barres, ou ${saisie.charAt(0).toLowerCase()}${saisie.slice(1)}`;
      const tour = async () => {
        if (!flux) return;
        try {
          const codes = await det.detect(v);
          if (codes.length) { const c = codes[0].rawValue; arreteCamera(); await action(() => chercheCode(c), "scan")(); return; }
        } catch { /* image pas prête */ }
        boucle = setTimeout(tour, 250);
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
      ouvrePortion(r.aliment, quantiteHabituelle(r.aliment.cle));
    } catch (e) {
      if (e.statut === 404) throw new Error(`Code ${code} inconnu du catalogue (ou clé de contrôle fausse).`);
      throw e;
    }
  }

  // ---------- 7 derniers jours
  ENTREES.semaine = async () => {
    const r = await api("GET", `/api/semaine?fin=${aujourdhui()}`);
    const jours = r.jours;
    const svg = $("#barres");
    svg.textContent = "";
    const NS = "http://www.w3.org/2000/svg";
    const cible = jours[jours.length - 1].cible_kcal;
    const max = Math.max(cible || 0, ...jours.map((j) => j.mange_kcal), 1) * 1.1;
    const largeur = 330 / jours.length;
    jours.forEach((j, i) => {
      const h = Math.max(3, (j.mange_kcal / max) * 140);
      const rect = document.createElementNS(NS, "rect");
      rect.setAttribute("x", String(i * largeur + 10));
      rect.setAttribute("y", String(148 - h));
      rect.setAttribute("width", String(largeur - 20));
      rect.setAttribute("height", String(h));
      rect.setAttribute("rx", "6");
      rect.setAttribute("class", j.lignes ? "b" : "b vide");
      svg.append(rect);
    });
    if (cible) {
      const y = 148 - (cible / max) * 140;
      const l = document.createElementNS(NS, "line");
      for (const [k, v] of Object.entries({ x1: 0, x2: 330, y1: y, y2: y, class: "cible" })) l.setAttribute(k, String(v));
      svg.append(l);
    }
    const notes = jours.filter((j) => j.lignes);
    const moy = notes.length ? notes.reduce((s, j) => s + j.mange_kcal, 0) / notes.length : null;
    $("#moyenne").textContent = "";
    $("#moyenne").append(moy == null ? "—" : ent(moy), el("small", { texte: " kcal" }));
    $("#moyenne-texte").textContent = notes.length
      ? `par jour en moyenne, sur ${notes.length} jour${notes.length > 1 ? "s" : ""} noté${notes.length > 1 ? "s" : ""}${cible ? ` (cible ${ent(cible)})` : ""}`
      : "Rien de noté cette semaine.";
    const z = $("#semaine-liste");
    z.textContent = "";
    for (const j of [...jours].reverse()) {
      z.append(el("button", { class: "ligne", "data-jour": j.date, onclick: () => { etat.date = j.date; montre("jour"); } },
        el("span", { texte: majuscule(dateFr(j.date, { weekday: "short", day: "numeric", month: "short" })) }),
        el("span", { class: "gris num", texte: j.lignes ? `${ent(j.mange_kcal)}${j.cible_kcal ? ` / ${ent(j.cible_kcal)}` : ""}` : "—" })));
    }
  };

  // ---------- moi
  ENTREES.moi = () => {
    $("#moi-objectif").textContent = etat.profil ? `${ent(etat.profil.cible_kcal)} kcal` : "—";
  };

  // ---------- infobulle « Comment Merlin calcule » (fermée par défaut)
  let ouvreur = null;
  const dlg = $("#infobulle");
  function ouvreInfo(ev) {
    ouvreur = ev.currentTarget;
    if (typeof dlg.showModal === "function") dlg.showModal(); else dlg.setAttribute("open", "");
    dlg.scrollTop = 0;
    $("#t-infobulle").focus({ preventScroll: true }); // lecture depuis le haut
  }
  function fermeInfo() {
    if (typeof dlg.close === "function") dlg.close(); else dlg.removeAttribute("open");
  }
  dlg.addEventListener("close", () => { if (ouvreur) ouvreur.focus(); });
  dlg.addEventListener("click", (e) => { if (e.target === dlg) fermeInfo(); }); // toucher le voile ferme
  $("#fermer-infobulle").addEventListener("click", fermeInfo);
  for (const b of $$("[data-info]")) b.addEventListener("click", ouvreInfo);

  // ---------- branchements
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-go],[data-retour],[data-onglet]");
    if (!b) return;
    if (b.hasAttribute("data-retour")) return retour();
    if (b.dataset.onglet) { if (b.dataset.onglet === "jour") etat.date = aujourdhui(); return montre(b.dataset.onglet); }
    if (b.dataset.go === "ajout") { etat.repasForce = null; videRecherche(); }
    montre(b.dataset.go);
  });
  for (const [cle, fn] of Object.entries(suivants)) $(`[data-suivant="${cle}"]`).addEventListener("click", action(fn, cle));
  for (const b of $$("[data-sexe]")) b.addEventListener("click", () => {
    etat.reglage.sexe = b.dataset.sexe;
    for (const x of $$("[data-sexe]")) x.setAttribute("aria-pressed", String(x === b));
  });
  for (const b of $$("[data-activite]")) b.addEventListener("click", () => { etat.reglage.activite = b.dataset.activite; montre("objectif"); });
  for (const b of $$("[data-objectif]")) b.addEventListener("click", action(async () => {
    etat.reglage.objectif = b.dataset.objectif;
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
  $("#recherche").addEventListener("input", () => { clearTimeout(minuteRecherche); minuteRecherche = setTimeout(action(cherche, "ajout"), 250); });
  $("#recherche").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); clearTimeout(minuteRecherche); action(cherche, "ajout")(); } });
  $("#quantite").addEventListener("input", () => {
    const v = lire($("#quantite"));
    if (Number.isFinite(v) && v > 0) { etat.quantite = v; $("#quantite-curseur").value = String(Math.min(600, v)); majPortion(); }
  });
  $("#quantite-curseur").addEventListener("input", () => {
    etat.quantite = $("#quantite-curseur").valueAsNumber;
    ecrit($("#quantite"), etat.quantite);
    majPortion();
  });
  for (const b of $$("[data-repas]")) b.addEventListener("click", () => {
    etat.repas = b.dataset.repas;
    for (const x of $$("[data-repas]")) x.setAttribute("aria-pressed", String(x === b));
  });
  $("#ajouter").addEventListener("click", action(ajoute, "portion"));
  $("#apres-ajout").addEventListener("click", () => montre("jour", { pousser: false }));
  $("#annuler-ajout").addEventListener("click", action(async () => {
    if (etat.derniere) {
      const r = await api("DELETE", `/api/journal/${etat.derniere.id}`);
      etat.derniere = null;
      etat.jour = r.jour;
      etat.animerDe = null;
    }
    montre("jour", { pousser: false });
  }));
  $("#ajouter-au-repas").addEventListener("click", () => { etat.repasForce = etat.repasOuvert; videRecherche(); montre("ajout"); });
  $("#vers-aujourdhui").addEventListener("click", action(async () => { etat.date = aujourdhui(); await ENTREES.jour(); }, "jour"));
  $("#form-code").addEventListener("submit", (e) => { e.preventDefault(); action(() => chercheCode($("#code").value), "scan")(); });
  $("#refaire").addEventListener("click", () => { if (etat.profil) Object.assign(etat.reglage, etat.profil.reglage); montre("poids"); });
  $("#reessayer").addEventListener("click", () => demarre());
  document.addEventListener("visibilitychange", () => {
    // retour sur l'appli un autre jour : « aujourd'hui » avance
    if (document.visibilityState === "visible" && etat.ecran === "jour" && etat.jour && etat.jour.date !== aujourdhui() && etat.pile.length === 0) {
      etat.date = aujourdhui();
      action(ENTREES.jour, "jour")();
    }
  });

  async function demarre() {
    try {
      const r = await api("GET", "/api/profil");
      etat.profil = r.profil;
      etat.pile = [];
      etat.ecran = null;
      if (r.profil) {
        Object.assign(etat.reglage, r.profil.reglage);
        etat.date = aujourdhui();
        montre("jour", { pousser: false });
      } else montre("ouverture", { pousser: false });
    } catch {
      montre("horsligne", { pousser: false });
    }
  }

  poussiere();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  demarre();
})();
