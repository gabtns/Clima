"""Si Open-Meteo rechaza los pedidos, el pronóstico sale de MET Norway."""
import json
from datetime import datetime, timedelta, timezone as tz
from unittest import mock

import requests
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from clima.servicios import pronostico, respaldo

from .apoyo import ARG, pronostico as datos_pronostico, sin_aeropuertos


def met(inicio, lluvia=None, simbolos=None):
    """60 horas de a una y después tramos de 6, como responde MET Norway."""
    lluvia, simbolos, serie = lluvia or {}, simbolos or {}, []
    base = inicio.astimezone(tz.utc).replace(minute=0, second=0, microsecond=0)
    momentos = [(base + timedelta(hours=i), 1) for i in range(60)] + [(base + timedelta(hours=60 + 6 * i), 6) for i in range(24)]
    for i, (cuando, largo) in enumerate(momentos):
        tramo = {"summary": {"symbol_code": simbolos.get(i, "partlycloudy_day")}, "details": {"precipitation_amount": lluvia.get(i, 0)}}
        if largo == 6:
            tramo["details"].update({"air_temperature_max": 31.0, "air_temperature_min": 15.0})
        serie.append({"time": cuando.strftime("%Y-%m-%dT%H:%M:%SZ"), "data": {f"next_{largo}_hours": tramo, "instant": {"details": {
            "air_temperature": 24.0, "apparent_air_temperature": 25.0, "relative_humidity": 55.0, "wind_speed": 10.0, "air_pressure_at_sea_level": 1012.0}}}})
    serie.append({"time": (momentos[-1][0] + timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ"), "data": {"instant": serie[0]["data"]["instant"]}})
    return {"properties": {"timeseries": serie}}


class Conversion(SimpleTestCase):
    ahora = datetime(2026, 12, 30, 15, 20, tzinfo=ARG)

    def test_la_lluvia_cae_en_su_hora_y_en_su_dia(self):
        crudos = respaldo.convertir(met(self.ahora, {2: 3.0, 3: 1.0, 60: 12}, {2: "rain", 3: "lightrainshowersandthunder_day", 60: "heavyrain"}), -32.95, -60.64, self.ahora)
        d = pronostico.interpretar(crudos)
        self.assertEqual([(h["etiqueta"], h["mm"], h["clima"]) for h in d["horas"][:5]],
                         [("Ahora", 0, "parcial"), ("16", 0, "parcial"), ("17", 3, "lluvia"), ("18", 1, "tormenta"), ("19", 0, "parcial")])
        self.assertEqual((d["ahora"]["temp"], d["ahora"]["viento"], d["ahora"]["rafagas"]), (24, 36, pronostico.SIN_DATO))
        self.assertEqual((len(d["horas"]), len(d["dias"])), (24, 7))
        self.assertEqual([(x["mm"], x["condicion"]) for x in d["dias"][:4]], [("4", "Tormenta"), ("0", "Parcialmente nublado"), ("0", "Parcialmente nublado"), ("12", "Lluvia")])

    def test_empieza_en_la_hora_actual_aunque_lo_guardado_sea_anterior(self):
        crudos = respaldo.convertir(met(self.ahora - timedelta(hours=2)), -32.95, -60.64, self.ahora)
        self.assertEqual(crudos["current"]["time"], "2026-12-30T15:00")

    def test_dia_y_noche(self):
        for hora, esperado in ((4, 0), (8, 1), (13, 1), (19, 1), (22, 0)):
            self.assertEqual(respaldo._es_dia(-32.95, -60.64, datetime(2026, 12, 30, hora, tzinfo=ARG)), esperado, hora)


class Cambio(TestCase):
    def setUp(self):
        cache.clear()
        sin_aeropuertos(self)

    def test_pasa_al_respaldo_no_insiste_y_vuelve(self):
        rechazo = requests.HTTPError(response=mock.Mock(status_code=429, text="Daily API request limit exceeded"))
        with mock.patch.object(pronostico.requests, "get", side_effect=rechazo) as get, \
                mock.patch.object(respaldo, "_bajar", return_value=json.dumps(met(timezone.now())).encode()) as bajar:
            with self.assertLogs("clima.servicios.pronostico", "WARNING") as registro:
                r = self.client.get("/?ciudad=rosario")
            self.assertContains(r, "MET Norway")
            self.assertIn("429 Daily API request limit", registro.output[0])
            self.assertEqual(self.client.get("/?ciudad=salta").status_code, 200)
            self.assertEqual((get.call_count, bajar.call_count), (1, 2))
        cache.clear()
        with mock.patch.object(pronostico, "_pedir", return_value=datos_pronostico()):
            self.assertContains(self.client.get("/?ciudad=rosario"), "Open-Meteo</a>")

    def test_si_fallan_los_dos_lo_dice(self):
        with mock.patch.object(pronostico, "_pedir", side_effect=pronostico.ErrorPronostico("No pudimos obtener el pronóstico")):
            self.assertContains(self.client.get("/?ciudad=rosario"), "No pudimos obtener el pronóstico", status_code=503)
