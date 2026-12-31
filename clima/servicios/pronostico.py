"""Pronóstico de Open-Meteo, traducido a lo que muestra la pantalla."""
import logging
import threading
import time
from datetime import datetime

import requests
from django.core.cache import cache

from clima.models import Aviso

from . import respaldo
from .presentacion import ICONOS, fondo

log = logging.getLogger(__name__)

URL = "https://api.open-meteo.com/v1/forecast"
URL_LUGARES = "https://geocoding-api.open-meteo.com/v1/search"
FRESCO, DESCARTAR = 600, 1800  # Segundos: en el medio se muestra lo guardado mientras se busca lo nuevo.
SIN_DATO = "–"
PAUSA = 600  # Segundos sin insistirle a Open-Meteo después de una falla.
ZONA = "America/Argentina/Buenos_Aires"
RAFAGA_FUERTE = 60  # km/h: desde acá, sin lluvia, se muestra como día ventoso.

# Intensidad de la lluvia. Los límites son propios de la app, no del SMN: cambialos acá.
LIMITES_HORA = (2, 15, 30)   # mm por hora
LIMITES_DIA = (10, 30, 60)   # mm por día
INTENSIDAD = [("Sin lluvia", "transparent"), ("Débil", "#2FA37C"), ("Moderada", "#FFD23F"), ("Fuerte", "#F58A2C"), ("Muy fuerte", "#E23744")]
AVISO = [("#CFE9FA", "#0B1B2B"), ("#BFE8D8", "#0B1B2B"), ("#FFD23F", "#0B1B2B"), ("#F58A2C", "#0B1B2B"), ("#C9202F", "#FFFFFF")]
CONSEJOS = ["", "Con un paraguas alcanza.", "Llevá paraguas y salí con tiempo.",
            "Evitá viajes que puedan esperar y no cruces calles anegadas.",
            "Quedate en un lugar cerrado y seguí las indicaciones oficiales."]
NOMBRES = {"soleado": "Soleado", "parcial": "Parcialmente nublado", "nublado": "Nublado", "lluvia": "Lluvia",
           "tormenta": "Tormenta", "granizo": "Tormenta con granizo", "nieve": "Nieve", "niebla": "Niebla",
           "viento": "Ventoso", "noche": "Cielo despejado"}
DIAS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
DIAS_LARGOS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]


class ErrorPronostico(Exception):
    pass


def clima_de(codigo, es_dia=True, rafaga=0):
    """Código WMO a tipo de clima (y, con él, a la imagen de fondo)."""
    if codigo in (96, 99):
        return "granizo"
    if codigo == 95:
        return "tormenta"
    if 71 <= codigo <= 77 or codigo in (85, 86):
        return "nieve"
    if 51 <= codigo <= 67 or 80 <= codigo <= 82:
        return "lluvia"
    if codigo in (45, 48):
        return "niebla"
    if rafaga and rafaga >= RAFAGA_FUERTE:
        return "viento"
    if codigo == 3:
        return "nublado"
    if not es_dia:
        return "noche"
    return "parcial" if codigo == 2 else "soleado"


def nombre_de(clima, codigo):
    return "Algo nublado" if clima == "noche" and codigo == 2 else NOMBRES[clima]


def intensidad(mm, limites):
    if mm <= 0:
        return 0
    return 1 + sum(mm >= limite for limite in limites[:2]) + (mm > limites[2])


def coma(numero):
    return f"{numero:g}".replace(".", ",")


def _pedir(url, params, error):
    try:
        respuesta = requests.get(url, params=params, timeout=10)
        respuesta.raise_for_status()
        return respuesta.json()
    except (requests.RequestException, ValueError) as causa:
        rechazo = getattr(causa, "response", None)
        log.warning("%s: %s %s", error, type(causa).__name__, f"{rechazo.status_code} {rechazo.text[:200]}" if rechazo is not None else "")
        raise ErrorPronostico(error) from causa


def _clave(lat, lon):
    return f"pronostico:{lat:.2f}:{lon:.2f}"


def guardado(lat, lon):
    return _clave(lat, lon) in cache


def _de_open_meteo(lat, lon):
    return _pedir(URL, {
        "latitude": f"{lat:.2f}", "longitude": f"{lon:.2f}", "timezone": ZONA, "forecast_days": 7,
        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,is_day,weather_code,wind_speed_10m,wind_gusts_10m,pressure_msl",
        "hourly": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,is_day,wind_speed_10m,wind_gusts_10m,pressure_msl",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum",
    }, "No pudimos obtener el pronóstico")


