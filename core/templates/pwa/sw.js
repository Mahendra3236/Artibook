/* Artibook service worker — version {{ version }}
 *
 * - App design files (/static/: CSS, JavaScript, icons) are kept on the device so the app opens fast.
 * - Pages always come from the internet. If there's no connection, a friendly offline page is shown.
 * - Nothing private (feeds, messages, profiles, uploads) is ever stored on the device.
 */
const CACHE = "artibook-{{ version }}";
const OFFLINE_URL = "{{ offline_url }}";
const PRECACHE = [OFFLINE_URL{% for u in precache %}, "{{ u }}"{% endfor %}];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll(PRECACHE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k.startsWith("artibook-") && k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;                         // posting, sending, uploading: always online
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;          // GitHub, STUN servers, etc.

  // design files: from the device first, refreshed in the background
  if (url.pathname.startsWith("/static/")) {
    event.respondWith(
      caches.open(CACHE).then(async (cache) => {
        const hit = await cache.match(req);
        const fresh = fetch(req).then((res) => { if (res.ok) cache.put(req, res.clone()); return res; }).catch(() => hit);
        return hit || fresh;
      })
    );
    return;
  }

  // opening a page: try the internet, show the offline page if there's no connection
  if (req.mode === "navigate") {
    event.respondWith(fetch(req).catch(() => caches.match(OFFLINE_URL)));
  }
  // everything else (chat polling, live video, uploads, API calls) goes straight to the network
});
