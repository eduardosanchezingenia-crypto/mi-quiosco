// Solo en la versión publicada. Siempre pide lo último a la red y guarda una copia,
// para que la app abra (con lo de la última vez) aunque no haya conexión.
const CACHE = "quiosco-v2";
const BASICOS = ["./", "index.html", "estilo.css", "modo.js", "app.js", "datos.json", "icono.png", "icono-192.png"];

self.addEventListener("install", (ev) => {
  self.skipWaiting();
  ev.waitUntil(caches.open(CACHE).then((c) => c.addAll(BASICOS)).catch(() => {}));
});

self.addEventListener("activate", (ev) => {
  ev.waitUntil(caches.keys()
    .then((claves) => Promise.all(claves.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (ev) => {
  const peticion = ev.request;
  // Audios, imágenes y enlaces de otras webs pasan sin tocar.
  if (peticion.method !== "GET" || new URL(peticion.url).origin !== self.location.origin) return;
  ev.respondWith(
    // «no-cache»: pregunta siempre si hay versión nueva (si no la hay, la respuesta es mínima).
    fetch(peticion, { cache: "no-cache" })
      .then((resp) => {
        if (resp.ok) { const copia = resp.clone(); caches.open(CACHE).then((c) => c.put(peticion, copia)); }
        return resp;
      })
      .catch(() => caches.match(peticion, { ignoreSearch: true })));
});
