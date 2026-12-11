"""
core.admin — tout ce qui se configure est une donnée (spéc. 3.10) : identité de l'entreprise, réglages de commande,
wilayas, TVA, zones de livraison, langues.

`CompanyInfo` et `CheckoutSettings` sont des singletons : « Ajouter » disparaît dès qu'une ligne existe, la
suppression est interdite et la liste renvoie directement à l'unique fiche.
"""
from django.contrib import admin
from django.shortcuts import redirect

from .models import CheckoutSettings, CompanyInfo, Language, ShippingZone, VATRate, Wilaya

admin.site.site_header = "NAYRA — Administration"
admin.site.site_title = "Administration NAYRA"
admin.site.index_title = "Gestion de la boutique"
admin.site.index_template = "admin/core/index.html"  # ajoute le lien « Statistiques » pour qui y a droit


class SingletonAdminMixin:
    """Une seule ligne : pas d'ajout une fois créée, pas de suppression, la liste mène à la fiche."""

    def has_add_permission(self, request):
        return not self.model.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        obj = self.model.get_solo()
        return redirect(f"admin:{self.model._meta.app_label}_{self.model._meta.model_name}_change", obj.pk)


@admin.register(CompanyInfo)
class CompanyInfoAdmin(SingletonAdminMixin, admin.ModelAdmin):
    fieldsets = (
        ("Marque", {
            "fields": ("trade_name", "tagline", "logo"),
            "description": "`trade_name` est le nom affiché partout (en-tête, titres de page, pied de page, factures) : "
                           "renommer l'entreprise ici la renomme sur tout le site.",
        }),
        ("Identité légale", {"fields": ("legal_name", "registration_number", "vat_number")}),
        ("Adresse du siège", {"fields": ("street", "city", "postal_code", "wilaya")}),
        ("Contact", {"fields": ("email", "phone", "website")}),
        ("Réseaux sociaux", {"fields": ("instagram_url", "facebook_url", "youtube_url", "twitter_url")}),
        ("Coordonnées bancaires de l'entreprise", {"fields": ("bank_name", "iban", "bic_swift")}),
        ("Compte de vente (virement BaridiMob / CCP)", {
            "fields": ("sales_account_holder", "sales_bank_name", "sales_rip", "sales_ccp_number", "sales_payment_email", "sales_payment_note"),
            "description": "Affiché sur la page de paiement des commandes par virement. Sans RIP, BaridiMob n'est pas proposé.",
        }),
        ("Facturation", {"fields": ("default_currency", "default_vat_rate", "invoice_footer_note")}),
    )
    readonly_fields = ("updated_at",)


@admin.register(CheckoutSettings)
class CheckoutSettingsAdmin(SingletonAdminMixin, admin.ModelAdmin):
    """
    Les chiffres qui étaient des constantes. Le seuil de livraison gratuite se relit après tout changement de prix :
    trop bas, il rend silencieusement inatteignables les paliers payants.
    """

    fieldsets = (
        ("Tarifs de livraison", {
            "fields": ("free_shipping_threshold", "standard_shipping_fee", "express_shipping_surcharge"),
            "description": "S'appliquent aux wilayas sans zone de livraison propre ; le tarif d'une zone l'emporte toujours. "
                           "Le seuil de livraison gratuite vaut pour toute commande, quelles que soient la zone et la méthode.",
        }),
        ("Paiement en ligne", {
            "fields": ("card_payments_enabled", "card_payments_unavailable_note"),
            "description": "L'intégration CIB / Edahabia (Chargily) reste branchée quand cette case est décochée : l'option est "
                           "simplement affichée « bientôt disponible » et refusée côté serveur. Cochez-la quand Chargily a "
                           "validé le compte ET l'application, et que les vraies clés CHARGILY_* sont dans l'environnement.",
        }),
    )
    readonly_fields = ("updated_at",)


@admin.register(VATRate)
class VATRateAdmin(admin.ModelAdmin):
    list_display = ("wilaya", "rate_percent", "is_active")
    list_filter = ("is_active",)
    list_editable = ("rate_percent", "is_active")
    search_fields = ("wilaya",)
    ordering = ("wilaya",)


@admin.register(ShippingZone)
class ShippingZoneAdmin(admin.ModelAdmin):
    """Tarifs par wilaya : modifier les tarifs et l'activation dans la liste évite 58 passages par la fiche après une hausse de transporteur."""

    list_display = ("wilaya", "home_fee", "desk_fee", "delivery_days_min", "delivery_days_max", "is_active")
    list_filter = ("is_active",)
    list_editable = ("home_fee", "desk_fee", "delivery_days_min", "delivery_days_max", "is_active")
    search_fields = ("wilaya",)
    ordering = ("wilaya",)


@admin.register(Wilaya)
class WilayaAdmin(admin.ModelAdmin):
    """
    Les wilayas derrière chaque liste déroulante. Ajouter une wilaya (réforme de 2026) est une action ici, pas un
    déploiement. Désactiver la retire des listes tout en laissant les commandes existantes afficher son nom.
    """

    list_display = ("code", "name", "is_active")
    list_editable = ("name", "is_active")
    list_filter = ("is_active",)
    search_fields = ("code", "name")
    ordering = ("code",)


@admin.register(Language)
class LanguageAdmin(admin.ModelAdmin):
    """Langues d'interface proposées dans Compte > Préférences."""

    list_display = ("code", "name", "sort_order", "is_active")
    list_editable = ("name", "sort_order", "is_active")
    list_filter = ("is_active",)
    search_fields = ("code", "name")
    ordering = ("sort_order", "code")
