"""
orders.notifications

E-mails de commande, envoyés via core.emails et déclenchés par
orders/signals.py (jamais directement par une vue). Les événements :

- **Commande passée** : un e-mail à la cliente (reçu + prochaine étape selon
  le mode de paiement), un aux équipes (admin + Commercial). Toujours envoyé,
  quelle que soit UserProfile.order_notifications_opt_in : c'est le reçu de la
  transaction, pas une mise à jour facultative.
- **Statut modifié** (action du personnel uniquement -- pas d'annulation en
  libre-service) : un e-mail à la cliente, soumis à order_notifications_opt_in
  pour les comptes. Les invitées n'ont pas de profil : toujours notifiées.
- **Suivi mis à jour** : liste de ce qui a changé (étape, transporteur,
  numéro), mêmes règles d'opt-out.

Le règlement par virement (BaridiMob / CCP) n'a pas de passerelle qui rappelle
le site : il avance par e-mails, un par étape, pour que personne n'attende
sans savoir :

- Instructions de paiement : envoyées avec le reçu (compte de vente + lien de
  retour pour téléverser le justificatif).
- Justificatif reçu : accusé à la cliente + alerte à l'administration avec le
  fichier en pièce jointe (rapprochement bancaire sans se connecter).
- Justificatif confirmé / refusé : l'issue, à la cliente. Un refus porte la
  note du vérificateur et le lien de re-téléversement, car c'est presque
  toujours une erreur corrigeable.

Les e-mails de paiement ignorent order_notifications_opt_in (BR-PAY-08) : ce
ne sont pas des mises à jour de statut, c'est la transaction elle-même. Les
justificatifs, données financières personnelles, ne sont envoyés qu'à la boîte
admin -- jamais aux boîtes Commercial, qui n'y ont pas accès (spéc. 15.3).
"""

import logging

from django.conf import settings
from django.urls import reverse

from core.constants import get_wilaya_name
from core.emails import (
    admin_order_url, guess_mimetype, send_admin_email, send_branded_email, send_staff_email,
)

logger = logging.getLogger("orders.notifications")


def _track_url(order):
    return f"{settings.SITE_URL}{reverse('orders:order_track', args=[order.reference])}"


def _payment_url(order):
    return f"{settings.SITE_URL}{reverse('orders:order_payment', args=[order.reference])}"


def _payment_context(order, **extra):
    """Contexte commun aux e-mails de virement : la commande, où payer, où revenir."""
    from core.models import CompanyInfo

    return {
        "order": order,
        "company": CompanyInfo.get_solo(),
        "payment_url": _payment_url(order),
        "admin_url": f"{settings.SITE_URL}{reverse('admin:orders_paymentproof_changelist')}",
        **extra,
    }


def _customer_should_be_notified(order):
    """Les clientes inscrites peuvent se désabonner des mises à jour de statut ; pas du reçu."""
    if not order.user_id:
        return True
    profile = getattr(order.user, "profile", None)
    return profile is None or profile.order_notifications_opt_in


def _customer_email(order):
    """L'adresse donnée au paiement, à défaut celle du compte ou de l'invitée."""
    return order.contact_email or (order.user.email if order.user_id else "") or order.guest_email


def _shipment_details(order):
    """Transporteur, numéro de suivi et étape la plus avancée, relus en base."""
    from .models import latest_reached_event

    events = list(order.shipment_events.all())
    carrier = next((e.carrier for e in reversed(events) if e.carrier), "")
    number = next((e.tracking_number for e in reversed(events) if e.tracking_number), "")
    latest = latest_reached_event(events)
    return {
        "carrier": carrier,
        "tracking_number": number,
        "current_stage": latest.get_stage_display() if latest else "",
    }


def send_order_confirmation(order):
    """Une fois, à la création de la commande -- voir orders/signals.py."""
    recipient = order.contact_email
    context = {
        "order": order,
        "items": order.items.select_related("product").all(),
        "track_url": _track_url(order),
        "payment_url": _payment_url(order),
        "delivery_wilaya_name": get_wilaya_name(order.delivery_wilaya),
    }
    send_branded_email(
        to=recipient,
        subject=f"Commande confirmée — {order.reference}",
        template_name="order_confirmation_customer",
        context=context,
    )
    # Admin + Commercial, avec un lien direct vers la page admin de la commande.
    send_staff_email(
        subject=f"Nouvelle commande — {order.reference}",
        template_name="order_confirmation_staff",
        context={**context, "admin_order_url": admin_order_url(order)},
        reply_to=recipient,
    )


def send_order_status_update(order):
    """À chaque changement de statut réel après la création -- voir orders/signals.py."""
    recipient = _customer_email(order)
    if not _customer_should_be_notified(order):
        logger.info("Mise à jour de %s non envoyée : la cliente a désactivé les notifications", order.reference)
        return
    if not recipient:
        logger.warning("Mise à jour de %s non envoyée : aucune adresse e-mail sur la commande", order.reference)
        return
    order.refresh_from_db()  # statut (et suivi) tels que validés, pas tels que tenus par l'appelant
    send_branded_email(
        to=recipient,
        subject=f"Commande {order.reference} — {order.get_status_display()}",
        template_name="order_status_update_customer",
        context={
            "order": order,
            "track_url": _track_url(order),
            **_shipment_details(order),
            "changes": getattr(order, "_tracking_change_lines", []),
        },
    )


def send_shipment_update(order, lines):
    """Le personnel a mis le suivi à jour (étape, transporteur, numéro) sans changer le statut."""
    recipient = _customer_email(order)
    if not recipient or not lines or not _customer_should_be_notified(order):
        return
    order.refresh_from_db()
    send_branded_email(
        to=recipient,
        subject=f"Commande {order.reference} — Mise à jour de l'expédition",
        template_name="shipment_update_customer",
        context={"order": order, "lines": lines, "track_url": _track_url(order), **_shipment_details(order)},
    )


