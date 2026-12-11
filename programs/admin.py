"""programs.admin — plans de paiement échelonné (6.15) et formules Protection NAYRA (6.16), sélectionnables au paiement."""
from django.contrib import admin

from .models import InstallmentPlan, ProtectionTier


@admin.register(InstallmentPlan)
class InstallmentPlanAdmin(admin.ModelAdmin):
    list_display = ("term_months", "apr", "zero_down_option", "is_featured", "is_active")
    list_filter = ("zero_down_option", "is_featured", "is_active")
    list_editable = ("apr", "is_featured", "is_active")
    ordering = ("term_months",)


@admin.register(ProtectionTier)
class ProtectionTierAdmin(admin.ModelAdmin):
    list_display = ("name", "price", "excess_amount", "is_featured", "is_active")
    list_filter = ("is_featured", "is_active")
    list_editable = ("price", "is_featured", "is_active")
    ordering = ("price",)
