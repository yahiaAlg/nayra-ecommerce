"""
core.notifications

Alertes internes qui n'appartiennent pas à une seule app : une cliente qui
s'inscrit ou modifie ses informations, un ajout au panier, une action sur les
favoris, une note déposée, et un Commercial qui agit sur une commande (pour
que l'administration soit toujours au courant). Appelées par les vues, tout
est au mieux et hors du fil de la requête -- voir core.emails.run_in_background.
"""

from django.conf import settings
from django.core.cache import cache
from django.urls import reverse

from core.emails import (
    admin_order_url, admin_return_url, run_in_background, send_admin_email, send_staff_email,
)

CART_ALERT_THROTTLE_SECONDS = 15 * 60
# Ajouter / retirer un cœur se spamme facilement ; les déplacements vers le
# panier sont rares et toujours envoyés.
FAVORITES_ALERT_THROTTLE_SECONDS = 2 * 60

FAVORITES_EVENT_LABELS = {
    "added": "Ajouté aux favoris",
    "removed": "Retiré des favoris",
    "moved": "Déplacé des favoris vers le panier",
}

REVIEW_EVENT_LABELS = {
    "posted": "Nouvelle note",
    "updated": "Note modifiée",
    "removed": "Note supprimée",
}

GUEST_CONTEXT = {"customer_name": "Visiteuse invitée", "customer_email": "", "customer_url": ""}


def _display_name(user):
    return user.get_full_name() or user.get_username()


def _customer_ctx(user):
    return {
        "customer_name": _display_name(user),
        "customer_email": user.email,
        "customer_url": f"{settings.SITE_URL}{reverse('admin:auth_user_change', args=[user.pk])}",
    }


def _who(request, user):
    return f"user:{user.pk}" if user else f"session:{request.session.session_key or 'anon'}"


def _blank_dash(value):
    return value if value not in (None, "") else "—"


def notify_customer_registered(user):
    run_in_background(
        send_admin_email,
        subject=f"Nouvelle cliente — {_display_name(user)}",
        template_name="customer_registered_admin",
        context={**_customer_ctx(user), "user": user},
        reply_to=user.email or None,
    )


def notify_customer_updated(user, section, changes):
    """`changes` : liste de (libellé, ancienne valeur, nouvelle valeur) ; rien n'est envoyé si elle est vide."""
    if not changes:
        return
    run_in_background(
        send_admin_email,
        subject=f"Cliente modifiée — {_display_name(user)}",
        template_name="customer_updated_admin",
        context={
            **_customer_ctx(user),
            "section": section,
            "changes": [
                {"label": label, "old": _blank_dash(old), "new": _blank_dash(new)} for label, old, new in changes
            ],
        },
        reply_to=user.email or None,
    )


def notify_cart_item_added(request, item):
    """
    Alerte admin + Commercial quand un article arrive dans un panier. Limitée
    à une par (cliente-ou-session, produit) et par 15 minutes pour que les
    clics répétés ne saturent pas les boîtes.
    """
    user = request.user if request.user.is_authenticated else None
    if not cache.add(f"cart-alert:{_who(request, user)}:{item.product_id}", 1, CART_ALERT_THROTTLE_SECONDS):
        return

    cart = item.cart
    ctx = {
        "item": item,
        "is_guest": user is None,
        "cart_items": list(cart.items.select_related("product")),
        "cart_subtotal": cart.subtotal,
        "cart_admin_url": f"{settings.SITE_URL}{reverse('admin:cart_cart_change', args=[cart.pk])}",
        **(_customer_ctx(user) if user else GUEST_CONTEXT),
    }
    run_in_background(
        send_staff_email,
        subject=f"Ajout au panier — {item.product.name}",
        template_name="cart_item_added_staff",
        context=ctx,
        reply_to=user.email if user and user.email else None,
    )


def notify_commercial_order_action(order, user, summary, previous_status=None):
    """Un Commercial a modifié une commande : prévenir l'administration, avec le lien direct."""
    from orders.models import OrderStatus

    run_in_background(
        send_admin_email,
        subject=f"Commande {order.reference} modifiée par {_display_name(user)}",
        template_name="order_commercial_action_admin",
        context={
            "order": order,
            "commercial": user,
            "commercial_name": _display_name(user),
            "summary": summary,
            "previous_status": previous_status,
            "previous_status_label": dict(OrderStatus.choices).get(previous_status, "") if previous_status else "",
            "admin_order_url": admin_order_url(order),
        },
    )


