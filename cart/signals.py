"""
cart.signals

BR-CART-03 : à la connexion, le panier de session d'une invitée est fusionné
dans le panier de son compte (les lignes identiques s'additionnent, les autres
s'ajoutent). Branché sur le signal natif `user_logged_in`, il s'exécute quel
que soit le chemin de connexion.

Piège P2 (spécification 11.3) : `login()` fait tourner la clé de session d'un
visiteur anonyme (`cycle_key()`, protection contre la fixation de session)
*avant* d'émettre `user_logged_in`. À ce moment `request.session.session_key`
est déjà la *nouvelle* clé et le panier invité, rattaché à l'ancienne, serait
silencieusement orphelin. La vue de connexion mémorise donc la clé d'avant
sous `request._pre_login_session_key` juste avant d'appeler `login()` ; ce
récepteur la lit en premier et ne se rabat sur `request.session.session_key`
que pour un autre chemin de connexion.
"""

from django.contrib.auth.signals import user_logged_in
from django.db import transaction
from django.dispatch import receiver

from .models import Cart


@receiver(user_logged_in)
def merge_guest_cart_into_account(sender, request, user, **kwargs):
    """
    Fusionne le Cart de la session invitée (s'il existe) dans le panier
    persistant du compte, puis supprime le panier invité vidé. L'identité
    d'une ligne est (produit, options_key) -- la même que celle imposée par
    CartItem (BR-CART-01) : seules des lignes réellement identiques se
    combinent, tout le reste s'ajoute.
    """
    if request is None:
        return
    session_key = getattr(request, "_pre_login_session_key", None) or request.session.session_key
    if not session_key:
        return

    guest_cart = (
        Cart.objects.filter(session_key=session_key, user__isnull=True).prefetch_related("items").first()
    )
    if guest_cart is None or not guest_cart.items.exists():
        return

    with transaction.atomic():
        account_cart, _ = Cart.objects.get_or_create(user=user)

        for guest_item in guest_cart.items.all():
            existing_item = account_cart.items.filter(
                product_id=guest_item.product_id, options_key=guest_item.options_key
            ).first()
            if existing_item:
                existing_item.quantity += guest_item.quantity
                existing_item.save(update_fields=["quantity"])
            else:
                guest_item.pk = None
                guest_item.cart = account_cart
                guest_item.save()

        guest_cart.delete()
