"""
support.notifications

E-mails du formulaire de contact, via core.emails, déclenchés par
support/signals.py à la création d'un ContactMessage. Identiques que la
soumission vienne de la page Contact ou du Centre d'aide.
"""

from django.conf import settings
from django.urls import reverse

from core.emails import send_branded_email, send_staff_email


def send_contact_acknowledgement(message):
    """Confirme à la cliente la réception de son message, avec une copie de ce qu'elle a envoyé."""
    send_branded_email(
        to=message.email,
        subject="Nous avons bien reçu votre message",
        template_name="contact_ack_customer",
        context={"message": message},
    )


def send_contact_staff_alert(message):
    """Alerte l'administration + Commercial, avec réponse directe vers la cliente."""
    send_staff_email(
        subject=f"Nouveau message — {message.get_department_display()}",
        template_name="contact_alert_staff",
        context={
            "message": message,
            "admin_url": f"{settings.SITE_URL}{reverse('admin:support_contactmessage_change', args=[message.pk])}",
        },
        reply_to=message.email,
    )
