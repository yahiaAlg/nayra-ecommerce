"""
orders.signals

Effets automatiques d'une commande :

- BR-ORD-03 / BR-CAT-07 : passer commande décrémente le stock de chaque
  produit (plancher à zéro) ; annuler le restaure **une seule fois** ;
  supprimer une commande encore « En traitement » le restaure aussi. La
  vérification faisant foi reste celle du checkout (BR-CHK-01).
- BR-ORD-05 : une cliente inscrite qui achète un vêtement obtient une entrée
  de garde-robe **par unité** (code pièce généré, accounts.utils). Aucune
  pour une invitée ni pour un accessoire.
- Suivi : les six étapes de la chronologie sont créées à la création de la
  commande, « Commande passée » faite et horodatée, les autres en attente.
- Règlement : `payment_state` est dérivé du mode de paiement à la création
  seulement (BR-PAY-01), puis piloté par les justificatifs (virement) ou le
  webhook Chargily (carte). Garder ces transitions ici, et non dans l'action
  admin ou la vue de téléversement, les rend identiques quel que soit
  l'auteur : script, admin ou shell produisent le même changement d'état et
  le même e-mail.
- E-mails (orders/notifications.py) : reçu à la création ; e-mail de statut à
  chaque changement ultérieur ; e-mails de paiement à chaque transition.
  Tous partent **après commit** (core.emails.send_after_commit) : une commande
  est créée avant ses lignes, dans une seule transaction.

Retours (extension, BR-RET-*) : un changement de statut de ReturnRequest déclenche, ici et nulle part ailleurs, la remise
en stock (reçu en bon état, une seule fois par article), le marquage « Retournée » de la garde-robe (remboursé) et les
e-mails. Les fonctions de orders/returns.py ne font que décider et horodater ; elles ne touchent jamais la commande.

Garde-fous communs
------------------
- Un enregistrement partiel (`save(update_fields=[...])`) ne touche que ses
  champs : un récepteur ne réagit à `status` / `payment_state` que s'il est
  dans update_fields (ou s'il n'y en a pas). Sans cela, enregistrer
  `payment_state` seul avec une instance périmée (statut obsolète) serait lu
  comme un changement de statut et enverrait un e-mail parasite (BR-PAY-09,
  piège P13).
- L'état précédent est relu en base au pre_save et rangé sur l'instance
  (`_previous_*`) pour détecter une vraie transition.

Effets sur le stock / la garde-robe : déclenchés par la création d'un
OrderItem (le checkout crée la commande d'abord, ses lignes ensuite ; à ce
moment produit et quantité sont définitifs). L'amorçage du suivi dépend de la
commande elle-même.
"""

from django.db.models import F
from django.db.models.functions import Greatest
from django.db.models.signals import post_save, pre_delete, pre_save
from django.dispatch import receiver
from django.utils import timezone

from accounts.models import WardrobeEntry
from accounts.utils import generate_unique_piece_code
from catalog.models import Product
from core.emails import send_after_commit

from .models import (
    Order,
    OrderItem,
    OrderStatus,
    PaymentMethod,
    PaymentProof,
    PaymentProofStatus,
    PaymentState,
    ReturnItem,
    ReturnRequest,
    ReturnStatus,
    ShipmentEvent,
    ShipmentStage,
)


def _touches(kwargs, field):
    """Vrai si ce save() peut avoir modifié `field` (save complet, ou `field` dans update_fields)."""
    update_fields = kwargs.get("update_fields")
    return update_fields is None or field in update_fields


def initial_payment_state(payment_method):
    """BR-PAY-01 : virement -> justificatif attendu ; carte -> en attente ; commande manuelle -> aucun paiement en ligne."""
    if payment_method == PaymentMethod.BARIDIMOB:
        return PaymentState.AWAITING_PROOF
    if payment_method == PaymentMethod.CIB:
        return PaymentState.PENDING
    return PaymentState.NOT_REQUIRED


# ---------------------------------------------------------------------------
# Lignes de commande : stock et garde-robe
# ---------------------------------------------------------------------------

