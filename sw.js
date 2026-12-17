// Service worker for PWA installability and instant launch.
// - App page (navigations): served from the cache at once and refreshed in the background, so
//   launching the installed app never waits for the network (a new page version shows on the
//   next launch).
// - Everything else: network-first as before. Same-origin requests carry a ?t=<now>
//   cache-buster; they are cached without it (one entry per file), which lets the page draw the
//   last downloaded data instantly and keeps the cache from growing on every launch.
const CACHE = 'portfolio-dashboard-v7';

self.addEventListener('install', (e) => {
  self.skipWaiting();
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

function cacheKey(request) {
  const url = new URL(request.url);
  if (url.origin !== self.location.origin || !url.searchParams.has('t')) return request;
  url.searchParams.delete('t');
  return url.href;
}

self.addEventListener('fetch', (e) => {
  if (e.request.method !== 'GET') return;
  if (e.request.mode === 'navigate') {
    e.respondWith((async () => {
      const c = await caches.open(CACHE);
      const cached = await c.match(e.request, { ignoreSearch: true });
      const network = fetch(e.request);
      e.waitUntil(network.then((resp) => (resp.ok ? c.put(e.request, resp.clone()) : undefined)).catch(() => {}));
      return cached || network;
    })());
    return;
  }
  const key = cacheKey(e.request);
  e.respondWith(
    fetch(e.request)
      .then((resp) => {
        const copy = resp.clone();
        caches.open(CACHE).then((c) => c.put(key, copy)).catch(() => {});
        return resp;
      })
      .catch(() => caches.match(key))
  );
});
