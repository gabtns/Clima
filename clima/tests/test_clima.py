import json
from datetime import timedelta
from unittest import mock

import http_ece
import requests
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from clima.models import Aviso, Envio, Estado, Suscripcion
from clima.servicios import geometria, lector, notificaciones, presentacion, pronostico, smn

from .apoyo import AHORA, ALERTA, ARG, BUENOS_AIRES, INMEDIATO, ROSARIO, SAN_FRANCISCO, Telefono, archivo, pronostico as datos_pronostico, sin_aeropuertos, vapid


def en(momento):
    return mock.patch("django.utils.timezone.now", return_value=momento)


class Respuesta:
    def __init__(self, contenido=b"", codigo=201):
        self.content, self.status_code, self.text, self.headers, self.reason = contenido, codigo, "", {}, ""

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


class LecturaSMN(TestCase):
    def test_corrige_las_horas_mal_etiquetadas_del_aviso_inmediato(self):
        with en(AHORA):
            a = smn.leer_cap(archivo("inmediato.xml"), INMEDIATO)
        self.assertEqual(a.emitido.astimezone(ARG).strftime("%H:%M"), "01:30")
        self.assertEqual(a.vence.astimezone(ARG).strftime("%H:%M"), "03:30")
        self.assertEqual((a.tipo, a.nivel, a.tornado), (Aviso.INMEDIATO, Aviso.NARANJA, False))

    def test_la_alerta_por_color_cae_en_la_franja_de_6_a_12(self):
        with en(AHORA):
            a = smn.leer_cap(archivo("alerta.xml"), ALERTA)
        self.assertEqual(a.inicio.astimezone(ARG).strftime("%H:%M"), "06:00")
        self.assertEqual(a.vence.astimezone(ARG).strftime("%H:%M"), "11:59")

    def test_una_alerta_leida_horas_despues_tambien_se_corrige(self):
        with en(AHORA + timedelta(hours=5)):
            a = smn.leer_cap(archivo("alerta.xml"), ALERTA)
        self.assertEqual(a.inicio.astimezone(ARG).hour, 6)

    def test_si_el_smn_corrige_la_hora_la_app_deja_de_restar(self):
        momento = AHORA.replace(hour=4, minute=31)
        with en(momento):
            Estado.guardar("lectura_inmediatos")
            a = smn.leer_cap(archivo("inmediato.xml"), INMEDIATO)
            self.assertEqual(a.vence.astimezone(ARG).strftime("%H:%M"), "06:30")
            b = smn.leer_cap(archivo("alerta.xml"), ALERTA)
        self.assertEqual(b.inicio.astimezone(ARG).hour, 9)

    def test_ignora_simulacros_y_cancelaciones(self):
        for viejo, nuevo in ((b"<status>Actual", b"<status>Exercise"), (b"<msgType>Update", b"<msgType>Cancel")):
            self.assertIsNone(smn.leer_cap(archivo("alerta.xml").replace(viejo, nuevo), ALERTA))

    def test_solo_sigue_enlaces_del_smn(self):
        self.assertEqual(smn.leer_canal(archivo("canal.xml")), [INMEDIATO, ALERTA])

    def test_lee_el_canal_aunque_llegue_como_pagina_web(self):
        item = '<div class="item"><div class="titulo">X</div><div class="link">\n<a href="%s" target="_blank">Ver XML CAP</a></div></div>'
        pagina = "<!DOCTYPE html>\n<html><body><h1>Servicio Meteorologico Nacional - RSS CAP</h1>%s</body></html>\n"
        completa = pagina % "".join(item % e for e in (INMEDIATO, ALERTA, "https://otro.example/x.xml"))
        self.assertEqual(smn.leer_canal(completa.encode()), [INMEDIATO, ALERTA])
        # Una página cortada, vacía o de error no puede dar por retiradas las alertas.
        for mala in (completa[:-30], pagina % "", pagina % '<div class="item"></div>', "<!DOCTYPE html><html>Mantenimiento</html>"):
            with self.assertRaises(smn.ErrorSMN):
                smn.leer_canal(mala.encode())

    def test_reconoce_aviso_rojo_y_tornado(self):
        xml = archivo("inmediato.xml").replace(b"AVISO NARANJA", b"AVISO ROJO").replace(b"RAFAGAS", b"POSIBLE TORNADO")
        with en(AHORA):
            a = smn.leer_cap(xml, INMEDIATO)
            t = presentacion.tarjeta([a])
        self.assertEqual((a.nivel, a.tornado), (Aviso.ROJO, True))
        self.assertEqual((t["clima"], t["pasos"]), ("tornado", presentacion.PASOS_TORNADO))