@receiver(post_save, sender=OrderItem)
def apply_order_item_placement_effects(sender, instance, created, **kwargs):
    """BR-ORD-03 (stock) et BR-ORD-05 (garde-robe), une fois par ligne achetée."""
    if not created or not instance.product_id:
        return

    product = instance.product
    Product.objects.filter(pk=product.pk).update(
        stock_quantity=Greatest(F("stock_quantity") - instance.quantity, 0)
    )

    order = instance.order
    if product.is_clothing and order.user_id:
        for _ in range(instance.quantity):
            WardrobeEntry.objects.create(
                user_id=order.user_id,
                product=product,
                order_item=instance,
                piece_code=generate_unique_piece_code(),
            )


# ---------------------------------------------------------------------------
# Commande : préparation avant enregistrement
# ---------------------------------------------------------------------------

@receiver(pre_save, sender=Order)
def prepare_order(sender, instance, **kwargs):
    """
    - Mémorise statut, état de paiement et date d'annulation tels qu'en base,
      pour que les récepteurs post_save voient une vraie transition.
    - Crée : dérive `payment_state` du mode de paiement (BR-PAY-01).
    - Horodate `cancelled_at` au premier passage à « Annulée » : l'appelant
      n'a qu'à positionner `status`.
    """
    if instance._state.adding:
        instance._previous_status = None
        instance._previous_payment_state = None
        instance._previous_cancelled_at = None
        instance.payment_state = initial_payment_state(instance.payment_method)
    else:
        row = (
            Order.objects.filter(pk=instance.pk).values("status", "payment_state", "cancelled_at").first() or {}
        )
        instance._previous_status = row.get("status")
        instance._previous_payment_state = row.get("payment_state")
        instance._previous_cancelled_at = row.get("cancelled_at")

    if instance.status == OrderStatus.CANCELLED and not instance.cancelled_at:
        instance.cancelled_at = timezone.now()


# ---------------------------------------------------------------------------
# Commande : suivi, stock, e-mails
# ---------------------------------------------------------------------------

@receiver(post_save, sender=Order)
def seed_shipment_timeline(sender, instance, created, **kwargs):
    """
    Les six étapes existent dès la commande passée (pages Confirmation et
    Suivi), « Commande passée » faite et horodatée, les autres en attente.
    `ignore_conflicts` : un second passage (seed relancé) n'échoue pas et ne
    duplique rien (piège P5 -- le code qui complète ensuite le suivi met à
    jour ces lignes, il ne les recrée pas).
    """
    if not created:
        return
    ShipmentEvent.objects.bulk_create(
        [
            ShipmentEvent(
                order=instance,
                stage=stage,
                occurred_at=timezone.now() if stage == ShipmentStage.ORDER_PLACED else None,
                is_complete=stage == ShipmentStage.ORDER_PLACED,
                sort_order=index,
            )
            for index, stage in enumerate(ShipmentStage.values)
        ],
        ignore_conflicts=True,
    )


@receiver(post_save, sender=Order)
def restore_stock_on_cancellation(sender, instance, created, **kwargs):
    """
    BR-ORD-03 : annuler restaure le stock décrémenté, **une seule fois**.
    La garde est `cancelled_at` : une commande déjà annulée un jour (puis
    rouverte à la main, puis ré-annulée) ne restaure pas deux fois un stock
    qui n'a été décrémenté qu'une fois.
    """
    if created or not _touches(kwargs, "status"):
        return
    if instance.status != OrderStatus.CANCELLED or instance._previous_status == OrderStatus.CANCELLED:
        return
    if instance._previous_cancelled_at is not None:
        return

    for item in instance.items.filter(product__isnull=False):
        Product.objects.filter(pk=item.product_id).update(stock_quantity=F("stock_quantity") + item.quantity)
    # Les entrées de garde-robe créées par cette commande ne sont volontairement
    # pas retirées : décision de politique laissée à l'administration.


