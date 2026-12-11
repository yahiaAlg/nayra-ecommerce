"""
bookings.notifications

E-mails d'essayage et de retouche, via core.emails, déclenchés par
bookings/signals.py. Deux événements, communs aux deux types de réservation
(même BookingStatus, même file du magasin) :

- Demande reçue (REQUESTED, à la création) : un e-mail à la cliente, un à
  l'administration + Commercial **et à la boîte du magasin** quand elle est
  renseignée, pour que le personnel traite la file (bookings:store_queue).
- Statut modifié (le personnel confirme / annule / termine depuis la file --
  seul endroit où le statut change après la création) : un e-mail à la
  cliente. L'« approbation » est la transition REQUESTED -> CONFIRMED.

FittingBooking et AlterationBooking nomment différemment les champs de contact
(first_name... / contact_first_name...) mais sont interchangeables pour
l'envoi : _describe() les ramène à une forme unique que les gabarits lisent.
"""

from django.conf import settings
from django.urls import reverse

from core.emails import send_branded_email, send_staff_email


def _describe(booking, booking_type):
    """Normalise les champs de contact des deux modèles en une seule forme."""
    if booking_type == "fitting":
        first_name, last_name = booking.first_name, booking.last_name
        email, phone = booking.email, booking.phone
        label = "Essayage"
    else:
        first_name, last_name = booking.contact_first_name, booking.contact_last_name
        email, phone = booking.contact_email, booking.contact_phone
        label = "Retouche"
    return {
        "booking": booking,
        "booking_type": booking_type,
        "booking_label": label,
        "first_name": first_name,
        "last_name": last_name,
        "email": email,
        "phone": phone,
    }


def admin_booking_url(booking, booking_type):
    """Lien direct vers la page admin de la réservation."""
    model = "fittingbooking" if booking_type == "fitting" else "alterationbooking"
    return f"{settings.SITE_URL}{reverse(f'admin:bookings_{model}_change', args=[booking.pk])}"


def send_booking_received(booking, booking_type):
    """Une fois, à la création de la réservation -- voir bookings/signals.py."""
    context = _describe(booking, booking_type)
    article = "Nouvel" if booking_type == "fitting" else "Nouvelle"
    send_branded_email(
        to=context["email"],
        subject=f"{context['booking_label']} — demande reçue",
        template_name="booking_received_customer",
        context=context,
    )
    send_staff_email(
        subject=f"{article} {context['booking_label'].lower()} — {booking.store.name}",
        template_name="booking_received_staff",
        context={**context, "admin_booking_url": admin_booking_url(booking, booking_type)},
        reply_to=context["email"],
        extra_to=[booking.store.email] if booking.store.email else None,
    )


def send_booking_status_update(booking, booking_type):
    """À chaque vraie transition de statut après la création -- voir bookings/signals.py."""
    context = _describe(booking, booking_type)
    send_branded_email(
        to=context["email"],
        subject=f"{context['booking_label']} — {booking.get_status_display()}",
        template_name="booking_status_update_customer",
        context=context,
    )
