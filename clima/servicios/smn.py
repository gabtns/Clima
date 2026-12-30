"""Lectura de los avisos y alertas oficiales del Servicio Meteorológico Nacional (formato CAP)."""
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta, timezone as tz
from html import unescape
from urllib.parse import urlparse

import requests
from defusedxml import ElementTree
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from clima.models import Aviso, Estado

log = logging.getLogger(__name__)

# Avisos a muy corto plazo (los más urgentes) y canal completo con las alertas por color.
CANAL_INMEDIATOS = "https://ssl.smn.gob.ar/feeds/CAP/avisocortoplazo/rss_acpCAP.xml"
CANAL_COMPLETO = "https://ssl.smn.gob.ar/CAP/AR.php"
SERVIDOR = "ssl.smn.gob.ar"
CABECERAS = {"User-Agent": "ClimaArgentina/1.0 (+Django)"}
TOLERANCIA = timedelta(minutes=10)
SEVERIDAD = {"Extreme": Aviso.ROJO, "Severe": Aviso.NARANJA, "Moderate": Aviso.AMARILLO, "Minor": Aviso.AMARILLO}


class ErrorSMN(Exception):
    pass


def _bajar(url):
    respuesta = requests.get(url, headers=CABECERAS, timeout=15)
    respuesta.raise_for_status()
    return respuesta.content


def _sin_espacio(etiqueta):
    return etiqueta.rsplit("}", 1)[-1]


def _hijos(nodo, nombre):
    return [h for h in nodo if _sin_espacio(h.tag) == nombre]


def _texto(nodo, nombre):
    encontrados = _hijos(nodo, nombre)
    return (encontrados[0].text or "").strip() if encontrados else ""


def _enlaces_de_pagina(contenido):
    """
    El SMN muestra el mismo canal como página web a los navegadores, y su caché a veces nos entrega esa versión.
    Ante cualquier duda es un error: una lista incompleta daría por retiradas alertas que siguen vigentes.
    """
    pagina = contenido.decode("utf-8", "replace")
    bloques = re.split(r'<div class="item">', pagina)[1:]
    enlaces = [re.findall(r'href="([^"]+\.xml)"', bloque) for bloque in bloques]
    if "RSS CAP" not in pagina or "</html>" not in pagina[-200:] or not enlaces or any(len(e) != 1 for e in enlaces):
        raise ErrorSMN("El SMN devolvió una página web que no es la lista de alertas completa")
    return [unescape(e[0]) for e in enlaces]


def leer_canal(contenido):
    """Enlaces a los avisos publicados en un canal RSS del SMN."""
    if contenido.lstrip()[:14].lower() == b"<!doctype html":
        candidatos = _enlaces_de_pagina(contenido)
    else:
        canal = _hijos(ElementTree.fromstring(contenido), "channel")
        if not canal:
            raise ErrorSMN("El canal del SMN no tiene el formato esperado")
        candidatos = [_texto(item, "link") for item in _hijos(canal[0], "item")]
    enlaces = []
    for enlace in candidatos:
        partes = urlparse(enlace)
        if partes.scheme == "https" and partes.hostname == SERVIDOR and enlace not in enlaces:
            enlaces.append(enlace)
    return enlaces


def _son_utc(emitido, tipo, ahora):
    """
    El SMN publica las horas en UTC pero las etiqueta como hora argentina (-03:00).
    Comprobado el 30/12/2026: a las 02:45 había avisos "emitidos" a las 04:30 -03:00.
    Leídas tal cual, cada aviso vencería 3 horas tarde. Acá se detecta el error, y
    también el día en que el SMN lo corrija, para no pasar a equivocarse al revés.
    """
    if emitido > ahora + TOLERANCIA:  # Nada se emite en el futuro: la etiqueta está mal.
        Estado.guardar("horas_smn", "utc")
        return True
    if tipo == Aviso.INMEDIATO:
        # Un aviso inmediato dura 3 horas como máximo. Si fuera UTC ya habría vencido.
        # Solo cuenta como prueba si veníamos leyendo sin cortes y este aviso recién aparece.
        lectura = Estado.leer("lectura_inmediatos")
        sin_cortes = lectura and lectura.actualizado > ahora - timedelta(minutes=5)
        if sin_cortes and emitido > ahora - timedelta(hours=1):
            Estado.guardar("horas_smn", "argentina")
        return False
    previo = Estado.leer("horas_smn")
    return previo is None or previo.valor == "utc"


