"""
support.signals

E-mails (support/notifications.py) : chaque ContactMessage -- venant de la page
Contact ou du formulaire intégré à l'Aide, qui passent tous deux par le même
chemin d'enregistrement (support.views.handle_contact_submission) -- déclenche
un accusé à l'expéditrice et une alerte au personnel dès sa création.
"""

from django.db.models.signals import post_save
from django.dispatch import receiver

from core.emails import send_after_commit

from .models import ContactMessage


@receiver(post_save, sender=ContactMessage)
def send_contact_mail(sender, instance, created, **kwargs):
    """Ne lève jamais (core.emails avale les échecs) : le formulaire n'est jamais bloqué."""
    if not created:
        return
    from . import notifications

    send_after_commit(notifications.send_contact_acknowledgement, instance)
    send_after_commit(notifications.send_contact_staff_alert, instance)
