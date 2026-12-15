// Offline practice: shell files are network-first (never pinned to old code),
// pattern datasets are cache-first (once used, they stay available offline).
// The cache name carries the app version, so a version bump retires the old cache.
const CACHE = 'apex-v1.46';
const SHELL = [
  './metronome.html',
  './index.html',
  './metronome.js',
  './styles.css',
  './voice/voice_manifest.json',
  './voice/neerja.mp3',
  './voice/prabhat.mp3',
  './voice/aria.mp3',
  './voice/guy.mp3',
  './voice/neerja_fast.mp3',
  './voice/prabhat_fast.mp3',
  './voice/aria_fast.mp3',
  './voice/guy_fast.mp3'
];
const DATASET = /(_adv_batches|completed_tempos)\.json$/;

// ?v=1.46 is a cache-busting tag on the same file: key by pathname so both share one entry.
const keyOf = (url) => new Request(new URL(url).pathname);

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((names) => Promise.all(names.filter((n) => n !== CACHE).map((n) => caches.delete(n))))
      .then(() => self.clients.claim())
  );
});

async function refresh(request, key) {
  const response = await fetch(request);
  if (response.ok) await (await caches.open(CACHE)).put(key, response.clone());
  return response;
}

self.addEventListener('fetch', (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin) return;
  const key = keyOf(request.url);

  if (DATASET.test(url.pathname)) {
    event.respondWith(caches.match(key).then((hit) => {
      if (!hit) return refresh(request, key);
      event.waitUntil(refresh(request, key).catch(() => {}));
      return hit;
    }));
    return;
  }

  if (SHELL.some((file) => url.pathname === new URL(file, self.location).pathname)) {
    event.respondWith(refresh(request, key).catch(async () => {
      const hit = await caches.match(key);
      if (hit) return hit;
      if (request.mode === 'navigate') return caches.match('./metronome.html');
      throw new Error('offline and not cached');
    }));
  }
});
