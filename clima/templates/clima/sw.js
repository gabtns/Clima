{% load static %}/* Trabaja en segundo plano: recibe las alertas aunque la app esté cerrada. */
const CACHE = 'clima-1';
const SIN_CONEXION = "{% url 'sin_conexion' %}";
const ICONO = "{% static 'clima/iconos/icono-192.png' %}";
const INSIGNIA = "{% static 'clima/iconos/insignia-96.png' %}";
const CSS = "{% static 'clima/css/app.css' %}";

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll([SIN_CONEXION, CSS])).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.registration.navigationPreload && self.registration.navigationPreload.enable()).then(() => self.clients.claim()));
});
// Solo se guarda la página "sin conexión": un pronóstico o una alerta vieja confundiría.
self.addEventListener('fetch', (e) => {
  if (e.request.mode === 'navigate') e.respondWith(Promise.resolve(e.preloadResponse).then((r) => r || fetch(e.request)).catch(() => caches.match(SIN_CONEXION)));
  else if (e.request.url.endsWith(CSS)) e.respondWith(fetch(e.request).catch(() => caches.match(CSS)));
});

self.addEventListener('push', (e) => {
  let d = {};
  try { d = e.data.json(); } catch (_) { /* mensaje sin datos: se avisa igual */ }
  e.waitUntil(self.registration.showNotification(d.titulo || 'Alerta meteorológica', {
    body: d.cuerpo || 'Hay un aviso nuevo para tu zona. Tocá para verlo.',
    icon: ICONO, badge: INSIGNIA, lang: 'es-AR',
    tag: d.etiqueta || 'alerta', renotify: true,
    requireInteraction: !!d.insistir,
    vibrate: d.insistir ? [400, 150, 400, 150, 400] : [200, 100, 200],
    data: { url: d.url || '/alertas/' }
  }));
});

self.addEventListener('notificationclick', (e) => {
  e.notification.close();
  const url = new URL(e.notification.data.url, self.location.origin).href;
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(async (ventanas) => {
    for (const v of ventanas) {
      try { await v.navigate(url); return v.focus(); } catch (_) { /* esa ventana no se puede usar */ }
    }
    return self.clients.openWindow(url);
  }));
});

// El navegador puede cambiar la dirección del dispositivo: se la informamos al servidor.
self.addEventListener('pushsubscriptionchange', (e) => {
  e.waitUntil((async () => {
    const anterior = e.oldSubscription;
    if (!anterior) return;
    const nueva = e.newSubscription || await self.registration.pushManager.subscribe(anterior.options);
    await fetch("{% url 'renovar' %}", { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ anterior: anterior.endpoint, dispositivo: nueva.toJSON() }) });
  })());
});
