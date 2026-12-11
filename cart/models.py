import hashlib
import json
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class Cart(models.Model):
    """
    Le panier d'une visiteuse est lié à sa session ; celui d'une cliente
    connectée est lié à son compte et la suit d'un appareil à l'autre
    (BR-CART-02). À la connexion, le panier de session est fusionné dans celui
    du compte (BR-CART-03) — fait par un signal, pas ici.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True, related_name="cart",
        verbose_name="utilisatrice",
    )
    session_key = models.CharField("clé de session", max_length=40, null=True, blank=True, db_index=True)
    created_at = models.DateTimeField("créé le", auto_now_add=True)
    updated_at = models.DateTimeField("mis à jour le", auto_now=True)

    class Meta:
        verbose_name = "panier"
        verbose_name_plural = "paniers"
        constraints = [
            models.UniqueConstraint(
                fields=["session_key"],
                condition=models.Q(user__isnull=True),
                name="unique_guest_cart_session",
            ),
        ]

    def __str__(self):
        return f"Panier n° {self.pk} ({self.user or self.session_key})"

    def clean(self):
        if not self.user_id and not self.session_key:
            raise ValidationError("Un panier doit appartenir à une utilisatrice ou à une session visiteuse.")

    @property
    def subtotal(self):
        """BR-CART-04 : toujours dérivé des prix actuels des lignes, jamais mis en cache."""
        return sum((item.line_total for item in self.items.all()), start=0)

    @property
    def item_count(self):
        return sum((item.quantity for item in self.items.all()), start=0)


class CartItem(models.Model):
    """
    L'identité d'une ligne est (produit, couleur, taille, options triées) —
    BR-CART-01. Une identité identique incrémente la quantité ; toute
    différence crée une ligne séparée, même pour le même produit.
    """

    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name="items", verbose_name="panier")
    product = models.ForeignKey(
        "catalog.Product", on_delete=models.CASCADE, related_name="cart_items", verbose_name="produit"
    )
    quantity = models.PositiveIntegerField("quantité", default=1)
    selected_color = models.CharField("couleur choisie", max_length=50, blank=True)
    selected_size = models.CharField("taille choisie", max_length=20, blank=True)
    selected_options = models.JSONField(
        "options choisies", default=list, blank=True,
        help_text="Liste de dictionnaires {option_group, option, price_delta} choisis sur la fiche produit ou dans « Composer ma tenue ».",
    )
    options_key = models.CharField(
        "clé des options", max_length=64, editable=False, db_index=True,
        help_text="Hash déterministe des choix ; forme avec produit + panier l'identité de la ligne.",
    )
    added_at = models.DateTimeField("ajouté le", auto_now_add=True)

    class Meta:
        verbose_name = "article du panier"
        verbose_name_plural = "articles du panier"
        ordering = ["-added_at"]
        constraints = [
            models.UniqueConstraint(fields=["cart", "product", "options_key"], name="unique_cart_line_identity"),
        ]

    def clean(self):
        if self.quantity < 1:
            raise ValidationError({"quantity": "La quantité doit être d'au moins 1 (BR-CART-05)."})

    def compute_options_key(self):
        options_sorted = sorted(
            self.selected_options or [],
            key=lambda o: (o.get("option_group", ""), o.get("option", "")),
        )
        payload = json.dumps(
            {"color": self.selected_color, "size": self.selected_size, "options": options_sorted},
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode()).hexdigest()

    def save(self, *args, **kwargs):
        self.options_key = self.compute_options_key()
        super().save(*args, **kwargs)

    @property
    def unit_price(self):
        """
        BR-CART-04 : prix unitaire = prix de base + deltas des options, calculé
        à la volée. `price_delta` est stocké en chaîne dans le JSON (un
        JSONField ne sait pas sérialiser Decimal) et reconverti via
        Decimal(str(...)) pour rester un calcul monétaire exact.
        """
        options_total = sum(
            (Decimal(str(o.get("price_delta", 0))) for o in (self.selected_options or [])),
            start=Decimal("0"),
        )
        return self.product.price + options_total

    @property
    def line_total(self):
        return self.unit_price * self.quantity

    def __str__(self):
        return f"{self.quantity} x {self.product.name}"


class PromoCode(models.Model):
    """Code promo du panier / paiement, en pourcentage (BR-CHK-03/05)."""

    code = models.CharField("code", max_length=30, unique=True)
    discount_percent = models.DecimalField("remise (%)", max_digits=5, decimal_places=2)
    valid_from = models.DateTimeField("valide à partir du")
    valid_until = models.DateTimeField("valide jusqu'au")
    min_order_value = models.DecimalField("commande minimale (DA)", max_digits=10, decimal_places=2, default=0)
    is_active = models.BooleanField("actif", default=True)

    class Meta:
        verbose_name = "code promo"
        verbose_name_plural = "codes promo"
        ordering = ["code"]

    def __str__(self):
        return self.code

    def clean(self):
        if not (0 < self.discount_percent <= 100):
            raise ValidationError({"discount_percent": "Doit être supérieur à 0 et au plus 100 (BR-CHK-05)."})
        if self.valid_until <= self.valid_from:
            raise ValidationError({"valid_until": "Doit être postérieure au début de validité."})

    def save(self, *args, **kwargs):
        self.code = self.code.upper()
        super().save(*args, **kwargs)

    def is_valid_for(self, subtotal, at=None):
        """BR-CHK-05 : actif, dans sa fenêtre de validité, et sous-total ≥ commande minimale."""
        at = at or timezone.now()
        return self.is_active and self.valid_from <= at <= self.valid_until and subtotal >= self.min_order_value
