"""
catalog.utils

Moteur de filtres et tris de la boutique (spéc. 6.1 / 6.2), recherche (6.19),
répartition des notes (6.4), récemment consultés (6.3), total de « Composer ma
tenue » (6.5) et listes de favoris / de comparaison (6.6 / 6.7).
"""

import re
from decimal import Decimal

from django.db.models import Avg, Case, Count, DecimalField, IntegerField, Q, When
from django.db.models.functions import Coalesce

from .models import (
    COMPARE_LIMIT, AvailabilityStatus, Compare, Favorites, Product, ProductType,
)

# Spec numérique lue pour le filtre / tri « longueur » (spéc. 6.1).
LENGTH_SPEC_KEY = "Longueur (cm)"
LENGTH_FILTER_CHOICES = [90, 110, 130]  # « Longueur minimale » : 90+, 110+, 130+ cm

SHOP_SORT_CHOICES = [
    ("newest", "Nouveautés"),
    ("price_asc", "Prix croissant"),
    ("price_desc", "Prix décroissant"),
    ("top_rated", "Mieux notés"),
    ("longest", "Plus longues"),
]
ACCESSORY_SORT_CHOICES = [c for c in SHOP_SORT_CHOICES if c[0] != "longest"]  # quatre tris, pas de longueur
DEFAULT_SORT = "newest"


def get_publish_blockers(product):
    """
    BR-CAT-06 (nom, catégorie, prix, au moins une image) et, pour un vêtement,
    BR-CAT-04 (chaque groupe de personnalisation a une option par défaut).
    Sert l'admin à bloquer l'activation. Retourne une liste de messages ;
    vide = prêt à publier.
    """
    blockers = []

    if not product.name:
        blockers.append("Le produit doit avoir un nom.")
    if not product.category_id:
        blockers.append("Le produit doit avoir une catégorie.")
    if product.price is None:
        blockers.append("Le produit doit avoir un prix.")
    if not product.images.exists():
        blockers.append("Le produit doit avoir au moins une image.")

    if product.product_type == ProductType.CLOTHING:
        for group in product.option_groups.all():
            if not group.has_default_option():
                blockers.append(f"Le groupe « {group.name} » doit avoir au moins une option par défaut.")

    return blockers


def annotate_average_rating(queryset):
    """Spéc. 6.4 : moyenne des avis approuvés, repli sur rating_cached — annotation SQL, pour trier."""
    return queryset.annotate(
        avg_rating=Coalesce(
            Avg("reviews__rating", filter=Q(reviews__is_approved=True)),
            "rating_cached",
            output_field=DecimalField(max_digits=4, decimal_places=2),
        )
    )


def _spec_number(product, key):
    """Valeur numérique en tête d'une spec libre (ex. « 120 cm » -> 120.0), ou None."""
    spec = next((s for s in product.specs.all() if s.key.strip().lower() == key.lower()), None)
    if not spec:
        return None
    match = re.match(r"[\d.]+", spec.value.strip().replace(",", "."))
    return float(match.group()) if match else None


def get_available_colors(product_type=ProductType.CLOTHING):
    """Pastilles du filtre « Couleur » : toutes les couleurs utilisées par des produits actifs du type."""
    from .models import ProductColor

    seen, colors = set(), []
    qs = ProductColor.objects.filter(product__is_active=True, product__product_type=product_type)
    for color in qs.order_by("name"):
        if color.name not in seen:
            seen.add(color.name)
            colors.append(color)
    return colors


PRICE_STEP = 500


