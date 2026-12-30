"""Nubosidad, viento en altura y probabilidad de lluvia de las próximas horas, para animarlas sobre el mapa."""
import json
import logging
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from django.conf import settings

from . import geometria
from .pronostico import URL, ZONA

log = logging.getLogger(__name__)

# Puntos repartidos en forma pareja sobre el recorte satelital. Open-Meteo cuenta cada punto como
# una consulta: 483 puntos cada 6 horas son 1.932 por día, sobre un máximo gratuito de 10.000.
COLUMNAS, FILAS = 21, 23
HORAS = 31          # Se muestran 24; el resto cubre el tiempo que el archivo queda guardado.
RENOVAR = 6 * 3600  # Los modelos globales se actualizan cada 6 horas.
POR_PEDIDO = 250    # Más puntos harían demasiado larga la dirección.
DESCARTAR = 12 * 3600  # Más viejo que esto no se muestra.
_candado = threading.Lock()
_ultimo_intento = 0


def _ruta():
    return settings.CARPETA_SATELITE / "nubes-2.json"


def _edad():
    try:
        return time.time() - _ruta().stat().st_mtime
    except OSError:
        return float("inf")


def _puntos():
    return [geometria.a_coordenadas(c * 100 / (COLUMNAS - 1), f * 100 / (FILAS - 1)) for f in range(FILAS) for c in range(COLUMNAS)]


def _avance(punto, velocidad, direccion):
    """Cuánto se mueve una nube en una hora, en décimas de porcentaje del mapa (x, y)."""
    if velocidad is None or direccion is None:
        return 0, 0
    lat, lon = punto
    hacia = math.radians(direccion + 180)  # El dato dice de dónde viene el viento.
    km = velocidad / geometria.KM_POR_GRADO
    x0, y0 = geometria.a_porcentaje(lat, lon)
    x1, y1 = geometria.a_porcentaje(lat + km * math.cos(hacia), lon + km * math.sin(hacia) / math.cos(math.radians(lat)))
    return round((x1 - x0) * 10), round((y1 - y0) * 10)


def armar(respuesta):
    """De la respuesta de Open-Meteo (una entrada por punto) a un cuadro por hora."""
    if len(respuesta) != COLUMNAS * FILAS:
        raise ValueError(f"Cantidad inesperada de puntos: {len(respuesta)}")
    por_punto = [p["hourly"] for p in respuesta]
    horas = por_punto[0]["time"]

    def cuadros(campo):
        return [[round(p[campo][i] or 0) for p in por_punto] for i in range(len(horas))]

    puntos = _puntos()
    viento = [[_avance(punto, p["wind_speed_700hPa"][i], p["wind_direction_700hPa"][i]) for punto, p in zip(puntos, por_punto)]
              for i in range(len(horas))]
    return {"columnas": COLUMNAS, "filas": FILAS, "horas": [h + ":00-03:00" for h in horas],
            "nubes": cuadros("cloud_cover"), "lluvia": cuadros("precipitation_probability"),
            "vx": [[v[0] for v in cuadro] for cuadro in viento], "vy": [[v[1] for v in cuadro] for cuadro in viento]}


def _descargar():
    puntos = _puntos()

    def pedir(i):
        grupo = puntos[i:i + POR_PEDIDO]
        respuesta = requests.get(URL, timeout=25, params={
            "latitude": ",".join(str(p[0]) for p in grupo), "longitude": ",".join(str(p[1]) for p in grupo),
            "hourly": "cloud_cover,precipitation_probability,wind_speed_700hPa,wind_direction_700hPa",
            "forecast_hours": HORAS, "timezone": ZONA})
        respuesta.raise_for_status()
        return respuesta.json()

    with ThreadPoolExecutor(max_workers=2) as hilos:
        partes = list(hilos.map(pedir, range(0, len(puntos), POR_PEDIDO)))
    datos = armar([punto for parte in partes for punto in parte])
    settings.CARPETA_SATELITE.mkdir(exist_ok=True)
    temporal = _ruta().with_suffix(f".{os.getpid()}.tmp")
    temporal.write_text(json.dumps(datos, separators=(",", ":")), encoding="utf-8")
    os.replace(temporal, _ruta())


def obtener():
    """El pronóstico guardado, en JSON, o None si no hay uno reciente."""
    global _ultimo_intento
    # Si falla, espera 5 minutos antes de volver a pedir.
    if _edad() > RENOVAR and time.time() - _ultimo_intento > 300 and _candado.acquire(blocking=_edad() > DESCARTAR):
        try:
            if _edad() > RENOVAR and time.time() - _ultimo_intento > 300:
                _ultimo_intento = time.time()
                _descargar()
        except Exception as error:
            log.warning("No se pudo bajar el pronóstico de nubes: %s", error)
        finally:
            _candado.release()
    return _ruta().read_text(encoding="utf-8") if _edad() < DESCARTAR else None
