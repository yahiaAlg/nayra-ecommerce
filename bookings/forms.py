"""
bookings.forms

Spec 6.12 (Essayage) et 6.13 (Retouches). Les deux formulaires répètent les
contrôles du `clean()` des modèles (date au plus tôt demain, appartenance de
la pièce) pour que l'erreur sorte comme une erreur de formulaire — jamais une
erreur serveur — et ajoutent le conflit de créneau (BR-BK-01/02,
bookings.utils.check_slot_conflict) que les docstrings des modèles laissent
volontairement à cette couche. Le texte d'une erreur n'est jamais dit deux
fois (core.forms.SkipDuplicateModelErrorsMixin).

`user` : une cliente connectée voit ses coordonnées pré-remplies (6.12.1) ; la
vue pose `booking.user`.
"""

from django import forms

from accounts.models import WardrobeEntry
from catalog.models import Product, ProductType
from core.forms import SkipDuplicateModelErrorsMixin, StyledFormMixin, user_contact_initial
from orders.models import OrderStatus
from stores.models import Store

from .models import AlterationBooking, AlterationTier, FittingBooking
from core.utils import format_money

from .utils import check_slot_conflict, earliest_booking_date

SLOT_TAKEN_MESSAGE = "Ce magasin a déjà une réservation à cette date et sur ce créneau. Choisissez un autre créneau."
DATE_TOO_EARLY_MESSAGE = "La date doit être au plus tôt demain."
_DATE_ERRORS = {"required": "Veuillez choisir une date.", "invalid": "Cette date n'est pas valide."}


def owned_wardrobe_entries(user):
    """
    Les pièces de la garde-robe de `user` : le périmètre d'une retouche
    « Depuis ma garde-robe ». Les entrées liées à une commande annulée sont
    écartées ; celles ajoutées à la main (sans lien de commande) restent.
    Vide pour une invitée — elle ne peut pas réserver sur une entrée (6.13.2).
    """
    if user is None or not user.is_authenticated:
        return WardrobeEntry.objects.none()
    return (
        WardrobeEntry.objects.filter(user=user)
        .exclude(order_item__order__status=OrderStatus.CANCELLED)
        .select_related("product")
        .order_by("-added_at")
    )


class _BookingFormMixin(StyledFormMixin, SkipDuplicateModelErrorsMixin):
    """Date « à partir de demain » (contrôle + attribut `min` du champ), créneau et conflit."""

    def _setup_date_widget(self):
        self.fields["date"].widget = forms.DateInput(
            attrs={"type": "date", "min": earliest_booking_date().isoformat()}, format="%Y-%m-%d",
        )
        self.fields["date"].widget.attrs["class"] = "form-control"

    def clean_date(self):
        value = self.cleaned_data["date"]
        if value < earliest_booking_date():
            raise forms.ValidationError(DATE_TOO_EARLY_MESSAGE)
        return value

    def _check_slot(self, model_cls, cleaned_data):
        store, date_, slot = cleaned_data.get("store"), cleaned_data.get("date"), cleaned_data.get("time_slot")
        if store and date_ and slot and check_slot_conflict(model_cls, store, date_, slot, exclude_pk=self.instance.pk):
            self.add_error("time_slot", SLOT_TAKEN_MESSAGE)


