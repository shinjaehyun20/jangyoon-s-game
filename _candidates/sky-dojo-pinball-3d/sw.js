const PREFIX = 'sky-dojo-pinball-3d:' + self.registration.scope;
const CACHE = PREFIX + 'd7283545a8076531';
const INDEX = new URL('./index.html', self.registration.scope).href;
const OFFLINE_ASSETS = ['./', './index.html', './thumb.svg', './THREE-LICENSE.txt']
  .map((p) => new URL(p, self.registration.scope).href);

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.addAll(OFFLINE_ASSETS))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys
          .filter((key) => key.startsWith(PREFIX) && key !== CACHE)
          .map((key) => caches.delete(key))
      ))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  if (req.mode === 'navigate') {
    event.respondWith(
      caches.open(CACHE).then(async (cache) => {
        const hit = (await cache.match(req, { ignoreSearch: true })) || (await cache.match(INDEX));
        if (hit) return hit;
        try {
          return await fetch(req);
        } catch {
          return (await cache.match(INDEX)) || Response.error();
        }
      })
    );
    return;
  }

  event.respondWith(
    caches.open(CACHE).then(async (cache) => {
      const hit = await cache.match(req, { ignoreSearch: true });
      if (hit) return hit;
      return fetch(req);
    })
  );
});
