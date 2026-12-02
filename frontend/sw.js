// Minimal network-first Service Worker for installable PWA support
self.addEventListener("install", (event) => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("fetch", (event) => {
  // Pass through to network so paper data and UI updates are always fresh
  event.respondWith(fetch(event.request));
});
