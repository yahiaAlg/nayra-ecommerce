from django.apps import AppConfig


class BookingsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "bookings"
    verbose_name = "Réservations"

    def ready(self):
        from . import signals  # noqa: F401  (entretien de la garde-robe, e-mails de réservation)
