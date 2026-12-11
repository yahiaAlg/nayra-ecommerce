"""
cart.views — page panier et code promo (spéc. 6.8, 7.4).

Les routes qui modifient répondent par une redirection (PRG) ou, quand la requête vient du JS du site
(`X-Requested-With`), par du JSON : c'est l'AJAX n° 1 « en place » (stepper, suppression, code promo). Aucune règle
métier ici : prix et totaux = `orders.utils.get_cart_summary`, identité de ligne = `cart.utils.add_item_to_cart`,
validation = `cart.forms`.

Écarts corrigés par rapport au bike :
  * `next` ne mène plus hors du site ;
  * les totaux viennent de la formule unique de la commande (le bike avait sa propre copie, sans TVA) ;
  * « Calculée selon votre wilaya » : la livraison vaut `null` dans le JSON tant qu'aucune wilaya n'est choisie ;
  * le code promo n'a aucune route de retrait (6.8, point 4) ; il est oublié quand le panier devient vide, sinon il
    resterait collé à un panier futur sans aucun moyen de le retirer ;
  * le titre compte les lignes, le badge de l'en-tête compte les unités : le JSON donne les deux.
"""
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from core.forms import GENERIC_FORM_ERROR, flatten_errors
from core.http import is_ajax, safe_next_url
from core.notifications import notify_cart_item_added
from orders.utils import get_cart_summary

from .forms import AddToCartForm, CartItemUpdateForm, PromoCodeForm
from .models import CartItem
from .utils import (
    add_item_to_cart, apply_promo_to_session, clear_promo_from_session, default_color_and_size, get_applied_promo_code,
    get_cart,
)


def _money(value):
    return None if value is None else str(value)


def _summary(request, cart):
    return get_cart_summary(cart, promo_code=get_applied_promo_code(request))


def _payload(request, cart, **extra):
    """Corps JSON commun : totaux en chaînes (jamais de float), compteurs, `empty` pour recharger l'état vide."""
    summary = _summary(request, cart)
    promo = get_applied_promo_code(request)
    line_count = cart.items.count()
    return {
        "ok": True,
        "empty": line_count == 0,
        "line_count": line_count,
        "cart_count": cart.item_count,
        "promo_code": promo.code if promo else None,
        "summary": {
            "subtotal": _money(summary["subtotal"]),
            "discount_amount": _money(summary["discount_amount"]),
            "shipping_cost": _money(summary["shipping_cost"]),
            "shipping_known": summary["shipping_known"],
            "vat_amount": _money(summary["vat_amount"]),
            "total": _money(summary["total"]),
        },
        **extra,
    }


def _errors_response(form):
    return JsonResponse({"ok": False, "errors": flatten_errors(form) or [GENERIC_FORM_ERROR]}, status=400)


def _toast_errors(request, form):
    for message in flatten_errors(form) or [GENERIC_FORM_ERROR]:
        messages.error(request, message)


def _forget_promo_if_empty(request, cart):
    if not cart.items.exists():
        clear_promo_from_session(request)


def cart_detail_view(request):
    cart = get_cart(request)
    items = list(cart.items.select_related("product", "product__category").prefetch_related("product__images"))
    return render(request, "cart/cart.html", {
        "cart": cart,
        "items": items,
        "line_count": len(items),
        "summary": _summary(request, cart),
        "applied_promo": get_applied_promo_code(request),
        "promo_form": PromoCodeForm(),
    })


def _add_look_accessories(request, cart, product):
    """« Composer ma tenue » (6.5) : chaque accessoire RECOMMANDÉ de la pièce, coché, devient sa propre ligne (1 unité,
    première couleur / taille). Un identifiant étranger ou une pièce indisponible est ignoré avec un message ; la
    pièce déjà ajoutée n'est jamais annulée. Le panier ne sait pas que la ligne vient du Look Builder."""
    from catalog.utils import get_recommended_accessories

    wanted = set()
    for raw in request.POST.getlist("accessory"):
        try:
            wanted.add(int(raw))
        except (TypeError, ValueError):
            continue
    added = []
    for accessory in get_recommended_accessories(product):
        if accessory.pk not in wanted:
            continue
        color, size = default_color_and_size(accessory)
        form = AddToCartForm({"product_id": accessory.pk, "quantity": 1, "color": color, "size": size})
        if not form.is_valid():
            _toast_errors(request, form)
            continue
        add_item_to_cart(
            cart, accessory, quantity=1, selected_color=color, selected_size=size,
            selected_options=form.get_selected_options(),
        )
        added.append(accessory)
    return added


