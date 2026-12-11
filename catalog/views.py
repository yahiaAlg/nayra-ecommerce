"""
catalog.views — boutique (6.1), accessoires (6.2), fiche produit (6.3), avis (6.4), « Composer ma tenue » (6.5),
comparer (6.6), favoris (6.7), recherche (6.19).

Fonctions simples, GET + Post-Redirect-Get. Les deux seuls points JSON sont les AJAX n° 2 (total courant de
« Composer ma tenue ») et n° 3 (suggestions de recherche). Aucune règle métier ici : filtres, tris, recherche, total,
plafond de comparaison et « récemment consultés » sont dans `catalog.utils`, la validation dans `catalog.forms` /
`cart.forms`.

Écarts corrigés par rapport au bike :
  * le total de « Composer ma tenue » vient de `compute_look_total` (même sélection que le panier, P1) et ignore les
    identifiants mal formés au lieu de lever une erreur ;
  * « Déplacer vers le panier » passe par `AddToCartForm` : stock et choix obligatoires sont revérifiés (le bike
    ajoutait directement, même une pièce épuisée) ; une pièce refusée reste dans les favoris, avec son motif ;
  * un seul e-mail par événement (P13) : un déplacement envoie l'alerte « favoris », pas en plus une alerte panier ;
  * `next` ne mène plus hors du site ;
  * l'avis est publié sous « Prénom N. », jamais sous le nom d'utilisateur ; un visiteur anonyme qui poste un avis est
    envoyé à la connexion puis ramené sur l'onglet Avis (6.4 : un compte est requis) ;
  * « Ajouter au panier » d'une carte et « Déplacer vers le panier » prennent la première couleur et la première taille
    (5.5) via `cart.utils.default_color_and_size`.
"""
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from cart.forms import AddToCartForm
from cart.utils import add_item_to_cart, default_color_and_size, get_cart
from core.forms import GENERIC_FORM_ERROR, flatten_errors
from core.http import safe_next_url
from core.models import CheckoutSettings
from core.notifications import notify_favorites_event, notify_review_event

from .forms import AccessoryFilterForm, ClothingFilterForm, ReviewForm, SearchForm
from .models import COMPARE_LIMIT, Category, Product, ProductType, Review
from .utils import (
    add_to_compare,
    compute_look_total,
    filter_and_sort_products,
    get_available_colors,
    get_compare,
    get_favorites,
    get_recently_viewed,
    get_recommended_accessories,
    get_related_products,
    price_ceiling,
    rating_breakdown,
    record_recently_viewed,
    review_author_name,
    search_products,
    search_suggestions,
)

COMPARE_FULL_MESSAGE = f"Vous pouvez comparer {COMPARE_LIMIT} pièces à la fois — retirez-en une."
COMPARE_NOT_CLOTHING_MESSAGE = "Seuls les vêtements peuvent être comparés."
REVIEWS_ANCHOR = "#reviews"


def _active(product_type=None):
    queryset = Product.objects.filter(is_active=True)
    return queryset.filter(product_type=product_type) if product_type else queryset


def _ints(values):
    """Identifiants de la requête : les valeurs qui ne sont pas des entiers sont ignorées, jamais une erreur 500."""
    return [int(value) for value in values if str(value).strip().isdigit()]


def _toast_form_errors(request, form):
    for message in flatten_errors(form) or [GENERIC_FORM_ERROR]:
        messages.error(request, message)


def _product_url(product, anchor=""):
    return reverse("catalog:product_detail", kwargs={"slug": product.slug}) + anchor


# -- Boutique et accessoires --------------------------------------------------

def shop_view(request):
    """6.1 : toutes les pièces actives qui correspondent, sans pagination ; les filtres vivent dans la chaîne de requête."""
    form = ClothingFilterForm.from_query(request.GET)
    form.price_ceiling = price_ceiling(ProductType.CLOTHING)
    products = filter_and_sort_products(_active(ProductType.CLOTHING), **form.filter_kwargs())
    categories = Category.objects.filter(product_type=ProductType.CLOTHING, is_active=True)
    return render(request, "catalog/shop.html", {
        "form": form,
        "products": products,
        "result_count": len(products),
        "is_filtered": form.is_filtered(),
        "category_counts": {c.slug: c.products.filter(is_active=True).count() for c in categories},
        "price_ceiling": form.price_ceiling,
        "color_options": get_available_colors(ProductType.CLOTHING),
        "nav_active": "shop",
    })


