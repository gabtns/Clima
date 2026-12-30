"""Tiempo medido en los aeropuertos (informes METAR), para que "Ahora" no dependa solo del pronóstico."""
import logging
import math
import re
import threading
import time
from datetime import datetime, timezone as tz

import requests
from django.core.cache import cache
from django.utils import timezone

from .presentacion import ICONOS, fondo
from .pronostico import SIN_DATO, clima_de, nombre_de

log = logging.getLogger(__name__)

URL = "https://aviationweather.gov/api/data/metar"
ZONA = "-56,-74,-21,-53"  # Un solo pedido trae todo el país.
FRESCO, VIEJO = 300, 1200  # Segundos: desde VIEJO se espera el dato nuevo antes de mostrar la página.
ESPERA = 3                 # Segundos como máximo: si el servicio tarda, la página sale igual.
EDAD_MAXIMA = 90 * 60      # Los aeropuertos informan una vez por hora.
DISTANCIA_MAXIMA = 40      # km
CLAVE = "observaciones"

AEROPUERTOS = {
    "SAAR": "Rosario", "SAEZ": "Ezeiza", "SABE": "Aeroparque", "SADP": "El Palomar", "SADF": "San Fernando", "SADL": "La Plata",
    "SAAV": "Santa Fe", "SAAP": "Paraná", "SAAC": "Concordia", "SATR": "Reconquista", "SACO": "Córdoba", "SAOC": "Río Cuarto",
    "SAME": "Mendoza", "SAMR": "San Rafael", "SAMM": "Malargüe", "SANU": "San Juan", "SAOU": "San Luis", "SAOR": "Villa Reynolds",
    "SANL": "La Rioja", "SANC": "Catamarca", "SANE": "Santiago del Estero", "SANT": "Tucumán", "SASA": "Salta", "SASJ": "Jujuy",
    "SARE": "Resistencia", "SARC": "Corrientes", "SARF": "Formosa", "SARP": "Posadas", "SARI": "Puerto Iguazú",
    "SAZM": "Mar del Plata", "SAZB": "Bahía Blanca", "SAZT": "Tandil", "SAZR": "Santa Rosa", "SAZN": "Neuquén", "SAZS": "Bariloche",
    "SAZY": "San Martín de los Andes", "SAVC": "Comodoro Rivadavia", "SAVT": "Trelew", "SAVV": "Viedma", "SAVE": "Esquel",
    "SAVY": "Puerto Madryn", "SAWG": "Río Gallegos", "SAWH": "Ushuaia", "SAWE": "Río Grande", "SAWC": "El Calafate",
}
_FENOMENO = re.compile(r"^(\+|-|VC)?(TS|SH|FZ|MI|BC|PR|DR|BL)?((?:DZ|RA|SN|SG|PL|GR|GS|FG)*)$")


def _bajar():
    respuesta = requests.get(URL, params={"bbox": ZONA, "format": "json", "hours": 2}, timeout=15)
    respuesta.raise_for_status()
    return respuesta.json() if respuesta.content else []


def _ultimas(informes):
    """El informe más nuevo de cada aeropuerto argentino."""
    ultimos = {}
    for informe in informes:
        try:
            codigo, hora = informe["icaoId"], float(informe["obsTime"])
            limpio = {"codigo": codigo, "hora": hora, "lat": float(informe["lat"]), "lon": float(informe["lon"]),
                      "fenomenos": str(informe.get("wxString") or ""), "cielo": str(informe.get("cover") or ""),
                      **{k: float(informe[k]) if isinstance(informe.get(k), (int, float)) else None for k in ("temp", "dewp", "wspd", "wgst", "altim")}}
        except (KeyError, TypeError, ValueError):
            continue
        if codigo in AEROPUERTOS and (codigo not in ultimos or ultimos[codigo]["hora"] < hora):
            ultimos[codigo] = limpio
    return list(ultimos.values())


def _renovar():
    try:
        cache.set(CLAVE, (time.time(), _ultimas(_bajar())), EDAD_MAXIMA)
    except (requests.RequestException, ValueError, TypeError) as error:
        log.warning("Sin observaciones nuevas de aeropuertos: %s", error)


def pedir():
    """Empieza a buscar datos nuevos si hacen falta. Devuelve el hilo solo cuando conviene esperarlo."""
    guardado = cache.get(CLAVE)
    edad = time.time() - guardado[0] if guardado else None
    # cache.add deja pasar a uno solo y, si el servicio falla, no insiste durante un minuto.
    if (edad is not None and edad <= FRESCO) or not cache.add(CLAVE + ":renovando", 1, 60):
        return None
    hilo = threading.Thread(target=_renovar, daemon=True)
    hilo.start()
    return hilo if edad is None or edad > VIEJO else None


def _km(lat1, lon1, lat2, lon2):
    return 111.2 * math.hypot(lat1 - lat2, (lon1 - lon2) * math.cos(math.radians((lat1 + lat2) / 2)))