@require_POST
def add_to_cart_view(request):
    """Point d'entrée unique : fiche produit, carte produit, « Composer ma tenue » postent tous ici."""
    cart = get_cart(request)
    form = AddToCartForm(request.POST)
    if not form.is_valid():
        if is_ajax(request):
            return _errors_response(form)
        _toast_errors(request, form)  # P4 : une couleur manquante affiche un message, jamais le silence
        return redirect(safe_next_url(request, "cart:cart_detail"))

    product = form.get_product()
    item = add_item_to_cart(
        cart, product,
        quantity=form.cleaned_data["quantity"],
        selected_color=form.cleaned_data.get("color", ""),
        selected_size=form.cleaned_data.get("size", ""),
        selected_options=form.get_selected_options(),
    )
    notify_cart_item_added(request, item)
    added_accessories = _add_look_accessories(request, cart, product)
    if is_ajax(request):
        return JsonResponse(_payload(request, cart, item_id=item.pk, message="Article ajouté à votre panier."))
    messages.success(request, "Article ajouté à votre panier." if not added_accessories else "Votre tenue a été ajoutée à votre panier.")
    return redirect(safe_next_url(request, "cart:cart_detail"))


@require_POST
def update_cart_item_view(request, item_id):
    cart = get_cart(request)
    item = get_object_or_404(CartItem.objects.select_related("product"), pk=item_id, cart=cart)
    form = CartItemUpdateForm(request.POST)
    if not form.is_valid():
        if is_ajax(request):
            return _errors_response(form)
        _toast_errors(request, form)
        return redirect("cart:cart_detail")
    item.quantity = form.cleaned_data["quantity"]
    item.save(update_fields=["quantity"])
    if is_ajax(request):
        return JsonResponse(_payload(request, cart, item_id=item.pk, quantity=item.quantity, line_total=str(item.line_total)))
    return redirect("cart:cart_detail")


@require_POST
def remove_cart_item_view(request, item_id):
    cart = get_cart(request)
    item = get_object_or_404(CartItem, pk=item_id, cart=cart)
    item.delete()
    _forget_promo_if_empty(request, cart)
    if is_ajax(request):
        return JsonResponse(_payload(request, cart, item_id=item_id))
    messages.success(request, "Article retiré de votre panier.")
    return redirect("cart:cart_detail")


@require_POST
def clear_cart_view(request):
    """« Vider le panier » : un vrai POST (6.8, point 5)."""
    cart = get_cart(request)
    cart.items.all().delete()
    clear_promo_from_session(request)
    messages.success(request, "Panier vidé.")
    return redirect("cart:cart_detail")


@require_POST
def apply_promo_view(request):
    cart = get_cart(request)
    form = PromoCodeForm(request.POST, cart=cart)
    if not form.is_valid():
        if is_ajax(request):
            return _errors_response(form)
        _toast_errors(request, form)  # « Ce code promo n'est pas valide. » ; rien d'autre ne change
        return redirect("cart:cart_detail")
    apply_promo_to_session(request, form.get_promo_code())
    if is_ajax(request):
        return JsonResponse(_payload(request, cart, message="Code promo appliqué."))
    messages.success(request, "Code promo appliqué.")
    return redirect("cart:cart_detail")


@require_GET
def cart_totals_json(request):
    """AJAX n° 1 en lecture : recalcule le panneau récapitulatif sans toucher au panier."""
    return JsonResponse(_payload(request, get_cart(request)))
