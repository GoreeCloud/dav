// SPDX-License-Identifier: GPL-3.0-or-later
// Keeps one thing: the page that says that the server cannot be reached, with its look and pictures.
// Sign-in pages, answers and private data are never kept.
const CACHE = "dav-admin-{{version}}";
const FILES = "files/{{version}}/";
const KEEP = ["offline", ...["app.css", "look.js", "inter-latin.woff2", "icons/app-icon.svg"].map(name => FILES + name)];

self.addEventListener("install", event => {
  // All of it or nothing: when one file is missing, the version before stays.
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(KEEP.map(url => new Request(url, {cache: "reload"})))).then(() => self.skipWaiting()));
});
self.addEventListener("activate", event => {
  event.waitUntil(caches.keys().then(names => Promise.all(names.filter(name => name.startsWith("dav-admin-") && name !== CACHE).map(name => caches.delete(name)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", event => {
  const {request} = event;
  if (request.method !== "GET") return;
  if (request.mode === "navigate")
    event.respondWith(fetch(request).catch(() => caches.match("offline").then(page => page ?? Response.error())));
  else if (KEEP.some(url => new URL(url, self.registration.scope).href === request.url))
    event.respondWith(caches.match(request.url).then(kept => kept ?? fetch(request)));
});
