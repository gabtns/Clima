'use strict';
const $ = (id) => document.getElementById(id);
const meta = (n) => document.querySelector(`meta[name="${n}"]`).content;

/* ---------- Fecha y hora de la Argentina ---------- */
if ($('hora-actual')) {
  const formato = new Intl.DateTimeFormat('es-AR', { timeZone: 'America/Argentina/Buenos_Aires', weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
  const numeros = new Intl.DateTimeFormat('es-AR', { timeZone: 'America/Argentina/Buenos_Aires', day: '2-digit', month: '2-digit', year: 'numeric' });
  const poner = (id, t) => { if ($(id).textContent !== t) $(id).textContent = t; };
  const reloj = () => {
    const ahora = new Date(), p = {};
    formato.formatToParts(ahora).forEach((x) => { p[x.type] = x.value; });
    poner('fecha-larga', `${p.weekday} ${p.day} de ${p.month} de ${p.year}`);
    poner('fecha-corta', numeros.format(ahora));
    poner('hora-actual', `${p.hour}:${p.minute}`);
  };
  reloj(); setInterval(reloj, 1000);
}

/* ---------- Señal de carga al cambiar de página ---------- */
const cargando = (si) => document.documentElement.classList.toggle('cargando', si);
document.addEventListener('click', (e) => {
  const a = e.target.closest('a[href]');
  if (!a || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || a.target || a.origin !== location.origin) return;
  cargando(true); setTimeout(cargando, 15000, false);
});
addEventListener('pageshow', () => cargando(false));

/* ---------- Aviso de alertas demoradas ---------- */
const demora = document.querySelector('.demora');
if (demora) {
  document.addEventListener('click', (e) => { if (!demora.contains(e.target)) demora.open = false; });
  document.addEventListener('keyup', (e) => { if (e.key === 'Escape') demora.open = false; });
}

/* ---------- Imagen satelital ---------- */
document.querySelectorAll('[data-satelite]').forEach((caja) => {
  const zona = caja.closest('.panel-satelite') || caja;
  const img = caja.querySelector('[data-imagen]');
  const texto = zona.querySelector('[data-tomada]');
  const error = zona.querySelector('.satelite-error');
  const mostrarHora = async () => {
    if (error) error.hidden = true;
    img.hidden = false;
    if (!texto) return;
    try {
      const r = await fetch(img.src);
      const f = new Date(r.headers.get('X-Tomada'));
      if (!isNaN(f)) texto.textContent = 'GOES-19, ' + f.toLocaleString('es-AR', { day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }) + '. Fuente: NOAA';
    } catch (_) { /* la imagen ya se ve; falta solo la hora */ }
  };
  const fallo = () => { if (error) { error.hidden = false; img.hidden = true; } if (texto) texto.textContent = 'Fuente: NOAA'; };
  img.addEventListener('load', mostrarHora);
  img.addEventListener('error', fallo);
  if (img.complete && (img.naturalWidth || img.loading !== 'lazy')) (img.naturalWidth ? mostrarHora : fallo)();
  zona.querySelectorAll('[data-capa]').forEach((b) => b.addEventListener('click', () => {
    zona.querySelectorAll('[data-capa]').forEach((o) => o.setAttribute('aria-pressed', o === b));
    zona.querySelectorAll('[data-solo]').forEach((o) => { o.hidden = o.dataset.solo !== b.dataset.capa; });
    if (img.dataset[b.dataset.capa]) img.src = img.dataset[b.dataset.capa];  // "nubes" la maneja nubes.js
  }));
});

/* ---------- Lista de alertas ---------- */
document.querySelectorAll('[data-aviso]').forEach((b) => b.addEventListener('click', () => {
  const id = b.dataset.aviso;
  document.querySelectorAll('[data-aviso]').forEach((o) => o.setAttribute('aria-pressed', o === b));
  document.querySelectorAll('[data-zona]').forEach((z) => z.classList.toggle('zona-elegida', z.dataset.zona === id));
  document.querySelectorAll('[data-portada]').forEach((p) => {
    p.hidden = p.dataset.portada !== id;
    const img = p.querySelector('img[data-src]');
    if (!p.hidden && img) { img.src = img.dataset.src; img.removeAttribute('data-src'); }
  });
  const quieto = matchMedia('(prefers-reduced-motion: reduce)').matches;
  window.scrollTo({ top: 0, behavior: quieto ? 'auto' : 'smooth' });
}));

/* ---------- Alertas en el dispositivo ---------- */
const memoria = {
  leer() { try { return JSON.parse(localStorage.getItem('alertas')); } catch (_) { return null; } },
  guardar(v) { try { v ? localStorage.setItem('alertas', JSON.stringify(v)) : localStorage.removeItem('alertas'); } catch (_) { /* modo privado */ } }
};

async function api(url, datos) {
  let r;
  try {
    r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': meta('csrf') }, body: JSON.stringify(datos) });
  } catch (_) { throw new Error('No hay conexión con el servidor.'); }
  const cuerpo = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(cuerpo.error || 'El servidor no pudo completar el pedido.'), { codigo: r.status });
  return cuerpo;
}

function clavePublica() {
  const t = meta('vapid').replace(/-/g, '+').replace(/_/g, '/');
  return Uint8Array.from(atob(t + '='.repeat((4 - t.length % 4) % 4)), (c) => c.charCodeAt(0));
}
const mismaClave = (s) => {
  const actual = s.options && s.options.applicationServerKey;
  if (!actual) return true;
  const a = new Uint8Array(actual), b = clavePublica();
  return a.length === b.length && a.every((v, i) => v === b[i]);
};

(async function alertasDispositivo() {
  const panel = $('dispositivo');
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch((e) => console.error('Service worker', e));
  if (!panel) return;
  const aca = { lugar: panel.dataset.lugar, lat: Number(panel.dataset.lat), lon: Number(panel.dataset.lon) };
  const activar = $('disp-activar'), prueba = $('disp-prueba'), desactivar = $('disp-desactivar'), nivel = $('disp-nivel');
  const decir = (t, mal) => { $('disp-estado').textContent = t || ''; $('disp-estado').classList.toggle('mal', !!mal); };
  const pintar = (titulo, texto, botones = {}) => {
    $('disp-titulo').textContent = titulo; $('disp-texto').textContent = texto;
    activar.hidden = !botones.activar; if (botones.activar) activar.textContent = botones.activar;
    prueba.hidden = desactivar.hidden = !botones.activa; $('disp-nivel-caja').hidden = !(botones.activar || botones.activa);
    panel.classList.toggle('dispositivo-activo', !!botones.activa); panel.hidden = false;
  };

  const esIphone = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  const instalada = matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
  if (!meta('vapid')) return pintar('Alertas en este dispositivo', 'El servidor todavía no tiene configuradas las notificaciones.');
  if (!window.isSecureContext) return pintar('Alertas en este dispositivo', 'Las notificaciones solo funcionan con la dirección segura (https).');
  if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) {
    return esIphone && !instalada
      ? pintar('Recibí las alertas en tu iPhone', 'Primero agregá la app a la pantalla de inicio: tocá Compartir, después "Agregar a inicio". Abrila desde ese ícono y activá las alertas.')
      : pintar('Alertas en este dispositivo', 'Este navegador no permite recibir alertas. Probá con Chrome, Edge o Firefox actualizados.');
  }

  let suscripcion = null;
  const mostrar = () => {
    const m = memoria.leer();
    if (Notification.permission === 'denied') {
      return pintar('Las notificaciones están bloqueadas', 'Habilitalas en los permisos de este sitio, desde el candado al lado de la dirección o desde los ajustes del teléfono, y volvé a cargar la página.');
    }
    if (!suscripcion || !m) {
      return pintar('Recibí las alertas en este dispositivo', `Te avisamos aunque la app esté cerrada cuando el SMN emita un aviso para ${aca.lugar}.`, { activar: `Activar para ${aca.lugar}` });
    }
    nivel.checked = m.nivel === 1;
    const otro = m.lat !== aca.lat || m.lon !== aca.lon;
    pintar(`Alertas activadas para ${m.lugar}`, m.nivel === 1 ? 'Recibís avisos inmediatos y todas las alertas del SMN.' : 'Recibís avisos inmediatos y alertas naranjas y rojas del SMN.', { activa: true, activar: otro ? `Cambiar a ${aca.lugar}` : '' });
  };

  const registrar = async (lugar) => {
    const registro = await navigator.serviceWorker.ready;
    suscripcion = await registro.pushManager.getSubscription();
    if (suscripcion && !mismaClave(suscripcion)) { await suscripcion.unsubscribe(); suscripcion = null; }
    if (!suscripcion) suscripcion = await registro.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: clavePublica() });
    await api('/api/avisos/activar/', { ...lugar, dispositivo: suscripcion.toJSON() });
    memoria.guardar(lugar);
  };
  const ocupado = async (boton, tarea) => {
    boton.disabled = true; decir('');
    try { await tarea(); } catch (e) { console.error(e); decir(e.name === 'AbortError' ? 'El navegador no pudo conectarse a su servicio de notificaciones. Revisá la conexión.' : e.message, true); }
    boton.disabled = false;
  };

  activar.addEventListener('click', () => ocupado(activar, async () => {
    // El permiso se pide primero: iPhone exige que sea respuesta directa al toque.
    const permiso = await Notification.requestPermission();
    if (permiso !== 'granted') { mostrar(); if (permiso === 'default') decir('Sin el permiso no podemos avisarte.', true); return; }
    decir('Activando');
    await registrar({ ...aca, nivel: nivel.checked ? 1 : 2 });
    mostrar(); decir('Listo. Enviá una prueba para confirmar que te llega.');
  }));
  nivel.addEventListener('change', () => { const m = memoria.leer(); if (suscripcion && m) ocupado(nivel, async () => { await registrar({ ...m, nivel: nivel.checked ? 1 : 2 }); mostrar(); decir('Cambio guardado.'); }); });
  prueba.addEventListener('click', () => ocupado(prueba, async () => {
    try { await api('/api/avisos/prueba/', { endpoint: suscripcion.endpoint }); }
    catch (e) {
      if (e.codigo !== 404) throw e;
      await registrar(memoria.leer()); await api('/api/avisos/prueba/', { endpoint: suscripcion.endpoint });
    }
    decir('Prueba enviada. Tiene que llegarte en unos segundos. Si no llega, revisá que el teléfono no tenga silenciado el navegador.');
  }));
  desactivar.addEventListener('click', () => ocupado(desactivar, async () => {
    const endpoint = suscripcion.endpoint;
    await suscripcion.unsubscribe(); suscripcion = null; memoria.guardar(null);
    await api('/api/avisos/desactivar/', { endpoint }).catch(() => {});  // Si falla, el servidor la borra al primer envío.
    mostrar(); decir('Ya no vas a recibir alertas en este dispositivo.');
  }));

  const registro = await navigator.serviceWorker.ready;
  suscripcion = await registro.pushManager.getSubscription();
  mostrar();
  // En cada visita se confirma la suscripción, por si el servidor la perdió o cambió su clave.
  const guardado = memoria.leer();
  if (suscripcion && guardado && Notification.permission === 'granted') {
    try { await registrar(guardado); } catch (e) { console.error(e); mostrar(); decir('No pudimos confirmar tus alertas con el servidor. Volvé a cargar la página.', true); }
  }
})();