class Zonas(TestCase):
    def test_punto_en_poligono(self):
        with en(AHORA):
            alerta, aviso = smn.leer_cap(archivo("alerta.xml"), ALERTA), smn.leer_cap(archivo("inmediato.xml"), INMEDIATO)
        self.assertTrue(geometria.alcanza(*ROSARIO, alerta.poligonos))
        self.assertFalse(geometria.alcanza(*BUENOS_AIRES, alerta.poligonos, 5))
        self.assertTrue(geometria.alcanza(*SAN_FRANCISCO, aviso.poligonos))

    def test_margen_en_kilometros(self):
        cuadrado = [[[-33, -61], [-33, -60], [-32, -60], [-32, -61]]]
        self.assertFalse(geometria.alcanza(-32.5, -59.96, cuadrado))
        self.assertTrue(geometria.alcanza(-32.5, -59.96, cuadrado, 5))
        self.assertFalse(geometria.alcanza(-32.5, -59.90, cuadrado, 5))

    def test_textos(self):
        with en(AHORA):
            t = presentacion.tarjeta([smn.leer_cap(archivo("inmediato.xml"), INMEDIATO)])
            r = presentacion.tarjeta([smn.leer_cap(archivo("alerta.xml"), ALERTA)])
        self.assertEqual(t["titulo"], "Tormentas fuertes")
        self.assertEqual(t["detalle"], "Con lluvias intensas, ráfagas y ocasional caída de granizo")
        self.assertEqual(t["zona"], "Córdoba (Gral San Martin, Marcos Juarez, Rio Primero, Rio Segundo, San Justo, Union)")
        self.assertEqual(t["vigencia"], "Vigente hasta las 03:30")
        self.assertEqual(r["vigencia"], "Desde las 06:00 hasta las 12:00")
        self.assertTrue(r["zona"].startswith("Rosario"), r["zona"])
        self.assertEqual(len(r["pasos"]), 3)


