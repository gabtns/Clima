"""Convierte avisos y códigos de clima en textos, colores, íconos e imágenes."""
import re
from datetime import timedelta
from functools import lru_cache

from django.core.cache import cache
from django.templatetags.static import static
from django.utils import timezone

from clima.ciudades import REFERENCIA
from clima.models import Aviso

from . import geometria

_NUBE = "M7 15h10a3.8 3.8 0 0 0 .5-7.6A5.7 5.7 0 0 0 6.2 8.4 3.3 3.3 0 0 0 7 15z"
ICONOS = {
    "soleado": "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8",
    "parcial": "M8 19h9a3.5 3.5 0 0 0 .4-7A5 5 0 0 0 8 12.6 3.2 3.2 0 0 0 8 19zM5.2 11.5A4 4 0 1 1 11.6 7M8.5 1.5v1.8M2.2 8H4M3.9 3.4l1.3 1.3M13.1 3.4l-1.3 1.3",
    "nublado": "M7 18h10a3.8 3.8 0 0 0 .5-7.6A5.7 5.7 0 0 0 6.2 11.4 3.3 3.3 0 0 0 7 18z",
    "lluvia": _NUBE + "M8 18l-1 3M12 18l-1 3M16 18l-1 3",
    "tormenta": _NUBE + "M12.5 14.5L10 18.5h4l-2.5 4",
    "granizo": _NUBE + "M8 19h.01M12 18.5h.01M16 19h.01M10 22h.01M14 22h.01",
    "nieve": "M12 3v18M4.2 7.5l15.6 9M19.8 7.5l-15.6 9M9.5 4.5L12 7l2.5-2.5M9.5 19.5L12 17l2.5 2.5",
    "niebla": "M4 8h16M6 12h12M4 16h16M8 20h8",
    "viento": "M3 9h11a3 3 0 1 0-3-3M3 14h15a3 3 0 1 1-3 3M3 19h6",
    "noche": "M20 14.5A8.5 8.5 0 1 1 9.5 4a7 7 0 0 0 10.5 10.5z",
    "tornado": "M3 4h18M5 8h13M8 12h9M10 16h5M11 20h2",
    "atencion": "M12 3L2 20h20L12 3zM12 10v4.5M12 17.2v.1",
}
ICONOS["zonda"] = ICONOS["viento"]

# Colores del sistema de alerta del SMN: (fondo, texto, nombre, qué significa)
NIVELES = {
    Aviso.ROJO: ("#C9202F", "#FFFFFF", "roja", "Seguí instrucciones oficiales"),
    Aviso.NARANJA: ("#F58A2C", "#0B1B2B", "naranja", "Preparate"),
    Aviso.AMARILLO: ("#FFD23F", "#0B1B2B", "amarilla", "Informate"),
}

# SINAGIR, https://www.argentina.gob.ar/sinagir/tornado/que-hacer
PASOS_TORNADO = [
    "Andá a un sótano o a un ambiente interior de la planta más baja.",
    "Alejate de las ventanas y evitá los pasillos.",
    "Metete debajo de una mesa pesada y protegete la cabeza.",
    "No te quedes en un auto, una carpa o una casa rodante.",
    "Si estás afuera y no hay refugio, acostate a lo largo de una zanja.",
]
_DIAS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
_TILDES = {"rafagas": "ráfagas", "caida": "caída", "electrica": "eléctrica", "precipitacion": "precipitación",
           "cordoba": "Córdoba", "entre rios": "Entre Ríos", "neuquen": "Neuquén", "tucuman": "Tucumán", "rio negro": "Río Negro"}


def fondo(clima):
    return static(f"clima/fondos/{clima}.webp")


def tipo_de_clima(aviso):
    texto = f"{aviso.evento} {aviso.descripcion}".lower()
    if aviso.tornado:
        return "tornado"
    for palabra, clima in (("zonda", "zonda"), ("torment", "tormenta"), ("granizo", "granizo"), ("nev", "nieve"),
                           ("nieve", "nieve"), ("viento", "viento"), ("niebla", "niebla"), ("lluvia", "lluvia")):
        if palabra in aviso.evento.lower() or (palabra in texto and palabra == "granizo"):
            return clima
    if "calor" in texto or "temperatura" in texto:
        return "soleado"
    return "nublado"


def legible(texto):
    """El SMN escribe los avisos inmediatos en mayúsculas y sin tildes."""
    if texto != texto.upper():
        return texto.strip()
    texto = texto.strip().lower()
    for sin, con in _TILDES.items():
        texto = re.sub(rf"\b{sin}\b", con, texto)
    return texto[:1].upper() + texto[1:]


def _zona_oficial(zona):
    """'CORDOBA: UNION - SAN JUSTO.' pasa a 'Córdoba (Union, San Justo)'."""
    partes = []
    for provincia, lugares in re.findall(r"([^:.]+):\s*([^:]+?)(?:\.(?=\s*[^:.]+:)|\.?\s*$)", zona):
        nombres = [n.strip().title() for n in lugares.split(" - ") if n.strip()]
        provincia = _TILDES.get(provincia.strip().lower(), provincia.strip().title())
        partes.append(f"{provincia} ({', '.join(nombres)})")
    return "; ".join(partes) or zona.strip()


@lru_cache(maxsize=2000)
def _ciudades_en(poligono):
    return frozenset(n for n, lat, lon in REFERENCIA if geometria.alcanza(lat, lon, [poligono]))