def price_ceiling(product_type):
    """
    Borne haute du curseur « Prix maximum » : le prix le plus élevé d'une pièce ACTIVE du type, arrondi au palier supérieur.
    Le curseur non touché envoie cette borne ; `valid_data` la traite alors comme « aucun filtre de prix ».
    """
    from django.db.models import Max

    from .models import Product

    top = Product.objects.filter(is_active=True, product_type=product_type).aggregate(top=Max("price"))["top"] or 0
    steps = -(-int(top) // PRICE_STEP)  # plafond entier
    return max(steps, 2) * PRICE_STEP


def filter_and_sort_products(queryset, *, category_slugs=None, max_price=None, min_length_cm=None,
                             availability=None, colors=None, in_stock_only=False, sort=DEFAULT_SORT):
    """
    Moteur partagé boutique Vêtements (6.1) et Accessoires (6.2) — « un miroir
    plus petit » : une seule fonction ; les accessoires ne passent jamais
    min_length_cm ni colors.

    ET entre groupes de filtres, OU au sein d'un groupe. La disponibilité
    (« dérivée, jamais stockée ») et la longueur (valeur libre d'une
    ProductSpec, pas une colonne numérique) ne se filtrent pas en base : ces
    étapes, comme la couleur, tournent en Python après que la base a appliqué
    catégorie, prix et stock — acceptable à l'échelle du catalogue (≤ 500).

    `availability` : sous-ensemble de {"in_stock", "pre_order"}. « En stock »
    couvre aussi « Stock limité » (encore achetable).
    """
    if category_slugs:
        queryset = queryset.filter(category__slug__in=category_slugs)
    if max_price is not None:
        queryset = queryset.filter(price__lte=max_price)
    if in_stock_only:
        queryset = queryset.filter(stock_quantity__gt=0)

    # Ordre « Nouveautés » posé explicitement : depuis Django 3.1 le Meta.ordering
    # est ignoré dès que la requête porte une annotation d'agrégat (GROUP BY),
    # ce que fait annotate_average_rating — sans ceci le tri par défaut serait
    # indéterminé (même défaut dans la base bike).
    queryset = annotate_average_rating(queryset).order_by("-created_at", "-id").prefetch_related("specs", "colors")
    products = list(queryset)

    if availability:
        expanded = set(availability)
        if "in_stock" in expanded:
            expanded.add(AvailabilityStatus.LOW_STOCK.value)
        products = [p for p in products if p.availability_status.value in expanded]

    if colors:
        products = [p for p in products if {c.name for c in p.colors.all()} & set(colors)]

    if min_length_cm is not None:
        products = [
            p for p in products
            if (val := _spec_number(p, LENGTH_SPEC_KEY)) is not None and val >= min_length_cm
        ]

    sort_key = {
        "price_asc": lambda p: p.price,
        "price_desc": lambda p: -p.price,
        "top_rated": lambda p: -float(p.avg_rating or 0),
        "longest": lambda p: -(_spec_number(p, LENGTH_SPEC_KEY) or 0),
    }.get(sort)
    if sort_key:
        products.sort(key=sort_key)  # tri stable : à égalité, l'ordre « Nouveautés » est conservé
    # « newest » (défaut, spéc. 6.1 étape 3) : l'ordre -created_at posé plus haut.

    return products


def search_products(query, product_type=None):
    """
    Spéc. 6.19 : recherche par sous-chaîne (insensible à la casse) sur nom,
    nom de catégorie et description, sur les deux types, restreinte par les
    pastilles « Tout / Vêtements / Accessoires ». Requête vide : aucun résultat.
    Seuls les produits actifs sont renvoyés (BR-CAT-03).
    """
    query = (query or "").strip()
    if not query:
        return Product.objects.none()
    qs = Product.objects.filter(is_active=True).filter(
        Q(name__icontains=query) | Q(category__name__icontains=query) | Q(description__icontains=query)
    ).select_related("category")
    if product_type in (ProductType.CLOTHING, ProductType.ACCESSORY):
        qs = qs.filter(product_type=product_type)
    # Un nom qui contient la saisie passe avant une simple mention dans la description ou la catégorie ;
    # à égalité, l'ordre par défaut du catalogue est conservé.
    name_first = Case(When(name__icontains=query, then=0), default=1, output_field=IntegerField())
    return qs.annotate(_name_rank=name_first).order_by("_name_rank", *Product._meta.ordering)


SEARCH_SUGGESTION_LIMIT = 8


def search_suggestions(query, limit=SEARCH_SUGGESTION_LIMIT):
    """Jusqu'à huit suggestions pendant la frappe (deuxième usage d'AJAX, spéc. 6.19)."""
    return list(search_products(query)[:limit])


def get_related_products(product, limit=4):
    """
    « Vous aimerez aussi » (spéc. 6.3 étape 7) : les pièces associées
    définies ; à défaut, d'autres produits actifs du même type.
    """
    related = [
        r.related_product for r in product.related_to.select_related("related_product")
        if r.related_product.is_active
    ]
    if related:
        return related[:limit]
    return list(
        Product.objects.filter(is_active=True, product_type=product.product_type).exclude(pk=product.pk)[:limit]
    )


def get_recommended_accessories(product):
    """« Complétez la tenue » / étape accessoires : accessoires recommandés actifs d'un vêtement."""
    return [
        r.accessory for r in product.recommended_accessories.select_related("accessory")
        if r.accessory.is_active
    ]


def rating_breakdown(product):
    """
    Spéc. 6.4 : « pour chaque valeur de 5 à 1 étoile, la part des avis ».
    Retourne {5: {"count", "percent"}, ..., 1: {...}}.
    """
    approved = product.reviews.filter(is_approved=True)
    total = approved.count()
    counts = {star: 0 for star in range(1, 6)}
    for row in approved.values("rating").annotate(count=Count("id")):
        counts[row["rating"]] = row["count"]
    return {
        star: {"count": counts[star], "percent": round(counts[star] / total * 100) if total else 0}
        for star in range(5, 0, -1)
    }


# -- « Composer ma tenue » : total courant (spéc. 6.5) --------------------------

def compute_look_total(product, option_ids=None, accessory_ids=None):
    """
    Total courant de « Composer ma tenue » : prix de la pièce, chaque option à
    supplément non nul, chaque accessoire recommandé choisi. Utilise
    cart.utils.build_selected_options : le total est donc égal au sous-total du
    panier pour la même sélection (contrôle de la section 17). Seuls les
    accessoires recommandés de CETTE pièce sont comptés.
    Retourne {"lines": [(libellé, montant)], "total": Decimal}.
    """
    from cart.utils import build_selected_options

    lines = [(product.name, product.price)]
    for choice in build_selected_options(product, option_ids):
        delta = Decimal(choice["price_delta"])
        if delta:
            lines.append((f"{choice['option_group']} : {choice['option']}", delta))

    wanted = {int(pk) for pk in (accessory_ids or [])}
    for accessory in get_recommended_accessories(product):
        if accessory.pk in wanted:
            lines.append((accessory.name, accessory.price))

    return {"lines": lines, "total": sum((amount for _, amount in lines), Decimal("0"))}


# -- Récemment consultés (session uniquement, spéc. 3.2 / 6.3) -----------------

RECENTLY_VIEWED_SESSION_KEY = "recently_viewed_product_ids"
RECENTLY_VIEWED_MAX = 8


def record_recently_viewed(request, product_id):
    """
    Garde les 8 derniers produits distincts dont la fiche a été ouverte, le
    plus récent d'abord, sans doublon. Volontairement limité à la session,
    même pour une cliente connectée : une commodité de navigation, pas une
    collection enregistrée (spéc. 3.2).
    """
    ids = request.session.get(RECENTLY_VIEWED_SESSION_KEY, [])
    ids = [pid for pid in ids if pid != product_id]
    ids.insert(0, product_id)
    request.session[RECENTLY_VIEWED_SESSION_KEY] = ids[:RECENTLY_VIEWED_MAX]


def get_recently_viewed(request, exclude_id=None):
    ids = request.session.get(RECENTLY_VIEWED_SESSION_KEY, [])
    if exclude_id is not None:
        ids = [pid for pid in ids if pid != exclude_id]
    products_by_id = {p.pk: p for p in Product.objects.filter(pk__in=ids, is_active=True)}
    return [products_by_id[pid] for pid in ids if pid in products_by_id]


# -- Favoris et comparaison : compte ou session (BR-CART-02) ------------------

def _get_collection(request, model):
    """Même schéma que cart.utils.get_cart : liste du compte si connectée, sinon de la session."""
    if request.user.is_authenticated:
        collection, _ = model.objects.get_or_create(user=request.user)
        return collection

    if not request.session.session_key:
        request.session.save()

    collection = model.objects.filter(session_key=request.session.session_key, user__isnull=True).first()
    if collection is None:
        collection = model.objects.create(session_key=request.session.session_key)
    return collection


def get_favorites(request):
    return _get_collection(request, Favorites)


def get_compare(request):
    return _get_collection(request, Compare)


def add_to_compare(compare, product):
    """
    Spéc. 6.6 : vêtements uniquement, quatre au plus, un produit une seule fois.
    Retourne "added", "already", "not_clothing" ou "full" — la vue en fait le
    message ; rien n'est écrit sauf pour "added".
    """
    if not product.is_clothing:
        return "not_clothing"
    if compare.items.filter(product=product).exists():
        return "already"
    if compare.items.count() >= COMPARE_LIMIT:
        return "full"
    compare.items.create(product=product)
    return "added"


# -- Avis : nom affiché ---------------------------------------------------------

def review_author_name(user):
    """
    Nom public d'un avis : « Prénom N. ». Jamais le nom d'utilisateur (généré depuis l'e-mail, il en révélerait
    le début). Sans prénom : « Cliente NAYRA ».
    """
    first, last = (user.first_name or "").strip(), (user.last_name or "").strip()
    if first and last:
        return f"{first} {last[0].upper()}."
    return first or "Cliente NAYRA"
