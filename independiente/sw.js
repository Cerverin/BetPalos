// Primero la red; sin conexión, lo último que se vio.
const C = 'betpalos-1';
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
  if (e.request.method !== 'GET') return;
  e.respondWith((async () => {
    const c = await caches.open(C);
    try {
      const r = await fetch(e.request);
      if (r.ok) c.put(e.request, r.clone());
      // Si la página ya no existe (cambio de dirección), sigue saliendo la última guardada
      return r.status === 404 && await c.match(e.request, { ignoreSearch: true }) || r;
    } catch (err) {
      const r = await c.match(e.request, { ignoreSearch: true });
      if (r) return r;
      throw err;
    }
  })());
});
