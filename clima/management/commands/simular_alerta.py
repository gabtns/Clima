from django.core.management.base import BaseCommand

from clima.models import Suscripcion
from clima.servicios import notificaciones


class Command(BaseCommand):
    help = "Manda una notificación de SIMULACRO a los dispositivos registrados. No crea ningún aviso en la app."

    def add_arguments(self, parser):
        parser.add_argument("--dispositivo", type=int, help="Número de dispositivo (se ve en el admin).")
        parser.add_argument("--todos", action="store_true")

    def handle(self, *args, **opciones):
        dispositivos = Suscripcion.objects.all()
        if opciones["dispositivo"]:
            dispositivos = dispositivos.filter(pk=opciones["dispositivo"])
        elif not opciones["todos"]:
            self.stdout.write("Indicá --dispositivo N o --todos. Registrados:")
            for s in dispositivos:
                self.stdout.write(f"  {s.pk}: {s.lugar}")
            return
        for s in dispositivos:
            resultado = notificaciones.enviar(s, {
                "titulo": "SIMULACRO: tormenta severa", "cuerpo": f"{s.lugar}. Esto es una prueba, no hay ningún aviso real.",
                "etiqueta": "simulacro", "url": "/alertas/", "insistir": True}, 300)
            self.stdout.write(f"{s}: {resultado}")
