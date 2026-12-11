"""
orders.returns

Règles des retours et remboursements (extension — SPEC_DELTA.md, BR-RET-*). Hors des vues et des formulaires pour que
l'aperçu montré à la cliente, la validation de la demande et le plafond du remboursement n'aient qu'une seule
implémentation, comme build_order_pricing pour le panier.

Un retour ne modifie jamais la commande (BR-RET-12) : tout ce qui est écrit ici l'est dans ReturnRequest / ReturnItem.
"""

from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (
    SELLER_SIDE_REASONS,
    ItemCondition,
    Order,
    OrderStatus,
    RefundMethod,
    RefundRecord,
    ReturnItem,
    ReturnReason,
    ReturnRequest,
    ReturnStatus,
)

TWO_PLACES = Decimal("0.01")


def _money(value):
    return Decimal(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


# -- Éligibilité (BR-RET-01 / 02 / 03) -------------------------------------------------------------------------------

def return_ineligibility(order):
    """
    Pourquoi cette commande n'accepte pas de demande de retour, en une phrase française — ou None si elle en accepte.
    Ordre des vérifications : livrée, dans le délai, au moins une unité retournable.
    """
    if order.status == OrderStatus.CANCELLED:
        return "Cette commande a été annulée : il n'y a rien à retourner."
    if order.status != OrderStatus.DELIVERED:
        return "Un retour se demande une fois la commande livrée."
    if not order.is_return_window_open:
        return (
            "Le délai de retour de cette commande est écoulé (il s'arrêtait le "
            f"{order.return_deadline.strftime('%d/%m/%Y')})."
        )
    if not returnable_lines(order):
        return "Aucun article de cette commande ne peut être retourné (pièces personnalisées, non retournables ou déjà retournées)."
    return None


def can_request_return(order):
    return return_ineligibility(order) is None


def returnable_lines(order):
    """[(OrderItem, unités encore retournables)] pour les lignes éligibles (BR-RET-02 / 03)."""
    lines = []
    for item in order.items.select_related("product").prefetch_related("product__images"):
        quantity = item.returnable_quantity
        if quantity > 0:
            lines.append((item, quantity))
    return lines


# -- Montant (BR-RET-05) ---------------------------------------------------------------------------------------------

def build_return_pricing(order, lines, reason, *, exclude_return=None):
    """
    La seule formule du remboursement, partagée par l'aperçu, la demande et le plafond de l'enregistrement.

    `lines` : [(OrderItem, quantité)].
    - Articles : prix payé = prix unitaire × quantité, moins la part de remise, plus la part de TVA — soit
      `× (sous-total − remise + TVA) / sous-total`, car la remise et la TVA de la commande sont proportionnelles au
      sous-total (build_order_pricing). Arrondi à deux décimales (demi vers le haut).
    - Livraison d'origine : remboursée seulement pour un motif imputable au vendeur (défaut, erreur), au prorata de la
      valeur retournée ; jamais plus que ce qui reste de la livraison payée. Le retour à la charge de la cliente
      n'est qu'une information, pas un montant.
    - Plafond : jamais au-delà de ce qui a été payé (total − livraison) en tenant compte des retours déjà engagés.
    Retourne un dict : lines [{order_item, quantity, gross, refund_amount}], items_amount, shipping_amount, total.
    """
    subtotal = order.subtotal
    ratio = (subtotal - order.discount_amount + order.vat_amount) / subtotal if subtotal else Decimal("1")

    priced, gross_total = [], Decimal("0")
    for item, quantity in lines:
        gross = item.unit_price_snapshot * quantity
        gross_total += gross
        priced.append({"order_item": item, "quantity": quantity, "gross": gross, "refund_amount": _money(gross * ratio)})

    earlier = order.returns.filter(status__in=ReturnStatus.CONSUMING)
    if exclude_return is not None:
        earlier = earlier.exclude(pk=exclude_return.pk)
    earlier_items = sum((r.items_amount for r in earlier), Decimal("0"))
    earlier_shipping = sum((r.shipping_amount for r in earlier), Decimal("0"))

    items_room = max(order.total - order.shipping_cost - earlier_items, Decimal("0"))
    items_amount = sum((line["refund_amount"] for line in priced), Decimal("0"))
    if items_amount > items_room and priced:
        priced[-1]["refund_amount"] -= items_amount - items_room  # l'arrondi ne dépasse jamais le payé
        items_amount = items_room

    shipping_amount = Decimal("0.00")
    if reason in SELLER_SIDE_REASONS and subtotal and order.shipping_cost:
        share = _money(order.shipping_cost * gross_total / subtotal)
        shipping_amount = min(share, max(order.shipping_cost - earlier_shipping, Decimal("0")))

    return {
        "lines": priced,
        "items_amount": _money(items_amount),
        "shipping_amount": _money(shipping_amount),
        "total": _money(items_amount + shipping_amount),
        "seller_side": reason in SELLER_SIDE_REASONS,
    }


# -- Création (BR-RET-01 … 07) ---------------------------------------------------------------------------------------

def create_return_request(order, quantities, *, reason, comment="", photo=None):
    """
    Dépose une demande de retour. `quantities` : {id de ligne de commande: quantité} (les quantités nulles sont ignorées).
    Lève ValidationError (messages français) sans rien créer si la commande n'est pas éligible, si une ligne est
    inconnue, non retournable ou dépasse ses unités restantes, si aucune ligne n'est choisie ou si le motif est inconnu.
    Tout est créé dans une transaction ; le contact est copié de la commande (instantané).
    """
    problem = return_ineligibility(order)
    if problem:
        raise ValidationError(problem)
    if reason not in ReturnReason.values:
        raise ValidationError("Choisissez un motif de retour.")
    if photo and reason != ReturnReason.DEFECT:
        raise ValidationError("Une photo ne se joint que pour un article défectueux.")

    chosen = {int(pk): int(q) for pk, q in quantities.items() if int(q or 0) > 0}
    if not chosen:
        raise ValidationError("Choisissez au moins un article à retourner.")

    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order.pk)  # deux demandes simultanées ne se partagent pas les mêmes unités
        items = {i.pk: i for i in order.items.select_related("product")}
        lines = []
        for pk, quantity in chosen.items():
            item = items.get(pk)
            if item is None:
                raise ValidationError("Cet article ne fait pas partie de la commande.")
            if not item.is_returnable_line:
                raise ValidationError(f"« {item.product_name_snapshot} » ne peut pas être retourné (pièce personnalisée ou non retournable).")
            if quantity > item.returnable_quantity:
                raise ValidationError(
                    f"Il reste {item.returnable_quantity} unité(s) retournable(s) pour « {item.product_name_snapshot} »."
                )
            lines.append((item, quantity))

        pricing = build_return_pricing(order, lines, reason)
        request = ReturnRequest.objects.create(
            order=order, user_id=order.user_id,
            contact_first_name=order.contact_first_name, contact_last_name=order.contact_last_name,
            contact_email=order.contact_email, contact_phone=order.contact_phone,
            reason=reason, comment=(comment or "").strip(), photo=photo or "",
            items_amount=pricing["items_amount"], shipping_amount=pricing["shipping_amount"],
        )
        for line in pricing["lines"]:
            item = line["order_item"]
            ReturnItem.objects.create(
                return_request=request, order_item=item, quantity=line["quantity"],
                product_name_snapshot=item.product_name_snapshot, unit_price_snapshot=item.unit_price_snapshot,
                selected_options_snapshot=item.selected_options_snapshot, refund_amount=line["refund_amount"],
            )
    return request


