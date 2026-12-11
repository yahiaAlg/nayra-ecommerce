"""
orders.chargily — paiement CIB / Edahabia par la page hébergée Chargily Pay (spéc. 6.10, 15.1 ; BR-PAY-04, BR-PAY-07).

Le seul module qui connaît le format des requêtes et des réponses de Chargily. Le reste du code passe par
`orders.payments.start_card_payment` (création / reprise du paiement) et par `process_webhook_event` (règlement).

Pourquoi une passerelle : CIB et Edahabia transitent par la SATIM ; un commerçant n'y accède que par un agrégateur déjà
raccordé, ce qu'est Chargily. Test et production sont deux environnements séparés (URL ET clés) : voir `settings`.

Principes
  * La redirection du navigateur n'est JAMAIS une preuve (P12) : les URL de retour ne servent qu'à une bannière
    (`?retour=succes|echec`). Seul le webhook signé règle la commande.
  * Signature : HMAC-SHA256 du corps BRUT avec CHARGILY_SECRET, comparée à temps constant.
  * Rejeu idempotent : un événement qui ne change rien n'écrit rien et n'envoie aucun e-mail.
  * Tout échec d'appel sortant devient `ChargilyError` ; la commande est gardée et la page propose « Réessayer ».

Écarts corrigés par rapport au bike
  * l'appel sortant a un délai maximal (`CHARGILY_TIMEOUT`) : le SDK n'en posait aucun et une passerelle muette
    bloquait la requête de la cliente ; l'appel HTTP est donc fait ici, sans le SDK ;
  * un paiement `confirmed` est FINAL : un `failed` / `canceled` / `expired` tardif ou rejoué ne le rétrograde plus ;
  * un échec ne s'applique qu'au paiement COURANT de la commande : l'événement d'un ancien paiement (remplacé par un
    « Réessayer ») ne casse pas le paiement en cours ;
  * un `paid` d'un ancien paiement est retrouvé par la référence de commande (métadonnées signées) : l'argent reçu
    n'est jamais perdu ;
  * le montant d'un `paid` doit correspondre au total de la commande, sinon rien n'est confirmé ;
  * l'URL du webhook vient de `reverse`, plus d'un chemin écrit en dur ; les URL de retour pointent sur la page de
    paiement française (`?retour=`).
"""
import hashlib
import hmac
import json
import logging
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

import requests
from django.conf import settings
from django.db import transaction
from django.urls import reverse

from .models import Order, OrderStatus, PaymentMethod, PaymentState

logger = logging.getLogger("orders.chargily")

# checkout.<événement> -> PaymentState. `pending` / `processing` (cliente en cours de paiement) et tout événement futur
# ne changent rien de notre côté : ils ne sont pas dans la table.
WEBHOOK_EVENT_STATES = {
    "checkout.paid": PaymentState.CONFIRMED,
    "checkout.failed": PaymentState.FAILED,
    "checkout.canceled": PaymentState.CANCELED,
    "checkout.expired": PaymentState.EXPIRED,
}

# Issues de `process_webhook_event` (pour les journaux et les tests ; la vue répond 200 pour toutes).
APPLIED = "applied"
DUPLICATE = "duplicate"
IGNORED_EVENT = "ignored_event"
UNKNOWN_ORDER = "unknown_order"
STALE = "stale"
AMOUNT_MISMATCH = "amount_mismatch"


class ChargilyError(Exception):
    """Chargily est injoignable, a refusé la demande ou a répondu sans les champs attendus."""


class MalformedWebhook(Exception):
    """Corps authentifié mais illisible : la vue répond 400."""


# -- Appel sortant -----------------------------------------------------------------------------------------------------

def _amount_in_dzd(order):
    """
    `amount` est un entier de dinars entiers (pas de ×100). Arrondi au dinar le plus proche, la moitié vers le haut :
    un total de x,50 ne fait jamais perdre un demi-dinar à la cliente. Le webhook compare au MÊME calcul.
    """
    return int(order.total.to_integral_value(rounding=ROUND_HALF_UP))


def _return_url(order, outcome):
    """Retour du navigateur : la page de paiement de la commande, avec `?retour=succes|echec` (bannière seulement, P12)."""
    return f"{settings.SITE_URL}{reverse('orders:order_payment', args=[order.reference])}?retour={outcome}"


def _post_checkout(payload):
    """L'unique appel HTTP sortant (point de substitution des tests)."""
    response = requests.post(
        settings.CHARGILY_API_URL.rstrip("/") + "/checkouts",
        headers={"Authorization": f"Bearer {settings.CHARGILY_SECRET}", "Content-Type": "application/json"},
        json=payload,
        timeout=settings.CHARGILY_TIMEOUT,
    )
    response.raise_for_status()
    return response.json()


