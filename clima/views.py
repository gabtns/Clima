import base64
import json
import time
from datetime import datetime, timedelta, timezone as tz
from functools import wraps
from urllib.parse import urlencode

from django.conf import settings
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.cache import never_cache
from django.views.decorators.gzip import gzip_page
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST, require_safe

from .ciudades import PRINCIPALES

from .models import Aviso, Estado, Suscripcion
from .proteccion import excedido
from .servicios import geometria, lector, notificaciones, nubes as servicio_nubes, observacion, presentacion, pronostico as servicio_pronostico, satelite as servicio_satelite

# Rectángulo que contiene a la Argentina continental e islas.
LIMITES = {"lat": (-56, -21), "lon": (-74, -53)}


def _coordenada(valor, eje):
    try:
        numero = float(valor)
    except (TypeError, ValueError, OverflowError):
        return None
    minimo, maximo = LIMITES[eje]
    return round(numero, 2) if minimo <= numero <= maximo else None


def _lugar(request):
    lat, lon = _coordenada(request.GET.get("lat"), "lat"), _coordenada(request.GET.get("lon"), "lon")
    if lat is not None and lon is not None:
        nombre = request.GET.get("lugar", "").strip()[:80] or "Tu ubicación"
        return {"clave": "", "nombre": nombre, "provincia": request.GET.get("provincia", "").strip()[:60], "lat": lat, "lon": lon}
    clave = request.GET.get("ciudad")
    if clave not in PRINCIPALES:
        clave = next(iter(PRINCIPALES))
    nombre, provincia, lat, lon = PRINCIPALES[clave]
    return {"clave": clave, "nombre": nombre, "provincia": provincia, "lat": lat, "lon": lon}


@require_safe
def pronostico(request):
    lugar = _lugar(request)
    datos, error = None, ""
    try:
        # Lo que ya está guardado no gasta la cuota de Open-Meteo y no se limita.
        if not servicio_pronostico.guardado(lugar["lat"], lugar["lon"]) and excedido(request, "pronostico", 60, 3600):
            raise servicio_pronostico.ErrorPronostico("Hiciste demasiadas consultas")
        hilo = observacion.pedir()  # Se busca a la vez que el pronóstico, para no sumar esperas.
        datos = servicio_pronostico.obtener(lugar["lat"], lugar["lon"], lambda: observacion.cercana(lugar["lat"], lugar["lon"], hilo))
    except servicio_pronostico.ErrorPronostico as problema:
        error = str(problema)
    locales = presentacion.vigentes_en(lugar["lat"], lugar["lon"])
    if datos:
        servicio_pronostico.con_lo_que_pasa(datos, locales)
    x, y = geometria.a_porcentaje(lugar["lat"], lugar["lon"])
    return render(request, "clima/pronostico.html", {
        "seccion": "pronostico", "lugar": lugar, "datos": datos, "error": error, "locales": locales,
        "ciudades": [{"clave": k, "nombre": v[0]} for k, v in PRINCIPALES.items()], "pin": {"x": x, "y": y},
        "fondo": datos["ahora"]["fondo"] if datos else presentacion.fondo("nublado"),
    }, status=200 if datos else 503)


@require_safe
def alertas(request):
    tarjetas = presentacion.vigentes()
    pedido = request.GET.get("aviso", "")
    elegida = next((t for t in tarjetas if str(t["id"]) == pedido), None)
    if elegida is None and tarjetas:
        # La notificación puede apuntar a un aviso del grupo que no es el primero.
        aviso = Aviso.vigentes().filter(pk=int(pedido)).first() if pedido.isdecimal() and len(pedido) < 19 else None
        elegida = next((t for t in tarjetas if aviso and t["nivel"] == aviso.nivel and t["detalle"] == presentacion.tarjeta([aviso])["detalle"]), tarjetas[0])
    return render(request, "clima/alertas.html", {
        "seccion": "alertas", "tarjetas": tarjetas, "elegida": elegida, "lugar": _lugar(request),
        "tranquilo": presentacion.fondo("soleado"),
    })


@require_safe
def satelite(request):
    puntos = []
    for nombre, _, lat, lon in PRINCIPALES.values():
        x, y = geometria.a_porcentaje(lat, lon)
        puntos.append({"nombre": nombre, "x": x, "y": min(y, 96), "lado": "izquierda" if lon < -64 and lat > -40 else "derecha"})
    return render(request, "clima/satelite.html", {"seccion": "satelite", "puntos": puntos, "lugar": _lugar(request)})