# -- Transitions (BR-RET-06 … 10) ------------------------------------------------------------------------------------
#
# Une fonction par décision. Chacune : verrouille le retour, vérifie le graphe, horodate et signe, puis enregistre
# UNIQUEMENT les champs qu'elle touche (save(update_fields=…), piège P13) en passant par ReturnRequest.save(), donc par
# la garde de transition. Aucune ne touche la commande (BR-RET-12). Les effets (stock, garde-robe, e-mails) sont dans
# orders/signals.py, déclenchés par le changement de statut : script, admin et shell produisent le même résultat.

def _locked(request, expected_from):
    """Relit le retour sous verrou et refuse si son statut n'est plus l'un de `expected_from` (deux clics, deux onglets)."""
    row = ReturnRequest.objects.select_for_update().get(pk=request.pk)
    if row.status not in expected_from:
        raise ValidationError(f"Ce retour est « {row.get_status_display()} » : cette action n'est plus possible.")
    return row


def _move(row, new_status, fields):
    """Applique `fields` + le nouveau statut à la ligne verrouillée et n'enregistre que ces champs."""
    for name, value in fields.items():
        setattr(row, name, value)
    row.status = new_status
    row.save(update_fields=[*fields, "status", "updated_at"])
    return row


def approve_return(request, user, note=""):
    """Demandé -> Approuvé. La note (facultative) est montrée telle quelle à la cliente : c'est la consigne de renvoi."""
    with transaction.atomic():
        row = _locked(request, (ReturnStatus.REQUESTED,))
        _move(row, ReturnStatus.APPROVED, {"reviewed_by": user, "reviewed_at": timezone.now(), "decision_note": (note or "").strip()})
    request.refresh_from_db()
    return request


def reject_return(request, user, note):
    """Demandé ou Reçu -> Refusé. La note est obligatoire et envoyée telle quelle (BR-RET-08)."""
    note = (note or "").strip()
    if not note:
        raise ValidationError("Indiquez pourquoi le retour est refusé : la note est envoyée telle quelle à la cliente.")
    with transaction.atomic():
        row = _locked(request, (ReturnStatus.REQUESTED, ReturnStatus.RECEIVED))
        _move(row, ReturnStatus.REJECTED, {"reviewed_by": user, "reviewed_at": timezone.now(), "decision_note": note})
    request.refresh_from_db()
    return request


