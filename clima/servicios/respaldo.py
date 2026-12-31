"""
Pronóstico del Instituto Meteorológico de Noruega (MET Norway), para cuando Open-Meteo no responde.

Open-Meteo cuenta las consultas por dirección de internet, y en un hospedaje gratuito esa dirección se comparte
con otras apps: el cupo puede agotarse aunque esta app casi no lo use. Acá la respuesta se pasa a la forma de Open-Meteo.
"""
import json
import math
import os
import zlib
from datetime import datetime, timedelta, timezone as tz
from zoneinfo import ZoneInfo

import requests
from django.core.cache import cache
from django.utils import timezone

URL = "https://api.met.no/weatherapi/locationforecast/2.0/complete"
VIGENCIA = 1800  # Segundos: MET Norway pide no repetir la misma consulta antes.
ARG = ZoneInfo("America/Argentina/Buenos_Aires")


def _bajar(lat, lon):
    # MET Norway exige que cada app se identifique; en Render se usa la dirección pública del sitio.
    sitio = os.environ.get("RENDER_EXTERNAL_HOSTNAME")
    cabeceras = {"User-Agent": "ClimaArgentina/1.0" + (f" https://{sitio}" if sitio else "")}
    respuesta = requests.get(URL, params={"lat": f"{lat:.2f}", "lon": f"{lon:.2f}"}, headers=cabeceras, timeout=10)
    respuesta.raise_for_status()
    return respuesta.content


def _codigo(simbolo):
    """Símbolo de MET Norway a código WMO."""
    s = simbolo.split("_")[0]
    if "thunder" in s:
        return 95
    fuerza = 0 if s.startswith("light") else 2 if s.startswith("heavy") else 1
    if "snow" in s or "sleet" in s:
        return (71, 73, 75)[fuerza]
    if "rain" in s:
        return ((80, 81, 82) if "showers" in s else (61, 63, 65))[fuerza]
    return {"fog": 45, "cloudy": 3, "partlycloudy": 2, "fair": 1, "clearsky": 0}[s]


def _es_dia(lat, lon, momento):
    """Si el sol está sobre el horizonte."""
    utc = momento.astimezone(tz.utc)
    declinacion = math.radians(-23.44 * math.cos(2 * math.pi * (utc.timetuple().tm_yday + 10) / 365))
    angulo = math.radians(15 * (utc.hour + utc.minute / 60 - 12) + lon)
    la = math.radians(lat)
    return int(math.sin(la) * math.sin(declinacion) + math.cos(la) * math.cos(declinacion) * math.cos(angulo) > -0.0145)


def convertir(datos, lat, lon, ahora):
    """A la forma de Open-Meteo. No informa ráfagas para la Argentina: quedan en None."""
    horas, dias = [], {}
    for paso in datos["properties"]["timeseries"]:
        cuando = datetime.fromisoformat(paso["time"].replace("Z", "+00:00")).astimezone(ARG)
        d, x = paso["data"], paso["data"]["instant"]["details"]
        tramo, largo = (d["next_1_hours"], 1) if "next_1_hours" in d else (d.get("next_6_hours"), 6)
        if tramo is None:
            continue
        codigo, mm = _codigo(tramo["summary"]["symbol_code"]), tramo["details"].get("precipitation_amount") or 0
        if largo == 1 and cuando > ahora - timedelta(hours=1) and (not horas or cuando - horas[-1]["cuando"] == timedelta(hours=1)):
            horas.append({"cuando": cuando, "mm": mm, "weather_code": codigo, "is_day": _es_dia(lat, lon, cuando + timedelta(minutes=30)),
                          "temperature_2m": x["air_temperature"], "apparent_temperature": x.get("apparent_air_temperature", x["air_temperature"]),
                          "relative_humidity_2m": x["relative_humidity"], "wind_speed_10m": x["wind_speed"] * 3.6, "wind_gusts_10m": None,
                          "pressure_msl": x["air_pressure_at_sea_level"]})
        # Un tramo de 6 horas que cruza la medianoche se cuenta en el día donde cae su mitad.
        dia = dias.setdefault((cuando + timedelta(hours=largo / 2)).date().isoformat(), {"codigos": [], "temps": [], "mm": 0})
        dia["codigos"].append(codigo)
        dia["mm"] += mm
        dia["temps"] += [t for t in (x["air_temperature"], tramo["details"].get("air_temperature_max"), tramo["details"].get("air_temperature_min")) if t is not None]
    if len(horas) < 26:
        raise ValueError("MET Norway no trajo las próximas 24 horas")
    hoy = horas[0]["cuando"].date().isoformat()
    fechas = [f for f in sorted(dias) if f >= hoy][:7]
    campos = ("temperature_2m", "apparent_temperature", "relative_humidity_2m", "weather_code", "is_day", "wind_speed_10m", "wind_gusts_10m", "pressure_msl")
    return {
        "respaldo": True,
        "current": {"time": horas[0]["cuando"].strftime("%Y-%m-%dT%H:%M"), **{c: horas[0][c] for c in campos}},
        # Open-Meteo informa en cada hora la lluvia y el código de la hora anterior.
        "hourly": {"time": [h["cuando"].strftime("%Y-%m-%dT%H:%M") for h in horas], "precipitation": [0] + [h["mm"] for h in horas[:-1]],
                   **{c: [h[c] for h in horas] for c in campos}, "weather_code": [h["weather_code"] for h in horas[:1] + horas[:-1]]},
        "daily": {"time": fechas, "weather_code": [max(dias[f]["codigos"]) for f in fechas], "precipitation_sum": [dias[f]["mm"] for f in fechas],
                  "temperature_2m_max": [max(dias[f]["temps"]) for f in fechas], "temperature_2m_min": [min(dias[f]["temps"]) for f in fechas]},
    }


def descargar(lat, lon):
    clave = f"respaldo:{lat:.2f}:{lon:.2f}"
    comprimido = cache.get(clave)
    if comprimido is None:
        comprimido = zlib.compress(_bajar(lat, lon))
        cache.set(clave, comprimido, VIGENCIA)
    return convertir(json.loads(zlib.decompress(comprimido)), lat, lon, timezone.localtime(timezone.now(), ARG))