def leer_cap(contenido, enlace, ahora=None):
    """Convierte un archivo CAP en un Aviso sin guardar. Devuelve None si no corresponde mostrarlo."""
    ahora = ahora or timezone.now()
    raiz = ElementTree.fromstring(contenido)
    if _texto(raiz, "status") != "Actual" or _texto(raiz, "msgType") == "Cancel":
        return None
    infos = _hijos(raiz, "info")
    if not infos:
        raise ErrorSMN(f"Aviso sin información: {enlace}")
    info = infos[0]
    tipo = Aviso.INMEDIATO if "/avisocortoplazo/" in enlace else Aviso.ALERTA

    emitido = parse_datetime(_texto(raiz, "sent"))
    vence = parse_datetime(_texto(info, "expires"))
    if not emitido or not vence:
        raise ErrorSMN(f"Aviso sin fechas: {enlace}")
    inicio = parse_datetime(_texto(info, "onset") or _texto(info, "effective") or _texto(raiz, "sent")) or emitido
    if _son_utc(emitido, tipo, ahora):
        emitido, inicio, vence = (f.replace(tzinfo=tz.utc) for f in (emitido, inicio, vence))

    titular = _texto(info, "headline")
    descripcion = _texto(info, "description")
    evento = _texto(info, "event") or titular or "Alerta"
    color = re.search(r"\b(ROJ[OA]|NARANJA|AMARILL[OA])\b", titular.upper())
    if color:
        nivel = {"R": Aviso.ROJO, "N": Aviso.NARANJA, "A": Aviso.AMARILLO}[color.group(1)[0]]
    else:
        nivel = SEVERIDAD.get(_texto(info, "severity"), Aviso.NARANJA)

    zonas, poligonos = [], []
    for area in _hijos(info, "area"):
        if _texto(area, "areaDesc"):
            zonas.append(_texto(area, "areaDesc"))
        for nodo in _hijos(area, "polygon"):
            puntos = [[float(n) for n in par.split(",")] for par in (nodo.text or "").split()]
            if len(puntos) >= 3:
                poligonos.append(puntos)

    return Aviso(
        enlace=enlace, tipo=tipo, evento=evento[:120], nivel=nivel,
        tornado="tornado" in f"{evento} {titular} {descripcion}".lower(),
        emitido=emitido, inicio=inicio, vence=vence, descripcion=descripcion,
        instrucciones=_texto(info, "instruction"), zona=" ".join(zonas), poligonos=poligonos,
    )


def _actualizar(tipo, enlaces):
    """Guarda los avisos nuevos y marca los que el SMN ya retiró. Devuelve cuántos fallaron."""
    conocidos = set(Aviso.objects.filter(enlace__in=enlaces).values_list("enlace", flat=True))
    nuevos = [e for e in enlaces if e not in conocidos]

    def bajar(enlace):
        try:
            return enlace, _bajar(enlace)
        except requests.RequestException as error:
            log.warning("No se pudo bajar %s: %s", enlace, error)
            return enlace, None

    fallas = 0
    with ThreadPoolExecutor(max_workers=8) as grupo:
        for enlace, contenido in grupo.map(bajar, nuevos):
            if contenido is None:
                fallas += 1  # Se reintenta en la próxima lectura.
                continue
            try:
                aviso = leer_cap(contenido, enlace)
            except Exception:  # Un aviso roto no puede frenar a los demás.
                log.exception("No se pudo interpretar %s", enlace)
                fallas += 1
                continue
            if aviso:
                Aviso.objects.bulk_create([aviso], ignore_conflicts=True)
    Aviso.objects.filter(tipo=tipo, en_canal=True).exclude(enlace__in=enlaces).update(en_canal=False)
    Aviso.objects.filter(enlace__in=enlaces, en_canal=False).update(en_canal=True)
    return fallas


def actualizar_inmediatos():
    fallas = _actualizar(Aviso.INMEDIATO, leer_canal(_bajar(CANAL_INMEDIATOS)))
    Estado.guardar("lectura_inmediatos", str(fallas))
    return fallas


def actualizar_alertas():
    enlaces = [e for e in leer_canal(_bajar(CANAL_COMPLETO)) if "/avisocortoplazo/" not in e]
    fallas = _actualizar(Aviso.ALERTA, enlaces)
    Estado.guardar("lectura_alertas", str(fallas))
    Aviso.objects.filter(vence__lt=timezone.now() - timedelta(days=7)).delete()
    return fallas
