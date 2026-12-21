/*
 * Service worker de la V3 : garde l'APPLICATION (page, manifeste, icônes) dans le téléphone
 * pour qu'elle s'ouvre sans réseau. La LISTE d'arrêts est gérée par la page elle-même
 * (téléchargement avec barre de progression, rangée dans le cache « arrets-v3-data »).
 * Changer VERSION à chaque modification de la page pour forcer la mise à jour.
 */
const VERSION = "3.11.0";
const SHELL_CACHE = `arrets-v3-shell-${VERSION}`;
const SHELL_FILES = [
  "./",
  "./manifest.webmanifest",
  "./icons/icon-192.png",
  "./icons/icon-512.png",
  "./icons/apple-touch-icon.png",
  "./vendor/leaflet/leaflet.js",
  "./vendor/leaflet/leaflet.css",
  "./logo-urbaneo.png",  // facultatif : ignoré s'il n'existe pas
];

self.addEventListener("install", event => {
  event.waitUntil((async () => {
    const shell = await caches.open(SHELL_CACHE);
    await Promise.all(SHELL_FILES.map(url =>
      fetch(url, { cache: "reload" })
        .then(r => (r.ok ? shell.put(url, r) : null))
        .catch(() => null)));
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    const names = await caches.keys();
    await Promise.all(names
      .filter(n => n.startsWith("arrets-v3-shell-") && n !== SHELL_CACHE)
      .map(n => caches.delete(n)));
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", event => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;                                   // Maps, Waze, journal…
  if (!url.pathname.startsWith(new URL("./", self.location).pathname)) return;        // hors V3 (V1, V2)
  if (/\/(stops\.json|stops-meta\.json)$/.test(url.pathname)) return;               // la page gère la liste
  event.respondWith(serveShell(event));
});

async function serveShell(event) {
  const cache = await caches.open(SHELL_CACHE);
  const req = event.request;
  const cached = (await cache.match(req, { ignoreSearch: true })) ||
                 (req.mode === "navigate" ? await cache.match("./") : undefined);
  const network = fetch(req).then(r => {
    if (r.ok) cache.put(req.mode === "navigate" ? "./" : req, r.clone());
    return r;
  });
  if (cached) {
    event.waitUntil(network.catch(() => null));
    return cached;
  }
  return network.catch(() => new Response("hors ligne", { status: 503 }));
}