def _descargar(lat, lon):
    try:
        if cache.get("open-meteo:pausa"):
            raise ErrorPronostico("No pudimos obtener el pronóstico")
        datos = _de_open_meteo(lat, lon)
    except ErrorPronostico as falla:
        cache.add("open-meteo:pausa", 1, PAUSA)
        try:
            datos = respaldo.descargar(lat, lon)
        except (requests.RequestException, ValueError, KeyError, TypeError, IndexError) as error:
            log.warning("Tampoco respondió el pronóstico de respaldo: %s", error)
            raise falla
    cache.set(_clave(lat, lon), (time.time(), datos), DESCARTAR)
    return datos


def _renovar(lat, lon):
    try:
        _descargar(lat, lon)
    except ErrorPronostico as error:
        log.warning("Se sigue mostrando el pronóstico guardado: %s", error)


def _datos(lat, lon):
    guardados = cache.get(_clave(lat, lon))
    if guardados is None:
        return _descargar(lat, lon)
    momento, datos = guardados
    # cache.add deja pasar a uno solo: no se pide dos veces lo mismo.
    if time.time() - momento > FRESCO and cache.add(_clave(lat, lon) + ":renovando", 1, 60):
        threading.Thread(target=_renovar, args=(lat, lon), daemon=True).start()
    return datos


def interpretar(datos):
    ahora_dato, h, d = datos["current"], datos["hourly"], datos["daily"]
    ahora = datetime.fromisoformat(ahora_dato["time"])
    desde = h["time"].index(ahora.strftime("%Y-%m-%dT%H:00"))

    def valores(origen, i=None, mm=0):
        v = (lambda campo: origen[campo]) if i is None else (lambda campo: origen[campo][i])
        # Igual que la lluvia, el código de cada hora describe la hora anterior: el ícono sale del siguiente.
        codigo = v("weather_code") if i is None else origen["weather_code"][i + 1]
        clima = clima_de(codigo, v("is_day"), v("wind_gusts_10m"))
        if mm and clima not in ("lluvia", "tormenta", "granizo", "nieve"):
            clima = "lluvia"
        return {
            "temp": round(v("temperature_2m")), "sensacion": round(v("apparent_temperature")),
            "humedad": round(v("relative_humidity_2m")), "viento": round(v("wind_speed_10m")),
            "rafagas": SIN_DATO if v("wind_gusts_10m") is None else round(v("wind_gusts_10m")), "presion": round(v("pressure_msl")),
            "clima": clima, "condicion": nombre_de(clima, codigo), "icono": ICONOS[clima], "fondo": fondo(clima),
        }

    horas = []
    for i in range(desde, desde + 24):
        cuando = datetime.fromisoformat(h["time"][i])
        # Open-Meteo informa la lluvia caída durante la hora anterior: la de 15 a 16 está en el dato de las 16.
        mm = round(h["precipitation"][i + 1] or 0, 1)
        nivel = intensidad(mm, LIMITES_HORA)
        hora = valores(ahora_dato) if i == desde else valores(h, i, mm)
        hora.update({
            "hora": cuando.hour, "etiqueta": "Ahora" if i == desde else str(cuando.hour), "mm": mm, "mm_texto": coma(mm) if mm else "",
            "nivel": nivel, "intensidad": INTENSIDAD[nivel][0], "color": INTENSIDAD[nivel][1], "nueva_fecha": cuando.hour == 0 and i != desde,
            "fuente": "Pronóstico",
            "momento": f"{DIAS_LARGOS[cuando.weekday()]} {cuando.day} de {MESES[cuando.month - 1]}, " + ("ahora" if i == desde else f"{cuando.hour} h"),
        })
        horas.append(hora)
    tope = max(10, *(x["mm"] for x in horas))
    for x in horas:
        x["alto"] = max(4, round(x["mm"] / tope * 150)) if x["mm"] else 0

    dias = []
    for i, fecha in enumerate(d["time"]):
        cuando = datetime.fromisoformat(fecha)
        mm = round(d["precipitation_sum"][i] or 0, 1)
        nivel = intensidad(mm, LIMITES_DIA)
        clima = clima_de(d["weather_code"][i])
        que = "Nieve" if clima == "nieve" else "Lluvia"
        dias.append({
            "dia": "Hoy" if i == 0 else f"{DIAS[cuando.weekday()]} {cuando.day}", "icono": ICONOS[clima], "condicion": NOMBRES[clima],
            "max": round(d["temperature_2m_max"][i]), "min": round(d["temperature_2m_min"][i]), "mm": coma(mm),
            "texto": f"{que} {INTENSIDAD[nivel][0].lower()}" if nivel else "Sin lluvia", "color": INTENSIDAD[nivel][1],
            "ancho": min(100, round(mm / 80 * 100)) if mm < 80 else 100,
        })

    return {"ahora": horas[0], "horas": horas, "dias": dias, "max": dias[0]["max"], "min": dias[0]["min"],
            "respaldo": bool(datos.get("respaldo")), "hay_lluvia": any(x["mm"] for x in horas), "resumen": _resumen(horas)}


