// Оболочка приложения обновляется часто, поэтому сначала спрашиваем сеть,
// а кэш держим только как запасной вариант на случай отсутствия связи.
// Данные (/api/) не кэшируются никогда: устаревший остаток калорий хуже ошибки.
const CACHE = 'calories-shell-v11';
const SHELL = ['./', './static/app.js', './static/training.js', './static/menu-model.js', './static/menu.js', './static/menu-plan.json', './static/styles.css', './static/icon.svg', './manifest.json'];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.addAll(SHELL))
      .catch(() => undefined)
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  if (url.pathname.includes('/api/')) return;
  if (event.request.method !== 'GET') return;
  if (url.origin !== self.location.origin) return;

  event.respondWith(
    // cache: 'no-cache' — сверяться с сервером, а не брать HTTP-кэш WebView
    fetch(event.request, { cache: 'no-cache' })
      .then((response) => {
        const copy = response.clone();
        caches.open(CACHE).then((cache) => cache.put(event.request, copy)).catch(() => undefined);
        return response;
      })
      .catch(() => caches.match(event.request).then((cached) => cached || caches.match('./')))
  );
});
