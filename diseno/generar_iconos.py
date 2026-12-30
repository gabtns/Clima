"""Genera los íconos de la app a partir de icono-oficial.png. Uso: python diseno/generar_iconos.py"""
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter

AQUI = Path(__file__).resolve().parent
SALIDA = AQUI.parent / "clima" / "static" / "clima" / "iconos"
ARRIBA, ABAJO = (226, 243, 253), (142, 205, 243)  # celeste claro: deja leer la firma y resalta la nube

oficial = Image.open(AQUI / "icono-oficial.png").convert("RGBA")
# Casi transparente = suciedad del recorte original.
alfa = oficial.getchannel("A").point(lambda v: 0 if v < 6 else v)
oficial.putalpha(alfa)
firmado = oficial.crop((256, 269, 1793, 1842))
dibujo = oficial.crop((216, 229, 1832, 1600))  # sin la firma, para tamaños donde no se lee


def con_fondo(lado, ocupa, nombre):
    franja = Image.new("RGB", (1, 256))
    for y in range(256):
        franja.putpixel((0, y), tuple(round(a + (b - a) * y / 255) for a, b in zip(ARRIBA, ABAJO)))
    lienzo = franja.resize((lado, lado), Image.BICUBIC).convert("RGBA")
    d = firmado.copy()
    d.thumbnail((round(lado * ocupa),) * 2, Image.LANCZOS)
    lienzo.alpha_composite(d, ((lado - d.width) // 2, (lado - d.height) // 2))
    lienzo.convert("RGB").save(SALIDA / nombre, optimize=True)


def transparente(lado, origen, nombre):
    d = origen.copy()
    d.thumbnail((lado, lado), Image.LANCZOS)
    lienzo = Image.new("RGBA", (lado, lado))
    lienzo.alpha_composite(d, ((lado - d.width) // 2, (lado - d.height) // 2))
    lienzo.save(SALIDA / nombre, optimize=True)


con_fondo(180, .84, "icono-180.png")
con_fondo(192, .84, "icono-192.png")
con_fondo(512, .84, "icono-512.png")
con_fondo(512, .68, "icono-recortable.png")  # Android lo recorta en círculo
transparente(128, dibujo, "logo-128.png")

# Insignia de la barra de Android: solo cuenta la silueta, en blanco.
r, _, b, a = dibujo.split()
solido = a.point(lambda v: 255 if v > 200 else 0)
nube = ImageChops.multiply(ImageChops.subtract(b, r).point(lambda v: 255 if v > 0 else 0), solido)
nube = nube.filter(ImageFilter.MedianFilter(9))
chica = nube.resize((nube.width // 4, nube.height // 4)).filter(ImageFilter.MaxFilter(21)).resize(nube.size)
silueta = ImageChops.lighter(nube, ImageChops.subtract(solido, chica))
blanco = Image.new("RGBA", dibujo.size, (255, 255, 255, 0))
blanco.putalpha(silueta)
transparente(96, blanco, "insignia-96.png")