class FittingBookingForm(_BookingFormMixin, forms.ModelForm):
    """
    Spec 6.12 : pièce (vêtement), magasin, date (dès demain), créneau demi-journée
    (défini en admin), prénom, nom, e-mail, téléphone, taille habituelle, et
    l'acceptation obligatoire des conditions d'essayage.
    """

    date = forms.DateField(label="Date souhaitée", error_messages=_DATE_ERRORS)
    terms_acknowledged = forms.BooleanField(
        label="J'accepte les conditions d'essayage",
        error_messages={"required": "Veuillez accepter les conditions d'essayage pour réserver."},
    )

    class Meta:
        model = FittingBooking
        fields = [
            "product", "store", "date", "time_slot", "first_name", "last_name",
            "email", "phone", "usual_size", "terms_acknowledged",
        ]
        labels = {"product": "Pièce", "store": "Magasin", "time_slot": "Créneau", "email": "Adresse e-mail"}
        error_messages = {
            "product": {"required": "Veuillez choisir une pièce.", "invalid_choice": "Cette pièce n'est pas disponible à l'essayage."},
            "store": {"required": "Veuillez choisir un magasin.", "invalid_choice": "Ce magasin n'est pas disponible."},
            "time_slot": {"required": "Veuillez choisir un créneau.", "invalid_choice": "Ce créneau n'est pas proposé."},
            "first_name": {"required": "Veuillez indiquer votre prénom."},
            "last_name": {"required": "Veuillez indiquer votre nom."},
            "email": {"required": "Veuillez indiquer votre adresse e-mail.", "invalid": "Cette adresse e-mail n'est pas valide."},
            "phone": {"required": "Veuillez indiquer votre numéro de téléphone."},
            "usual_size": {"required": "Veuillez indiquer votre taille habituelle."},
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.filter(product_type=ProductType.CLOTHING, is_active=True)
        self.fields["store"].queryset = Store.objects.filter(is_active=True)
        self.fields["product"].empty_label = "Choisissez une pièce"
        self.fields["product"].label_from_instance = lambda product: f"{product.name} — {format_money(product.price)}"  # prix à côté du choix (6.12.1), sans JS
        self.fields["store"].empty_label = "Choisissez un magasin"
        self._setup_date_widget()
        if not self.is_bound:
            for name, value in user_contact_initial(user).items():
                self.initial.setdefault(name, value)

    def clean(self):
        cleaned_data = super().clean()
        self._check_slot(FittingBooking, cleaned_data)
        return cleaned_data


class AlterationBookingForm(_BookingFormMixin, forms.ModelForm):
    """
    Spec 6.13 : une formule (cartes sélectionnables qui remplissent un champ caché
    obligatoire), la pièce, le magasin, la date, le créneau, les coordonnées.

    La pièce vient de la garde-robe (« Depuis ma garde-robe ») ou se choisit
    dans le catalogue. Si une entrée de garde-robe est choisie, `product` est
    déduit d'elle, jamais posté (il ne peut pas être forgé). L'entrée doit
    appartenir à la cliente connectée ; une invitée ne peut pas en choisir une.
    """

    date = forms.DateField(label="Date souhaitée", error_messages=_DATE_ERRORS)

    class Meta:
        model = AlterationBooking
        fields = [
            "wardrobe_entry", "product", "store", "alteration_tier", "date", "time_slot",
            "contact_first_name", "contact_last_name", "contact_email", "contact_phone",
        ]
        labels = {
            "wardrobe_entry": "Depuis ma garde-robe", "product": "Pièce", "store": "Magasin",
            "alteration_tier": "Formule", "time_slot": "Créneau", "contact_email": "Adresse e-mail",
            "contact_first_name": "Prénom", "contact_last_name": "Nom", "contact_phone": "Téléphone",
        }
        widgets = {"alteration_tier": forms.HiddenInput}
        error_messages = {
            "store": {"required": "Veuillez choisir un magasin.", "invalid_choice": "Ce magasin n'est pas disponible."},
            "alteration_tier": {"required": "Veuillez choisir une formule de retouche.", "invalid_choice": "Cette formule n'est pas proposée."},
            "time_slot": {"required": "Veuillez choisir un créneau.", "invalid_choice": "Ce créneau n'est pas proposé."},
            "contact_first_name": {"required": "Veuillez indiquer votre prénom."},
            "contact_last_name": {"required": "Veuillez indiquer votre nom."},
            "contact_email": {"required": "Veuillez indiquer votre adresse e-mail.", "invalid": "Cette adresse e-mail n'est pas valide."},
            "contact_phone": {"required": "Veuillez indiquer votre numéro de téléphone."},
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._user = user
        self._is_authenticated = bool(user is not None and user.is_authenticated)

        self.fields["store"].queryset = Store.objects.filter(is_active=True)
        self.fields["store"].empty_label = "Choisissez un magasin"
        self.fields["alteration_tier"].queryset = AlterationTier.objects.filter(is_active=True)
        self.fields["product"].queryset = Product.objects.filter(product_type=ProductType.CLOTHING, is_active=True)
        self.fields["product"].required = False  # déduit de la garde-robe quand une entrée est choisie
        self.fields["product"].empty_label = "Choisissez une pièce"
        self.fields["wardrobe_entry"].required = False
        self.fields["wardrobe_entry"].queryset = owned_wardrobe_entries(user)
        self.fields["wardrobe_entry"].empty_label = "Une autre pièce"
        self.fields["wardrobe_entry"].label_from_instance = lambda entry: f"{entry.product.name} — {entry.piece_code}"  # pas le nom d'utilisatrice
        self.fields["wardrobe_entry"].error_messages["invalid_choice"] = "Cette pièce n'appartient pas à votre garde-robe."
        self._setup_date_widget()
        if not self.is_bound:
            initial = user_contact_initial(user)
            for src, dest in (("first_name", "contact_first_name"), ("last_name", "contact_last_name"),
                              ("email", "contact_email"), ("phone", "contact_phone")):
                if src in initial:
                    self.initial.setdefault(dest, initial[src])

    def clean(self):
        cleaned_data = super().clean()
        entry = cleaned_data.get("wardrobe_entry")

        if entry is not None:
            cleaned_data["product"] = entry.product  # jamais lu depuis la requête
        else:
            raw_entry = str(self.data.get(self.add_prefix("wardrobe_entry")) or "").strip() if self.is_bound else ""
            if raw_entry and not self._is_authenticated:
                # Une invitée n'a aucune entrée : « choix invalide » se lirait comme un bogue, on dit pourquoi.
                self.errors.pop("wardrobe_entry", None)
                self.add_error("wardrobe_entry", "Connectez-vous pour réserver une retouche depuis votre garde-robe.")
            elif "wardrobe_entry" not in self.errors and not cleaned_data.get("product") and "product" not in self.errors:
                self.add_error("product", "Veuillez choisir la pièce à retoucher.")

        self._check_slot(AlterationBooking, cleaned_data)
        return cleaned_data