@receiver(post_save, sender=Order)
def send_order_mails(sender, instance, created, **kwargs):
    """
    Création : reçu + alerte équipes, et instructions de paiement pour un
    virement. Ensuite : e-mail de statut à chaque vraie transition. Tout part
    après commit ; une panne d'envoi ne lève jamais (core.emails).
    """
    from . import notifications

    if created:
        send_after_commit(notifications.send_order_confirmation, instance)
        if instance.requires_payment_proof:
            send_after_commit(notifications.send_payment_instructions, instance)
        return

    if not _touches(kwargs, "status"):
        return
    previous = instance._previous_status
    if previous is not None and previous != instance.status:
        # Marque ce save pour que l'admin n'envoie pas en plus un e-mail
        # « mise à jour de l'expédition » pour le suivi modifié dans le même
        # envoi de formulaire : un seul e-mail couvre statut + suivi.
        instance._status_mail_queued = True
        send_after_commit(notifications.send_order_status_update, instance)


@receiver(post_save, sender=Order)
def send_card_payment_update_mail(sender, instance, created, **kwargs):
    """
    Prévient la cliente quand le paiement d'une commande CIB / Edahabia passe à
    CONFIRMED / FAILED / CANCELED / EXPIRED. C'est la vue du webhook Chargily qui
    écrit l'état ; ceci transforme « le champ a changé » en « la cliente est
    prévenue », une seule fois par événement (un événement rejoué ne change
    rien, donc n'envoie rien).

    Un FAILED / CANCELED / EXPIRED tardif sur un paiement déjà CONFIRMED ne
    déclenche aucun e-mail « paiement non abouti ».
    """
    if created or not instance.uses_card_gateway or not _touches(kwargs, "payment_state"):
        return
    previous = instance._previous_payment_state
    if previous is None or previous == instance.payment_state:
        return

    from . import notifications

    if instance.payment_state == PaymentState.CONFIRMED:
        send_after_commit(notifications.send_payment_confirmed, instance)
    elif instance.payment_state in (PaymentState.FAILED, PaymentState.CANCELED, PaymentState.EXPIRED):
        if previous != PaymentState.CONFIRMED:
            send_after_commit(notifications.send_card_payment_incomplete, instance)


@receiver(pre_delete, sender=Order)
def restore_stock_on_deletion(sender, instance, **kwargs):
    """
    Supprimer une commande encore « En traitement » (marchandise jamais
    partie) remet son stock, comme une annulation. Expédiée / livrée / déjà
    annulée : rien (marchandise partie, ou stock déjà restauré).
    """
    if instance.status != OrderStatus.PROCESSING:
        return
    for item in instance.items.filter(product__isnull=False):
        Product.objects.filter(pk=item.product_id).update(stock_quantity=F("stock_quantity") + item.quantity)


# ---------------------------------------------------------------------------
# Justificatifs de paiement (virement)
# ---------------------------------------------------------------------------

@receiver(pre_save, sender=PaymentProof)
def prepare_payment_proof(sender, instance, **kwargs):
    """
    Mémorise le statut en base pour distinguer une vraie décision d'un
    enregistrement qui laisse le verdict intact (une faute corrigée dans la
    note), et horodate `reviewed_at` au premier verdict : l'appelant n'a qu'à
    positionner `status`.
    """
    if instance._state.adding:
        instance._previous_status = None
    else:
        instance._previous_status = (
            PaymentProof.objects.filter(pk=instance.pk).values_list("status", flat=True).first()
        )
    if instance.status != PaymentProofStatus.PENDING and not instance.reviewed_at:
        instance.reviewed_at = timezone.now()


@receiver(post_save, sender=PaymentProof)
def apply_payment_proof_effects(sender, instance, created, **kwargs):
    """
    Fait avancer `payment_state` de la commande avec le justificatif et
    prévient la cliente à chaque étape.

    Téléversement : AWAITING_PROOF / REJECTED -> UNDER_REVIEW, accusé à la
    cliente, alerte (fichier joint) à l'administration.
    Verdict : -> CONFIRMED, ou retour à REJECTED (ce qui ré-ouvre le
    téléversement, voir Order.can_upload_payment_proof), issue envoyée dans les
    deux cas.

    La commande est enregistrée avec update_fields=["payment_state"] : les
    champs figés (BR-ORD-01) ne sont jamais touchés, et les récepteurs de
    commande voient un `status` hors update_fields et se taisent -- une
    décision de paiement n'est pas un changement de statut d'exécution
    (BR-PAY-09).
    """
    from . import notifications

    order = Order.objects.get(pk=instance.order_id)  # état frais, pas l'instance mise en cache sur le justificatif

    if created:
        if order.payment_state in (PaymentState.AWAITING_PROOF, PaymentState.REJECTED):
            order.payment_state = PaymentState.UNDER_REVIEW
            order.save(update_fields=["payment_state"])
        send_after_commit(notifications.send_payment_proof_received, instance)
        return

    previous = instance._previous_status
    if previous is None or previous == instance.status:
        return

    if instance.status == PaymentProofStatus.CONFIRMED:
        order.payment_state = PaymentState.CONFIRMED
        order.save(update_fields=["payment_state"])
        send_after_commit(notifications.send_payment_confirmed, order, instance)
    elif instance.status == PaymentProofStatus.REJECTED:
        order.payment_state = PaymentState.REJECTED
        order.save(update_fields=["payment_state"])
        send_after_commit(notifications.send_payment_rejected, order, instance)


