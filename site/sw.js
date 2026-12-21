/* Opens the page without a connection.  The newest copy is used whenever it arrives in time.
   Files are asked for with no-cache, so a new version shows at once instead of after the browser's own ten-minute copy runs out;
   the page itself goes as the browser sent it, so a redirect there still works. */
const NAME = 'analyzer-1797866067';
const SHELL = ['./', 'index.html', 'app.css', 'app.js', 'sans.woff2', 'serif.woff2', 'manifest.webmanifest', 'icon-192.png', 'market/chart.js', 'market/live.js', 'market/lightweight-charts.js', 'market/market.css', 'data/core.json', 'data/text-es.json', 'data/text-en.json', 'data/charts.json', 'data/markets.json'];
self.addEventListener('install', e => { self.skipWaiting(); e.waitUntil(caches.open(NAME).then(c => Promise.allSettled(SHELL.map(u => c.add(new Request(u, { cache: 'no-cache' })))))); });
self.addEventListener('activate', e => e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== NAME).map(k => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin) return;
  e.respondWith((async () => {
    const cache = await caches.open(NAME), old = await cache.match(e.request, { ignoreSearch: true });
    const ask = e.request.mode === 'navigate' ? e.request : new Request(e.request.url, { cache: 'no-cache', credentials: 'same-origin' });
    const fresh = fetch(ask).then(r => { if (r.ok) cache.put(e.request, r.clone()); return r; });
    if (!old) return fresh;
    const late = new Promise(done => setTimeout(() => done(old), 4000));
    return Promise.race([fresh.catch(() => old), late]);
  })());
});
