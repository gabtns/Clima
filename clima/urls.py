from django.urls import path

from . import views

urlpatterns = [
    path("", views.pronostico, name="pronostico"),
    path("alertas/", views.alertas, name="alertas"),
    path("satelite/", views.satelite, name="satelite"),
    path("satelite/<str:capa>.webp", views.satelite_imagen, name="satelite_imagen"),
    path("satelite/nubes.json", views.nubes, name="nubes"),
    path("sin-conexion/", views.sin_conexion, name="sin_conexion"),
    path("api/lugares/", views.lugares, name="lugares"),
    path("api/avisos/activar/", views.activar, name="activar"),
    path("api/avisos/renovar/", views.renovar, name="renovar"),
    path("api/avisos/desactivar/", views.desactivar, name="desactivar"),
    path("api/avisos/prueba/", views.prueba, name="prueba"),
    path("tareas/leer-avisos/", views.tarea_leer, name="tarea_leer"),
    path("salud/", views.salud, name="salud"),
    path("sw.js", views.trabajador, name="trabajador"),
    path("manifest.webmanifest", views.manifiesto, name="manifiesto"),
]