# ---------------------------------------------------------------------------
# Retours et remboursements (BR-RET-09 / 11, e-mails)
# ---------------------------------------------------------------------------

@receiver(pre_save, sender=ReturnRequest)
def prepare_return_request(sender, instance, **kwargs):
    """Mémorise le statut tel qu'en base pour que post_save voie une vraie transition (comme pour la commande)."""
    if instance._state.adding:
        instance._previous_status = None
    else:
        instance._previous_status = ReturnRequest.objects.filter(pk=instance.pk).values_list("status", flat=True).first()


def restock_returned_items(return_request):
    """
    BR-RET-09 : remet en stock les articles reçus en bon état, jamais pour un défaut, **une seule fois** chacun.
    L'article est « réclamé » par un UPDATE conditionnel (restocked_at encore vide) avant d'incrémenter le stock : deux
    exécutions concurrentes ou rejouées ne comptent qu'une fois. Retourne le nombre d'articles remis en stock.
    """
    restocked = 0
    for item in return_request.items.select_related("order_item", "return_request"):
        if not item.should_restock:
            continue
        claimed = ReturnItem.objects.filter(pk=item.pk, restocked_at__isnull=True).update(restocked_at=timezone.now())
        if claimed:
            Product.objects.filter(pk=item.order_item.product_id).update(stock_quantity=F("stock_quantity") + item.quantity)
            restocked += 1
    return restocked


def mark_wardrobe_returned(return_request):
    """
    BR-RET-11 : une entrée de garde-robe par unité remboursée, les plus anciennes non retournées de la ligne d'abord.
    Les entrées sont conservées (marquées « Retournée ») ; leurs réservations de retouche restent. Une invitée ou un
    accessoire n'ont pas d'entrée : rien à marquer.
    """
    now = timezone.now()
    for item in return_request.items.all():
        ids = list(
            WardrobeEntry.objects.filter(order_item_id=item.order_item_id, returned_at__isnull=True)
            .order_by("added_at", "id").values_list("pk", flat=True)[: item.quantity]
        )
        WardrobeEntry.objects.filter(pk__in=ids).update(returned_at=now)


@receiver(post_save, sender=ReturnRequest)
def apply_return_effects(sender, instance, created, **kwargs):
    """
    Création : accusé à la cliente + alerte aux équipes. Ensuite, à chaque vraie transition : approuvé / refusé /
    remboursé -> e-mail à la cliente ; reçu -> remise en stock ; remboursé -> garde-robe marquée. Les e-mails partent après
    commit et ignorent l'option « notifications de commande » : ce sont des décisions sur son argent, pas des nouvelles.
    """
    from . import notifications

    if created:
        send_after_commit(notifications.send_return_requested, instance)
        return
    if not _touches(kwargs, "status"):
        return
    previous = instance._previous_status
    if previous is None or previous == instance.status:
        return

    if instance.status == ReturnStatus.APPROVED:
        send_after_commit(notifications.send_return_approved, instance)
    elif instance.status == ReturnStatus.REJECTED:
        send_after_commit(notifications.send_return_rejected, instance)
    elif instance.status == ReturnStatus.RECEIVED:
        restock_returned_items(instance)
    elif instance.status == ReturnStatus.REFUNDED:
        mark_wardrobe_returned(instance)
        send_after_commit(notifications.send_return_refunded, instance)
