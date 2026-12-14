
const PREFIX = 'aether-bastion:' + self.registration.scope;
const CACHE = PREFIX + 'acc8381a607877da';
const INDEX = new URL('index.html', self.registration.scope).href;
const OFFLINE = ["assets/aegis-C0fmqtfG.webp","assets/arc-CJzLGeiN.webp","assets/boss-wn8_FDS-.webp","assets/bruiser-D1ZxnUXR.webp","assets/frost-BuaSUcF3.webp","assets/index-BH8e_wSC.js","assets/index-ChJx4S89.css","assets/mender-iQBJtk27.webp","assets/phaser-CPWyHGUp.webp","assets/prism-C0fw6wd-.webp","assets/rail-BCQ9LGoU.webp","assets/runner-BJKEkXJy.webp","assets/stage-bastion-BYIXB6u6.webp","assets/stage-canyon-T2ut5DKX.webp","assets/stage-multiring-DgwTqcSc.webp","assets/sunburst-DOqVCOOD.webp","assets/three-BJ7vAlcr.js","assets/vulcan-C0dOmJez.webp","assets/warden-C-W6miOk.webp","assets/wraith-BwEjnvJz.webp","favicon.svg","fonts/OFL-Barlow.txt","fonts/barlow-condensed-800.woff2","icons/aether-192.png","icons/aether-512.png","icons/aether-app.svg","icons/aether-maskable-512.png","icons/apple-touch-180.png","icons/favicon-32.png","icons/favicon-64.png","index.html","manifest.webmanifest","og-aether.png"].map(path => new URL(path, self.registration.scope).href);
self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(OFFLINE)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys
    .filter(key => key.startsWith(PREFIX) && /^[a-f0-9]{16}$/.test(key.slice(PREFIX.length)) && key !== CACHE)
    .map(key => caches.delete(key)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET' || !request.url.startsWith(self.registration.scope)) return;
  if (request.mode === 'navigate') {
    event.respondWith(fetch(request).catch(async () => {
      const cache = await caches.open(CACHE);
      return (await cache.match(INDEX)) || Response.error();
    }));
    return;
  }
  if (!OFFLINE.includes(request.url)) return;
  event.respondWith(caches.open(CACHE).then(async cache => (await cache.match(request)) || fetch(request)));
});