def accessories_view(request):
    """6.2 : le miroir réduit de la boutique."""
    form = AccessoryFilterForm.from_query(request.GET)
    form.price_ceiling = price_ceiling(ProductType.ACCESSORY)
    products = filter_and_sort_products(_active(ProductType.ACCESSORY), **form.filter_kwargs())
    categories = Category.objects.filter(product_type=ProductType.ACCESSORY, is_active=True)
    return render(request, "catalog/accessories.html", {
        "form": form,
        "products": products,
        "result_count": len(products),
        "is_filtered": form.is_filtered(),
        "category_counts": {c.slug: c.products.filter(is_active=True).count() for c in categories},
        "price_ceiling": form.price_ceiling,
        "nav_active": "accessories",
    })


# -- Fiche produit ------------------------------------------------------------

def product_detail_view(request, slug):
    """6.3 : une page pour les deux types ; 404 si la pièce est inactive (BR-CAT-03)."""
    product = get_object_or_404(
        Product.objects.select_related("category").prefetch_related(
            "colors", "sizes", "images", "specs", "option_groups__options",
        ),
        slug=slug, is_active=True,
    )
    record_recently_viewed(request, product.pk)

    my_review, review_form = None, ReviewForm()
    if request.user.is_authenticated:
        review_form = ReviewForm.for_customer(request.user, product)
        my_review = review_form.instance if review_form.instance.pk else None

    return render(request, "catalog/product_detail.html", {
        "product": product,
        "related_products": get_related_products(product),
        "recommended_accessories": get_recommended_accessories(product) if product.is_clothing else [],
        "rating_breakdown": rating_breakdown(product),
        "reviews": product.reviews.filter(is_approved=True),
        "my_review": my_review,
        "review_form": review_form,
        "recently_viewed": get_recently_viewed(request, exclude_id=product.pk),
        "free_shipping_threshold": CheckoutSettings.get_safe().free_shipping_threshold,
        # catalog:product_detail n'a pas d'entrée dans NAV_ACTIVE_BY_URL_NAME : un seul gabarit, deux onglets possibles.
        "nav_active": "shop" if product.is_clothing else "accessories",
    })


# -- Avis (6.4) -----------------------------------------------------------------

def review_submit_view(request, slug):
    product = get_object_or_404(Product, slug=slug, is_active=True)
    if request.method != "POST":
        return redirect(_product_url(product, REVIEWS_ANCHOR))
    if not request.user.is_authenticated:
        messages.info(request, "Connectez-vous pour publier un avis.")
        return redirect(f"{reverse('accounts:login')}?next={_product_url(product, REVIEWS_ANCHOR)}")

    form = ReviewForm.for_customer(request.user, product, request.POST)
    existing = form.instance if form.instance.pk else None
    # Instantané avant is_valid() : le ModelForm modifie l'instance en place, et l'alerte montre ancien -> nouveau.
    before = {"rating": existing.rating, "title": existing.title, "body": existing.body} if existing else None
    if not form.is_valid():
        _toast_form_errors(request, form)
        return redirect(_product_url(product, REVIEWS_ANCHOR))

    review = form.save(commit=False)
    review.product = product
    review.user = request.user
    review.author_name = review_author_name(request.user)
    review.save()  # « Achat vérifié » et la moyenne en cache sont posés côté serveur (catalog.signals)
    if before is None:
        notify_review_event(request.user, product, "posted", review)
        messages.success(request, "Merci, votre avis a été publié.")
    else:
        changes = [
            (label, before[key], getattr(review, key))
            for key, label in (("rating", "Note"), ("title", "Titre"), ("body", "Avis"))
            if before[key] != getattr(review, key)
        ]
        notify_review_event(request.user, product, "updated", review, changes)
        messages.success(request, "Votre avis a été mis à jour.")
    return redirect(_product_url(product, REVIEWS_ANCHOR))


