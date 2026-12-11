"""
orders.utils

Logique de paiement et de passage de commande (BR-CHK-*, BR-ORD-*). Hors de
la vue de paiement pour que la formule de prix et la séquence de création
n'aient qu'une seule implémentation, utilisée pour prévisualiser les totaux
comme pour passer la commande. Contient aussi l'accès invitée aux commandes.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from django.db import transaction
from django.utils import timezone

from core.utils import get_shipping_cost, get_vat_rate

from .models import DeliveryMethod, Order, OrderItem, OrderStatus, ShipmentStage, latest_reached_event

# Références de commande que la session invitée a le droit de consulter.
GUEST_ACCESS_SESSION_KEY = "guest_order_references"


@dataclass
class CheckoutIssue:
    cart_item_id: int
    product_name: str
    issue_type: str  # "inactive" | "out_of_stock" | "price_changed"
    message: str


class CheckoutValidationError(Exception):
    """Raised by create_order_from_cart when BR-CHK-01 revalidation finds a problem."""

    def __init__(self, issues):
        self.issues = issues
        super().__init__("; ".join(issue.message for issue in issues))


def calculate_shipping_cost(subtotal, delivery_method, destination_wilaya=None):
    """
    BR-CHK-02, tarifée par wilaya : gratuite au-delà du seuil, sinon le tarif
    de la wilaya de destination selon le mode (domicile / agence ;
    core.utils.get_shipping_cost lit ShippingZone, repli sur le tarif
    standard sans ligne) ; l'express ajoute son supplément.
    """
    return get_shipping_cost(
        subtotal=subtotal,
        delivery_method=delivery_method,
        wilaya_code=destination_wilaya,
    )


def calculate_discount(subtotal, promo_code, at=None):
    """BR-CHK-05 : appliquée seulement si le code est actif, dans sa fenêtre, et le sous-total atteint son minimum."""
    if promo_code is None or not promo_code.is_valid_for(subtotal, at=at):
        return Decimal("0.00")
    return (subtotal * promo_code.discount_percent / Decimal("100")).quantize(Decimal("0.01"))


def build_order_pricing(*, subtotal, promo_code, delivery_method, destination_wilaya):
    """BR-CHK-04/06 : TVA sur (sous-total − remise) ; Total = Sous-total − Remise + Livraison + TVA."""
    discount_amount = calculate_discount(subtotal, promo_code)
    shipping_cost = calculate_shipping_cost(subtotal, delivery_method, destination_wilaya)
    vat_rate = get_vat_rate(destination_wilaya)
    vat_amount = ((subtotal - discount_amount) * vat_rate / Decimal("100")).quantize(Decimal("0.01"))
    total = subtotal - discount_amount + shipping_cost + vat_amount
    return {
        "subtotal": subtotal,
        "discount_amount": discount_amount,
        "shipping_cost": shipping_cost,
        "vat_amount": vat_amount,
        "total": total,
    }


def validate_cart_for_checkout(cart, expected_prices: Optional[dict] = None):
    """
    BR-CHK-01 : revalide côté serveur le stock et le prix courant de chaque
    ligne juste avant la commande. Statut actif et stock suffisant sont
    toujours contrôlés ; `expected_prices` ({id_ligne: Decimal}, capturé lors
    de l'étape Vérification) permet en plus de détecter un changement de prix
    entre-temps. Retourne une liste de CheckoutIssue ; vide = panier sûr.
    """
    expected_prices = expected_prices or {}
    issues = []

    for item in cart.items.select_related("product"):
        product = item.product

        if not product.is_active:
            issues.append(CheckoutIssue(item.id, product.name, "inactive", f'« {product.name} » n\'est plus disponible.'))
            continue

        if not product.is_pre_order and product.stock_quantity < item.quantity:
            issues.append(CheckoutIssue(
                item.id, product.name, "out_of_stock",
                f"Il n'en reste que {product.stock_quantity} de « {product.name} » — merci d'ajuster la quantité.",
            ))

        expected = expected_prices.get(item.id)
        if expected is not None and Decimal(expected) != item.unit_price:
            issues.append(CheckoutIssue(
                item.id, product.name, "price_changed",
                f"Le prix de « {product.name} » a changé depuis son ajout au panier.",
            ))

    return issues


def create_order_from_cart(
    cart, *,
    user=None, guest_email="", guest_name="", guest_phone="",
    contact_first_name, contact_last_name, contact_email, contact_phone,
    delivery_street, delivery_city, delivery_postal_code, delivery_wilaya,
    delivery_method=DeliveryMethod.STANDARD,
    payment_method, save_payment_method=True,
    promo_code=None, installment_plan=None, protection_tier=None,
    expected_prices=None,
):
    """
    Transforme un Cart validé en Order passée (BR-CHK-01/06/07, BR-ORD-01/02/06).
    Lève CheckoutValidationError — sans rien créer — si la revalidation trouve
    un problème de stock, de disponibilité ou de prix. En cas de succès, chaque
    OrderItem est un instantané en écriture unique de sa ligne de panier
    (BR-ORD-01), ce qui déclenche les signaux de décrément de stock et de
    garde-robe (BR-ORD-03/05) ; la chronologie de six étapes et l'état de
    paiement sont posés par les signaux de création de la commande ; le panier
    est ensuite vidé.

    BR-CHK-08 : `installment_plan` / `protection_tier` sont rattachés tels
    quels à la commande ; aucun ne modifie le total (spéc. 6.15 / 6.16).
    """
    issues = validate_cart_for_checkout(cart, expected_prices=expected_prices)
    if issues:
        raise CheckoutValidationError(issues)

    with transaction.atomic():
        subtotal = cart.subtotal
        pricing = build_order_pricing(
            subtotal=subtotal,
            promo_code=promo_code,
            delivery_method=delivery_method,
            destination_wilaya=delivery_wilaya,
        )

        order = Order.objects.create(
            user=user,
            guest_email=guest_email, guest_name=guest_name, guest_phone=guest_phone,
            contact_first_name=contact_first_name, contact_last_name=contact_last_name,
            contact_email=contact_email, contact_phone=contact_phone,
            delivery_street=delivery_street, delivery_city=delivery_city,
            delivery_postal_code=delivery_postal_code, delivery_wilaya=delivery_wilaya,
            delivery_method=delivery_method,
            payment_method=payment_method, save_payment_method=save_payment_method,
            subtotal=pricing["subtotal"], shipping_cost=pricing["shipping_cost"],
            vat_amount=pricing["vat_amount"], discount_amount=pricing["discount_amount"],
            total=pricing["total"],
            promo_code=promo_code, installment_plan=installment_plan, protection_tier=protection_tier,
        )

        for line in cart.items.select_related("product"):
            OrderItem.objects.create(
                order=order,
                product=line.product,
                product_name_snapshot=line.product.name,
                unit_price_snapshot=line.unit_price,
                quantity=line.quantity,
                selected_options_snapshot={
                    "color": line.selected_color,
                    "size": line.selected_size,
                    "options": line.selected_options,
                },
            )

        cart.items.all().delete()

    return order


# -- Récapitulatif du panier (spéc. 6.8) ---------------------------------------

def get_cart_summary(cart, *, promo_code=None, wilaya_code=None, delivery_method=DeliveryMethod.STANDARD):
    """
    Récapitulatif du panier : sous-total, remise, livraison, TVA, total. Tant
    qu'aucune wilaya n'est choisie, la livraison vaut None (le gabarit affiche
    « Calculée selon votre wilaya ») et le total l'exclut. Sert aussi la
    réponse JSON de mise à jour « en place » : une seule formule (BR-CHK-06).
    """
    subtotal = cart.subtotal
    discount_amount = calculate_discount(subtotal, promo_code)
    if wilaya_code:
        pricing = build_order_pricing(
            subtotal=subtotal, promo_code=promo_code,
            delivery_method=delivery_method, destination_wilaya=wilaya_code,
        )
        return {**pricing, "shipping_known": True}
    vat_rate = get_vat_rate(None)
    vat_amount = ((subtotal - discount_amount) * vat_rate / Decimal("100")).quantize(Decimal("0.01"))
    return {
        "subtotal": subtotal,
        "discount_amount": discount_amount,
        "shipping_cost": None,
        "vat_amount": vat_amount,
        "total": subtotal - discount_amount + vat_amount,
        "shipping_known": False,
    }


# -- Accès invitée (piège P7) ---------------------------------------------------

def grant_guest_order_access(request, order):
    """
    Mémorise en session qu'elle a passé cette commande (le lien de confirmation n'est pas devinable) ou l'a
    retrouvée par référence + e-mail d'achat. Une cliente connectée propriétaire n'en a pas besoin ; une cliente
    connectée qui retrouve une ancienne commande d'invitée, si : sans cela, la recherche bouclerait.
    """
    if request.user.is_authenticated and order.user_id == request.user.pk:
        return
    references = request.session.setdefault(GUEST_ACCESS_SESSION_KEY, [])
    if order.reference not in references:
        references.append(order.reference)
        request.session.modified = True


def can_access_order(request, order):
    """
    Propriétaire connectée, ou session qui a passé / retrouvé la commande (référence + e-mail d'achat).
    Faux sinon : la vue redirige vers la recherche de commande (spéc. 15.1).
    """
    if request.user.is_authenticated and order.user_id == request.user.pk:
        return True
    return order.reference in request.session.get(GUEST_ACCESS_SESSION_KEY, [])


# -- Suivi d'expédition édité par le personnel (spéc. 6.22.2) -------------------------------------------------------
# Règles pures, appelées par l'admin : le statut de la commande SUIT l'étape atteinte la plus récente, sauf statut choisi
# à la main dans la même sauvegarde ; une commande annulée n'est jamais ressuscitée par le suivi.

STAGE_TO_STATUS = {
    ShipmentStage.ORDER_PLACED: OrderStatus.PROCESSING,
    ShipmentStage.PREPARATION: OrderStatus.PROCESSING,
    ShipmentStage.QUALITY_CHECK: OrderStatus.PROCESSING,
    ShipmentStage.SHIPPED: OrderStatus.SHIPPED,
    ShipmentStage.OUT_FOR_DELIVERY: OrderStatus.SHIPPED,
    ShipmentStage.DELIVERED: OrderStatus.DELIVERED,
}
TRACKING_FIELDS = ("carrier", "tracking_number", "note", "occurred_at", "is_complete")
TRACKING_FIELD_LABELS = {
    "carrier": "Transporteur", "tracking_number": "Numéro de suivi", "note": "Note",
    "occurred_at": "Date et heure", "is_complete": "État",
}


def stamp_ticked_stages(order, now=None):
    """Une étape cochée sans date a eu lieu « maintenant » (spéc. 6.22.2). Retourne le nombre d'étapes datées."""
    return order.shipment_events.filter(is_complete=True, occurred_at__isnull=True).update(occurred_at=now or timezone.now())


def status_from_tracking(order):
    """Statut que le suivi impose, ou None si la commande est annulée (jamais ressuscitée)."""
    if order.status == OrderStatus.CANCELLED:
        return None
    event = latest_reached_event(order.shipment_events.all())
    return STAGE_TO_STATUS.get(event.stage if event else ShipmentStage.ORDER_PLACED, OrderStatus.PROCESSING)


def sync_status_with_tracking(order):
    """
    Aligne le statut sur l'étape atteinte la plus récente, dans les deux sens (cocher ou décocher garde le statut
    vrai). Passe par `order.save()` : le signal envoie le e-mail de statut. Retourne (ancien, nouveau) ou None.
    """
    target = status_from_tracking(order)
    if target is None or target == order.status:
        return None
    previous = order.status
    order.status = target
    order.save(update_fields=["status", "updated_at"])
    return previous, target


def snapshot_tracking(order):
    """{pk: valeurs} de toutes les étapes, lu en base (avant / après une édition)."""
    return {e.pk: {"stage": e.stage, **{f: getattr(e, f) for f in TRACKING_FIELDS}} for e in order.shipment_events.all()}


def _moment(value):
    return timezone.localtime(value).strftime("%d/%m/%Y à %H:%M") if value else "—"


def _tracking_value(field, value):
    if field == "occurred_at":
        return _moment(value)
    if field == "is_complete":
        return "Terminée" if value else "En attente"
    return str(value) if value not in (None, "") else "—"


def _tracking_norm(field, value):
    if field == "occurred_at":
        return value.replace(microsecond=0) if value else None
    if field == "is_complete":
        return bool(value)
    return value or None


def tracking_change_lines(before, after):
    """
    Ce qui a VRAIMENT changé, ancien → nouveau, une ligne par champ : c'est le texte de l'e-mail de la cliente et de
    l'alerte de l'administration. La note se lit telle quelle (une cliente lit le message, pas un diff).
    """
    stages = dict(ShipmentStage.choices)
    lines = []
    for pk, new in after.items():
        old = before.get(pk)
        if old is None:
            continue
        name = stages.get(new["stage"], new["stage"])
        for field in TRACKING_FIELDS:
            o, n = _tracking_norm(field, old[field]), _tracking_norm(field, new[field])
            if o == n:
                continue
            if field == "note":
                lines.append(f"{name} — Note : {n}" if n else f"{name} — Note supprimée")
            else:
                lines.append(f"{name} — {TRACKING_FIELD_LABELS[field]} : {_tracking_value(field, o)} → {_tracking_value(field, n)}")
    return lines
