"""
stores.admin — l'annuaire des magasins. `is_active` ne s'édite que par la fiche (pas dans la liste) pour que `save_model`
applique la règle de désactivation à chaque fois.
"""
from django.contrib import admin, messages

from .models import Store


@admin.register(Store)
class StoreAdmin(admin.ModelAdmin):
    list_display = ("name", "city", "wilaya", "phone", "is_active")
    list_filter = ("wilaya", "is_active")
    search_fields = ("name", "city", "address")
    prepopulated_fields = {"slug": ("name",)}

    def save_model(self, request, obj, form, change):
        """
        BR-BK-06 : un magasin qui a des réservations en cours reste actif, avec un avertissement (le personnel du magasin
        a besoin de sa file). La réactivation est toujours permise.
        """
        if change and not obj.is_active and obj.has_pending_bookings():
            obj.is_active = True
            self.message_user(
                request,
                f"« {obj.name} » est resté actif : il a encore des réservations en cours. Réaffectez-les ou terminez-les d'abord.",
                level=messages.WARNING,
            )
        super().save_model(request, obj, form, change)
