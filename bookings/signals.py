"""
bookings.signals

BR-BK-05 : terminer une retouche liée à une entrée de garde-robe repousse son
« Entretien conseillé » de l'intervalle de la formule (calcul dans
bookings.utils.calculate_next_care_due).

E-mails (bookings/notifications.py) : FittingBooking et AlterationBooking
partagent le même cycle (Demandé -> Confirmé / Annulé -> Terminé, piloté par
la file du magasin, bookings.views), donc une seule paire de récepteurs couvre
les deux modèles. Même schéma « statut précédent mémorisé au pre_save » que
orders.signals ; les envois partent après commit.
"""

from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.utils import timezone

from accounts.models import WardrobeEntry
from core.emails import send_after_commit

from .models import AlterationBooking, BookingStatus, FittingBooking
from .utils import calculate_next_care_due


@receiver(pre_save, sender=AlterationBooking)
@receiver(pre_save, sender=FittingBooking)
def stash_previous_status(sender, instance, **kwargs):
    """Mémorise le statut en base pour que post_save détecte une vraie transition."""
    if instance._state.adding:
        instance._previous_status = None
    else:
        instance._previous_status = (
            sender.objects.filter(pk=instance.pk).values_list("status", flat=True).first()
        )


@receiver(post_save, sender=AlterationBooking)
def update_wardrobe_care_date(sender, instance, created, **kwargs):
    """BR-BK-05 : pousse `care_due_at` de la pièce liée, une seule fois, au passage à « Terminé »."""
    if created or not instance.wardrobe_entry_id:
        return
    if instance.status != BookingStatus.COMPLETED or instance._previous_status == BookingStatus.COMPLETED:
        return

    next_due = calculate_next_care_due(timezone.localdate(), instance.alteration_tier.name)
    WardrobeEntry.objects.filter(pk=instance.wardrobe_entry_id).update(care_due_at=next_due)


@receiver(post_save, sender=AlterationBooking)
@receiver(post_save, sender=FittingBooking)
def send_booking_mail(sender, instance, created, **kwargs):
    """
    Création : « demande reçue » à la cliente + alerte au personnel. Ensuite :
    e-mail de statut à chaque vraie transition (confirmer / annuler / terminer
    depuis la file du magasin). Ne lève jamais (core.emails).
    """
    from . import notifications

    booking_type = "fitting" if sender is FittingBooking else "alteration"

    if created:
        send_after_commit(notifications.send_booking_received, instance, booking_type)
        return

    previous = instance._previous_status
    if previous is not None and previous != instance.status:
        send_after_commit(notifications.send_booking_status_update, instance, booking_type)