@require_POST
def review_delete_view(request, slug):
    product = get_object_or_404(Product, slug=slug)
    if not request.user.is_authenticated:
        return redirect(f"{reverse('accounts:login')}?next={_product_url(product, REVIEWS_ANCHOR)}")
    review = Review.objects.filter(product=product, user=request.user).first()  # son propre avis, jamais un autre
    if review is None:
        messages.error(request, "Vous n'avez pas encore donné d'avis sur cette pièce.")
    else:
        snapshot = Review(
            product=product, rating=review.rating, title=review.title, body=review.body,
            is_verified_purchase=review.is_verified_purchase,
        )
        review.delete()
        notify_review_event(request.user, product, "removed", snapshot)
        messages.success(request, "Votre avis a été supprimé.")
    return redirect(_product_url(product, REVIEWS_ANCHOR))


# -- Composer ma tenue (6.5) ----------------------------------------------------

def look_builder_view(request, slug=None):
    """Étape 1 = cette vue sans slug ; choisir une pièce recharge la page avec ses données (étapes 2 à 6)."""
    pieces = _active(ProductType.CLOTHING)
    selected, context = None, {}
    if slug:
        selected = get_object_or_404(
            pieces.prefetch_related("colors", "sizes", "option_groups__options"), slug=slug,
        )
        steps = [{"key": "piece", "label": "Choisissez votre pièce"}]
        if selected.colors.all():
            steps.append({"key": "color", "label": "Choisissez votre couleur"})
        if selected.sizes.all():
            steps.append({"key": "size", "label": "Choisissez votre taille"})
        steps += [{"key": "group", "label": g.name, "group": g} for g in selected.option_groups.all()]
        steps.append({"key": "accessories", "label": "Accessoires & coordonnés"})
        context = {
            "steps": steps,
            "recommended_accessories": get_recommended_accessories(selected),
            "initial_total": compute_look_total(selected),
        }
    return render(request, "catalog/look_builder.html", {
        "pieces": pieces.select_related("category").prefetch_related("images") if not selected else pieces,
        "selected": selected, "nav_active": "look_builder", **context,
    })


@require_GET
def look_total_json(request):
    """AJAX n° 2 : le total courant. Même calcul que le panier pour la même sélection (section 17)."""
    product = _active(ProductType.CLOTHING).filter(pk__in=_ints([request.GET.get("product_id", "")])).first()
    if product is None:
        return JsonResponse({"error": "Choisissez d'abord une pièce."}, status=400)
    result = compute_look_total(
        product, option_ids=_ints(request.GET.getlist("option")), accessory_ids=_ints(request.GET.getlist("accessory")),
    )
    return JsonResponse({
        "lines": [{"label": label, "price": str(amount)} for label, amount in result["lines"]],
        "total": str(result["total"]),
    })


# -- Comparer (6.6) --------------------------------------------------------------

def compare_view(request):
    """La liste enregistrée par défaut ; `?ids=` donne un lien partageable, au-delà de quatre identifiants : ignorés."""
    if request.GET.get("ids") is not None:
        ids = list(dict.fromkeys(_ints(request.GET["ids"].split(","))))[:COMPARE_LIMIT]
    else:
        ids = get_compare(request).product_ids[:COMPARE_LIMIT]

    by_id = {
        p.pk: p for p in _active(ProductType.CLOTHING).filter(pk__in=ids).prefetch_related("colors", "sizes", "specs", "images")
    }
    products = [by_id[pk] for pk in ids if pk in by_id]

    keys = []
    for product in products:
        for spec in product.specs.all():
            if spec.key not in keys:
                keys.append(spec.key)
    spec_rows = []
    for key in keys:
        values = [next((s.value for s in p.specs.all() if s.key == key), "—") for p in products]
        spec_rows.append({"key": key, "values": values, "differs": len(set(values)) > 1})

    return render(request, "catalog/compare.html", {
        "products": products,
        "spec_rows": spec_rows,
        "can_add_more": len(products) < COMPARE_LIMIT,
        "other_pieces": _active(ProductType.CLOTHING).exclude(pk__in=[p.pk for p in products]),
        "nav_active": "shop",
    })


@require_POST
def compare_toggle_view(request):
    product = get_object_or_404(_active(), pk=(_ints([request.POST.get("product_id", "")]) or [0])[0])
    compare = get_compare(request)
    existing = compare.items.filter(product=product).first()
    if existing:
        existing.delete()
        messages.success(request, "Retiré de la comparaison.")
    else:
        outcome = add_to_compare(compare, product)
        if outcome == "added":
            messages.success(request, "Ajouté à la comparaison.")
        elif outcome == "full":
            messages.error(request, COMPARE_FULL_MESSAGE)
        else:
            messages.error(request, COMPARE_NOT_CLOTHING_MESSAGE)
    return redirect(safe_next_url(request, "catalog:compare"))


