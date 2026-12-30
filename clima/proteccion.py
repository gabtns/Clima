"""Límites de uso y cabeceras de seguridad."""
import hashlib

from django.core.cache import cache
from django.http import HttpResponse

# Los estilos usan atributos style en las plantillas; los scripts, solo archivos propios.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; object-src 'none'; "
       "base-uri 'self'; form-action 'self'; frame-ancestors 'none'")


def _direccion(request):
    # Render recibe el tráfico a través de Cloudflare, que informa la dirección real del visitante.
    return (request.headers.get("CF-Connecting-IP")
            or request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            or request.META.get("REMOTE_ADDR", ""))


def excedido(request, accion, maximo, segundos):
    """
    Suma un uso y dice si esta dirección pasó el máximo. Cada proceso web lleva su
    propia cuenta: con 2 procesos, el límite real puede llegar al doble.
    """
    clave = f"limite:{accion}:" + hashlib.sha256(_direccion(request).encode()).hexdigest()[:32]
    if cache.add(clave, 1, segundos):
        return False
    try:
        return cache.incr(clave) > maximo
    except ValueError:  # Venció justo ahora.
        return False


class Proteccion:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method == "POST" and request.path == "/admin/login/" and excedido(request, "admin", 10, 900):
            respuesta = HttpResponse("Demasiados intentos. Esperá 15 minutos.", status=429, content_type="text/plain; charset=utf-8")
        else:
            respuesta = self.get_response(request)
        respuesta.headers.setdefault("Content-Security-Policy", CSP)
        return respuesta
