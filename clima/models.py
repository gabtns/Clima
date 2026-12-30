from django.db import models
from django.utils import timezone


class Aviso(models.Model):
    """Un aviso o alerta oficial del SMN, tal como llega en formato CAP."""

    INMEDIATO, ALERTA = "inmediato", "alerta"
    TIPOS = [(INMEDIATO, "Aviso a muy corto plazo"), (ALERTA, "Alerta")]
    AMARILLO, NARANJA, ROJO = 1, 2, 3
    NIVELES = [(AMARILLO, "Amarillo"), (NARANJA, "Naranja"), (ROJO, "Rojo")]

    enlace = models.URLField(max_length=300, unique=True)
    tipo = models.CharField(max_length=10, choices=TIPOS)
    evento = models.CharField(max_length=120)
    nivel = models.PositiveSmallIntegerField(choices=NIVELES)
    tornado = models.BooleanField(default=False, help_text="El texto oficial menciona un tornado.")
    emitido = models.DateTimeField()
    inicio = models.DateTimeField()
    vence = models.DateTimeField()
    descripcion = models.TextField(blank=True)
    instrucciones = models.TextField(blank=True)
    zona = models.TextField(blank=True)
    poligonos = models.JSONField(default=list)
    en_canal = models.BooleanField(default=True, help_text="Sigue publicado por el SMN.")
    leido = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-nivel", "inicio"]
        indexes = [models.Index(fields=["en_canal", "vence"])]

    def __str__(self):
        return f"{self.get_tipo_display()} {self.get_nivel_display().lower()}: {self.evento}"

    @classmethod
    def vigentes(cls):
        return cls.objects.filter(en_canal=True, vence__gt=timezone.now())


class Suscripcion(models.Model):
    """Un dispositivo que recibe alertas para una ubicación."""

    endpoint = models.CharField(max_length=700, unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    lugar = models.CharField(max_length=120)
    lat = models.FloatField()
    lon = models.FloatField()
    nivel_minimo = models.PositiveSmallIntegerField(choices=Aviso.NIVELES, default=Aviso.NARANJA)
    creada = models.DateTimeField(auto_now_add=True)
    ultima_prueba = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "suscripción"
        verbose_name_plural = "suscripciones"

    def __str__(self):
        return f"{self.lugar} (dispositivo {self.pk})"


class Envio(models.Model):
    """Registro de lo ya enviado, para no repetir la misma alerta."""

    suscripcion = models.ForeignKey(Suscripcion, on_delete=models.CASCADE, related_name="envios")
    clave = models.CharField(max_length=200)
    nivel = models.PositiveSmallIntegerField()
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["suscripcion", "clave", "nivel"], name="envio_unico")]


class Estado(models.Model):
    """Datos sueltos que comparten la web y el lector (por ejemplo, la última lectura)."""

    clave = models.CharField(max_length=40, primary_key=True)
    valor = models.CharField(max_length=200, blank=True)
    actualizado = models.DateTimeField()

    @classmethod
    def guardar(cls, clave, valor=""):
        cls.objects.update_or_create(clave=clave, defaults={"valor": valor, "actualizado": timezone.now()})

    @classmethod
    def leer(cls, clave):
        return cls.objects.filter(pk=clave).first()
