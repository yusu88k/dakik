// Dakik service worker: the app shell works offline (metro tunnels, Marmaray);
// live data is always fetched fresh and never served stale as if it were live.

const SHELL = "dakik-shell-v20";
const SHELL_FILES = [
  "/", "/app.css", "/app.js", "/map.js", "/icon.svg", "/icon-192.png", "/icon-512.png", "/manifest.webmanifest",
  "/style-light.json", "/style-dark.json",
  "/fonts/onest-latin.woff2", "/fonts/onest-latin-ext.woff2",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(SHELL).then((cache) => cache.addAll(SHELL_FILES)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== SHELL).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== location.origin) return;
  if (url.pathname.startsWith("/api/")) return; // Live data: network only.

  if (url.pathname.startsWith("/vendor/") || url.pathname.startsWith("/fonts/")) {
    event.respondWith(caches.open(SHELL).then(async (cache) => {
      const hit = await cache.match(event.request);
      if (hit) return hit;
      const response = await fetch(event.request);
      if (response.ok) cache.put(event.request, response.clone());
      return response;
    }));
    return;
  }

  // App shell: network first so updates arrive, cache when offline.
  event.respondWith(
    fetch(event.request)
      .then((response) => {
        if (response.ok && SHELL_FILES.includes(url.pathname)) {
          const copy = response.clone();
          caches.open(SHELL).then((cache) => cache.put(event.request, copy));
        }
        return response;
      })
      .catch(async () => (await caches.match(event.request)) || caches.match("/")),
  );
});