@require_safe
def satelite_imagen(request, capa):
    if capa not in servicio_satelite.CAPAS:
        raise Http404
    ruta = servicio_satelite.obtener(capa)
    if ruta is None:
        return HttpResponse(status=503)
    respuesta = HttpResponse(ruta.read_bytes(), content_type="image/webp")
    respuesta["Cache-Control"] = "public, max-age=300"
    respuesta["X-Tomada"] = datetime.fromtimestamp(ruta.stat().st_mtime, tz.utc).isoformat()
    return respuesta


@gzip_page
@require_safe
def nubes(request):
    datos = servicio_nubes.obtener()
    if datos is None:
        return JsonResponse({"error": "No pudimos obtener el pronóstico de nubes"}, status=503)
    respuesta = HttpResponse(datos, content_type="application/json")
    respuesta["Cache-Control"] = "public, max-age=600"
    return respuesta


@require_safe
def sin_conexion(request):
    return render(request, "clima/sin_conexion.html", {"seccion": ""})


@require_safe
def lugares(request):
    texto = request.GET.get("q", "").strip()[:60]
    if len(texto) < 2:
        return JsonResponse({"lugares": []})
    if excedido(request, "lugares", 150, 3600):
        return JsonResponse({"error": "Hiciste demasiadas búsquedas. Probá más tarde."}, status=429)
    try:
        encontrados = servicio_pronostico.buscar_lugares(texto)
    except servicio_pronostico.ErrorPronostico as error:
        return JsonResponse({"error": str(error)}, status=503)
    for lugar in encontrados:
        lugar["url"] = reverse("pronostico") + "?" + urlencode(
            {"lat": lugar["lat"], "lon": lugar["lon"], "lugar": lugar["nombre"], "provincia": lugar["provincia"]})
    return JsonResponse({"lugares": encontrados})


# --- Alertas en el dispositivo ---

class DatosInvalidos(ValueError):
    pass


def _api(vista):
    @wraps(vista)
    def envoltura(request):
        if len(request.body) > 8000:
            return JsonResponse({"error": "Pedido demasiado grande"}, status=413)
        if excedido(request, "api", 60, 60):
            return JsonResponse({"error": "Demasiados pedidos. Esperá un minuto."}, status=429)
        try:
            datos = json.loads(request.body)
            if not isinstance(datos, dict):
                raise DatosInvalidos("Pedido inválido")
            json.dumps(datos, ensure_ascii=False).encode()  # Rechaza texto que la base no puede guardar.
            if "\\u0000" in json.dumps(datos):
                raise DatosInvalidos("Pedido inválido")
            return vista(request, datos)
        except (json.JSONDecodeError, UnicodeError, RecursionError):
            return JsonResponse({"error": "Pedido inválido"}, status=400)
        except DatosInvalidos as error:
            return JsonResponse({"error": str(error)}, status=400)
    return envoltura


def _dispositivo(datos):
    """Valida lo que manda el navegador antes de guardarlo."""
    dispositivo = datos.get("dispositivo")
    claves = dispositivo.get("keys") if isinstance(dispositivo, dict) else None
    if not isinstance(claves, dict):
        raise DatosInvalidos("Falta la información del dispositivo")
    endpoint, p256dh, auth = dispositivo.get("endpoint"), claves.get("p256dh"), claves.get("auth")
    if not all(isinstance(v, str) for v in (endpoint, p256dh, auth)):
        raise DatosInvalidos("Falta la información del dispositivo")
    if len(endpoint) > 700 or not notificaciones.endpoint_valido(endpoint):
        raise DatosInvalidos("Este navegador usa un servicio de notificaciones que no reconocemos")
    try:
        largos = [len(base64.urlsafe_b64decode(v + "=" * (-len(v) % 4))) for v in (p256dh, auth)]
    except ValueError:
        largos = []
    if largos != [65, 16]:
        raise DatosInvalidos("Las claves del dispositivo no son válidas")
    return endpoint, p256dh, auth


@require_POST
@_api
def activar(request, datos):
    if not notificaciones.configurado():
        return JsonResponse({"error": "El servidor todavía no tiene configuradas las notificaciones"}, status=503)
    endpoint, p256dh, auth = _dispositivo(datos)
    lat, lon = _coordenada(datos.get("lat"), "lat"), _coordenada(datos.get("lon"), "lon")
    if lat is None or lon is None:
        raise DatosInvalidos("La ubicación tiene que estar en la Argentina")
    nivel = datos.get("nivel")
    if not isinstance(nivel, int) or nivel not in dict(Aviso.NIVELES):
        nivel = Aviso.NARANJA
    lugar = str(datos.get("lugar") or "Tu ubicación").strip()[:120]
    if not Suscripcion.objects.filter(endpoint=endpoint).exists() and excedido(request, "altas", 30, 3600):
        return JsonResponse({"error": "Demasiados dispositivos nuevos desde tu conexión. Probá más tarde."}, status=429)
    suscripcion, _ = Suscripcion.objects.update_or_create(endpoint=endpoint, defaults={
        "p256dh": p256dh, "auth": auth, "lugar": lugar, "lat": lat, "lon": lon, "nivel_minimo": nivel})
    return JsonResponse({"lugar": suscripcion.lugar, "nivel": suscripcion.nivel_minimo})


