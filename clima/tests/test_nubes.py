import json
import os
import tempfile
import time
from pathlib import Path
from unittest import mock

import requests
from django.test import SimpleTestCase, TestCase, override_settings

from clima.servicios import geometria, nubes


def respuesta(n=nubes.COLUMNAS * nubes.FILAS):
    punto = {"hourly": {"time": ["2026-12-30T03:00", "2026-12-30T04:00"], "cloud_cover": [100, None], "precipitation_probability": [30, 0]}}
    return mock.Mock(json=lambda: [punto] * n, raise_for_status=lambda: None)


class Proyeccion(SimpleTestCase):
    def test_ida_y_vuelta(self):
        for lugar in ((-32.95, -60.64), (-54.8, -68.3), (-24.79, -65.41)):
            lat, lon = geometria.a_coordenadas(*geometria.a_porcentaje(*lugar))
            self.assertAlmostEqual(lat, lugar[0], delta=0.03)
            self.assertAlmostEqual(lon, lugar[1], delta=0.03)


class Nubes(TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        ajustes = override_settings(CARPETA_SATELITE=Path(carpeta.name))
        ajustes.enable()
        self.addCleanup(ajustes.disable)
        nubes._ultimo_intento = 0

    def test_guarda_y_no_vuelve_a_pedir(self):
        with mock.patch.object(nubes.requests, "get", return_value=respuesta()) as pedir:
            datos = self.client.get("/satelite/nubes.json").json()
            self.client.get("/satelite/nubes.json")
        self.assertEqual(pedir.call_count, 1)
        self.assertEqual((datos["horas"][0], len(datos["nubes"]), len(datos["nubes"][0])), ("2026-12-30T03:00:00-03:00", 2, 240))
        self.assertEqual((datos["nubes"][1][0], datos["lluvia"][0][0]), (0, 30))

    def test_si_falla_no_insiste(self):
        with mock.patch.object(nubes.requests, "get", side_effect=requests.ConnectionError) as pedir:
            codigos = [self.client.get("/satelite/nubes.json").status_code for _ in range(3)]
        self.assertEqual((codigos, pedir.call_count), ([503] * 3, 1))

    def test_usa_lo_guardado_si_falla_pero_no_si_es_muy_viejo(self):
        ruta = nubes._ruta()
        ruta.write_text(json.dumps({"horas": []}), encoding="utf-8")
        with mock.patch.object(nubes.requests, "get", return_value=respuesta(3)):  # respuesta incompleta
            for horas, codigo in ((4, 200), (13, 503)):
                os.utime(ruta, (time.time() - horas * 3600,) * 2)
                self.assertEqual(self.client.get("/satelite/nubes.json").status_code, codigo)
