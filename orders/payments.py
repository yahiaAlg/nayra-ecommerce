"""
orders.payments — LE point d'appel du paiement par carte (CIB / Edahabia).

Les vues n'appellent jamais Chargily directement : elles appellent `start_card_payment(order)` et rien d'autre.

Contrat :
  * retourne l'URL vers laquelle rediriger la cliente (page hébergée) ;
  * REPREND un paiement vivant (`order.can_resume_card_checkout` : on renvoie `chargily_checkout_url`) au lieu d'en
    créer un second ; en crée un nouveau seulement si `order.can_retry_card_payment` (BR-PAY-07) ;
  * lève `CardPaymentError` si la passerelle est injoignable ou refuse, ou si la commande n'a rien à payer par carte :
    la commande est gardée, la page de paiement propose « Réessayer » (spéc. 6.10, 15.1) ;
  * ses URL de retour sont `orders:order_payment` avec `?retour=succes` / `?retour=echec` : une bannière, JAMAIS un état
    de paiement (P12). Seul le webhook signé confirme (`orders.chargily.process_webhook_event`).

La ligne de commande est verrouillée pendant la décision : deux clics simultanés sur « Réessayer » ne créent pas deux
paiements (le second reprend celui du premier).
"""
from django.db import transaction

from .models import Order


class CardPaymentError(Exception):
    """La passerelle de paiement est injoignable ou a refusé la demande, ou la commande n'est pas payable par carte."""


def start_card_payment(order):
    """Retourne l'URL de paiement hébergée pour `order` (reprise ou création). `CardPaymentError` sinon."""
    from . import chargily

    try:
        with transaction.atomic():
            locked = Order.objects.select_for_update().get(pk=order.pk)
            if locked.can_resume_card_checkout:
                url = locked.chargily_checkout_url
            elif locked.can_retry_card_payment:
                url = chargily.create_checkout_for_order(locked)
            else:
                raise CardPaymentError("Cette commande ne peut pas être réglée par carte.")
    except chargily.ChargilyError as exc:
        raise CardPaymentError(str(exc)) from exc
    order.refresh_from_db()  # l'appelant continue avec l'état à jour (identifiant, lien, état)
    return url
