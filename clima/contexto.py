from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from .models import Aviso, Estado
from .servicios import notificaciones, presentacion


def _resumen():
    tarjetas = presentacion.agrupar(Aviso.vigentes())
    lectura = Estado.leer("lectura_inmediatos")
    return {"cantidad": len(tarjetas), "hay_rojo": any(t["nivel"] == Aviso.ROJO for t in tarjetas),
            "lectura": lectura.actualizado if lectura else None}


def comun(request):
    if request.path.startswith("/admin/"):
        return {}
    resumen = cache.get_or_set("resumen_alertas", _resumen, 20)
    lectura = resumen["lectura"]
    return {
        "alertas_cantidad": resumen["cantidad"], "alertas_hay_rojo": resumen["hay_rojo"], "ultima_lectura": lectura,
        # Si el lector se detuvo hay que decirlo: "sin alertas" y "sin datos" no son lo mismo.
        "alertas_demoradas": lectura is None or lectura < timezone.now() - timedelta(minutes=10),
        "vapid_publica": settings.VAPID_PUBLICA if notificaciones.configurado() else "",
    }
