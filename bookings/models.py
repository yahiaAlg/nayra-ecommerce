from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from core.constants import time_slot_choices


class TimeSlot(models.Model):
    """
    Un créneau demi-journée réservable proposé par les formulaires Essayage et
    Retouches, et source des choix `time_slot` des deux modèles de réservation
    via core.constants.time_slot_choices.

    Les horaires sont une décision d'exploitation, pas de code : ajouter un
    créneau du soir ou décaler l'après-midi se fait dans l'admin.
    `is_active` retire un créneau des formulaires tout en laissant les
    réservations existantes afficher leur libellé.
    """

    code = models.SlugField(
        "code", max_length=20, unique=True,
        help_text="Stocké sur les réservations, ex. « morning ». Le modifier orpheline les réservations existantes — ajoutez plutôt un nouveau créneau.",
    )
    label = models.CharField(
        "libellé", max_length=100, help_text="Ce que voit la cliente, ex. « Matin (9h00 - 13h00) »."
    )
    is_active = models.BooleanField(
        "actif", default=True, help_text="Décochez pour ne plus proposer ce créneau sans le supprimer."
    )
    sort_order = models.PositiveSmallIntegerField(
        "ordre", default=0, help_text="Les plus petits nombres apparaissent en premier."
    )

    class Meta:
        verbose_name = "créneau"
        verbose_name_plural = "créneaux"
        ordering = ["sort_order", "code"]

    def __str__(self):
        return self.label


class BookingStatus(models.TextChoices):
    REQUESTED = "requested", "Demandé"
    CONFIRMED = "confirmed", "Confirmé"
    COMPLETED = "completed", "Terminé"
    CANCELLED = "cancelled", "Annulé"


class AlterationTierName(models.TextChoices):
    HEM = "hem", "Ourlet"
    FIT = "fit", "Ajustement de taille"
    FULL = "full", "Retouche complète"


class AlterationTier(models.Model):
    """L'une des trois formules de retouche à prix fixe."""

    name = models.CharField("formule", max_length=30, choices=AlterationTierName.choices, unique=True)
    price = models.DecimalField("prix (DA)", max_digits=8, decimal_places=2)
    description = models.TextField("description", blank=True)
    is_active = models.BooleanField("active", default=True)

    class Meta:
        verbose_name = "formule de retouche"
        verbose_name_plural = "formules de retouche"
        ordering = ["price"]

    def __str__(self):
        return f"{self.get_name_display()} ({self.price:,.0f} DA)".replace(",", "\u202f")


class FittingBooking(models.Model):
    """
    Un rendez-vous d'essayage. La disponibilité du créneau est garantie en
    base pour les réservations CONFIRMED (BR-BK-02) ; le contrôle des
    demandes REQUESTED concurrentes se fait au niveau du formulaire (BR-BK-01).
    """

    product = models.ForeignKey(
        "catalog.Product", on_delete=models.PROTECT, related_name="fitting_bookings", verbose_name="pièce"
    )
    store = models.ForeignKey(
        "stores.Store", on_delete=models.PROTECT, related_name="fitting_bookings", verbose_name="magasin"
    )
    date = models.DateField("date")
    time_slot = models.CharField("créneau", max_length=20, choices=time_slot_choices)
    first_name = models.CharField("prénom", max_length=100)
    last_name = models.CharField("nom", max_length=100)
    email = models.EmailField("e-mail")
    phone = models.CharField("téléphone", max_length=30)
    usual_size = models.CharField("taille habituelle", max_length=20)
    terms_acknowledged = models.BooleanField("conditions d'essayage acceptées", default=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="fitting_bookings", verbose_name="utilisatrice",
    )
    status = models.CharField("statut", max_length=20, choices=BookingStatus.choices, default=BookingStatus.REQUESTED)
    created_at = models.DateTimeField("créé le", auto_now_add=True)
    updated_at = models.DateTimeField("mis à jour le", auto_now=True)

    class Meta:
        verbose_name = "réservation d'essayage"
        verbose_name_plural = "réservations d'essayage"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["store", "date", "time_slot"],
                condition=models.Q(status=BookingStatus.CONFIRMED),
                name="unique_confirmed_fitting_slot",
            ),
        ]

    def __str__(self):
        return f"Essayage - {self.product.name} @ {self.store.name} le {self.date}"

    def clean(self):
        if self.date and self.date <= timezone.localdate():
            raise ValidationError({"date": "La date d'essayage doit être au plus tôt demain."})
        if not self.terms_acknowledged:
            raise ValidationError({"terms_acknowledged": "Les conditions d'essayage doivent être acceptées (BR-BK-07)."})
        if self.product_id and not self.product.is_clothing:
            raise ValidationError({"product": "L'essayage concerne uniquement les vêtements (BR-BK-07)."})


class AlterationBooking(models.Model):
    """Un rendez-vous de retouche."""

    wardrobe_entry = models.ForeignKey(
        "accounts.WardrobeEntry", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="alteration_bookings", verbose_name="pièce de la garde-robe",
        help_text="La pièce possédée concernée, quand la réservation vient de « Ma garde-robe ».",
    )
    product = models.ForeignKey(
        "catalog.Product", on_delete=models.PROTECT, related_name="alteration_bookings", verbose_name="pièce"
    )
    store = models.ForeignKey(
        "stores.Store", on_delete=models.PROTECT, related_name="alteration_bookings", verbose_name="magasin"
    )
    alteration_tier = models.ForeignKey(
        AlterationTier, on_delete=models.PROTECT, related_name="bookings", verbose_name="formule de retouche"
    )
    date = models.DateField("date")
    time_slot = models.CharField("créneau", max_length=20, choices=time_slot_choices)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="alteration_bookings", verbose_name="utilisatrice",
    )
    contact_first_name = models.CharField("prénom", max_length=100)
    contact_last_name = models.CharField("nom", max_length=100)
    contact_email = models.EmailField("e-mail")
    contact_phone = models.CharField("téléphone", max_length=30)
    status = models.CharField("statut", max_length=20, choices=BookingStatus.choices, default=BookingStatus.REQUESTED)
    created_at = models.DateTimeField("créé le", auto_now_add=True)
    updated_at = models.DateTimeField("mis à jour le", auto_now=True)

    class Meta:
        verbose_name = "réservation de retouche"
        verbose_name_plural = "réservations de retouche"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["store", "date", "time_slot"],
                condition=models.Q(status=BookingStatus.CONFIRMED),
                name="unique_confirmed_alteration_slot",
            ),
        ]

    def __str__(self):
        return f"Retouche - {self.product.name} @ {self.store.name} le {self.date}"

    def clean(self):
        if self.date and self.date <= timezone.localdate():
            raise ValidationError({"date": "La date de retouche doit être au plus tôt demain."})
        if self.wardrobe_entry_id and self.user_id and self.wardrobe_entry.user_id != self.user_id:
            raise ValidationError({"wardrobe_entry": "La pièce doit appartenir à l'utilisatrice de la réservation."})
