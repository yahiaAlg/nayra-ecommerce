from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "Configuration"

    def ready(self):
        from . import signals  # noqa: F401  (invalide le cache des listes de choix)
        from . import checks  # noqa: F401  (contrôles `check --deploy` propres au projet)
