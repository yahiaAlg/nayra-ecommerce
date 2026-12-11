from django.apps import AppConfig


class CartConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "cart"
    verbose_name = "Panier"

    def ready(self):
        from . import signals  # noqa: F401  (fusion du panier invité à la connexion)
