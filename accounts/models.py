from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from core.constants import language_choices, wilaya_choices


class UserRole(models.TextChoices):
    CUSTOMER = "customer", "Cliente"
    STORE_STAFF = "store_staff", "Personnel de magasin"
    ADMIN = "admin", "Administrateur"


class UserProfile(models.Model):
    """
    Extension OneToOne du modèle User de Django. Porte le rôle utilisé pour
    le cloisonnement des permissions (BR-ACC-04) et les champs de l'onglet
    Préférences du compte.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile", verbose_name="utilisateur"
    )
    role = models.CharField("rôle", max_length=20, choices=UserRole.choices, default=UserRole.CUSTOMER)
    store = models.ForeignKey(
        "stores.Store", on_delete=models.SET_NULL, null=True, blank=True, related_name="staff_profiles",
        verbose_name="magasin",
        help_text="Obligatoire pour le rôle Personnel de magasin (BR-ACC-04) ; la file de réservations est limitée à ce magasin.",
    )
    phone = models.CharField("téléphone", max_length=30, blank=True)
    date_of_birth = models.DateField("date de naissance", null=True, blank=True)
    preferred_language = models.CharField(
        "langue préférée", max_length=5, choices=language_choices, default="fr"
    )

    # Onglet Préférences : trois bascules de notification.
    marketing_opt_in = models.BooleanField(
        "nouveautés produits", default=True, help_text="Actualités et nouveautés — activé par défaut."
    )
    order_notifications_opt_in = models.BooleanField(
        "notifications de commande", default=True, help_text="Notifications de commande — activé par défaut."
    )
    promo_opt_in = models.BooleanField(
        "offres promotionnelles", default=False, help_text="Offres promotionnelles — désactivé par défaut."
    )

    created_at = models.DateTimeField("créé le", auto_now_add=True)
    updated_at = models.DateTimeField("mis à jour le", auto_now=True)

    class Meta:
        verbose_name = "profil utilisateur"
        verbose_name_plural = "profils utilisateurs"

    def __str__(self):
        return f"{self.user} ({self.get_role_display()})"

    def clean(self):
        if self.role == UserRole.STORE_STAFF and not self.store_id:
            raise ValidationError({"store": "Le personnel de magasin doit être rattaché à un magasin (BR-ACC-04)."})
        if self.role != UserRole.STORE_STAFF and self.store_id:
            raise ValidationError({"store": "Seul le personnel de magasin peut être rattaché à un magasin."})


class Address(models.Model):
    """Adresse de livraison enregistrée d'une cliente. Une seule adresse par
    défaut par utilisateur : en enregistrer une nouvelle retire l'indicateur
    aux autres (BR-ACC-05)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="addresses", verbose_name="utilisateur"
    )
    label = models.CharField("libellé", max_length=50, blank=True, help_text="Ex. : « Domicile », « Bureau ».")
    street = models.CharField("adresse", max_length=255)
    city = models.CharField("commune", max_length=100, help_text="Commune / ville.")
    postal_code = models.CharField("code postal", max_length=20)
    wilaya = models.CharField("wilaya", max_length=2, choices=wilaya_choices)
    is_default = models.BooleanField("adresse par défaut", default=False)
    created_at = models.DateTimeField("créée le", auto_now_add=True)

    class Meta:
        verbose_name = "adresse"
        verbose_name_plural = "adresses"
        ordering = ["-is_default", "-created_at"]

    def __str__(self):
        return f"{self.street}, {self.city} ({self.user})"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_default:
            Address.objects.filter(user=self.user).exclude(pk=self.pk).update(is_default=False)


class WardrobeEntry(models.Model):
    """
    Une pièce du dressing d'une cliente (« Ma garde-robe »). Créée
    automatiquement à l'achat d'un vêtement, une entrée par unité (BR-ORD-05) —
    cette création est faite par un signal, pas ici.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="wardrobe_entries", verbose_name="utilisatrice"
    )
    product = models.ForeignKey(
        "catalog.Product", on_delete=models.PROTECT, related_name="wardrobe_entries", verbose_name="produit"
    )
    order_item = models.ForeignKey(
        "orders.OrderItem", on_delete=models.SET_NULL, null=True, blank=True, related_name="wardrobe_entry",
        verbose_name="ligne de commande",
        help_text="Lie cette entrée à l'achat qui l'a créée, le cas échéant.",
    )
    piece_code = models.CharField("code pièce", max_length=17, unique=True)
    guarantee_active = models.BooleanField("garantie couture active", default=True)
    care_due_at = models.DateField("entretien conseillé le", null=True, blank=True)
    added_at = models.DateTimeField("ajoutée le", auto_now_add=True)
    returned_at = models.DateTimeField(
        "retournée le", null=True, blank=True, editable=False,
        help_text="Renseigné quand le retour de cette pièce est remboursé (BR-RET-11). L'entrée est conservée, "
                  "marquée « Retournée » ; ses réservations de retouche restent.",
    )

    class Meta:
        verbose_name = "pièce de la garde-robe"
        verbose_name_plural = "garde-robe"
        ordering = ["-added_at"]

    def __str__(self):
        return f"{self.product.name} - {self.piece_code} ({self.user})"

    @property
    def is_returned(self):
        return self.returned_at is not None

    def clean(self):
        if self.product_id and not self.product.is_clothing:
            raise ValidationError({"product": "Seuls les vêtements peuvent être ajoutés à la garde-robe."})