def send_payment_instructions(order):
    """
    Avec le reçu d'une commande par virement : le compte de vente où payer,
    dans la boîte de la cliente plutôt que sur une page qu'elle a quittée.
    """
    send_branded_email(
        to=order.contact_email,
        subject=f"Instructions de paiement — {order.reference}",
        template_name="payment_instructions_customer",
        context=_payment_context(order),
    )


def send_payment_proof_received(proof):
    """
    Au téléversement d'un justificatif : accusé à la cliente, alerte (fichier
    joint) à l'administration. La pièce jointe est lue défensivement : un
    fichier illisible ne doit pas coûter l'alerte elle-même.
    """
    order = proof.order
    context = _payment_context(order, proof=proof)

    send_branded_email(
        to=order.contact_email,
        subject=f"Justificatif reçu — {order.reference}",
        template_name="payment_proof_received_customer",
        context=context,
    )

    attachments = []
    try:
        with proof.file.open("rb") as handle:
            name = proof.original_filename or "justificatif"
            attachments.append((name, handle.read(), guess_mimetype(name)))
    except Exception:  # noqa: BLE001 -- l'alerte compte plus que la pièce jointe
        logger.warning("Impossible de joindre le justificatif %s à l'alerte admin", proof.pk)

    send_admin_email(
        subject=f"Justificatif à vérifier — {order.reference}",
        template_name="payment_proof_admin",
        context=context,
        reply_to=order.contact_email,
        attachments=attachments,
    )


def send_payment_confirmed(order, proof=None):
    """Quand un justificatif est confirmé ou qu'un paiement par carte aboutit : le « paiement reçu » de la cliente."""
    send_branded_email(
        to=order.contact_email,
        subject=f"Paiement confirmé — {order.reference}",
        template_name="payment_confirmed_customer",
        context=_payment_context(order, proof=proof, track_url=_track_url(order)),
    )


def send_payment_rejected(order, proof=None):
    """
    Quand un justificatif est refusé : la note du vérificateur, mot pour mot.
    « Refusé » sans motif ne donne rien à corriger, et la commande reste
    ouverte au téléversement précisément pour que la cliente puisse agir.
    """
    send_branded_email(
        to=order.contact_email,
        subject=f"Justificatif à corriger — {order.reference}",
        template_name="payment_rejected_customer",
        context=_payment_context(order, proof=proof),
    )


def send_card_payment_incomplete(order):
    """
    Quand un paiement CIB / Edahabia passe à FAILED, CANCELED ou EXPIRED
    (webhook Chargily). Trois issues ordinaires et récupérables -- carte
    refusée, onglet fermé, délai écoulé : le message dit « réessayez », pas
    « refusé », et le bouton ramène directement au réessai.
    """
    send_branded_email(
        to=order.contact_email,
        subject=f"Paiement non abouti — {order.reference}",
        template_name="card_payment_incomplete_customer",
        context=_payment_context(order),
    )


# ---------------------------------------------------------------------------
# Retours et remboursements (extension). Ignorent order_notifications_opt_in : décisions sur l'argent de la cliente.
# Le lien mène pour l'instant au suivi de la commande ; la sous-étape 2c le fait pointer vers la page du retour.
# ---------------------------------------------------------------------------

def _return_url(return_request):
    return f"{settings.SITE_URL}{reverse('orders:return_detail', args=[return_request.reference])}"


def _admin_return_url(return_request):
    from core.emails import admin_return_url

    return admin_return_url(return_request)


def _return_context(return_request, **extra):
    return {
        "return_request": return_request,
        "order": return_request.order,
        "items": return_request.items.all(),
        "return_url": _return_url(return_request),
        **extra,
    }


def send_return_requested(return_request):
    """Une fois, à la demande : accusé à la cliente, alerte à l'administration et au Commercial."""
    return_request = type(return_request).objects.select_related("order").get(pk=return_request.pk)
    context = _return_context(return_request)
    send_branded_email(
        to=return_request.contact_email,
        subject=f"Demande de retour reçue — {return_request.reference}",
        template_name="return_requested_customer",
        context=context,
    )
    send_staff_email(
        subject=f"Nouvelle demande de retour — {return_request.reference}",
        template_name="return_requested_staff",
        context={**context, "admin_return_url": _admin_return_url(return_request)},
        reply_to=return_request.contact_email,
    )


def send_return_approved(return_request):
    """Approuvé : la note du vérificateur est la consigne de renvoi, montrée telle quelle."""
    return_request = type(return_request).objects.select_related("order").get(pk=return_request.pk)
    send_branded_email(
        to=return_request.contact_email,
        subject=f"Retour approuvé — {return_request.reference}",
        template_name="return_approved_customer",
        context=_return_context(return_request),
    )


def send_return_rejected(return_request):
    """Refusé : la note est envoyée verbatim (BR-RET-08)."""
    return_request = type(return_request).objects.select_related("order").get(pk=return_request.pk)
    send_branded_email(
        to=return_request.contact_email,
        subject=f"Retour refusé — {return_request.reference}",
        template_name="return_rejected_customer",
        context=_return_context(return_request),
    )


def send_return_refunded(return_request):
    """Remboursement effectué : montant, mode et référence, relus en base."""
    return_request = type(return_request).objects.select_related("order", "refund").get(pk=return_request.pk)
    send_branded_email(
        to=return_request.contact_email,
        subject=f"Remboursement effectué — {return_request.reference}",
        template_name="return_refunded_customer",
        context=_return_context(return_request, refund=return_request.refund),
    )