def create_checkout_for_order(order):
    """
    Crée le paiement hébergé de `order`, enregistre son identifiant et son lien, remet l'état à « en attente » et
    retourne le lien. Toute panne (clé absente, réseau, délai, refus, réponse incomplète) lève `ChargilyError`.
    """
    if not settings.CHARGILY_SECRET:
        raise ChargilyError("CHARGILY_SECRET n'est pas renseignée.")
    amount = _amount_in_dzd(order)
    if amount <= 0:
        raise ChargilyError(f"Montant invalide pour la commande {order.reference} : {amount}.")
    try:
        body = _post_checkout({
            "amount": amount,
            "currency": "dzd",
            "success_url": _return_url(order, "succes"),
            "failure_url": _return_url(order, "echec"),
            "webhook_endpoint": f"{settings.SITE_URL}{reverse('orders:chargily_webhook')}",
            "description": f"Commande NAYRA {order.reference}",
            "locale": "fr",
            "metadata": [{"order_reference": order.reference}],
        })
        checkout_id, checkout_url = str(body["id"]), str(body["checkout_url"])
        if not checkout_id or not checkout_url:
            raise KeyError("réponse vide")
    except Exception as exc:  # noqa: BLE001 — un seul type d'erreur pour l'appelant
        logger.warning("Création du paiement Chargily impossible (commande %s) : %s", order.reference, exc)
        raise ChargilyError(str(exc)) from exc

    order.chargily_checkout_id = checkout_id
    order.chargily_checkout_url = checkout_url
    order.payment_state = PaymentState.PENDING
    order.save(update_fields=["chargily_checkout_id", "chargily_checkout_url", "payment_state"])
    return checkout_url


# -- Webhook -----------------------------------------------------------------------------------------------------------

def verify_webhook_signature(payload, signature):
    """
    HMAC-SHA256 du corps BRUT (`request.body`, avant tout `json.loads` : re-sérialiser change les octets et casse la
    signature) avec CHARGILY_SECRET, comparé à temps constant. Sans secret configuré, rien n'est jamais accepté.
    """
    if not signature or not settings.CHARGILY_SECRET:
        return False
    computed = hmac.new(settings.CHARGILY_SECRET.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature, computed)


def parse_webhook_body(payload):
    """Corps brut -> (type d'événement, données). `MalformedWebhook` si la structure n'est pas celle d'un événement."""
    try:
        event = json.loads(payload)
        event_type, data = event["type"], event["data"]
    except (ValueError, KeyError, TypeError) as exc:
        raise MalformedWebhook(str(exc)) from exc
    if not isinstance(event_type, str) or not isinstance(data, dict):
        raise MalformedWebhook("type ou données invalides")
    return event_type, data


def _metadata_reference(metadata):
    """Référence de commande placée par `create_checkout_for_order` (liste de dictionnaires ; un dictionnaire seul toléré)."""
    for item in metadata if isinstance(metadata, list) else [metadata]:
        if isinstance(item, dict) and item.get("order_reference"):
            return str(item["order_reference"])
    return ""


def _amount_matches(order, data):
    """Un montant absent n'invalide pas l'événement ; un montant présent doit être celui de la commande."""
    amount = data.get("amount")
    if amount is None:
        return True
    try:
        return int(Decimal(str(amount))) == _amount_in_dzd(order)
    except (InvalidOperation, ValueError):
        return False


def _find_order(checkout_id, reference, is_paid_event):
    cards = Order.objects.select_for_update().filter(payment_method=PaymentMethod.CIB)
    order = cards.filter(chargily_checkout_id=checkout_id).first() if checkout_id else None
    if order is None and is_paid_event and reference:
        order = cards.filter(reference=reference).first()  # paiement d'un ancien lien : l'argent est réel, on le retrouve
    return order


def process_webhook_event(event_type, data):
    """
    Applique un événement DÉJÀ authentifié et lu. Retourne l'issue (constantes ci-dessus). Une seule écriture, sous
    verrou de ligne : deux livraisons simultanées du même événement ne produisent qu'une transition, donc qu'un e-mail
    (le signal de commande n'envoie que sur un vrai changement d'état).
    """
    new_state = WEBHOOK_EVENT_STATES.get(event_type)
    if new_state is None:
        return IGNORED_EVENT
    checkout_id = str(data.get("id") or "")
    is_paid = new_state == PaymentState.CONFIRMED

    with transaction.atomic():
        order = _find_order(checkout_id, _metadata_reference(data.get("metadata")), is_paid)
        if order is None:
            logger.info("Événement %s sans commande correspondante (paiement %s).", event_type, checkout_id)
            return UNKNOWN_ORDER
        if order.payment_state == new_state:
            return DUPLICATE
        if order.payment_state == PaymentState.CONFIRMED:
            logger.info("Commande %s : %s ignoré, le paiement est déjà confirmé.", order.reference, event_type)
            return STALE
        if not is_paid and order.chargily_checkout_id != checkout_id:
            logger.info("Commande %s : %s ignoré, il concerne un ancien paiement.", order.reference, event_type)
            return STALE
        if is_paid and not _amount_matches(order, data):
            logger.error("Commande %s : montant payé %r ≠ total attendu %s. Rien n'est confirmé.",
                         order.reference, data.get("amount"), _amount_in_dzd(order))
            return AMOUNT_MISMATCH

        fields = ["payment_state"]
        if is_paid and order.chargily_checkout_id != checkout_id:
            order.chargily_checkout_id, order.chargily_checkout_url = checkout_id, ""
            fields += ["chargily_checkout_id", "chargily_checkout_url"]
        if is_paid and order.status == OrderStatus.CANCELLED:
            logger.error("Commande %s ANNULÉE mais payée : remboursement à faire.", order.reference)
        order.payment_state = new_state
        order.save(update_fields=fields)
        return APPLIED
