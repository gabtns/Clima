'use strict';
/* Anima la nubosidad y la probabilidad de lluvia pronosticadas. */
(function () {
  const $ = (id) => document.getElementById(id);
  const capa = $('nubes'), lienzo = $('nubes-lienzo'), boton = $('nubes-play'), barra = $('nubes-hora'), texto = $('nubes-texto');
  const POR_SEGUNDO = 2;  // horas de pronóstico por segundo
  const quieto = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const ANCHO = lienzo.width, ALTO = lienzo.height, ctx = lienzo.getContext('2d'), imagen = ctx.createImageData(ANCHO, ALTO);
  const formato = new Intl.DateTimeFormat('es-AR', { timeZone: 'America/Argentina/Buenos_Aires', weekday: 'long', day: 'numeric', hour: '2-digit', hourCycle: 'h23' });
  let datos = null, pidiendo = false, activa = false, andando = false, t = 0, antes = 0, cuadro = 0, espera = 0, pesosX, pesosY;

  function etiqueta(i) {
    const p = {};
    formato.formatToParts(new Date(datos.horas[i])).forEach((x) => { p[x.type] = x.value; });
    return `${p.weekday[0].toUpperCase()}${p.weekday.slice(1)} ${p.day}, ${Number(p.hour)} h`;
  }

  // Suaviza entre puntos con una curva (B-spline) para que no se note la grilla.
  function pesos(largo, puntos) {
    return Array.from({ length: largo }, (_, i) => {
      const g = i / (largo - 1) * (puntos - 1), b = Math.min(Math.floor(g), puntos - 2), u = g - b, r = 1 - u;
      const p = [r * r * r / 6, (3 * u * u * u - 6 * u * u + 4) / 6, (3 * r * r * r - 6 * r * r + 4) / 6, u * u * u / 6];
      return p.map((peso, k) => [Math.min(puntos - 1, Math.max(0, b - 1 + k)), peso]);
    });
  }
  function ampliar(serie, a, b, f) {
    const { columnas: C, filas: F } = datos, medio = new Float32Array(F * ANCHO), fin = new Float32Array(ALTO * ANCHO);
    for (let y = 0; y < F; y++) for (let x = 0; x < ANCHO; x++) {
      let s = 0;
      for (const [c, p] of pesosX[x]) s += p * (serie[a][y * C + c] * (1 - f) + serie[b][y * C + c] * f);
      medio[y * ANCHO + x] = s / 100;
    }
    for (let y = 0; y < ALTO; y++) for (const [c, p] of pesosY[y]) for (let x = 0; x < ANCHO; x++) fin[y * ANCHO + x] += p * medio[c * ANCHO + x];
    return fin;
  }

  function dibujar() {
    const a = Math.floor(t), b = Math.min(a + 1, datos.nubes.length - 1), px = imagen.data;
    const nubes = ampliar(datos.nubes, a, b, t - a), lluvia = ampliar(datos.lluvia, a, b, t - a);
    for (let k = 0, o = 0; k < nubes.length; k++, o += 4) {
      const nube = nubes[k], prob = Math.min(1, Math.max(0, (lluvia[k] - 0.15) / 0.7));
      px[o] = 240 - 212 * prob; px[o + 1] = 245 - 125 * prob; px[o + 2] = 250 - 5 * prob;
      px[o + 3] = 255 * Math.max(nube * nube * 0.85, prob * 0.85);
    }
    ctx.putImageData(imagen, 0, 0);
    const i = Math.round(t), nombre = etiqueta(i);
    if (texto.textContent !== nombre) { texto.textContent = nombre; barra.setAttribute('aria-valuetext', nombre); }
    barra.value = i;
  }

  function pintarBoton() { boton.textContent = andando ? 'Pausar' : 'Reproducir'; }
  function paso(ahora) {
    if (!andando) return;
    const seg = Math.max(0, Math.min(0.1, (ahora - antes) / 1000)); antes = ahora;  // El primer cuadro puede ser anterior al toque.
    if (espera > 0) { espera -= seg; if (espera <= 0) t = 0; }
    else { t += seg * POR_SEGUNDO; if (t >= datos.horas.length - 1) { t = datos.horas.length - 1; espera = 1.2; } }
    dibujar();
    cuadro = requestAnimationFrame(paso);
  }
  function andar(si) {
    andando = si; cancelAnimationFrame(cuadro); pintarBoton();
    if (si) { if (t >= datos.horas.length - 1) t = 0; espera = 0; antes = performance.now(); cuadro = requestAnimationFrame(paso); }
  }

  async function cargar() {
    if (pidiendo) return;
    pidiendo = true; texto.textContent = 'Buscando el pronóstico';
    try {
      const r = await fetch(capa.dataset.url);
      if (!r.ok) throw new Error(r.status);
      const d = await r.json();
      // Se descartan las horas que ya pasaron y se dejan 24 hacia adelante.
      const desde = Math.max(0, d.horas.findLastIndex((h) => new Date(h) <= new Date()));
      for (const c of ['horas', 'nubes', 'lluvia']) d[c] = d[c].slice(desde, desde + 25);
      if (d.horas.length < 2) throw new Error('sin horas');
      datos = d; pesosX = pesos(ANCHO, d.columnas); pesosY = pesos(ALTO, d.filas);
      barra.max = d.horas.length - 1; barra.disabled = boton.disabled = false;
      dibujar(); if (activa && !quieto) andar(true);
    } catch (e) { console.error('Nubes', e); texto.textContent = 'No pudimos obtener el pronóstico de nubes. Probá de nuevo en unos minutos.'; }
    pidiendo = false;
  }

  document.querySelectorAll('[data-capa]').forEach((b) => b.addEventListener('click', () => {
    activa = b.dataset.capa === 'nubes';
    capa.hidden = !activa;
    document.querySelectorAll('[data-tomada], .satelite-figura figcaption').forEach((e) => { e.hidden = activa; });
    if (!activa) { if (datos) andar(false); return; }
    if (!datos) cargar(); else if (!quieto) andar(true);
  }));
  boton.addEventListener('click', () => andar(!andando));
  barra.addEventListener('input', () => { andar(false); t = Number(barra.value); dibujar(); });

  if (new URLSearchParams(location.search).get('ver') === 'nubes') document.querySelector('[data-capa="nubes"]').click();
})();
