from django.contrib import admin

from .models import Aviso, Envio, Estado, Suscripcion


@admin.register(Aviso)
class AvisoAdmin(admin.ModelAdmin):
    list_display = ["evento", "tipo", "nivel", "inicio", "vence", "en_canal", "tornado"]
    list_filter = ["tipo", "nivel", "en_canal", "tornado"]


@admin.register(Suscripcion)
class SuscripcionAdmin(admin.ModelAdmin):
    list_display = ["lugar", "nivel_minimo", "creada"]
    exclude = ["p256dh", "auth"]


@admin.register(Envio)
class EnvioAdmin(admin.ModelAdmin):
    list_display = ["suscripcion", "clave", "nivel", "creado"]


admin.site.register(Estado)