def notify_commercial_return_action(return_request, user, summary):
    """Un Commercial a agi sur un retour (il ne peut que le marquer « reçu ») : prévenir l'administration, avec le lien direct."""
    run_in_background(
        send_admin_email,
        subject=f"Retour {return_request.reference} modifié par {_display_name(user)}",
        template_name="return_commercial_action_admin",
        context={
            "return_request": return_request,
            "order": return_request.order,
            "items": list(return_request.items.all()),
            "commercial": user,
            "commercial_name": _display_name(user),
            "summary": summary,
            "admin_return_url": admin_return_url(return_request),
        },
    )


def notify_favorites_event(request, event, products, cart=None, favorites=None):
    """
    Alerte admin + Commercial pour une action sur les favoris : `event` vaut
    "added", "removed" ou "moved" (favoris -> panier, un ou plusieurs
    `products`). Les ajouts / retraits sont limités par (cliente-ou-session,
    produit, événement) ; les déplacements ne le sont pas. `cart` est passé
    pour "moved" afin que le message montre le contenu du panier.
    """
    products = list(products)
    if not products:
        return
    user = request.user if request.user.is_authenticated else None
    if event in ("added", "removed"):
        if not cache.add(
            f"favorites-alert:{_who(request, user)}:{event}:{products[0].pk}", 1, FAVORITES_ALERT_THROTTLE_SECONDS
        ):
            return

    label = FAVORITES_EVENT_LABELS[event]
    names = products[0].name if len(products) == 1 else f"{len(products)} articles"
    ctx = {
        "event": event,
        "event_label": label,
        "products": products,
        "is_guest": user is None,
        "cart_items": list(cart.items.select_related("product")) if cart else [],
        "cart_subtotal": cart.subtotal if cart else None,
        "cart_admin_url": (
            f"{settings.SITE_URL}{reverse('admin:cart_cart_change', args=[cart.pk])}" if cart else ""
        ),
        "favorites_admin_url": (
            f"{settings.SITE_URL}{reverse('admin:catalog_favorites_change', args=[favorites.pk])}" if favorites else ""
        ),
        **(_customer_ctx(user) if user else GUEST_CONTEXT),
    }
    run_in_background(
        send_staff_email,
        subject=f"{label} — {names}",
        template_name="favorites_event_staff",
        context=ctx,
        reply_to=user.email if user and user.email else None,
    )


def notify_review_event(user, product, event, review, changes=None):
    """
    Alerte admin + Commercial pour une note : `event` vaut "posted", "updated"
    (avec `changes`, liste de (libellé, ancien, nouveau) ; rien n'est envoyé si
    elle est vide) ou "removed". `review` est l'avis enregistré, ou son
    instantané avant suppression pour "removed". La moyenne du produit est
    relue pour que le message montre la nouvelle valeur.
    """
    if event == "updated" and not changes:
        return
    from catalog.models import Product

    fresh = Product.objects.filter(pk=product.pk).first() or product
    label = REVIEW_EVENT_LABELS[event]
    run_in_background(
        send_staff_email,
        subject=f"{label} — {product.name} ({review.rating}★)",
        template_name="review_event_staff",
        context={
            **_customer_ctx(user),
            "event": event,
            "event_label": label,
            "product": product,
            "review": review,
            "is_verified_purchase": review.is_verified_purchase,
            "changes": [{"label": l, "old": _blank_dash(o), "new": _blank_dash(n)} for l, o, n in (changes or [])],
            "new_average": fresh.average_rating,
            "new_count": fresh.review_count_cached,
            "product_url": f"{settings.SITE_URL}{reverse('catalog:product_detail', kwargs={'slug': product.slug})}#reviews",
            "review_admin_url": (
                "" if event == "removed" or not review.pk
                else f"{settings.SITE_URL}{reverse('admin:catalog_review_change', args=[review.pk])}"
            ),
        },
        reply_to=user.email or None,
    )
