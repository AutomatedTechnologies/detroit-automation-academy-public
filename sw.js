/* Detroit Automation Academy offline shell (feature 067).
   Network-first for pages so the served register is never stale when
   online; cache fallback renders the register offline. Static assets
   (fonts, icons) are cache-first. Bump VERSION to retire old caches. */
'use strict';
var VERSION = 'daa-shell-v1';
var SHELL = [
  '/',
  '/assets/manifest.webmanifest',
  '/assets/favicon.svg',
  '/assets/icon-192.png',
  '/assets/icon-512.png',
  '/assets/fonts/ibm-plex-serif-400.woff2',
  '/assets/fonts/ibm-plex-serif-400-italic.woff2',
  '/assets/fonts/ibm-plex-serif-600.woff2',
  '/assets/fonts/ibm-plex-serif-700.woff2',
  '/assets/fonts/ibm-plex-mono-400.woff2',
  '/assets/fonts/ibm-plex-mono-600.woff2'
];
self.addEventListener('install', function (e) {
  e.waitUntil(caches.open(VERSION).then(function (c) {
    return c.addAll(SHELL);
  }).then(function () { return self.skipWaiting(); }));
});
self.addEventListener('activate', function (e) {
  e.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.filter(function (k) { return k !== VERSION; })
      .map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});
self.addEventListener('fetch', function (e) {
  var req = e.request;
  if (req.method !== 'GET') return;
  var url = new URL(req.url);
  if (url.origin !== self.location.origin) return; /* thumbnails: network */
  if (req.mode === 'navigate') {
    e.respondWith(fetch(req).then(function (res) {
      var copy = res.clone();
      caches.open(VERSION).then(function (c) { c.put('/', copy); });
      return res;
    }).catch(function () {
      return caches.match('/').then(function (hit) {
        return hit || caches.match(req);
      });
    }));
    return;
  }
  e.respondWith(caches.match(req).then(function (hit) {
    if (hit) return hit;
    return fetch(req).then(function (res) {
      if (res.ok) {
        var copy = res.clone();
        caches.open(VERSION).then(function (c) { c.put(req, copy); });
      }
      return res;
    });
  }));
});