@override_settings(**vapid())
class Notificaciones(TestCase):
    def setUp(self):
        self.reloj = en(AHORA)
        self.reloj.start()
        self.addCleanup(self.reloj.stop)
        self.telefono = Telefono()

    def suscribir(self, lugar=ROSARIO, nivel=Aviso.NARANJA, telefono=None):
        t = telefono or self.telefono
        k = t.json()["keys"]
        return Suscripcion.objects.create(endpoint=t.endpoint, p256dh=k["p256dh"], auth=k["auth"], lugar="Rosario", lat=lugar[0], lon=lugar[1], nivel_minimo=nivel)

    def aviso(self, nombre="alerta.xml", enlace=ALERTA, **cambios):
        a = smn.leer_cap(archivo(nombre), enlace)
        for campo, valor in cambios.items():
            setattr(a, campo, valor)
        a.save()
        return a

    def test_el_telefono_puede_descifrar_lo_que_recibe(self):
        self.suscribir()
        self.aviso()
        with mock.patch("requests.post", return_value=Respuesta()) as post:
            self.assertEqual(notificaciones.notificar(Aviso.ALERTA), 1)
        (url,), datos = post.call_args
        self.assertEqual(url, self.telefono.endpoint)
        cabeceras = {k.lower(): v for k, v in datos["headers"].items()}
        self.assertEqual(cabeceras["urgency"], "high")
        self.assertIn("vapid", cabeceras["authorization"].lower())
        self.assertGreater(int(cabeceras["ttl"]), 3600)
        claro = json.loads(http_ece.decrypt(datos["data"], private_key=self.telefono.clave, auth_secret=self.telefono.auth, version="aes128gcm"))
        self.assertEqual(claro["titulo"], "Alerta naranja: tormentas")
        self.assertTrue(claro["cuerpo"].startswith("Rosario. Desde las 06:00 hasta las 12:00."), claro["cuerpo"])

    def notificar(self, tipo=Aviso.ALERTA, resultado=notificaciones.ENVIADA):
        with mock.patch.object(notificaciones, "enviar", return_value=resultado) as e:
            notificaciones.notificar(tipo)
        return e.call_count

    def test_no_repite_pero_avisa_si_sube_de_nivel(self):
        self.suscribir()
        self.aviso()
        self.assertEqual([self.notificar(), self.notificar()], [1, 0])
        self.aviso(enlace=ALERTA + "?2")  # el SMN republica la misma alerta
        self.assertEqual(self.notificar(), 0)
        self.aviso(enlace=ALERTA + "?3", nivel=Aviso.ROJO)
        self.assertEqual([self.notificar(), self.notificar()], [1, 0])

    def test_solo_a_quien_corresponde(self):
        self.suscribir(BUENOS_AIRES)
        self.aviso()
        self.assertEqual(self.notificar(), 0)

    def test_nivel_minimo(self):
        self.suscribir()
        self.suscribir(nivel=Aviso.AMARILLO, telefono=Telefono("b"))
        self.aviso(nivel=Aviso.AMARILLO)
        self.assertEqual(self.notificar(), 1)

    def test_aviso_inmediato_llega_siempre_y_cada_uno_nuevo(self):
        self.suscribir(SAN_FRANCISCO, nivel=Aviso.ROJO)
        self.aviso("inmediato.xml", INMEDIATO)
        self.assertEqual([self.notificar(Aviso.INMEDIATO), self.notificar(Aviso.INMEDIATO)], [1, 0])
        self.aviso("inmediato.xml", INMEDIATO + "?2")
        self.assertEqual(self.notificar(Aviso.INMEDIATO), 1)

    def test_si_falla_reintenta_y_si_no_existe_da_de_baja(self):
        self.suscribir()
        self.aviso()
        self.assertEqual(self.notificar(resultado=notificaciones.REINTENTAR), 1)
        self.assertEqual(Envio.objects.count(), 0)
        self.assertEqual(self.notificar(resultado=notificaciones.BAJA), 1)
        self.assertFalse(Suscripcion.objects.exists())

    def test_codigos_del_servidor_de_notificaciones(self):
        s = self.suscribir()
        for codigo, esperado in ((201, notificaciones.ENVIADA), (410, notificaciones.BAJA), (404, notificaciones.BAJA), (500, notificaciones.REINTENTAR), (429, notificaciones.REINTENTAR)):
            with mock.patch("requests.post", return_value=Respuesta(codigo=codigo)):
                self.assertEqual(notificaciones.enviar(s, {"titulo": "x"}), esperado, codigo)
        with mock.patch("requests.post", side_effect=requests.ConnectionError):
            self.assertEqual(notificaciones.enviar(s, {"titulo": "x"}), notificaciones.REINTENTAR)

    def test_no_avisa_lo_vencido_ni_lo_retirado(self):
        self.suscribir()
        self.aviso(vence=AHORA - timedelta(minutes=1))
        self.aviso(enlace=ALERTA + "?2", en_canal=False)
        self.assertEqual(self.notificar(), 0)

    def test_ciclo_completo_y_canal_caido(self):
        self.suscribir()

        def web(url, **_):
            return Respuesta(archivo("canal.xml") if url in (smn.CANAL_INMEDIATOS, smn.CANAL_COMPLETO) else archivo("inmediato.xml" if "avisocortoplazo" in url else "alerta.xml"), 200)

        with mock.patch.object(smn.requests, "get", side_effect=web), mock.patch.object(notificaciones, "enviar", return_value=notificaciones.ENVIADA):
            r = lector.ciclo()
        self.assertEqual((r["errores"], r["enviadas"], r["vigentes"]), ([], 1, 2))
        with mock.patch.object(smn.requests, "get", side_effect=requests.ConnectionError):
            r = lector.ciclo()
        self.assertEqual((len(r["errores"]), r["vigentes"]), (2, 2))  # Una caída no borra las alertas vigentes.


