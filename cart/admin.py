"""
cart.admin — un panier est la vue vivante d'une session, pas un enregistrement qu'on écrit à la main : lecture seule
(utile pour comprendre ce qu'une cliente voit). Seul `PromoCode` est une vraie donnée métier que l'administration gère.
"""
from django.contrib import admin

from .models import Cart, CartItem, PromoCode


class CartItemInline(admin.TabularInline):
    model = CartItem
    extra = 0
    can_delete = False
    fields = ("product", "quantity", "selected_color", "selected_size", "selected_options", "added_at")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Cart)
class CartAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "session_key", "line_count", "updated_at")
    search_fields = ("user__username", "user__email", "session_key")
    readonly_fields = ("user", "session_key", "created_at", "updated_at")
    inlines = [CartItemInline]

    @admin.display(description="Lignes")
    def line_count(self, obj):
        return obj.items.count()

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(PromoCode)
class PromoCodeAdmin(admin.ModelAdmin):
    list_display = ("code", "discount_percent", "valid_from", "valid_until", "min_order_value", "is_active")
    list_filter = ("is_active",)
    list_editable = ("is_active",)
    search_fields = ("code",)
