"""
core.signals

Garde honnête le cache de core.constants.

Les listes de choix (wilayas, langues, créneaux) sont lues à presque chaque
requête -- chaque <select>, chaque `get_wilaya_display()` -- et écrites
quasiment jamais ; core.constants les met donc en cache par processus. Les
récepteurs ci-dessous rendent ce cache sûr : modifier une wilaya dans
l'admin prend effet à la requête suivante, pas au prochain redémarrage.

Enregistré depuis core.apps.CoreConfig.ready.
"""

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from core.constants import clear_choice_cache


@receiver(post_save, sender="core.Wilaya")
@receiver(post_delete, sender="core.Wilaya")
def _invalidate_wilaya_choices(sender, **kwargs):
    clear_choice_cache("wilaya")


@receiver(post_save, sender="core.Language")
@receiver(post_delete, sender="core.Language")
def _invalidate_language_choices(sender, **kwargs):
    clear_choice_cache("language")


@receiver(post_save, sender="bookings.TimeSlot")
@receiver(post_delete, sender="bookings.TimeSlot")
def _invalidate_time_slot_choices(sender, **kwargs):
    clear_choice_cache("time_slot")