@override_settings(**vapid(), CLAVE_TAREAS="secreta")
class Api(TestCase):
    def setUp(self):
        cache.clear()

    def activar(self, cliente=None, **cambios):
        datos = {"dispositivo": Telefono().json(), "lugar": "Rosario", "lat": -32.95, "lon": -60.64, "nivel": 2, **cambios}
        return (cliente or self.client).post("/api/avisos/activar/", json.dumps(datos), content_type="application/json")

    def test_activar_dos_veces_no_duplica(self):
        self.assertEqual([self.activar().status_code, self.activar(lugar="Salta", lat=-24.79, lon=-65.41).status_code], [200, 200])
        self.assertEqual(Suscripcion.objects.get().lugar, "Salta")

    def test_rechaza_datos_malos(self):
        interno = {**Telefono().json(), "endpoint": "https://169.254.169.254/x"}
        parecido = {**Telefono().json(), "endpoint": "https://fcm.googleapis.com.malo.example/x"}
        for cambios in ({"dispositivo": interno}, {"dispositivo": parecido}, {"dispositivo": {}}, {"lat": 40}, {"lat": None},
                        {"dispositivo": {**Telefono().json(), "keys": {"p256dh": "AAAA", "auth": "AAAA"}}}):
            self.assertEqual(self.activar(**cambios).status_code, 400, cambios)
        self.assertEqual(self.client.post("/api/avisos/activar/", "[1]", content_type="application/json").status_code, 400)
        self.assertFalse(Suscripcion.objects.exists())

    def test_exige_csrf(self):
        self.assertEqual(self.activar(Client(enforce_csrf_checks=True)).status_code, 403)

    def test_prueba_renovar_y_desactivar(self):
        self.activar()
        t = Telefono()
        enviar = lambda ruta, d: self.client.post(f"/api/avisos/{ruta}/", json.dumps(d), content_type="application/json").status_code
        with mock.patch.object(notificaciones, "enviar", return_value=notificaciones.ENVIADA):
            self.assertEqual([enviar("prueba", {"endpoint": t.endpoint}), enviar("prueba", {"endpoint": t.endpoint})], [200, 429])
        nuevo = Telefono("nuevo")
        self.assertEqual(enviar("renovar", {"anterior": "x", "dispositivo": nuevo.json()}), 404)
        self.assertEqual(enviar("renovar", {"anterior": t.endpoint, "dispositivo": nuevo.json()}), 200)
        self.assertEqual(enviar("desactivar", {"endpoint": nuevo.endpoint}), 200)
        self.assertFalse(Suscripcion.objects.exists())

    def test_tarea_protegida(self):
        self.assertEqual(self.client.post("/tareas/leer-avisos/").status_code, 403)
        with mock.patch.object(lector, "ciclo", return_value={"enviadas": 0}):
            self.assertEqual(self.client.post("/tareas/leer-avisos/", headers={"Authorization": "Bearer secreta"}).status_code, 200)
        with override_settings(CLAVE_TAREAS=""):
            self.assertEqual(self.client.post("/tareas/leer-avisos/", headers={"Authorization": "Bearer "}).status_code, 403)