@require_POST
def compare_clear_view(request):
    get_compare(request).items.all().delete()
    messages.success(request, "Comparaison vidée.")
    return redirect(safe_next_url(request, "catalog:compare"))


# -- Favoris (6.7) ---------------------------------------------------------------

def favorites_view(request):
    items = get_favorites(request).items.select_related("product", "product__category").filter(product__is_active=True)
    return render(request, "catalog/favorites.html", {"products": [item.product for item in items]})


@require_POST
def favorites_toggle_view(request):
    product = get_object_or_404(_active(), pk=(_ints([request.POST.get("product_id", "")]) or [0])[0])
    favorites = get_favorites(request)
    existing = favorites.items.filter(product=product).first()
    if existing:
        existing.delete()
        messages.success(request, "Retiré de vos favoris.")
        notify_favorites_event(request, "removed", [product], favorites=favorites)
    else:
        favorites.items.create(product=product)
        messages.success(request, "Ajouté à vos favoris.")
        notify_favorites_event(request, "added", [product], favorites=favorites)
    return redirect(safe_next_url(request, "catalog:favorites"))


def _move_to_cart(cart, product):
    """Ajoute 1 unité avec la première couleur et la première taille ; (ligne, None) ou (None, [motifs de refus])."""
    color, size = default_color_and_size(product)
    form = AddToCartForm({"product_id": product.pk, "quantity": 1, "color": color, "size": size})
    if not form.is_valid():
        return None, flatten_errors(form) or [GENERIC_FORM_ERROR]
    item = add_item_to_cart(
        cart, product, quantity=1, selected_color=color, selected_size=size,
        selected_options=form.get_selected_options(),
    )
    return item, None


def _move_products(request, favorites, products):
    cart = get_cart(request)
    moved = []
    for product in products:
        item, problems = _move_to_cart(cart, product)
        if item is None:
            for problem in problems:
                messages.error(request, problem)  # la pièce reste dans les favoris
            continue
        favorites.items.filter(product=product).delete()
        moved.append(product)
    if moved:
        notify_favorites_event(request, "moved", moved, cart=cart, favorites=favorites)
    return moved


@require_POST
def favorites_move_to_cart_view(request):
    favorites = get_favorites(request)
    product_id = (_ints([request.POST.get("product_id", "")]) or [0])[0]
    product = get_object_or_404(_active().filter(favorited_by__favorites=favorites), pk=product_id)
    if _move_products(request, favorites, [product]):
        messages.success(request, "Pièce déplacée vers votre panier.")
        return redirect("cart:cart_detail")
    return redirect("catalog:favorites")


@require_POST
def favorites_move_all_to_cart_view(request):
    favorites = get_favorites(request)
    products = [item.product for item in favorites.items.select_related("product") if item.product.is_active]
    moved = _move_products(request, favorites, products)
    if not products:
        messages.info(request, "Vous n'avez aucune pièce en favoris.")
        return redirect("catalog:favorites")
    if moved:
        messages.success(request, "Toutes les pièces ont été déplacées vers votre panier." if len(moved) == len(products)
                         else "Les pièces disponibles ont été déplacées vers votre panier.")
        return redirect("cart:cart_detail")
    return redirect("catalog:favorites")


# -- Recherche (6.19) -------------------------------------------------------------

def search_view(request):
    form = SearchForm(request.GET)
    query, product_type = form.search_kwargs()
    products = list(search_products(query, product_type))
    return render(request, "catalog/search.html", {
        "form": form,
        "query": query,
        "product_type": product_type or "all",
        "products": products,
        "result_count": len(products),
        "nav_active": "shop",
    })


@require_GET
def search_suggest_json(request):
    """AJAX n° 3 : jusqu'à huit suggestions pendant la frappe ; requête vide, aucune."""
    query, _ = SearchForm(request.GET).search_kwargs()
    return JsonResponse({"results": [
        {
            "id": product.pk, "slug": product.slug, "name": product.name, "product_type": product.product_type,
            "price": str(product.price), "url": _product_url(product),
        }
        for product in search_suggestions(query)
    ]})
