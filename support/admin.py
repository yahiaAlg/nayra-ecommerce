"""support.admin — messages du formulaire de contact (page Contact et centre d'aide), à trier par l'administration."""
from django.contrib import admin

from .models import ContactMessage


@admin.register(ContactMessage)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display = ("name", "department", "email", "subject", "is_resolved", "created_at")
    list_filter = ("department", "is_resolved")
    list_editable = ("is_resolved",)
    search_fields = ("name", "email", "subject", "message")
    readonly_fields = ("name", "email", "department", "subject", "message", "user", "created_at")
    date_hierarchy = "created_at"

    def has_add_permission(self, request):
        return False  # un message ne vient que d'une cliente qui écrit
