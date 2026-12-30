"""Última imagen del satélite GOES-19 (NOAA), recortada a la Argentina y guardada en el servidor."""
import io
import logging
import os
import threading
import time
from email.utils import parsedate_to_datetime

import requests
from django.conf import settings
from PIL import Image

log = logging.getLogger(__name__)

BASE = "https://cdn.star.nesdis.noaa.gov/GOES19/ABI/SECTOR/ssa/"
CAPAS = {"color": BASE + "GEOCOLOR/3600x2160.jpg", "tormentas": BASE + "Sandwich/3600x2160.jpg"}
RECORTE, TAMANO = (807, 434, 2116, 1787), (1078, 1114)
VIEJA = 45  # Minutos: hasta acá se muestra la guardada mientras se baja la nueva.
MINUTOS = 10  # La NOAA publica una imagen nueva cada 10 minutos.
_candados = {capa: threading.Lock() for capa in CAPAS}
_ultimo_intento = {}


def _ruta(capa):
    return settings.CARPETA_SATELITE / f"{capa}.webp"


def _descargar(capa):
    respuesta = requests.get(CAPAS[capa], timeout=25)
    respuesta.raise_for_status()
    imagen = Image.open(io.BytesIO(respuesta.content), formats=["JPEG"]).convert("RGB")
    if imagen.size != (3600, 2160):
        raise ValueError(f"Tamaño inesperado: {imagen.size}")
    settings.CARPETA_SATELITE.mkdir(exist_ok=True)
    temporal = _ruta(capa).with_suffix(f".{os.getpid()}.tmp")
    imagen.crop(RECORTE).resize(TAMANO, Image.LANCZOS).save(temporal, "WEBP", quality=80, method=2)
    if respuesta.headers.get("Last-Modified"):
        tomada = parsedate_to_datetime(respuesta.headers["Last-Modified"]).timestamp()
        os.utime(temporal, (time.time(), tomada))  # mtime guarda la hora de la imagen
    os.replace(temporal, _ruta(capa))


def _toca(capa):
    return time.time() - _ultimo_intento.get(capa, 0) > MINUTOS * 60


def _actualizar(capa, esperar):
    if not _candados[capa].acquire(blocking=esperar):
        return
    try:
        if _toca(capa) or not _ruta(capa).exists():
            _descargar(capa)
            _ultimo_intento[capa] = time.time()
    except Exception as error:
        log.warning("No se pudo bajar la imagen satelital (%s): %s", capa, error)
        _ultimo_intento[capa] = time.time() - (MINUTOS - 1) * 60  # Reintenta en un minuto.
    finally:
        _candados[capa].release()


def obtener(capa):
    """Ruta a la imagen más reciente disponible, o None si nunca se pudo bajar."""
    ruta = _ruta(capa)
    if not ruta.exists():
        _actualizar(capa, esperar=True)
    elif _toca(capa):
        if time.time() - ruta.stat().st_mtime > VIEJA * 60:
            _actualizar(capa, esperar=False)
        else:
            threading.Thread(target=_actualizar, args=(capa, False), daemon=True).start()
    return ruta if ruta.exists() else None
