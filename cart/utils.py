"""
cart.utils

Panier : résolution (compte / session), ajout selon l'identité de ligne, choix
d'options, code promo en session.
"""

from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from .models import Cart, CartItem, PromoCode


def get_cart(request):
    """
    BR-CART-02 : le panier d'une cliente connectée est lié à son compte, celui
    d'une visiteuse à sa session. Retourne le bon pour la requête, créé au
    premier usage.
    """
    if request.user.is_authenticated:
        cart, _ = Cart.objects.get_or_create(user=request.user)
        return cart

    if not request.session.session_key:
        request.session.save()

    cart = Cart.objects.filter(session_key=request.session.session_key, user__isnull=True).first()
    if cart is None:
        cart = Cart.objects.create(session_key=request.session.session_key)
    return cart


def build_selected_options(product, option_ids=None):
    """
    Transforme les choix de personnalisation en liste stockable sur la ligne :
    [{"option_group", "option", "price_delta"}, ...] (`price_delta` en chaîne,
    un JSONField ne sait pas sérialiser Decimal). Un seul choix par groupe
    (spéc. 6.5, étape 4) ; un groupe sans choix reçoit son option par défaut.
    `option_ids` ne peut contenir que des options de CE produit — les autres
    sont ignorées, jamais appliquées. Sert au formulaire d'ajout au panier ET à
    « Composer ma tenue » : même sélection, même prix (cohérence section 17).
    """
    chosen = {}
    wanted = {int(pk) for pk in (option_ids or [])}
    for group in product.option_groups.prefetch_related("options"):
        options = list(group.options.all())
        picked = next((o for o in options if o.pk in wanted), None)
        picked = picked or next((o for o in options if o.is_default), None)
        if picked is not None:
            chosen[group.pk] = {
                "option_group": group.name,
                "option": picked.label,
                "price_delta": str(Decimal(picked.price_delta)),
            }
    return list(chosen.values())


def default_color_and_size(product):
    """
    Choix « en un clic » (spéc. 5.5) : première couleur et première taille de la pièce, chaînes vides si elle n'en
    a pas. Sert « Déplacer vers le panier » des favoris ; la carte produit poste les mêmes valeurs.
    """
    color, size = product.colors.first(), product.sizes.first()
    return (color.name if color else ""), (size.label if size else "")


def add_item_to_cart(cart, product, quantity=1, selected_color="", selected_size="", selected_options=None):
    """
    BR-CART-01 : l'identité d'une ligne est (produit, couleur, taille, options
    triées). Identité identique : la quantité de la ligne existante augmente ;
    toute différence crée une ligne séparée.
    """
    selected_options = selected_options or []
    probe = CartItem(
        cart=cart,
        product=product,
        selected_color=selected_color,
        selected_size=selected_size,
        selected_options=selected_options,
    )
    options_key = probe.compute_options_key()

    with transaction.atomic():
        existing = cart.items.filter(product=product, options_key=options_key).first()
        if existing:
            existing.quantity += quantity
            existing.full_clean(exclude=["cart", "product", "options_key"])
            existing.save(update_fields=["quantity"])
            return existing

        probe.quantity = quantity
        probe.full_clean(exclude=["options_key"])
        probe.save()
        return probe


CART_PROMO_SESSION_KEY = "cart_promo_code"


def apply_promo_to_session(request, promo_code):
    """BR-CHK-03 : un code appliqué sur le panier est gardé en session (Cart n'a pas de colonne
    de code promo) pour que le paiement l'honore sans ressaisie."""
    request.session[CART_PROMO_SESSION_KEY] = promo_code.code


def clear_promo_from_session(request):
    request.session.pop(CART_PROMO_SESSION_KEY, None)


def get_applied_promo_code(request):
    """Retrouve le PromoCode vivant à partir du code en session ; l'abandonne en silence s'il a été désactivé ou est expiré (spéc. 15.1)."""
    code = request.session.get(CART_PROMO_SESSION_KEY)
    if not code:
        return None
    now = timezone.now()
    promo_code = PromoCode.objects.filter(
        code=code, is_active=True, valid_from__lte=now, valid_until__gte=now
    ).first()
    if promo_code is None:
        clear_promo_from_session(request)
    return promo_code