@csrf_exempt  # La llama el navegador en segundo plano; se autoriza con el endpoint anterior, que es secreto.
@require_POST
@_api
def renovar(request, datos):
    endpoint, p256dh, auth = _dispositivo(datos)
    anterior = datos.get("anterior")
    suscripcion = Suscripcion.objects.filter(endpoint=anterior).first() if isinstance(anterior, str) else None
    if suscripcion is None:
        return JsonResponse({"error": "Dispositivo desconocido"}, status=404)
    Suscripcion.objects.filter(endpoint=endpoint).exclude(pk=suscripcion.pk).delete()
    suscripcion.endpoint, suscripcion.p256dh, suscripcion.auth = endpoint, p256dh, auth
    suscripcion.save()
    return JsonResponse({"lugar": suscripcion.lugar})


@require_POST
@_api
def desactivar(request, datos):
    Suscripcion.objects.filter(endpoint=str(datos.get("endpoint", ""))).delete()
    return JsonResponse({"activa": False})


@require_POST
@_api
def prueba(request, datos):
    suscripcion = Suscripcion.objects.filter(endpoint=str(datos.get("endpoint", ""))).first()
    if suscripcion is None:
        return JsonResponse({"error": "Este dispositivo no tiene las alertas activadas"}, status=404)
    ahora = timezone.now()
    if suscripcion.ultima_prueba and ahora - suscripcion.ultima_prueba < timedelta(seconds=20):
        return JsonResponse({"error": "Esperá unos segundos antes de probar de nuevo"}, status=429)
    Suscripcion.objects.filter(pk=suscripcion.pk).update(ultima_prueba=ahora)
    resultado = notificaciones.enviar(suscripcion, {
        "titulo": "Prueba de alertas", "cuerpo": f"Es solo una prueba. Así te van a llegar las alertas para {suscripcion.lugar}.",
        "etiqueta": "prueba", "url": reverse("alertas"), "insistir": False}, 120)
    if resultado == notificaciones.BAJA:
        suscripcion.delete()
        return JsonResponse({"error": "El dispositivo ya no acepta avisos. Activá las alertas de nuevo."}, status=410)
    if resultado != notificaciones.ENVIADA:
        return JsonResponse({"error": "No pudimos enviar la prueba. Intentá de nuevo en un minuto."}, status=502)
    return JsonResponse({"enviada": True})


# --- Funcionamiento ---

@csrf_exempt
@require_POST
@never_cache
def tarea_leer(request):
    """Para hospedajes sin procesos propios: un reloj externo la llama cada minuto."""
    recibida = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    if not settings.CLAVE_TAREAS or not constant_time_compare(recibida, settings.CLAVE_TAREAS):
        return JsonResponse({"error": "No autorizado"}, status=403)
    inicio = time.monotonic()
    resumen = lector.ciclo()
    return JsonResponse({**resumen, "segundos": round(time.monotonic() - inicio, 1)})


@require_safe
@never_cache
def salud(request):
    """Para un monitor externo: responde 503 si hace más de 10 minutos que no se leen los avisos."""
    lectura = Estado.leer("lectura_inmediatos")
    al_dia = bool(lectura and lectura.actualizado > timezone.now() - timedelta(minutes=10))
    return JsonResponse({"avisos_al_dia": al_dia, "ultima_lectura": lectura.actualizado if lectura else None,
                         "notificaciones": notificaciones.configurado()}, status=200 if al_dia else 503)


@require_safe
@never_cache
def trabajador(request):
    return render(request, "clima/sw.js", content_type="application/javascript")


@require_safe
def manifiesto(request):
    return JsonResponse({
        "name": "Clima Argentina", "short_name": "Clima", "description": "Pronóstico, satélite y alertas del SMN",
        "lang": "es-AR", "id": "/", "start_url": "/", "scope": "/", "display": "standalone",
        "background_color": "#0B1B2B", "theme_color": "#0B1B2B",
        "icons": [
            {"src": static("clima/iconos/icono-192.png"), "sizes": "192x192", "type": "image/png"},
            {"src": static("clima/iconos/icono-512.png"), "sizes": "512x512", "type": "image/png"},
            {"src": static("clima/iconos/icono-recortable.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
    }, content_type="application/manifest+json")
