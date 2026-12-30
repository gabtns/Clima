"""Nubosidad y probabilidad de lluvia de las próximas horas, para animarlas sobre el mapa."""
import json
import logging
import os
import threading
import time

import requests
from django.conf import settings

from . import geometria
from .pronostico import URL, ZONA

log = logging.getLogger(__name__)

# Puntos repartidos en forma pareja sobre el recorte satelital. Open-Meteo cuenta cada punto como
# una consulta: 240 puntos cada 3 horas son 1.920 por día, sobre un máximo gratuito de 10.000.
COLUMNAS, FILAS = 15, 16
HORAS = 28          # Se muestran 24; el resto cubre el tiempo que el archivo queda guardado.
RENOVAR = 3 * 3600
DESCARTAR = 12 * 3600  # Más viejo que esto no se muestra.
_candado = threading.Lock()
_ultimo_intento = 0


def _ruta():
    return settings.CARPETA_SATELITE / "nubes.json"


def _edad():
    try:
        return time.time() - _ruta().stat().st_mtime
    except OSError:
        return float("inf")


def armar(respuesta):
    """De la respuesta de Open-Meteo (una entrada por punto) a un cuadro por hora."""
    if len(respuesta) != COLUMNAS * FILAS:
        raise ValueError(f"Cantidad inesperada de puntos: {len(respuesta)}")
    por_punto = [p["hourly"] for p in respuesta]
    horas = por_punto[0]["time"]

    def cuadros(campo):
        return [[round(p[campo][i] or 0) for p in por_punto] for i in range(len(horas))]

    return {"columnas": COLUMNAS, "filas": FILAS, "horas": [h + ":00-03:00" for h in horas],
            "nubes": cuadros("cloud_cover"), "lluvia": cuadros("precipitation_probability")}


def _descargar():
    puntos = [geometria.a_coordenadas(c * 100 / (COLUMNAS - 1), f * 100 / (FILAS - 1)) for f in range(FILAS) for c in range(COLUMNAS)]
    respuesta = requests.get(URL, timeout=25, params={
        "latitude": ",".join(str(p[0]) for p in puntos), "longitude": ",".join(str(p[1]) for p in puntos),
        "hourly": "cloud_cover,precipitation_probability", "forecast_hours": HORAS, "timezone": ZONA})
    respuesta.raise_for_status()
    datos = armar(respuesta.json())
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
