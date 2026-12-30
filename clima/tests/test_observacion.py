"""El "Ahora" sale de lo medido en el aeropuerto; el caso base es la tormenta de Rosario del 30/12/2026."""
import time
from datetime import timedelta
from unittest import mock

import requests
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from clima.models import Aviso
from clima.servicios import observacion, pronostico

from .apoyo import pronostico as datos_pronostico


def informe(minutos=33, **cambios):
    return {"icaoId": "SAAR", "obsTime": time.time() - minutos * 60, "lat": -32.918, "lon": -60.782, "temp": 24, "dewp": 22, "wspd": 15, "wgst": 26,
            "altim": 1002, "wxString": "-TSRA", "cover": "SCT", **cambios}


class Fenomenos(SimpleTestCase):
    def test_traduccion(self):
        casos = {"-TSRA": ("tormenta", "Tormenta con lluvia", True), "+TSRA BR": ("tormenta", "Tormenta con lluvia fuerte", True), "TS": ("tormenta", "Tormenta eléctrica", False),
                 "VCTS": ("tormenta", "Tormenta en las cercanías", False), "VCTS -RA": ("lluvia", "Lluvia débil", True), "TSRAGR": ("granizo", "Tormenta con granizo", True),
                 "-RA": ("lluvia", "Lluvia débil", True), "+SHRA": ("lluvia", "Lluvia fuerte", True), "RA": ("lluvia", "Lluvia", True), "-DZ BR": ("lluvia", "Llovizna", True),
                 "SN": ("nieve", "Nieve", False), "-RASN": ("nieve", "Lluvia y nieve", True), "FG": ("niebla", "Niebla", False),
                 "BCFG": None, "VCFG": None, "VCSH": None, "BR": None, "HZ": None, "": None, "<script>": None}
        for texto, esperado in casos.items():
            self.assertEqual(observacion.tiempo_presente(texto), esperado, texto)


class Eleccion(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def cercana(self, lat, lon, *informes):
        cache.set(observacion.CLAVE, (time.time(), observacion._ultimas(informes)), 600)
        return observacion.cercana(lat, lon)

    def test_elige_la_mas_nueva_y_descarta_lo_lejano_y_lo_viejo(self):
        elegida = self.cercana(-32.95, -60.64, informe(90 - 5, wxString="TS"), informe(), informe(60, wxString=""))
        self.assertEqual(elegida["fenomenos"], "-TSRA")
        self.assertIsNone(self.cercana(-31.43, -62.08, informe()))   # San Francisco, a 200 km.
        self.assertIsNone(self.cercana(-32.95, -60.64, informe(95)))

    def test_ignora_informes_incompletos(self):
        self.assertEqual(observacion._ultimas([{}, None, informe(lat=None), informe(icaoId="SCEL"), informe(obsTime="x")]), [])
        self.assertIsNone(observacion._ultimas([informe(temp=None, wspd="VRB")])[0]["wspd"])

    def test_si_el_servicio_falla_no_insiste(self):
        with mock.patch.object(observacion, "_bajar", side_effect=requests.ConnectionError) as bajar:
            for _ in range(3):
                self.assertIsNone(observacion.cercana(-32.95, -60.64, observacion.pedir()))
        self.assertEqual(bajar.call_count, 1)

    def test_espera_solo_si_lo_guardado_es_viejo(self):
        with mock.patch.object(observacion.threading, "Thread"):
            for edad, espera in ((10, False), (600, False), (1500, True)):
                cache.clear()
                cache.set(observacion.CLAVE, (time.time() - edad, []), 600)
                self.assertEqual(observacion.pedir() is not None, espera, edad)


class Pantalla(TestCase):
    def setUp(self):
        cache.clear()

    def pagina(self, informes, lluvia=None, ciudad="rosario"):
        with mock.patch.object(pronostico, "_datos", return_value=datos_pronostico(lluvia=lluvia, codigo=3)), mock.patch.object(observacion, "_bajar", return_value=informes):
            return self.client.get("/", {"ciudad": ciudad})

    def alerta(self, nivel):
        ahora = timezone.now()
        Aviso.objects.create(enlace="https://x/1", tipo="alerta", evento="Tormentas", nivel=nivel, emitido=ahora, inicio=ahora, vence=ahora + timedelta(hours=3),
                             poligonos=[[[-34, -62], [-34, -60], [-32, -60], [-32, -62]]])

    def test_llueve_en_rosario_y_el_pronostico_decia_nublado(self):
        r = self.pagina([informe()])
        ahora = r.context["datos"]["ahora"]
        self.assertEqual((ahora["condicion"], ahora["temp"], ahora["rafagas"], ahora["presion"], ahora["humedad"]), ("Tormenta con lluvia", 24, 48, 1002, 89))
        self.assertRegex(ahora["fuente"], r"^Observado en el aeropuerto de Rosario a las \d{1,2}:\d\d$")
        for texto in ("fondos/tormenta.webp", "Ahora: tormenta con lluvia", "no la había previsto"):
            self.assertContains(r, texto)
        for texto in ("Sin lluvia prevista", "Sin lluvia en las próximas"):
            self.assertNotContains(r, texto)

    def test_con_tormenta_no_dice_que_alcanza_un_paraguas(self):
        r = self.pagina([informe()], lluvia={16: 1})
        self.assertContains(r, "Lluvia débil entre las 15 y las 16 h. Quedate bajo techo mientras haya rayos.")
        self.assertNotContains(r, "Con un paraguas alcanza")

    def test_sin_medicion_queda_el_pronostico_y_lo_aclara(self):
        for informes in ([], [informe(200)]):
            cache.clear()
            r = self.pagina(informes)
            self.assertEqual(r.context["datos"]["ahora"]["condicion"], "Nublado")
            self.assertContains(r, "Estimación del pronóstico: sin medición reciente cerca")

    def test_el_cielo_medido_manda_sobre_el_previsto(self):
        r = self.pagina([informe(wxString=None, cover="FEW", wgst=None)])
        self.assertEqual(r.context["datos"]["ahora"]["condicion"], "Soleado")
        self.assertContains(r, "Sin lluvia prevista")

    def test_con_alerta_naranja_no_tranquiliza(self):
        self.alerta(2)
        for informes in ([], [informe()]):
            cache.clear()
            r = self.pagina(informes, lluvia={16: 1})
            self.assertEqual(r.context["datos"]["resumen"]["titulo"], "Alerta naranja: tormentas")
            self.assertContains(r, "Pronóstico: lluvia débil entre las 15 y las 16 h.")
            self.assertNotContains(r, "Con un paraguas alcanza")

    def test_con_alerta_amarilla_sigue_el_consejo(self):
        self.alerta(1)
        self.assertContains(self.pagina([], lluvia={16: 1}), "Con un paraguas alcanza")
