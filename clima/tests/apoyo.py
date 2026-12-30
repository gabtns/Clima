import base64
import os
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

ARG = ZoneInfo("America/Argentina/Buenos_Aires")
AHORA = datetime(2026, 12, 30, 2, 45, tzinfo=ARG)  # Momento en que se tomaron los archivos de prueba.
INMEDIATO = "https://ssl.smn.gob.ar/feeds/CAP/avisocortoplazo/2026_12_30_0430_cap_es.xml"
ALERTA = "https://ssl.smn.gob.ar/feeds/CAP/xml_generados/CAP_28.xml"
ROSARIO, SAN_FRANCISCO, BUENOS_AIRES = (-32.95, -60.64), (-31.43, -62.28), (-34.61, -58.38)


def archivo(nombre):
    return (Path(__file__).parent / "datos" / nombre).read_bytes()


def sin_aeropuertos(prueba):
    """Las pruebas no salen a internet."""
    for parche in (mock.patch("clima.servicios.observacion._bajar", return_value=[]),
                   mock.patch("clima.servicios.respaldo._bajar", side_effect=requests.ConnectionError)):
        parche.start()
        prueba.addCleanup(parche.stop)


def b64(datos):
    return base64.urlsafe_b64encode(datos).decode().rstrip("=")


class Telefono:
    """Un dispositivo de mentira, con claves reales para poder descifrar lo que recibe."""

    def __init__(self, nombre="a"):
        self.clave, self.auth = ec.generate_private_key(ec.SECP256R1()), os.urandom(16)
        self.endpoint = f"https://fcm.googleapis.com/fcm/send/{nombre}"
        self.publica = self.clave.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)

    def json(self):
        return {"endpoint": self.endpoint, "keys": {"p256dh": b64(self.publica), "auth": b64(self.auth)}}


def vapid():
    clave = ec.generate_private_key(ec.SECP256R1())
    publica = clave.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return {"VAPID_PRIVADA": b64(clave.private_numbers().private_value.to_bytes(32, "big")), "VAPID_PUBLICA": b64(publica),
            "VAPID_CONTACTO": "mailto:prueba@example.com"}


def pronostico(inicio=datetime(2026, 12, 30), ahora="2026-12-30T14:45", lluvia=None, codigo=61):
    """Respuesta con la forma de Open-Meteo. lluvia: {índice de hora: mm}."""
    lluvia = lluvia or {}
    horas = [inicio + timedelta(hours=i) for i in range(168)]
    n = len(horas)
    return {
        "current": {"time": ahora, "temperature_2m": 25.6, "relative_humidity_2m": 88, "apparent_temperature": 28.8, "is_day": 1,
                    "weather_code": codigo, "wind_speed_10m": 28.2, "wind_gusts_10m": 47.5, "pressure_msl": 1006.1},
        "hourly": {"time": [h.strftime("%Y-%m-%dT%H:%M") for h in horas],
                   "temperature_2m": [20 + (h.hour % 12) / 2 for h in horas], "apparent_temperature": [21.0] * n, "relative_humidity_2m": [70] * n,
                   "precipitation": [lluvia.get(i, 0) for i in range(n)], "weather_code": [61 if lluvia.get(i + 1) else (0 if h.hour < 6 or h.hour > 20 else 2) for i, h in enumerate(horas)],
                   "is_day": [int(6 <= h.hour <= 20) for h in horas], "wind_speed_10m": [15.0] * n, "wind_gusts_10m": [30.0] * n, "pressure_msl": [1008.0] * n},
        "daily": {"time": [(inicio + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)], "weather_code": [63, 2, 0, 0, 95, 96, 3],
                  "temperature_2m_max": [26, 28, 31, 33, 30, 27, 26], "temperature_2m_min": [19, 17, 18, 20, 21, 19, 18],
                  "precipitation_sum": [98.6, 0, 0, 0, 42, 14, 3]},
    }
