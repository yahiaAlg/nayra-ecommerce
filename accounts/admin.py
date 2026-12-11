"""
accounts.admin — comptes, rôles, adresses, garde-robe.

Le profil (rôle, magasin, téléphone, préférences) s'édite en ligne sur la fiche de l'utilisateur plutôt que dans une
page à part. Le rôle « personnel de magasin » exige un magasin : la règle est celle du modèle (`UserProfile.clean`), le
formulaire en ligne la fait respecter.
"""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.contrib.auth.models import User

from .models import Address, UserProfile, WardrobeEntry


class UserProfileInline(admin.StackedInline):
    model = UserProfile
    can_delete = False
    verbose_name_plural = "Profil"
    fk_name = "user"
    fields = ("role", "store", "phone", "date_of_birth", "preferred_language", "marketing_opt_in", "order_notifications_opt_in", "promo_opt_in")


class UserAdmin(DjangoUserAdmin):
    inlines = (UserProfileInline,)
    list_display = (*DjangoUserAdmin.list_display, "role")
    list_select_related = ("profile",)

    @admin.display(description="Rôle")
    def role(self, obj):
        return obj.profile.get_role_display() if hasattr(obj, "profile") else "—"


admin.site.unregister(User)
admin.site.register(User, UserAdmin)


@admin.register(Address)
class AddressAdmin(admin.ModelAdmin):
    list_display = ("user", "label", "street", "city", "wilaya", "is_default")
    list_filter = ("wilaya", "is_default")
    search_fields = ("user__username", "user__email", "street", "city", "postal_code")
    autocomplete_fields = ("user",)


@admin.register(WardrobeEntry)
class WardrobeEntryAdmin(admin.ModelAdmin):
    """Ajoutées par le signal à la commande ; le code pièce est une preuve d'achat : on ne le modifie pas."""

    list_display = ("piece_code", "product", "user", "guarantee_active", "care_due_at", "added_at")
    list_filter = ("guarantee_active",)
    search_fields = ("piece_code", "user__username", "user__email", "product__name")
    autocomplete_fields = ("user", "product")
    raw_id_fields = ("order_item",)
    readonly_fields = ("piece_code", "added_at")
