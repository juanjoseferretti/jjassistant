// Service worker: guarda la app en el teléfono para que abra sin señal.
const CACHE = 'flota-v1';
const APP = ['/flota/', '/flota/manifest.webmanifest', '/flota/icon.svg'];
self.addEventListener('install', e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(APP))); self.skipWaiting(); });
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))));
  self.clients.claim();
});
self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.pathname.startsWith('/flota/api/')) return; // la API va siempre a la red
  // Red primero (para recibir actualizaciones), caché si no hay señal
  e.respondWith(fetch(e.request).then(r => {
    if (r.ok && APP.includes(url.pathname)) { const cp = r.clone(); caches.open(CACHE).then(c => c.put(e.request, cp)); }
    return r;
  }).catch(() => caches.match(e.request)));
});
