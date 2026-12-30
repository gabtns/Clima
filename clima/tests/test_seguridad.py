import json
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from clima.models import Aviso, Suscripcion
from clima.servicios import notificaciones, pronostico

from .apoyo import Telefono, pronostico as datos_pronostico, sin_aeropuertos, vapid


@override_settings(**vapid())
class Seguridad(TestCase):
    def setUp(self):
        cache.clear()
        sin_aeropuertos(self)

    def activar(self, nombre="a", **cambios):
        datos = {"dispositivo": Telefono(nombre).json(), "lugar": "Rosario", "lat": -32.95, "lon": -60.64, "nivel": 2, **cambios}
        return self.client.post("/api/avisos/activar/", json.dumps(datos), content_type="application/json").status_code

    def test_datos_hostiles_no_rompen_la_api(self):
        for cambios in ({"lat": 10 ** 400}, {"lat": float("nan")}, {"lugar": "a\0"}, {"lugar": "\ud800"},
                        {"dispositivo": {**Telefono().json(), "endpoint": "https://fcm.googleapis.com:999999/x"}}):
            self.assertEqual(self.activar(**cambios), 400, str(cambios)[:60])
        self.assertEqual(self.activar(nivel=[1]), 200)  # Usa el nivel por defecto.

    def test_aviso_invalido_en_la_direccion(self):
        ahora = timezone.now()
        Aviso.objects.create(enlace="https://x/1", tipo="alerta", evento="Tormenta", nivel=2, emitido=ahora, inicio=ahora, vence=ahora + timedelta(hours=1))
        for valor in ("²", "9" * 60, "-1", "\0", "<script>"):
            self.assertEqual(self.client.get("/alertas/", {"aviso": valor}).status_code, 200, valor)

    def test_limite_de_dispositivos_nuevos(self):
        codigos = [self.activar(f"n{i}") for i in range(32)]
        self.assertEqual((codigos.count(200), codigos.count(429)), (30, 2))
        self.assertEqual(Suscripcion.objects.count(), 30)
        self.assertEqual(self.activar("n0"), 200)  # Los ya registrados siguen funcionando.

    def test_limite_de_consultas_al_pronostico(self):
        with mock.patch.object(pronostico, "_pedir", return_value=datos_pronostico()) as pedir:
            for i in range(65):
                ultima = self.client.get("/", {"lat": -30 - i / 100, "lon": -60})
            self.assertEqual((pedir.call_count, ultima.status_code), (60, 503))
            self.assertEqual(self.client.get("/", {"lat": -30, "lon": -60}).status_code, 200)  # Lo guardado no se limita.
            self.assertEqual(self.client.get("/", {"lat": -40, "lon": -60}, headers={"CF-Connecting-IP": "1.2.3.4"}).status_code, 200)

    def test_limite_de_intentos_en_el_admin(self):
        codigos = [self.client.post("/admin/login/", {"username": "a", "password": "b"}).status_code for _ in range(11)]
        self.assertEqual((codigos[9], codigos[10]), (200, 429))

    def test_cabeceras(self):
        r = self.client.get("/alertas/")
        self.assertIn("script-src 'self';", r["Content-Security-Policy"])
        self.assertEqual(r["X-Frame-Options"], "DENY")

    def test_solo_servidores_de_notificaciones_conocidos(self):
        for malo in ("http://fcm.googleapis.com/x", "https://localhost/x", "https://a@fcm.googleapis.com/x", "https://[mal/x"):
            self.assertFalse(notificaciones.endpoint_valido(malo), malo)

    def test_detecta_claves_vapid_mal_cargadas(self):
        self.assertTrue(notificaciones.configurado())
        otra = vapid()
        for cambio in ({"VAPID_PUBLICA": "0123456789abcdef0123456789abcdef"}, {"VAPID_PUBLICA": otra["VAPID_PUBLICA"]},
                       {"VAPID_PRIVADA": "ñ"}, {"VAPID_PRIVADA": ""}, {"VAPID_CONTACTO": "a@b.com"}):
            with override_settings(**cambio):
                self.assertFalse(notificaciones.configurado(), cambio)
