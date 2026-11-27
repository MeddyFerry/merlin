/* Service worker de Merlin : garde la coquille de l'appli pour l'écran hors ligne.
   Les données (/api/) ne sont jamais mises en cache : toujours le réseau. */
"use strict";
const VERSION = "merlin-coquille-v5"; // v5 : borne de l'historique (relecture t_b8039a3d) ; v4 : retour partout, Merlin a faim (27/11)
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
