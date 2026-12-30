import base64
import secrets

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.core.management.base import BaseCommand


def _b64(datos):
    return base64.urlsafe_b64encode(datos).decode().rstrip("=")


class Command(BaseCommand):
    help = "Genera las claves que necesita el archivo .env."

    def handle(self, *args, **opciones):
        clave = ec.generate_private_key(ec.SECP256R1())
        publica = clave.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        self.stdout.write(f"SECRET_KEY={secrets.token_urlsafe(50)}")
        self.stdout.write(f"CLAVE_TAREAS={secrets.token_urlsafe(32)}")
        self.stdout.write(f"VAPID_PRIVADA={_b64(clave.private_numbers().private_value.to_bytes(32, 'big'))}")
        self.stdout.write(f"VAPID_PUBLICA={_b64(publica)}")
        self.stderr.write("\nCopialas en .env una sola vez. Si cambiás las VAPID, todos tienen que volver a activar las alertas.")