class Paginas(TestCase):
    def setUp(self):
        cache.clear()
        sin_aeropuertos(self)

    def test_la_lluvia_se_muestra_en_la_hora_en_que_cae(self):
        d = pronostico.interpretar(datos_pronostico(lluvia={16: 18, 17: 22, 18: 9}))
        self.assertEqual([(h["etiqueta"], h["mm"], h["intensidad"]) for h in d["horas"][:4]],
                         [("Ahora", 0, "Sin lluvia"), ("15", 18, "Fuerte"), ("16", 22, "Fuerte"), ("17", 9, "Moderada")])
        self.assertEqual(d["resumen"]["titulo"], "Lluvia fuerte entre las 15 y las 17 h")
        self.assertEqual((len(d["horas"]), len(d["dias"]), d["ahora"]["clima"]), (24, 7, "lluvia"))

    def test_el_icono_de_cada_hora_coincide_con_su_lluvia(self):
        crudos = datos_pronostico(lluvia={16: 18, 17: 2, 20: 1})
        crudos["hourly"]["weather_code"][17], crudos["hourly"]["weather_code"][20] = 95, 3
        horas = pronostico.interpretar(crudos)["horas"]
        self.assertEqual([(h["etiqueta"], h["clima"], h["mm"]) for h in horas[1:7]],
                         [("15", "lluvia", 18), ("16", "tormenta", 2), ("17", "parcial", 0), ("18", "parcial", 0), ("19", "lluvia", 1), ("20", "soleado", 0)])
        with mock.patch.object(pronostico, "_datos", return_value=crudos):
            r = self.client.get("/?ciudad=rosario")
        self.assertContains(r, 'class="icono hora-icono', count=24)
        self.assertContains(r, "cielo-tormenta", count=1)

    def test_codigos_de_clima(self):
        casos = {(0, 1, 0): "soleado", (0, 0, 0): "noche", (2, 1, 0): "parcial", (3, 0, 0): "nublado", (45, 1, 0): "niebla", (63, 1, 90): "lluvia",
                 (75, 1, 0): "nieve", (82, 1, 0): "lluvia", (95, 1, 0): "tormenta", (99, 1, 0): "granizo", (1, 1, 70): "viento"}
        for (codigo, dia, rafaga), esperado in casos.items():
            self.assertEqual(pronostico.clima_de(codigo, dia, rafaga), esperado)

    def test_paginas(self):
        with mock.patch.object(pronostico, "_datos", return_value=datos_pronostico(lluvia={16: 18})):
            r = self.client.get("/?ciudad=mendoza")
        self.assertContains(r, "Mendoza")
        self.assertContains(r, "fondos/lluvia.webp")
        for ruta in ("/satelite/", "/alertas/", "/sin-conexion/", "/sw.js", "/manifest.webmanifest"):
            self.assertEqual(self.client.get(ruta).status_code, 200, ruta)

    def test_pronostico_caido_no_oculta_las_alertas(self):
        ahora = timezone.now()
        Aviso.objects.create(enlace=ALERTA, tipo="alerta", evento="Tormentas", nivel=2, emitido=ahora, inicio=ahora, vence=ahora + timedelta(hours=3), poligonos=[[[-34, -62], [-34, -60], [-32, -60], [-32, -62]]])
        with mock.patch.object(pronostico, "_datos", side_effect=pronostico.ErrorPronostico("No pudimos obtener el pronóstico")):
            r = self.client.get("/?ciudad=rosario")
        self.assertContains(r, "Alerta naranja: Tormentas", status_code=503)

    def test_sin_datos_no_dice_que_no_hay_alertas(self):
        self.assertContains(self.client.get("/alertas/"), "No sabemos si hay alertas")
        self.assertEqual(self.client.get("/salud/").status_code, 503)
        cache.clear()
        Estado.guardar("lectura_inmediatos")
        self.assertContains(self.client.get("/alertas/"), "No hay alertas vigentes")
        self.assertEqual(self.client.get("/salud/").status_code, 200)

    def test_no_se_puede_inyectar_codigo_en_el_lugar(self):
        with mock.patch.object(pronostico, "_datos", return_value=datos_pronostico()):
            r = self.client.get("/", {"lat": "-32.9", "lon": "-60.6", "lugar": "<script>alert(1)</script>"})
        self.assertNotContains(r, "<script>alert(1)")
