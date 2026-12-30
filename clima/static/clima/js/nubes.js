'use strict';
/* Anima la nubosidad y la probabilidad de lluvia pronosticadas. */
(function () {
  const $ = (id) => document.getElementById(id);
  const capa = $('nubes'), lienzo = $('nubes-lienzo'), boton = $('nubes-play'), barra = $('nubes-hora'), texto = $('nubes-texto');
  const POR_SEGUNDO = 2;  // horas de pronóstico por segundo
  const quieto = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const ANCHO = 180, ALTO = 186;  // tamaño de los datos suavizados; el detalle lo agrega la placa de video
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
  function ampliar(serie, a, b, f, escala = 100) {
    const { columnas: C, filas: F } = datos, medio = new Float32Array(F * ANCHO), fin = new Float32Array(ALTO * ANCHO);
    for (let y = 0; y < F; y++) for (let x = 0; x < ANCHO; x++) {
      let s = 0;
      for (const [c, p] of pesosX[x]) s += p * (serie[a][y * C + c] * (1 - f) + serie[b][y * C + c] * f);
      medio[y * ANCHO + x] = s / escala;
    }
    for (let y = 0; y < ALTO; y++) for (const [c, p] of pesosY[y]) for (let x = 0; x < ANCHO; x++) fin[y * ANCHO + x] += p * medio[c * ANCHO + x];
    return fin;
  }

  /* ---------- Dibujo con la placa de video ---------- */
  // El pronóstico da la cantidad de nubes, el viento y la probabilidad de lluvia. La textura
  // (bordes, volumen, sombras) es ilustrativa y avanza con el viento pronosticado.
  const VERTICES = 'attribute vec2 p;varying vec2 uv;void main(){uv=vec2(p.x*.5+.5,.5-p.y*.5);gl_Position=vec4(p,0.,1.);}';
  const PIXELES = `
    precision highp float;
    varying vec2 uv;
    uniform sampler2D campoA, campoB, textura;
    uniform float f, t;
    const float PERIODO = 8.0;                 // horas que se arrastra una textura antes de renovarla
    const float VMAX = 0.06;                   // avance máximo por hora, en fracción del mapa
    float ruido(vec2 q) {
      vec4 a = texture2D(textura, mat2(.97, .59, -.59, .97) * q), b = texture2D(textura, mat2(1.86, -2.43, 2.43, 1.86) * q + .37);  // giradas, para que no se note la grilla
      return a.r * .52 + a.g * .26 + b.r * .12 + b.g * .10;
    }
    float relieve(vec2 q, vec2 v) {
      // Dos texturas desfasadas que se turnan: así avanzan siempre sin deformarse.
      float h1 = mod(t, PERIODO) - PERIODO * .5, h2 = mod(t + PERIODO * .5, PERIODO) - PERIODO * .5;
      float c1 = floor(t / PERIODO), c2 = floor((t + PERIODO * .5) / PERIODO);
      float w = 1. - abs(h1) / (PERIODO * .5);
      float n = ruido(q - v * h1 + c1 * vec2(.31, .17)) * w + ruido(q - v * h2 + c2 * vec2(.23, .41) + .5) * (1. - w);
      return (n - .5) / sqrt(w * w + (1. - w) * (1. - w)) + .5;  // compensa el contraste que se pierde al mezclar
    }
    float espesor(float n, float cubierto) {
      float borde = mix(.86, .12, cubierto);
      return smoothstep(borde - .035, borde + .30, n) * smoothstep(.04, .22, cubierto);
    }
    void main() {
      vec4 d = mix(texture2D(campoA, uv), texture2D(campoB, uv), f);
      vec2 v = (d.ba * 255. - 128.) / 127. * VMAX;
      float n = relieve(uv, v), m = relieve(uv + vec2(-.008, -.011), v), g = relieve(uv + vec2(-.022, -.028), v);
      float e = espesor(n, d.r), luz = clamp(.5 + (n - m) * 2.2 + (n - g) * 1.3, 0., 1.);
      float prob = clamp((d.g - .15) / .7, 0., 1.);
      vec3 nube = mix(vec3(.50, .58, .67), vec3(1.), clamp(luz * .75 + e * .32, 0., 1.));
      vec3 lluvia = mix(vec3(.04, .22, .62), vec3(.30, .66, 1.), clamp(luz * .8 + e * .15, 0., 1.));
      vec3 color = mix(nube, lluvia, prob);
      float alfa = max(e * .97, prob * .42);   // la zona con lluvia probable se ve aunque haya un claro
      gl_FragColor = vec4(color * alfa, alfa);
    }`;

  function azar(semilla) { return () => { semilla = (semilla * 1664525 + 1013904223) >>> 0; return semilla / 4294967296; }; }
  /* Textura que se repite sin costuras: humo (rojo) y copos (verde). */
  function crearTextura(L) {
    const suma = [new Float32Array(L * L), new Float32Array(L * L)];
    const r = azar(7);
    for (let o = 0, n = 5, amp = 1; o < 6; o++, n *= 2, amp *= 0.52) {
      const g = Float32Array.from({ length: n * n }, r);
      for (let y = 0; y < L; y++) {
        const gy = y / L * n, y0 = gy | 0, y1 = (y0 + 1) % n; let v = gy - y0; v = v * v * (3 - 2 * v);
        for (let x = 0; x < L; x++) {
          const gx = x / L * n, x0 = gx | 0, x1 = (x0 + 1) % n; let u = gx - x0; u = u * u * (3 - 2 * u);
          suma[0][y * L + x] += amp * ((g[y0 * n + x0] * (1 - u) + g[y0 * n + x1] * u) * (1 - v) + (g[y1 * n + x0] * (1 - u) + g[y1 * n + x1] * u) * v);
        }
      }
    }
    for (let o = 0, n = 9, amp = 1; o < 3; o++, n *= 2, amp *= 0.5) {
      const px = Float32Array.from({ length: n * n }, r), py = Float32Array.from({ length: n * n }, r);
      for (let y = 0; y < L; y++) for (let x = 0; x < L; x++) {
        const gx = x / L * n, gy = y / L * n, cx = gx | 0, cy = gy | 0; let m = 9;
        for (let j = -1; j < 2; j++) for (let i = -1; i < 2; i++) {
          const k = ((cy + j + n) % n) * n + (cx + i + n) % n, dx = cx + i + px[k] - gx, dy = cy + j + py[k] - gy;
          m = Math.min(m, dx * dx + dy * dy);
        }
        suma[1][y * L + x] += amp * (1 - Math.min(1, Math.sqrt(m)));
      }
    }
    // Se reparten los valores en forma pareja, para que "70 % cubierto" cubra más o menos el 70 %.
    const datos = new Uint8Array(L * L * 4);
    suma.forEach((s, c) => {
      const orden = Float32Array.from(s).sort(), min = orden[Math.floor(L * L * 0.005)], max = orden[Math.floor(L * L * 0.995)];
      for (let i = 0; i < s.length; i++) datos[i * 4 + c] = 255 * Math.min(1, Math.max(0, (s[i] - min) / (max - min)));
    });
    return datos;
  }

  let gl = null, lugares, campos = [];
  function iniciarVideo() {
    gl = lienzo.getContext('webgl', { alpha: true, premultipliedAlpha: true, antialias: false });
    if (!gl) return;
    const programa = gl.createProgram();
    for (const [tipo, fuente] of [[gl.VERTEX_SHADER, VERTICES], [gl.FRAGMENT_SHADER, PIXELES]]) {
      const s = gl.createShader(tipo); gl.shaderSource(s, fuente); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(s));
      gl.attachShader(programa, s);
    }
    gl.linkProgram(programa); gl.useProgram(programa);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const p = gl.getAttribLocation(programa, 'p'); gl.enableVertexAttribArray(p); gl.vertexAttribPointer(p, 2, gl.FLOAT, false, 0, 0);
    lugares = Object.fromEntries(['campoA', 'campoB', 'textura', 'f', 't'].map((n) => [n, gl.getUniformLocation(programa, n)]));
    gl.uniform1i(lugares.campoA, 0); gl.uniform1i(lugares.campoB, 1); gl.uniform1i(lugares.textura, 2);
    gl.activeTexture(gl.TEXTURE2); gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 512, 512, 0, gl.RGBA, gl.UNSIGNED_BYTE, crearTextura(512));
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    campos = [];
  }
  /* Los datos de una hora, como textura: nubes, lluvia y viento. */
  function campo(i) {
    if (!campos[i]) {
      const partes = [ampliar(datos.nubes, i, i, 0), ampliar(datos.lluvia, i, i, 0), ampliar(datos.vx, i, i, 0, 1000), ampliar(datos.vy, i, i, 0, 1000)];
      const px = new Uint8Array(ANCHO * ALTO * 4);
      for (let k = 0; k < ANCHO * ALTO; k++) {
        px[k * 4] = 255 * partes[0][k]; px[k * 4 + 1] = 255 * partes[1][k];
        for (const c of [2, 3]) px[k * 4 + c] = Math.min(255, Math.max(0, 128 + partes[c][k] / 0.06 * 127));
      }
      campos[i] = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, campos[i]);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, ANCHO, ALTO, 0, gl.RGBA, gl.UNSIGNED_BYTE, px);
      for (const [n, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, n, v);
    }
    gl.bindTexture(gl.TEXTURE_2D, campos[i]);
  }
  function dibujarVideo(a, b) {
    const nitidez = Math.min(devicePixelRatio || 1, 2), w = Math.min(1100, Math.round(lienzo.clientWidth * nitidez)), h = Math.round(w * 1114 / 1078);
    if (w && lienzo.width !== w) { lienzo.width = w; lienzo.height = h; }
    gl.viewport(0, 0, lienzo.width, lienzo.height);
    gl.activeTexture(gl.TEXTURE0); campo(a);
    gl.activeTexture(gl.TEXTURE1); campo(b);
    gl.uniform1f(lugares.f, t - a); gl.uniform1f(lugares.t, t);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
  /* Sin placa de video: las mismas zonas, sin textura. */
  function dibujarSimple(a, b) {
    lienzo.width = ANCHO; lienzo.height = ALTO;
    const ctx = lienzo.getContext('2d'), imagen = ctx.createImageData(ANCHO, ALTO), px = imagen.data;
    const nubes = ampliar(datos.nubes, a, b, t - a), lluvia = ampliar(datos.lluvia, a, b, t - a);
    for (let k = 0, o = 0; k < nubes.length; k++, o += 4) {
      const nube = nubes[k], prob = Math.min(1, Math.max(0, (lluvia[k] - 0.15) / 0.7));
      px[o] = 240 - 212 * prob; px[o + 1] = 245 - 125 * prob; px[o + 2] = 250 - 5 * prob;
      px[o + 3] = 255 * Math.max(nube * nube * 0.85, prob * 0.85);
    }
    ctx.putImageData(imagen, 0, 0);
  }
  lienzo.addEventListener('webglcontextlost', (e) => { e.preventDefault(); if (datos) andar(false); });
  lienzo.addEventListener('webglcontextrestored', () => { iniciarVideo(); if (datos) dibujar(); });

  function dibujar() {
    const a = Math.floor(t), b = Math.min(a + 1, datos.nubes.length - 1);
    if (!gl) dibujarSimple(a, b); else if (!gl.isContextLost()) dibujarVideo(a, b);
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
      for (const c of ['horas', 'nubes', 'lluvia', 'vx', 'vy']) d[c] = d[c].slice(desde, desde + 25);
      if (d.horas.length < 2) throw new Error('sin horas');
      datos = d; pesosX = pesos(ANCHO, d.columnas); pesosY = pesos(ALTO, d.filas);
      barra.max = d.horas.length - 1; barra.disabled = boton.disabled = false;
      if (!gl) iniciarVideo();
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
  addEventListener('resize', () => { if (datos && activa && !andando) dibujar(); });
  barra.addEventListener('input', () => { andar(false); t = Number(barra.value); dibujar(); });

  if (new URLSearchParams(location.search).get('ver') === 'nubes') document.querySelector('[data-capa="nubes"]').click();
})();
