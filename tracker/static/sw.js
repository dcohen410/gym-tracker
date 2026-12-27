// Opens the workout under way when there's no signal. app.js keeps the copy; served at /sw.js with VERSION added.
const APP = "app-" + VERSION;
const FILES = ["/static/offline.html", "/static/app.css", "/static/app.js"];
const SLOW = 5000;   // with a bar of signal, don't wait for ever when there's a copy to show

self.addEventListener("install", (e) => e.waitUntil(caches.open(APP)
  .then((cache) => cache.addAll(FILES.map((file) => `${file}?v=${VERSION}`))).then(() => self.skipWaiting())));

self.addEventListener("activate", (e) => e.waitUntil(caches.keys()
  .then((names) => Promise.all(names.filter((n) => n.startsWith("app-") && n !== APP).map((n) => caches.delete(n))))
  .then(() => self.clients.claim())));

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (url.origin !== location.origin) return;
  if (e.request.mode === "navigate") e.respondWith(page(e.request, url.pathname));
  else if (FILES.includes(url.pathname)) e.respondWith(fetch(e.request).catch(() => file(url.pathname)));
});

// "Rest done", from alerts.py. Newer iPhones show it without asking this.
self.addEventListener("push", (e) => {
  const { title, navigate, ...options } = e.data.json().notification;
  e.waitUntil(self.registration.showNotification(title, { ...options, icon: "/static/icon-192.png", data: navigate }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  e.waitUntil(self.clients.matchAll({ type: "window" }).then((open) => {
    const there = open.find((page) => page.url.split(/[?#]/)[0] === e.notification.data);
    return there ? there.focus() : self.clients.openWindow(e.notification.data);
  }));
});

const file = (path) => caches.match(path, { cacheName: APP, ignoreSearch: true });

async function page(request, path) {
  const answer = fetch(request).catch(() => null);
  const copy = request.method === "GET" && await caches.match(path, { cacheName: "workout" });
  const response = await (copy ? Promise.race([answer, new Promise((done) => setTimeout(done, SLOW))]) : answer);
  if (response && !(copy && response.status >= 500)) return response;
  if (!copy) return file("/static/offline.html");
  const html = (await copy.text()).replace("<body ", "<body data-offline ");
  return new Response(html, { headers: {
    "Content-Type": "text/html; charset=utf-8", "Content-Security-Policy": copy.headers.get("Content-Security-Policy") } });
}
