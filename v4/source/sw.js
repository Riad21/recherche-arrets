/*
 * Service worker de la V4, style {{NOM}} : garde l'APPLICATION (page, manifeste, icônes, polices, cartes) dans le téléphone
 * pour qu'elle s'ouvre sans réseau. La LISTE d'arrêts est gérée par la page elle-même, dans le cache « arrets-v4-data »
 * commun à tous les styles. VERSION est calculée par v4/construire.py : elle change dès que la page change.
 */
const VERSION = "{{VERSION}}";
const PREFIX = "arrets-v4-{{STYLE}}-shell-", SHELL_CACHE = PREFIX + VERSION;
const SHELL_FILES = {{FICHIERS}};      // logo-urbaneo.png : facultatif, ignoré s'il n'existe pas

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
      .filter(n => n.startsWith(PREFIX) && n !== SHELL_CACHE)
      .map(n => caches.delete(n)));
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", event => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;                                   // Maps, Waze, fonds de carte…
  if (!url.pathname.startsWith(new URL("./", self.location).pathname)) return;        // hors de ce style : liste d'arrêts, V1, V2, V3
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