def nombrar_zona(avisos):
    oficiales = [_zona_oficial(a.zona) for a in avisos if a.zona]
    if oficiales:
        return "; ".join(dict.fromkeys(oficiales))
    alcanzadas = set().union(*(_ciudades_en(tuple(map(tuple, p))) for a in avisos for p in a.poligonos))
    ciudades = [n for n, _, _ in REFERENCIA if n in alcanzadas]
    if not ciudades:
        return "Zona marcada en el mapa"
    if len(ciudades) > 7:
        return ", ".join(ciudades[:7]) + f" y {len(ciudades) - 7} ciudades más"
    return ", ".join(ciudades[:-1]) + " y " + ciudades[-1] if len(ciudades) > 1 else ciudades[0]


def _redondear(fecha):
    fecha = timezone.localtime(fecha)
    return (fecha + timedelta(seconds=30)).replace(second=0, microsecond=0)


def momento(fecha):
    """'a las 16:20', 'mañana a las 03:00', 'el vie 1 a las 09:00'."""
    fecha = _redondear(fecha)
    hoy = timezone.localdate()
    if fecha.hour == 0 and fecha.minute == 0:  # Medianoche: se entiende mejor como fin del día anterior.
        fecha_texto, dia = "a las 24:00", (fecha - timedelta(days=1)).date()
    else:
        fecha_texto, dia = fecha.strftime("a las %H:%M"), fecha.date()
    distancia = (dia - hoy).days
    prefijo = {0: "", 1: "mañana ", -1: "ayer "}.get(distancia, f"el {_DIAS[dia.weekday()]} {dia.day} ")
    return prefijo + fecha_texto


def vigencia(inicio, vence):
    if inicio <= timezone.now():
        return f"Vigente hasta {momento(vence)}".replace("hasta a las", "hasta las").replace("hasta el", "hasta el")
    return f"Desde {momento(inicio)} hasta {momento(vence)}".replace("Desde a las", "Desde las").replace("hasta a las", "hasta las")


def pasos(aviso):
    texto = aviso.instrucciones
    lista = [p.strip() for p in re.split(r"(?:^|\s)\d{1,2}-\s+", texto) if p.strip()]
    if len(lista) < 2:
        lista = [p.strip() for p in re.split(r"(?<=\.)\s+(?=[A-ZÁÉÍÓÚÑ])", texto) if p.strip()]
    if aviso.tornado:
        # Ante un tornado manda la guía específica; la general contradice alguno de sus puntos.
        return PASOS_TORNADO
    return lista or ["Seguí la información oficial en smn.gob.ar/alertas."]


def tarjeta(avisos):
    """Datos para mostrar un grupo de avisos iguales como uno solo."""
    primero = max(avisos, key=lambda a: (a.tornado, a.nivel))
    color, tinta, nombre, significado = NIVELES[primero.nivel]
    inmediato = primero.tipo == Aviso.INMEDIATO
    clima = tipo_de_clima(primero)
    inicio, vence = min(a.inicio for a in avisos), max(a.vence for a in avisos)
    titulo = legible(primero.evento)
    if primero.tornado and "tornado" not in titulo.lower():
        titulo += " con mención de tornado"
    detalle = legible(primero.descripcion)
    if detalle.lower().startswith(titulo.lower() + " con "):
        detalle = "Con " + detalle[len(titulo) + 5:]
    return {
        "id": primero.pk, "titulo": titulo, "detalle": detalle, "zona": nombrar_zona(avisos),
        "etiqueta": "Aviso inmediato" if inmediato else f"Alerta {nombre}", "nivel": primero.nivel,
        "nombre_nivel": nombre, "significado": significado, "inmediato": inmediato, "tornado": primero.tornado,
        "color": color, "tinta": tinta, "clima": clima, "icono": ICONOS[clima], "fondo": fondo(clima),
        "vigencia": vigencia(inicio, vence), "hasta": "Hasta " + momento(vence).replace("a las", "las", 1) if momento(vence).startswith("a las") else "Hasta " + momento(vence),
        "pasos": pasos(primero), "poligonos": [geometria.a_svg(p) for a in avisos for p in a.poligonos],
    }


def agrupar(avisos):
    """El SMN parte cada alerta en muchas zonas y franjas horarias: acá se vuelven a juntar."""
    grupos = {}
    for a in avisos:
        clave = a.enlace if a.tipo == Aviso.INMEDIATO else (a.evento, a.nivel, a.descripcion)
        grupos.setdefault(clave, []).append(a)
    tarjetas = [tarjeta(g) for g in grupos.values()]
    return sorted(tarjetas, key=lambda t: (not t["tornado"], not t["inmediato"], -t["nivel"], t["titulo"]))


def avisos_en(lat, lon, avisos=None):
    avisos = Aviso.vigentes() if avisos is None else avisos
    return [a for a in avisos if geometria.alcanza(lat, lon, a.poligonos)]


# Las pantallas reutilizan estas cuentas unos segundos; las notificaciones no pasan por acá.
SEGUNDOS = 20


def vigentes():
    return cache.get_or_set("tarjetas", lambda: agrupar(Aviso.vigentes()), SEGUNDOS)


def vigentes_en(lat, lon):
    return cache.get_or_set(f"tarjetas:{lat:.2f}:{lon:.2f}", lambda: agrupar(avisos_en(lat, lon)), SEGUNDOS)


def mensaje(avisos, lugar):
    """Contenido de la notificación."""
    t = tarjeta(avisos)
    detalle = t["detalle"] if len(t["detalle"]) <= 140 else t["detalle"][:137].rsplit(" ", 1)[0] + "..."
    return {
        "titulo": f"{t['etiqueta']}: {t['titulo'].lower()}", "cuerpo": f"{lugar}. {t['vigencia']}. {detalle}",
        "etiqueta": f"aviso-{t['id']}" if t["inmediato"] else f"alerta-{t['titulo'].lower()}",
        "url": f"/alertas/?aviso={t['id']}", "insistir": t["inmediato"] or t["nivel"] >= Aviso.ROJO,
    }
