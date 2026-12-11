"""
cart.forms

Spec 6.8 (panier, code promo) et 6.3 / 6.5 (ajout au panier). AddToCartForm
sert tous les points d'entrée — carte produit, page produit, « Composer ma
tenue » : ils envoient tous la même chose (produit, quantité, couleur,
taille, options). Les erreurs sont des phrases complètes, affichées en toasts
par la vue (P4).
"""

from django import forms

from catalog.models import Option, Product
from core.forms import StyledFormMixin

from .models import PromoCode
from .utils import build_selected_options

PROMO_INVALID_MESSAGE = "Ce code promo n'est pas valide."


class AddToCartForm(forms.Form):
    """
    BR-CART-01 : l'identité d'une ligne est (produit, couleur, taille, options
    triées). `options` accepte au plus un choix par groupe (6.5) et seulement
    des options DE CE produit. Un groupe sans choix reçoit son option par
    défaut (6.3) : la sélection est construite par cart.utils.build_selected_options,
    la même fonction que « Composer ma tenue » (même sélection, même prix, P1).
    """

    product_id = forms.IntegerField(widget=forms.HiddenInput, error_messages={"required": "Choisissez une pièce.", "invalid": "Choisissez une pièce."})
    quantity = forms.IntegerField(
        min_value=1, initial=1,
        error_messages={
            "required": "Indiquez une quantité.", "invalid": "La quantité doit être un nombre entier.",
            "min_value": "La quantité doit être d'au moins 1.",
        },
    )
    color = forms.CharField(required=False, max_length=50)
    size = forms.CharField(required=False, max_length=20)
    options = forms.ModelMultipleChoiceField(
        queryset=Option.objects.none(), required=False,
        error_messages={"invalid_choice": "Cette option n'existe pas pour cette pièce.", "invalid_pk_value": "Cette option n'existe pas pour cette pièce."},
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._product = None

    def clean_product_id(self):
        product_id = self.cleaned_data["product_id"]
        try:
            product = Product.objects.get(pk=product_id, is_active=True)
        except Product.DoesNotExist:
            raise forms.ValidationError("Cet article n'est plus disponible.")
        self._product = product
        self.fields["options"].queryset = Option.objects.filter(option_group__product=product)
        return product_id

    def clean(self):
        cleaned_data = super().clean()
        product = self._product
        if product is None:
            return cleaned_data

        quantity = cleaned_data.get("quantity")
        if quantity and not product.is_pre_order:
            if product.stock_quantity <= 0:
                self.add_error("quantity", f"« {product.name} » est épuisé.")
            elif quantity > product.stock_quantity:
                self.add_error("quantity", f"Il n'en reste que {product.stock_quantity} de « {product.name} ».")

        color = cleaned_data.get("color", "")
        available_colors = set(product.colors.values_list("name", flat=True))
        if available_colors:
            if not color:
                self.add_error("color", "Veuillez choisir une couleur.")
            elif color not in available_colors:
                self.add_error("color", "Cette couleur n'existe pas pour cette pièce.")
        elif color:
            cleaned_data["color"] = ""

        # BR-CAT-05 : la taille vaut pour les vêtements ET les accessoires dès que la pièce en propose.
        size = cleaned_data.get("size", "")
        available_sizes = set(product.sizes.values_list("label", flat=True))
        if available_sizes:
            if not size:
                self.add_error("size", "Veuillez choisir une taille.")
            elif size not in available_sizes:
                self.add_error("size", "Cette taille n'existe pas pour cette pièce.")
        elif size:
            cleaned_data["size"] = ""

        chosen = cleaned_data.get("options")
        if chosen:
            seen_groups = set()
            for option in chosen:
                if option.option_group_id in seen_groups:
                    self.add_error("options", f"Un seul choix est possible pour « {option.option_group.name} ».")
                    break
                seen_groups.add(option.option_group_id)
        return cleaned_data

    def get_product(self):
        """Disponible après un clean() réussi : le produit résolu depuis product_id."""
        return self._product

    def get_selected_options(self):
        """Options au format stocké sur CartItem (`price_delta` en texte, P1), défauts compris."""
        option_ids = [option.pk for option in self.cleaned_data.get("options") or []]
        return build_selected_options(self._product, option_ids)


class CartItemUpdateForm(forms.Form):
    """Spec 6.8 : le stepper de quantité (plancher 1, BR-CART-05)."""

    quantity = forms.IntegerField(
        min_value=1,
        error_messages={
            "required": "Indiquez une quantité.", "invalid": "La quantité doit être un nombre entier.",
            "min_value": "La quantité doit être d'au moins 1.",
        },
    )


class PromoCodeForm(StyledFormMixin, forms.Form):
    """
    Spec 6.8 / 7.4 : le champ de code promo du panier. Le contrôle ici donne le
    retour immédiat ; il n'est pas l'autorité — celle-ci est orders.utils
    (BR-CHK-05), parce qu'un code peut expirer entre les deux moments (15.1).
    Toute raison de refus (inconnu, désactivé, expiré, commande minimale) donne
    le même message : « Ce code promo n'est pas valide. »
    """

    code = forms.CharField(label="Code promo", max_length=30, error_messages={"required": PROMO_INVALID_MESSAGE})

    def __init__(self, *args, cart=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._cart = cart
        self._promo_code = None

    def clean_code(self):
        code = self.cleaned_data["code"].strip().upper()
        promo_code = PromoCode.objects.filter(code__iexact=code).first()
        subtotal = self._cart.subtotal if self._cart is not None else 0
        if promo_code is None or not promo_code.is_valid_for(subtotal):
            raise forms.ValidationError(PROMO_INVALID_MESSAGE)
        self._promo_code = promo_code
        return promo_code.code

    def get_promo_code(self):
        return self._promo_code
