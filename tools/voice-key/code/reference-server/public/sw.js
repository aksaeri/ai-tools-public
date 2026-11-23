// Minimal service worker. Edge/Chrome on Android require a registered SW with
// a fetch handler before they offer "Install app" (and the standalone shortcut
// behaves better). We deliberately do NOT cache transcripts or audio — every
// /transcribe POST must go to the network.

self.addEventListener("install", (event) => {
  // Activate immediately so the home-screen launch doesn't sit on an old SW.
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("fetch", (event) => {
  // Pass everything through to the network. Standalone display + install
  // prompt only require a SW *exists* and has a fetch handler — caching is
  // not necessary.
});
