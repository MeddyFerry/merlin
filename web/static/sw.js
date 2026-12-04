/* Service worker de Merlin : garde la coquille de l'appli pour l'écran hors ligne.
   Les données (/api/) ne sont jamais mises en cache : toujours le réseau. */
"use strict";
// v12 : correctifs de la relecture du lot web v7 (t_8494e6fb : double toucher, « Revenir à … » qui se défait) ;
// v11 : lot web v7 (dépense réelle : bonus d'activité du jour, proposition du lundi, interrupteur) ;
// v10 : lot web v6 (gestes sur les aliments, anneau en trois niveaux, photo d'un plat, rattrapage d'un excès) ;
// v9 : correctifs de la relecture du lot web v5 (t_465fa83e : balayage, jeton, tête du jour, macros, pannes) ;
// v8 : lot web v5 (naviguer dans le temps, planifier la semaine, calendrier, vue Semaine refaite) ;
// v7 : report de retour-v3 (borne de l'historique) dans le lot web v4, n1 à n3 de la relecture t_1a4091cb ;
// au-dessus des deux branches réunies : v6 (lot-web-v4, correctifs de la relecture v4) et v5 (main, borne de
// l'historique ; lot-web-v4 avait aussi pris v5 pour son premier état) ; v4 : retour partout, Merlin a faim (27/11)
const VERSION = "merlin-coquille-v12";
const COQUILLE = [
  "/",
  "/app.css",
  "/app.js",
  "/manifest.webmanifest",
  "/logo.svg",
  "/fonts/Kosko-Bold.woff2",
  "/icones/apple-touch-icon.png",
  "/icones/icone-192.png",
  "/icones/icone-512.png",
  "/papier.png",
  "/traits/souligne.svg",
  "/traits/cercle.svg",
  "/traits/fleche.svg",
  "/traits/coche.svg",
  "/traits/etoile.svg",
  "/illustrations/merlin_faim.svg",
  "/lecteur-code.js",
  "/vendor/zxing/zxing.min.js",
];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(COQUILLE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((cles) => Promise.all(cles.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin || url.pathname.startsWith("/api/")) return;
  // Réseau d'abord (mise à jour immédiate), copie de secours si hors ligne.
  e.respondWith(
    fetch(req)
      .then((r) => {
        if (r.ok && COQUILLE.includes(url.pathname)) {
          const copie = r.clone();
          caches.open(VERSION).then((c) => c.put(url.pathname, copie));
        }
        return r;
      })
      .catch(() =>
        caches.match(url.pathname).then((r) => r || (req.mode === "navigate" ? caches.match("/") : Response.error())),
      ),
  );
});
