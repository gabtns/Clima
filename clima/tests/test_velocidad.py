"""Lo que se guarda para responder rápido no puede mostrar datos vencidos."""
import os
import tempfile
import time
from datetime import timedelta
from pathlib import Path
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from clima.models import Aviso
from clima.servicios import presentacion, pronostico, satelite

from .apoyo import sin_aeropuertos


class HiloDirecto:
    """Reemplaza a threading.Thread: ejecuta en el momento."""

    def __init__(self, target, args=(), daemon=None):
        self.start = lambda: target(*args)


class Pronostico(SimpleTestCase):
    def setUp(self):
        cache.clear()
        sin_aeropuertos(self)

    def test_muestra_lo_guardado_y_renueva_una_vez(self):
        with mock.patch.object(pronostico, "_pedir", side_effect=["viejo", "nuevo"]) as pedir, mock.patch.object(pronostico.threading, "Thread", HiloDirecto):
            self.assertEqual([pronostico._datos(-32, -60) for _ in range(2)], ["viejo", "viejo"])
            self.assertEqual(pedir.call_count, 1)
            cache.set(pronostico._clave(-32, -60), (time.time() - 700, "viejo"), 60)
            self.assertEqual([pronostico._datos(-32, -60) for _ in range(3)], ["viejo", "nuevo", "nuevo"])
            self.assertEqual(pedir.call_count, 2)

    def test_si_no_puede_renovar_sigue_con_lo_guardado(self):
        cache.set(pronostico._clave(-32, -60), (time.time() - 700, "viejo"), 60)
        with mock.patch.object(pronostico, "_pedir", side_effect=pronostico.ErrorPronostico("x")) as pedir, mock.patch.object(pronostico.threading, "Thread", HiloDirecto):
            self.assertEqual([pronostico._datos(-32, -60) for _ in range(2)], ["viejo", "viejo"])
            self.assertEqual(pedir.call_count, 1)


class Satelite(SimpleTestCase):
    def test_solo_espera_si_la_imagen_es_vieja(self):
        with tempfile.TemporaryDirectory() as carpeta, override_settings(CARPETA_SATELITE=Path(carpeta)), \
                mock.patch.dict(satelite._ultimo_intento, clear=True), mock.patch.object(satelite, "_actualizar") as actualizar, \
                mock.patch.object(satelite.threading, "Thread") as hilo:
            ruta = satelite._ruta("color")
            self.assertIsNone(satelite.obtener("color"))
            actualizar.assert_called_once_with("color", esperar=True)
            ruta.write_bytes(b"x")
            self.assertEqual(satelite.obtener("color"), ruta)
            self.assertEqual((actualizar.call_count, hilo.call_count), (1, 1))  # Reciente: se renueva aparte.
            os.utime(ruta, (0, time.time() - 3 * 3600))
            satelite.obtener("color")
            self.assertEqual((actualizar.call_count, hilo.call_count), (2, 1))


class Alertas(TestCase):
    def test_una_alerta_nueva_aparece_al_vencer_lo_guardado(self):
        cache.clear()
        ahora = timezone.now()
        self.assertEqual(presentacion.vigentes(), [])
        Aviso.objects.create(enlace="https://x/1", tipo="alerta", evento="Tormentas", nivel=2, emitido=ahora, inicio=ahora, vence=ahora + timedelta(hours=3),
                             poligonos=[[[-34, -62], [-34, -60], [-32, -60], [-32, -62]]])
        self.assertLessEqual(presentacion.SEGUNDOS, 20)
        cache.delete("tarjetas")
        self.assertTrue(presentacion.vigentes()[0]["zona"].startswith("Rosario, San Nicol"))
        self.assertEqual((len(presentacion.vigentes_en(-32.95, -60.64)), presentacion.vigentes_en(-24.79, -65.41)), (1, []))
