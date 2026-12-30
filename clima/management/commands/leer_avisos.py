import signal
import threading
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils import timezone

from clima.servicios import lector, notificaciones, nubes


class Command(BaseCommand):
    help = "Lee los avisos del SMN y manda las notificaciones. Con --continuo repite cada minuto."

    def add_arguments(self, parser):
        parser.add_argument("--continuo", action="store_true", help="No termina: repite el ciclo.")
        parser.add_argument("--cada", type=int, default=60, help="Segundos entre lecturas (mínimo 30).")

    def handle(self, *args, **opciones):
        if not notificaciones.configurado():
            self.stderr.write(self.style.WARNING("Faltan las claves VAPID o no son válidas: se leen los avisos, pero no se notifica a nadie."))
        frenar = threading.Event()
        if opciones["continuo"]:
            for senal in (signal.SIGINT, signal.SIGTERM):
                signal.signal(senal, lambda *_: frenar.set())
        while True:
            comienzo = time.monotonic()
            try:
                close_old_connections()
                r = lector.ciclo()
                texto = f"{timezone.localtime():%H:%M:%S} vigentes: {r['vigentes']}, notificaciones enviadas: {r['enviadas']}"
                self.stdout.write(texto + (f", problemas: {'; '.join(r['errores'])}" if r["errores"] else ""))
            except Exception as error:  # El lector no puede caerse por un error pasajero.
                if not opciones["continuo"]:
                    raise
                self.stderr.write(f"Error en el ciclo, se reintenta: {error!r}")
            if opciones["continuo"]:
                # Deja lista la animación de nubes, aparte para no demorar los avisos.
                threading.Thread(target=nubes.obtener, daemon=True).start()
            if not opciones["continuo"] or frenar.wait(max(1, max(30, opciones["cada"]) - (time.monotonic() - comienzo))):
                return
