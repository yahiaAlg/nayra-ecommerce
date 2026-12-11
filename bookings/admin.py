"""
bookings.admin — côté administrateur (et Commercial) des réservations (BR-BK-04). Le personnel de magasin passe par la file
du site, limitée à son magasin ; ici rien n'est limité, et `status` est modifiable directement : terminer une retouche
ici avance quand même l'entretien conseillé (signal), exactement comme depuis la file.

Un créneau déjà confirmé pour un autre rendez-vous (contrainte « un seul confirmé par magasin, date et créneau ») est un
message d'erreur du formulaire, jamais une erreur serveur.
"""
from django.contrib import admin, messages
from django.core.exceptions import NON_FIELD_ERRORS
from django.db import IntegrityError, transaction

from .models import AlterationBooking, AlterationTier, FittingBooking, TimeSlot

SLOT_TAKEN = "Un autre rendez-vous est déjà confirmé sur ce créneau : l'enregistrement a été refusé."
SLOT_TAKEN_FORM = "Un autre rendez-vous est déjà confirmé sur ce créneau (même magasin, même date, même demi-journée)."


class SlotMessageFormMixin:
    """Remplace le message technique de la contrainte (« La contrainte « unique_confirmed_… » n'est pas respectée ») par une phrase claire."""

    def _post_clean(self):
        super()._post_clean()
        errors = self._errors.get(NON_FIELD_ERRORS) if self._errors else None
        if not errors:
            return
        replaced = [
            SLOT_TAKEN_FORM if "unique_confirmed" in str(e.message) else e  # message déjà formaté : le nom de la contrainte y figure
            for e in errors.as_data()
        ]
        self._errors[NON_FIELD_ERRORS] = self.error_class(replaced, error_class="nonfield", renderer=self.renderer)


class BookingAdminMixin:
    def _with_slot_message(self, form):
        return type(form.__name__, (SlotMessageFormMixin, form), {})

    def get_form(self, request, obj=None, **kwargs):
        return self._with_slot_message(super().get_form(request, obj, **kwargs))

    def get_changelist_form(self, request, **kwargs):
        return self._with_slot_message(super().get_changelist_form(request, **kwargs))

    def save_model(self, request, obj, form, change):
        try:
            with transaction.atomic():
                super().save_model(request, obj, form, change)
        except IntegrityError:  # filet : la validation du formulaire l'attrape d'abord
            self.message_user(request, SLOT_TAKEN, level=messages.ERROR)


@admin.register(AlterationTier)
class AlterationTierAdmin(admin.ModelAdmin):
    list_display = ("name", "price", "is_active")
    list_editable = ("price", "is_active")
    list_filter = ("is_active",)


@admin.register(FittingBooking)
class FittingBookingAdmin(BookingAdminMixin, admin.ModelAdmin):
    list_display = ("__str__", "status", "date", "time_slot", "first_name", "last_name", "email")
    list_filter = ("status", "store", "date")
    list_editable = ("status",)
    search_fields = ("first_name", "last_name", "email", "product__name", "store__name")
    autocomplete_fields = ("product", "store", "user")
    date_hierarchy = "date"
    readonly_fields = ("created_at", "updated_at")


@admin.register(AlterationBooking)
class AlterationBookingAdmin(BookingAdminMixin, admin.ModelAdmin):
    list_display = ("__str__", "status", "date", "time_slot", "alteration_tier", "contact_first_name", "contact_last_name")
    list_filter = ("status", "store", "alteration_tier", "date")
    list_editable = ("status",)
    search_fields = ("contact_first_name", "contact_last_name", "contact_email", "product__name", "store__name")
    autocomplete_fields = ("product", "store", "user", "wardrobe_entry")
    date_hierarchy = "date"
    readonly_fields = ("created_at", "updated_at")


@admin.register(TimeSlot)
class TimeSlotAdmin(admin.ModelAdmin):
    """
    Les créneaux proposés par les formulaires. `code` est ce que chaque réservation enregistre : modifiable seulement à la
    création (le renommer orphelinerait les réservations faites). Retirer un créneau = décocher `is_active` : les anciennes
    réservations affichent toujours leur libellé.
    """

    list_display = ("code", "label", "sort_order", "is_active")
    list_editable = ("label", "sort_order", "is_active")
    list_filter = ("is_active",)
    search_fields = ("code", "label")
    ordering = ("sort_order", "code")

    def get_readonly_fields(self, request, obj=None):
        return ("code",) if obj else ()
