from django.db import models
from django.utils.text import slugify

from core.constants import wilaya_choices


class Store(models.Model):
    """Un point de vente / retouche physique."""

    name = models.CharField("nom", max_length=150)
    slug = models.SlugField("identifiant URL", max_length=170, unique=True, blank=True)
    city = models.CharField("ville", max_length=100)
    wilaya = models.CharField("wilaya", max_length=2, choices=wilaya_choices)
    address = models.CharField("adresse", max_length=255, help_text="Adresse complète sur une seule ligne.")
    phone = models.CharField("téléphone", max_length=30)
    email = models.EmailField("e-mail", blank=True)
    latitude = models.DecimalField("latitude", max_digits=9, decimal_places=6)
    longitude = models.DecimalField("longitude", max_digits=9, decimal_places=6)
    hours = models.CharField("horaires", max_length=255, help_text="Horaires d'ouverture lisibles.")
    is_active = models.BooleanField("actif", default=True)

    class Meta:
        verbose_name = "magasin"
        verbose_name_plural = "magasins"
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.city}, {self.get_wilaya_display()})"

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def has_pending_bookings(self):
        """Sert à bloquer la désactivation tant que des réservations sont en cours (BR-BK-06)."""
        return (
            self.fitting_bookings.filter(status__in=["requested", "confirmed"]).exists()
            or self.alteration_bookings.filter(status__in=["requested", "confirmed"]).exists()
        )