def _resumen(horas):
    """La franja más intensa de las próximas 24 horas, en una frase."""
    nivel = max(x["nivel"] for x in horas)
    color, tinta = AVISO[nivel]
    if not nivel:
        return {"nivel": 0, "titulo": "Sin lluvia prevista en las próximas 24 horas", "texto": "", "color": color, "tinta": tinta, "icono": ICONOS[horas[0]["clima"]]}
    inicio = next(i for i, x in enumerate(horas) if x["nivel"] == nivel)
    fin = inicio
    while fin + 1 < len(horas) and horas[fin + 1]["nivel"] == nivel:
        fin += 1
    nieva = horas[inicio]["clima"] == "nieve"
    que = {"nieve": "Nevada", "tormenta": "Tormenta con lluvia", "granizo": "Tormenta con lluvia"}.get(horas[inicio]["clima"], "Lluvia")
    desde, hasta = horas[inicio]["hora"], (horas[fin]["hora"] + 1) % 24
    manana = "mañana " if any(x["nueva_fecha"] for x in horas[: inicio + 1]) else ""
    franja = f"a partir de ahora y hasta las {hasta} h" if inicio == 0 else f"{manana}entre las {desde} y las {hasta} h"
    return {
        "nivel": nivel, "titulo": f"{que} {INTENSIDAD[nivel][0].lower()} {franja}", "color": color, "tinta": tinta,
        "texto": "Manejá despacio: puede haber hielo en la ruta." if nieva else CONSEJOS[nivel],
        "icono": ICONOS["atencion"] if nivel >= 3 else ICONOS[horas[inicio]["clima"]],
    }


def con_lo_que_pasa(datos, alertas):
    """Ajusta la frase de resumen: no puede contradecir la lluvia medida ni quitarle peso a una alerta."""
    resumen = datos["resumen"]
    if datos.get("llueve"):
        previsto = resumen["titulo"] if resumen["nivel"] else "El pronóstico no la había previsto y no indica cuánto va a durar"
        color, tinta = AVISO[max(1, resumen["nivel"])]
        if datos["ahora"]["clima"] in ("tormenta", "granizo"):
            resumen["texto"] = "Quedate bajo techo mientras haya rayos."
        resumen.update({"titulo": f"Ahora: {datos['ahora']['condicion'].lower()}", "texto": f"{previsto}. {resumen['texto']}".strip(),
                        "color": color, "tinta": tinta, "icono": datos["ahora"]["icono"]})
    grave = next((a for a in alertas if a["inmediato"] or a["nivel"] >= Aviso.NARANJA), None)
    if grave:
        frase = previsto if datos.get("llueve") else resumen["titulo"]
        resumen.update({"titulo": f"{grave['etiqueta']}: {grave['titulo'].lower()}", "color": grave["color"], "tinta": grave["tinta"], "icono": ICONOS["atencion"],
                        "texto": f"{grave['vigencia']}. Seguí las indicaciones oficiales. Pronóstico: {frase[:1].lower() + frase[1:]}."})
    return datos


def obtener(lat, lon, medicion=lambda: None):
    from . import observacion  # Acá para no importarse mutuamente.
    try:
        crudos = _datos(lat, lon)
        datos = interpretar(crudos)
        return observacion.aplicar(datos, medicion(), crudos["current"]["weather_code"], crudos["current"]["is_day"])
    except (KeyError, ValueError, IndexError, TypeError) as causa:
        raise ErrorPronostico("El pronóstico llegó incompleto") from causa


def buscar_lugares(texto):
    clave = "lugares:" + texto.lower().encode("utf-8").hex()[:180]
    lugares = cache.get(clave)
    if lugares is None:
        datos = _pedir(URL_LUGARES, {"name": texto, "count": 6, "language": "es", "countryCode": "AR"}, "No pudimos buscar la localidad")
        lugares = [{"nombre": r["name"], "provincia": r.get("admin1", "").replace("Provincia de ", "").replace("Provincia del ", ""),
                    "departamento": r.get("admin2", ""), "lat": round(r["latitude"], 2), "lon": round(r["longitude"], 2)}
                   for r in datos.get("results", [])]
        cache.set(clave, lugares, 86400)
    return lugares