def cercana(lat, lon, hilo=None):
    """La medición reciente del aeropuerto más cercano, o None."""
    if hilo:
        hilo.join(ESPERA)
    _, estaciones = cache.get(CLAVE) or (0, [])
    ahora = timezone.now().timestamp()
    candidatas = [(_km(lat, lon, e["lat"], e["lon"]), e["codigo"], e) for e in estaciones if -600 <= ahora - e["hora"] <= EDAD_MAXIMA]
    distancia, _, estacion = min(candidatas, default=(math.inf, "", None))
    return estacion if distancia <= DISTANCIA_MAXIMA else None


def tiempo_presente(fenomenos):
    """'-TSRA' pasa a (clima, texto, si llueve). None si no hay lluvia, nieve, tormenta ni niebla."""
    hallados = [m.groups() for m in map(_FENOMENO.match, fenomenos.split()) if m and any(m.groups()[1:])]
    sobre = [(fuerza or "", forma or "", que) for fuerza, forma, que in hallados if fuerza != "VC"]
    caidas = "".join(que for _, _, que in sobre)
    fuerte, debil = any(f == "+" for f, _, q in sobre if q), any(f == "-" for f, _, q in sobre if q)
    llueve = any(x in caidas for x in ("RA", "DZ")) or any(forma == "SH" and not que for _, forma, que in sobre)
    if "TS" in (forma for _, forma, _ in sobre):
        if "GR" in caidas or "GS" in caidas:
            return "granizo", "Tormenta con granizo", True
        return ("tormenta", "Tormenta con lluvia fuerte" if fuerte else "Tormenta con lluvia", True) if llueve else ("tormenta", "Tormenta eléctrica", False)
    if "GR" in caidas:
        return "granizo", "Granizo", True
    if any(x in caidas for x in ("SN", "SG", "PL", "GS")):
        return "nieve", "Lluvia y nieve" if llueve else "Nieve", llueve
    if llueve:
        if "RA" not in caidas and "DZ" in caidas:
            return "lluvia", "Llovizna", True
        return "lluvia", "Lluvia fuerte" if fuerte else "Lluvia débil" if debil else "Lluvia", True
    if any(fuerza == "VC" and forma == "TS" for fuerza, forma, _ in hallados):
        return "tormenta", "Tormenta en las cercanías", False
    # Los bancos de niebla sueltos (MI, BC, PR) no alcanzan para decir que hay niebla.
    if any("FG" in que and forma in ("", "FZ") for _, forma, que in sobre):
        return "niebla", "Niebla", False
    return None


def _codigo_de_cielo(cielo, previsto):
    if cielo in ("BKN", "OVC", "OVX"):
        return 3
    if cielo in ("FEW", "SCT"):
        return {"FEW": 1, "SCT": 2}[cielo]
    # CAVOK y similares solo descartan nubes bajas: las altas las aporta el pronóstico.
    return previsto if previsto in (0, 1, 2, 3) else 2


def aplicar(datos, estacion, codigo_previsto, es_dia):
    """Cambia "Ahora" del pronóstico por lo medido en el aeropuerto."""
    ahora = datos["ahora"]
    datos["llueve"] = False
    if not estacion:
        ahora["fuente"] = "Estimación del pronóstico: sin medición reciente cerca"
        return datos
    temp, rocio, viento, rafaga = (estacion[k] for k in ("temp", "dewp", "wspd", "wgst"))
    if temp is not None:
        ahora["sensacion"] = round(ahora["sensacion"] + temp - ahora["temp"])
        ahora["temp"] = round(temp)
        datos["max"], datos["min"] = max(datos["max"], ahora["temp"]), min(datos["min"], ahora["temp"])
        if rocio is not None:
            vapor = [math.exp(17.625 * t / (243.04 + t)) for t in (rocio, temp)]
            ahora["humedad"] = min(100, round(100 * vapor[0] / vapor[1]))
    if viento is not None:  # Viene en nudos. Sin ráfagas informadas se deja, como mínimo, el viento.
        ahora["viento"] = round(viento * 1.852)
        ahora["rafagas"] = round(rafaga * 1.852) if rafaga is not None else ahora["rafagas"] if ahora["rafagas"] == SIN_DATO else max(ahora["rafagas"], ahora["viento"])
    if estacion["altim"] is not None:
        ahora["presion"] = round(estacion["altim"])

    presente = tiempo_presente(estacion["fenomenos"])
    if presente:
        clima, condicion, datos["llueve"] = presente
    else:
        codigo = _codigo_de_cielo(estacion["cielo"], codigo_previsto)
        clima = clima_de(codigo, es_dia, (rafaga or 0) * 1.852)
        condicion = nombre_de(clima, codigo)
    hora = timezone.localtime(datetime.fromtimestamp(estacion["hora"], tz.utc))
    lugar = AEROPUERTOS[estacion["codigo"]]
    ahora.update({
        "clima": clima, "condicion": condicion, "icono": ICONOS[clima], "fondo": fondo(clima),
        "fuente": f"Observado en {'' if lugar == 'Aeroparque' else 'el aeropuerto de '}{lugar} a las {hora.hour}:{hora:%M}",
    })
    return datos