def mark_received(request, user, conditions):
    """
    Approuvé -> Reçu. `conditions` : {id d'article retourné: ItemCondition} — un état pour CHAQUE article (BR-RET-09).
    Les états sont écrits avant le changement de statut : le récepteur de stock les lit à la transition.
    """
    with transaction.atomic():
        row = _locked(request, (ReturnStatus.APPROVED,))
        items = list(row.items.all())
        wanted = {int(pk): value for pk, value in (conditions or {}).items()}
        for item in items:
            if wanted.get(item.pk) not in ItemCondition.values:
                raise ValidationError(f"Indiquez l'état de « {item.product_name_snapshot} » à la réception.")
        for item in items:
            item.condition = wanted[item.pk]
            item.save(update_fields=["condition"])
        _move(row, ReturnStatus.RECEIVED, {"received_by": user, "received_at": timezone.now()})
    request.refresh_from_db()
    return request


def record_refund(request, user, *, method, reference, amount=None, paid_at=None, note=""):
    """
    Reçu -> Remboursé : enregistre le remboursement fait hors site (virement, CCP, espèces) avec sa référence, puis
    clôt le retour. Le montant vaut par défaut l'estimation figée ; RefundRecord refuse tout dépassement (BR-RET-05).
    """
    if method not in RefundMethod.values:
        raise ValidationError("Choisissez le mode de remboursement.")
    with transaction.atomic():
        row = _locked(request, (ReturnStatus.RECEIVED,))
        extra = {"paid_at": paid_at} if paid_at else {}
        RefundRecord.objects.create(
            return_request=row, amount=row.estimated_refund if amount is None else amount, method=method,
            reference=(reference or "").strip(), recorded_by=user, note=note, **extra,
        )
        _move(row, ReturnStatus.REFUNDED, {"refunded_at": timezone.now()})
    request.refresh_from_db()
    return request


def cancel_by_customer(request):
    """Demandé ou Approuvé -> Annulé, à l'initiative de la cliente (le colis n'est pas encore chez nous)."""
    with transaction.atomic():
        row = _locked(request, (ReturnStatus.REQUESTED, ReturnStatus.APPROVED))
        _move(row, ReturnStatus.CANCELLED, {"cancelled_at": timezone.now()})
    request.refresh_from_db()
    return request


# -- Frise de suivi (page de la cliente) -----------------------------------------------------------------------------

# Étapes du parcours normal, dans l'ordre ; « Refusé » et « Annulé » sont des arrêts, pas des étapes.
TIMELINE_STEPS = (
    (ReturnStatus.REQUESTED, "Demande déposée"),
    (ReturnStatus.APPROVED, "Demande approuvée"),
    (ReturnStatus.RECEIVED, "Colis reçu"),
    (ReturnStatus.REFUNDED, "Remboursement envoyé"),
)
TIMELINE_STOPS = {ReturnStatus.REJECTED: "Demande refusée", ReturnStatus.CANCELLED: "Demande annulée"}


def return_timeline(return_request):
    """
    [{key, label, date, state}] pour la frise : state vaut « done » (faite), « current » (prochaine étape), « pending »
    (à venir) ou « stopped » (le retour s'est arrêté là). Un retour refusé ou annulé n'affiche pas d'étapes à venir.
    Un refus peut tomber avant ou après la réception : la réception compte si elle est horodatée ; une annulation
    après approbation garde l'approbation (reviewed_at n'est posé que par une décision).
    """
    r = return_request
    reached = {ReturnStatus.REQUESTED: r.created_at}
    if r.status in (ReturnStatus.APPROVED, ReturnStatus.RECEIVED, ReturnStatus.REFUNDED):
        reached[ReturnStatus.APPROVED] = r.reviewed_at
    elif r.status == ReturnStatus.CANCELLED and r.reviewed_at:
        reached[ReturnStatus.APPROVED] = r.reviewed_at
    elif r.status == ReturnStatus.REJECTED and r.received_at:
        reached[ReturnStatus.APPROVED] = None  # approuvé avant la réception : la date de décision a été remplacée par le refus
    if r.received_at:
        reached[ReturnStatus.RECEIVED] = r.received_at
    if r.refunded_at:
        reached[ReturnStatus.REFUNDED] = r.refunded_at

    stopped = r.status in TIMELINE_STOPS
    steps, current_marked = [], False
    for key, label in TIMELINE_STEPS:
        if key in reached:
            steps.append({"key": key, "label": label, "date": reached[key], "state": "done"})
        elif stopped:
            continue
        else:
            steps.append({"key": key, "label": label, "date": None, "state": "pending" if current_marked else "current"})
            current_marked = True
    if stopped:
        stop_date = r.cancelled_at if r.status == ReturnStatus.CANCELLED else r.reviewed_at
        steps.append({"key": r.status, "label": TIMELINE_STOPS[r.status], "date": stop_date, "state": "stopped"})
    return steps
