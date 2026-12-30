"""Cuentas geográficas simples: puntos, polígonos y posición sobre la imagen satelital."""
import math
from functools import lru_cache

KM_POR_GRADO = 111.2


def _dentro(lat, lon, poligono):
    dentro = False
    j = len(poligono) - 1
    for i in range(len(poligono)):
        (lat1, lon1), (lat2, lon2) = poligono[i], poligono[j]
        if (lon1 > lon) != (lon2 > lon) and lat < (lat2 - lat1) * (lon - lon1) / (lon2 - lon1) + lat1:
            dentro = not dentro
        j = i
    return dentro


def _km_al_borde(lat, lon, poligono):
    escala = math.cos(math.radians(lat))
    menor = float("inf")
    for (lat1, lon1), (lat2, lon2) in zip(poligono, poligono[1:] + poligono[:1]):
        x1, y1 = (lon1 - lon) * escala, lat1 - lat
        dx, dy = (lon2 - lon1) * escala, lat2 - lat1
        largo = dx * dx + dy * dy
        t = 0 if largo == 0 else max(0, min(1, -(x1 * dx + y1 * dy) / largo))
        menor = min(menor, math.hypot(x1 + t * dx, y1 + t * dy))
    return menor * KM_POR_GRADO


def alcanza(lat, lon, poligonos, margen_km=0):
    """True si el punto está dentro de algún polígono, o a menos de margen_km del borde."""
    for poligono in poligonos:
        if len(poligono) < 3:
            continue
        if _dentro(lat, lon, poligono) or (margen_km and _km_al_borde(lat, lon, poligono) <= margen_km):
            return True
    return False


# Proyección del satélite GOES-19 (75,2° O) llevada al recorte de Argentina que usa la app.
_A, _B, _H, _LON0 = 6378137.0, 6356752.314, 42164160.0, -75.2
_KX, _CX, _KY, _CY = 14.14691628, 0.08687595, -13.32922029, -0.82170650


def a_porcentaje(lat, lon):
    """Posición (x, y) en porcentaje sobre el recorte satelital."""
    la, dl = math.radians(lat), math.radians(lon - _LON0)
    phi = math.atan((_B / _A) ** 2 * math.tan(la))
    r = _B / math.sqrt(1 - (1 - _B**2 / _A**2) * math.cos(phi) ** 2)
    x = _H - r * math.cos(phi) * math.cos(dl)
    y = -r * math.cos(phi) * math.sin(dl)
    z = r * math.sin(phi)
    este, norte = math.asin(-y / math.sqrt(x * x + y * y + z * z)), math.atan(z / x)
    return round((este * _KX + _CX) * 100, 2), round((norte * _KY + _CY) * 100, 2)


@lru_cache(maxsize=2000)
def _svg(poligono):
    puntos = []
    for lat, lon in poligono:
        x, y = a_porcentaje(lat, lon)
        punto = f"{x:.1f},{y:.1f}"  # Una décima es 1 píxel: más detalle no se ve y pesa el doble.
        if not puntos or puntos[-1] != punto:
            puntos.append(punto)
    return " ".join(puntos)


def a_svg(poligono):
    return _svg(tuple(map(tuple, poligono)))


def a_coordenadas(x, y):
    """La cuenta inversa de a_porcentaje: latitud y longitud de un punto del recorte."""
    este, norte = (x / 100 - _CX) / _KX, (y / 100 - _CY) / _KY
    k = (_A / _B) ** 2
    a = math.sin(este) ** 2 + math.cos(este) ** 2 * (math.cos(norte) ** 2 + k * math.sin(norte) ** 2)
    b = -2 * _H * math.cos(este) * math.cos(norte)
    distancia = (-b - math.sqrt(b * b - 4 * a * (_H**2 - _A**2))) / (2 * a)
    px = _H - distancia * math.cos(este) * math.cos(norte)
    py = distancia * math.sin(este)
    pz = distancia * math.cos(este) * math.sin(norte)
    return round(math.degrees(math.atan(k * pz / math.hypot(px, py))), 2), round(_LON0 + math.degrees(math.atan2(py, px)), 2)
