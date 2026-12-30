"""Un ciclo completo: leer el SMN y avisar. Los avisos inmediatos van primero."""
import logging

from clima.models import Aviso

from . import notificaciones, smn

log = logging.getLogger(__name__)


def ciclo():
    resumen = {"enviadas": 0, "errores": []}
    for tipo, actualizar in ((Aviso.INMEDIATO, smn.actualizar_inmediatos), (Aviso.ALERTA, smn.actualizar_alertas)):
        try:
            fallas = actualizar()
            if fallas:
                resumen["errores"].append(f"{fallas} avisos de tipo {tipo} sin leer")
        except Exception as error:
            log.exception("No se pudo leer el canal de tipo %s", tipo)
            resumen["errores"].append(f"canal {tipo}: {type(error).__name__}")
        # Aunque falle la lectura, puede haber envíos que reintentar.
        resumen["enviadas"] += notificaciones.notificar(tipo)
    resumen["vigentes"] = Aviso.vigentes().count()
    return resumen
