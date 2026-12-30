# Clima Argentina

App en Django con pronóstico, imagen satelital y alertas oficiales del SMN que llegan al dispositivo aunque la app esté cerrada.

## 1. Probarla en tu computadora (Windows)

Necesitás Python 3.11 o más nuevo. Dentro de la carpeta del proyecto:

```
py -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.ejemplo .env
python manage.py generar_claves
```

Copiá las cuatro líneas que muestra el último comando dentro de `.env` (reemplazan a las vacías), poné tu correo en `VAPID_CONTACTO` y seguí:

```
python manage.py migrate
python manage.py runserver
```

En **otra ventana**, con el entorno activado, dejá corriendo el lector de avisos:

```
python manage.py leer_avisos --continuo
```

Abrí http://localhost:8000, tocá **Activar** y después **Enviar una prueba**. La notificación tiene que aparecer en tu computadora.

En Linux o Mac cambia solo la activación: `source venv/bin/activate`.

## 2. Publicarla en Render

El teléfono exige una dirección segura (https), así que para probar ahí hay que publicarla.

1. Subí la carpeta a un repositorio de GitHub (el `.env` queda afuera, está en `.gitignore`).
2. Creá una base PostgreSQL en Render y copiá su dirección interna.
3. En Render: **New > Blueprint**, elegí el repositorio. Te va a pedir:
   - `DATABASE_URL`: la dirección de la base.
   - `VAPID_PRIVADA`, `VAPID_PUBLICA`: generá un par nuevo con `python manage.py generar_claves`.
   - `VAPID_CONTACTO`: `mailto:tu-correo@...`
4. Si usás un dominio propio, agregalo en `ALLOWED_HOSTS`, separado por comas.

`inicio.sh` arranca la web y el lector juntos, en un solo servicio.

**Plan gratis.** `render.yaml` usa el plan gratis, que se duerme a los 15 minutos sin visitas y, dormido, no lee avisos. Para mantenerlo despierto, programá en un reloj externo (como cron-job.org) una visita a `/sin-conexion/` cada 10 minutos. Aun así puede haber cortes: para alertas confiables, cambiá a `plan: starter`. La base gratuita de Render vence a los 30 días y se pierden los dispositivos registrados.

Si el lector no puede correr junto a la web, el reloj también puede mandar cada minuto un POST a `/tareas/leer-avisos/` con la cabecera `Authorization: Bearer CLAVE_TAREAS`.

## 3. Activar las alertas en el teléfono

- **Android:** abrí la app en Chrome, elegí tu localidad y tocá **Activar**.
- **iPhone (iOS 16.4 o más nuevo):** en Safari, Compartir > Agregar a inicio. Abrila desde ese ícono y tocá **Activar**. Desde Safari directamente no funciona, es un límite de Apple.

Enviá siempre una prueba. Si no llega en Android, sacá a Chrome del ahorro de batería.

## Qué se notifica

| Origen | Cuándo |
|---|---|
| Aviso a muy corto plazo | Siempre, cada aviso nuevo |
| Alerta naranja o roja | Una vez por fenómeno y por día; de nuevo si sube de nivel |
| Alerta amarilla | Solo si la persona lo elige |

Se avisa a quien está dentro de la zona que marca el SMN o a menos de 5 km del borde (`MARGEN_KM`).

## Vigilar que funcione

`/salud/` responde 503 si pasaron más de 10 minutos sin leer avisos. Conviene apuntarle un monitor externo que te mande un correo. La app también muestra una franja amarilla cuando los datos están demorados.

`python manage.py simular_alerta --dispositivo N` manda un simulacro, rotulado como tal.

## Dónde está cada cosa

| Archivo | Para qué |
|---|---|
| `clima/servicios/smn.py` | Lee y corrige los avisos del SMN |
| `clima/servicios/notificaciones.py` | Decide a quién avisar y envía |
| `clima/servicios/pronostico.py` | Pronóstico, límites y colores de la lluvia |
| `clima/servicios/observacion.py` | Tiempo medido en el aeropuerto más cercano, para el "Ahora" |
| `clima/servicios/respaldo.py` | Pronóstico de MET Norway, para cuando Open-Meteo no responde |
| `clima/servicios/satelite.py` | Baja y recorta la imagen del GOES-19 |
| `clima/servicios/presentacion.py` | Textos, íconos, fondos y consejos |
| `clima/ciudades.py` | Ciudades de acceso rápido |
| `clima/static/clima/fondos/` | Imágenes de fondo (podés reemplazarlas con el mismo nombre) |
| `clima/templates/clima/sw.js` | Recibe la notificación en el teléfono |

Pruebas automáticas: `python manage.py test`

## Detalles a tener en cuenta

- **Horas del SMN.** Al 30/12/2026 el SMN publica las horas en UTC pero etiquetadas como hora argentina, con 3 horas de diferencia. La app lo detecta y lo corrige, y también detecta si un día lo arreglan (`_son_utc` en `smn.py`).
- **Tornados.** El SMN no tiene una alerta de tornado aparte. La app muestra tornado solo si el texto oficial lo menciona.
- **Open-Meteo** es gratis para uso no comercial, hasta 10.000 consultas por día. Con publicidad o cobro hace falta su plan pago.
- **Licencias.** Los datos del SMN y de Open-Meteo son CC BY 4.0: hay que mantener el pie que los cita.
- **No es un sistema oficial de emergencia.** Una notificación puede demorarse o no llegar por falta de señal, batería o ajustes del teléfono.
