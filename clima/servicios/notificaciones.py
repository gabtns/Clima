"""Envío de alertas al dispositivo (Web Push). Llegan aunque la app esté cerrada."""
import base64
import hashlib
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from functools import lru_cache
from urllib.parse import urlparse

import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.conf import settings
from django.utils import timezone
from pywebpush import WebPushException, webpush

from clima.models import Aviso, Envio, Suscripcion

from . import geometria, presentacion

log = logging.getLogger(__name__)

# También se avisa a quien está muy cerca del borde de la zona afectada.
MARGEN_KM = 5
# Únicos servidores a los que se envía: los de Google, Mozilla, Apple y Microsoft.
SERVIDORES = ("fcm.googleapis.com", ".push.services.mozilla.com", ".push.apple.com", ".notify.windows.com")
ENVIADA, REINTENTAR, BAJA = "enviada", "reintentar", "baja"


@lru_cache(maxsize=4)
def _par_valido(privada, publica):
    """True si las dos claves VAPID tienen el formato correcto y son del mismo par."""
    try:
        numero = base64.urlsafe_b64decode(privada + "=" * (-len(privada) % 4))
        esperada = ec.derive_private_key(int.from_bytes(numero, "big"), ec.SECP256R1()).public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        valido = len(numero) == 32 and base64.urlsafe_b64encode(esperada).decode().rstrip("=") == publica.rstrip("=")
    except ValueError:
        valido = False
    if not valido:
        log.error("Las claves VAPID no son válidas o no son del mismo par. Generalas con: python manage.py generar_claves")
    return valido


def configurado():
    return bool(settings.VAPID_CONTACTO.startswith("mailto:") and settings.VAPID_PRIVADA and settings.VAPID_PUBLICA
                and _par_valido(settings.VAPID_PRIVADA, settings.VAPID_PUBLICA))


def endpoint_valido(endpoint):
    try:
        partes = urlparse(endpoint)
        puerto = partes.port
    except ValueError:
        return False
    anfitrion = partes.hostname or ""
    return partes.scheme == "https" and puerto in (None, 443) and not partes.username and any(
        anfitrion.endswith(s) if s.startswith(".") else anfitrion == s for s in SERVIDORES)


def enviar(suscripcion, mensaje, duracion=3600):
    """Manda un mensaje a un dispositivo. duracion: segundos que se guarda si el dispositivo está apagado."""
    try:
        webpush(
            subscription_info={"endpoint": suscripcion.endpoint, "keys": {"p256dh": suscripcion.p256dh, "auth": suscripcion.auth}},
            data=json.dumps(mensaje, ensure_ascii=False),
            vapid_private_key=settings.VAPID_PRIVADA,
            vapid_claims={"sub": settings.VAPID_CONTACTO},
            ttl=max(60, int(duracion)),
            headers={"Urgency": "high"},
            timeout=10,
        )
        return ENVIADA
    except WebPushException as error:
        codigo = getattr(error.response, "status_code", None)
        if codigo in (404, 410):  # Desinstaló la app o quitó el permiso.
            return BAJA
        log.warning("Falló el envío a %s (código %s)", suscripcion, codigo)
    except requests.RequestException as error:
        log.warning("Falló el envío a %s: %s", suscripcion, error)
    except Exception:
        log.exception("Error inesperado al enviar a %s", suscripcion)
    return REINTENTAR


def pendientes(suscripcion, avisos, enviados):
    """
    Qué hay que mandarle a este dispositivo: lista de (clave, nivel, avisos).
    - Aviso inmediato: siempre, uno por cada aviso nuevo.
    - Alerta por color: una por fenómeno y por día. Se repite solo si sube de nivel.
    """
    resultado, por_fenomeno = [], {}
    for aviso in avisos:
        if not geometria.alcanza(suscripcion.lat, suscripcion.lon, aviso.poligonos, MARGEN_KM):
            continue
        if aviso.tipo == Aviso.INMEDIATO:
            clave = "inmediato:" + hashlib.sha256(aviso.enlace.encode()).hexdigest()[:32]
            if clave not in enviados:
                resultado.append((clave, aviso.nivel, [aviso]))
        elif aviso.nivel >= suscripcion.nivel_minimo or aviso.tornado:
            dia = timezone.localtime(max(aviso.inicio, aviso.emitido)).date().isoformat()
            por_fenomeno.setdefault(f"alerta:{aviso.evento.lower()}:{dia}", []).append(aviso)
    for clave, grupo in por_fenomeno.items():
        nivel = max(a.nivel for a in grupo)
        if enviados.get(clave, 0) < nivel:
            resultado.append((clave, nivel, [a for a in grupo if a.nivel == nivel]))
    return resultado


def notificar(tipo):
    """Avisa a cada dispositivo sobre lo nuevo que lo afecta. Devuelve cuántos mensajes se enviaron."""
    if not configurado():
        log.error("Faltan las claves VAPID o no son válidas: no se puede avisar a los dispositivos. Corré: python manage.py generar_claves")
        return 0
    avisos = list(Aviso.vigentes().filter(tipo=tipo))
    if not avisos:
        return 0
    ahora = timezone.now()
    trabajos = []
    for suscripcion in Suscripcion.objects.prefetch_related("envios").iterator(chunk_size=500):
        enviados = {}
        for envio in suscripcion.envios.all():
            enviados[envio.clave] = max(envio.nivel, enviados.get(envio.clave, 0))
        for clave, nivel, grupo in pendientes(suscripcion, avisos, enviados):
            # Se reserva antes de enviar: si corren dos lectores a la vez, manda uno solo.
            envio, creado = Envio.objects.get_or_create(suscripcion=suscripcion, clave=clave, nivel=nivel)
            if creado:
                vence = max(a.vence for a in grupo)
                trabajos.append((envio, suscripcion, presentacion.mensaje(grupo, suscripcion.lugar), (vence - ahora).total_seconds()))

    with ThreadPoolExecutor(max_workers=10) as grupo_hilos:
        resultados = list(grupo_hilos.map(lambda t: enviar(t[1], t[2], t[3]), trabajos))
    enviadas = 0
    for (envio, suscripcion, *_), resultado in zip(trabajos, resultados):
        if resultado == ENVIADA:
            enviadas += 1
        elif resultado == BAJA:
            Suscripcion.objects.filter(pk=suscripcion.pk).delete()
        else:
            Envio.objects.filter(pk=envio.pk).delete()  # Queda libre para reintentar en un minuto.
    Envio.objects.filter(creado__lt=ahora - timedelta(days=5)).delete()
    return enviadas
