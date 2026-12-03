/*
 * Service worker de la V2 : rend l'app utilisable sans réseau.
 *  - Coquille (page, manifest, icônes) : servie depuis le téléphone, rafraîchie en arrière-plan.
 *  - Liste d'arrêts (stops.json) : servie depuis le téléphone, puis on vérifie en arrière-plan
 *    s'il existe une nouvelle liste ; si oui, elle est enregistrée et la page est prévenue.
 * Changer VERSION à chaque modification de la page pour forcer la mise à jour de la coquille.
 */
const VERSION = "2.0.0";
const SHELL_CACHE = `arrets-v2-shell-${VERSION}`;
const DATA_CACHE = "arrets-v2-data";  // garde la liste d'une version à l'autre
const DATA_KEY = "stops.json";
const SHELL_FILES = [
  "./",
  "./manifest.webmanifest",
  "./icons/icon-192.png",
  "./icons/icon-512.png",
  "./icons/apple-touch-icon.png",
  "./logo-urbaneo.png",  // facultatif : ignoré s'il n'existe pas
];

self.addEventListener("install", event => {
  event.waitUntil((async () => {
    const shell = await caches.open(SHELL_CACHE);
    await Promise.all(SHELL_FILES.map(url =>
      fetch(url, { cache: "reload" })
        .then(r => (r.ok ? shell.put(url, r) : null))
        .catch(() => null)));
    const data = await caches.open(DATA_CACHE);
    if (!(await data.match(DATA_KEY))) {
      const r = await fetch(DATA_KEY, { cache: "no-cache" }).catch(() => null);
      if (r && r.ok) await data.put(DATA_KEY, r);
    }
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    const names = await caches.keys();
    await Promise.all(names
      .filter(n => n.startsWith("arrets-v2-shell-") && n !== SHELL_CACHE)
      .map(n => caches.delete(n)));
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", event => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;           // Google Maps, Waze, journal…
  if (!url.pathname.startsWith(new URL("./", self.location).pathname)) return;  // hors V2 (ex. V1)
  if (url.pathname.endsWith("/stops.json")) event.respondWith(serveData(event));
  else event.respondWith(serveShell(event));
});

// Empreinte d'une réponse pour savoir si la liste a changé
const tag = r => [r.headers.get("ETag"), r.headers.get("Last-Modified"), r.headers.get("Content-Length")].join("|");

async function serveData(event) {
  const cache = await caches.open(DATA_CACHE);
  const cached = await cache.match(DATA_KEY);
  const update = fetch(DATA_KEY, { cache: "no-cache" }).then(async r => {
    if (!r.ok) return null;
    const changed = cached && tag(r) !== tag(cached);
    await cache.put(DATA_KEY, r.clone());
    if (changed) {
      const clients = await self.clients.matchAll({ includeUncontrolled: true });
      clients.forEach(c => c.postMessage({ type: "stops-updated" }));
    }
    return r;
  });
  if (cached) {
    event.waitUntil(update.catch(() => null));
    return cached;
  }
  const r = await update.catch(() => null);
  return r || new Response("hors ligne", { status: 503 });
}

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
