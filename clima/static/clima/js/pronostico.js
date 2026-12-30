'use strict';
(function () {
  const datos = document.getElementById('horas');
  if (datos) {
    const horas = JSON.parse(datos.textContent);
    const botones = document.querySelectorAll('.hora');
    botones.forEach((b) => b.addEventListener('click', () => {
      const h = horas[Number(b.dataset.i)];
      botones.forEach((o) => o.setAttribute('aria-pressed', o === b));
      for (const c of ['temp', 'condicion', 'momento', 'fuente', 'sensacion', 'humedad', 'viento', 'rafagas', 'presion']) document.getElementById(c).textContent = h[c];
      document.getElementById('icono').setAttribute('d', h.icono);
      const fondo = document.getElementById('fondo');
      if (fondo.getAttribute('src') !== h.fondo) fondo.src = h.fondo;
      document.getElementById('capa').className = 'capa' + ({ lluvia: ' capa-lluvia', tormenta: ' capa-lluvia', nieve: ' capa-nieve' }[h.clima] || '');
    }));
  }

  const entrada = document.getElementById('buscar'), lista = document.getElementById('resultados');
  const caja = document.getElementById('buscador'), iniciales = [...lista.children];
  let espera, turno = 0, mostrado = '';  // mostrado: la búsqueda a la que corresponde la lista
  const abrir = () => { lista.hidden = false; entrada.setAttribute('aria-expanded', 'true'); };
  const cerrar = () => { lista.hidden = true; entrada.setAttribute('aria-expanded', 'false'); };
  const mostrarCiudades = () => { mostrado = ''; lista.replaceChildren(...iniciales); abrir(); };
  const fila = (texto, url) => {
    const li = document.createElement('li'), el = document.createElement(url ? 'a' : 'span');
    el.textContent = texto; if (url) el.href = url;
    li.append(el); return li;
  };
  async function buscar() {
    const q = entrada.value.trim(), mio = ++turno;
    if (q.length < 2) return mostrarCiudades();
    let filas;
    try {
      const r = await fetch('/api/lugares/?q=' + encodeURIComponent(q)), j = await r.json();
      filas = r.ok ? j.lugares.map((l) => fila([l.nombre, l.provincia].filter(Boolean).join(', '), l.url)) : [fila(j.error)];
      if (!filas.length) filas = [fila('No encontramos esa localidad')];
    } catch (_) { filas = [fila('No hay conexión')]; }
    if (mio !== turno) return;
    mostrado = q; lista.replaceChildren(...filas); abrir();
  }
  entrada.addEventListener('input', () => { clearTimeout(espera); espera = setTimeout(buscar, 300); });
  entrada.addEventListener('click', () => { if (entrada.value.trim() === mostrado) abrir(); else buscar(); });
  // Con las flechas se recorre la lista; Tab también funciona.
  caja.addEventListener('keydown', (e) => {
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    e.preventDefault();
    if (lista.hidden) abrir();
    const opciones = [entrada, ...lista.querySelectorAll('a, button')];
    const i = opciones.indexOf(document.activeElement) + (e.key === 'ArrowDown' ? 1 : -1);
    opciones[(i + opciones.length) % opciones.length].focus();
  });
  caja.addEventListener('focusout', (e) => { if (e.relatedTarget && !caja.contains(e.relatedTarget)) cerrar(); });
  caja.addEventListener('submit', (e) => {
    e.preventDefault();
    const q = entrada.value.trim(), primero = q.length >= 2 && q === mostrado && lista.querySelector('a');
    if (primero) location.href = primero.href; else buscar();
  });
  document.addEventListener('click', (e) => { if (!e.target.closest('#buscador')) cerrar(); });
  document.addEventListener('keyup', (e) => { if (e.key === 'Escape') cerrar(); });

  const ubicar = document.getElementById('ubicarme');
  ubicar.addEventListener('click', () => {
    const falla = (t) => { ubicar.textContent = t; ubicar.disabled = false; };
    if (!navigator.geolocation) return falla('Ubicación no disponible');
    ubicar.disabled = true; ubicar.textContent = 'Buscando';
    navigator.geolocation.getCurrentPosition(
      (p) => { location.href = '/?' + new URLSearchParams({ lat: p.coords.latitude.toFixed(2), lon: p.coords.longitude.toFixed(2), lugar: 'Tu ubicación' }); },
      (e) => falla(e.code === 1 ? 'Ubicación bloqueada' : 'No pudimos ubicarte'), { timeout: 10000, maximumAge: 600000 });
  });
})();
