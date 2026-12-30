const CACHE_NAME = "pamasmma-shell-v2";
const STATIC_CACHE = "pamasmma-static-v1";
const OFFLINE_URL = "/offline";

async function cacheOfflineRoute(cache, route) {
  const response = await fetch(route, { cache: "reload" });
  if (!response.ok) throw new Error(`Could not precache ${route}.`);
  await cache.put(route, response.clone());

  // Only cache public application shells and their content-hashed assets.
  // Never cache authenticated HTML, API responses, or private user data.
  const html = await response.text();
  const assets = [...html.matchAll(/(?:src|href)="([^"]*\\/_next\\/static\\/[^"]+)"/g)]
    .map((match) => new URL(match[1], self.location.origin).href)
    .filter((url) => new URL(url).origin === self.location.origin);
  await Promise.all(assets.map(async (url) => {
    try {
      const asset = await fetch(url, { cache: "reload" });
      if (asset.ok) await caches.open(STATIC_CACHE).then((store) => store.put(url, asset));
    } catch {
      // An optional chunk must not prevent installation.
    }
  }));
}

async function cacheOfflineShell(cache) {
  await cacheOfflineRoute(cache, OFFLINE_URL);
  await cacheOfflineRoute(cache, "/offline-workspace");
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then(cacheOfflineShell)
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys
        .filter((key) => key.startsWith("pamasmma-shell-") && key !== CACHE_NAME)
        .map((key) => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin) return;

  // Never cache API, authentication, or server-rendered private workspace data.
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/auth")) return;

  // Cache versioned Next.js assets and public brand assets as they are used.
  const isStaticAsset = url.pathname.startsWith("/_next/static/") ||
    url.pathname.startsWith("/brand/") ||
    url.pathname === "/manifest.webmanifest";
  if (isStaticAsset) {
    event.respondWith((async () => {
      const cache = await caches.open(STATIC_CACHE);
      const cached = await cache.match(request);
      if (cached) return cached;
      const response = await fetch(request);
      if (response.ok) await cache.put(request, response.clone());
      return response;
    })());
    return;
  }

  if (request.mode !== "navigate") return;
  event.respondWith(
    fetch(request).catch(async () => {
      const cache = await caches.open(CACHE_NAME);
      if (url.pathname === "/offline-workspace") {
        return (await cache.match("/offline-workspace")) || (await cache.match(OFFLINE_URL)) || Response.error();
      }
      return (await cache.match(OFFLINE_URL)) || Response.error();
    })
  );
});
