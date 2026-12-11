"""core.context_processors — valeurs communes à tous les gabarits (en-tête, pied de page, menu).

* `site_identity` : CompanyInfo + nom de marque (une seule source, spéc. 11.2).
* `header_badges` : compteurs panier / favoris / comparaison, calculés à chaque requête, en lecture seule
  (jamais de création de ligne juste parce qu'une page est affichée) ; ensembles d'identifiants pour les cœurs.
* `nav_active_default` : entrée de navigation active déduite de `request.resolver_match`.
* `mega_menu_catalog` : catégories de vêtements, pièces mises en avant, catégories d'accessoires.
"""

NAV_ACTIVE_BY_URL_NAME = {
    "content:home": "home",
    "catalog:shop": "shop",
    "catalog:compare": "shop",
    "catalog:accessories": "accessories",
    "catalog:look_builder": "look_builder",
    "catalog:look_builder_piece": "look_builder",
    "stores:store_list": "stores",
    "bookings:fitting": "stores",
    "bookings:fitting_confirmation": "stores",
    "bookings:alteration": "stores",
    "bookings:alteration_confirmation": "stores",
    "content:support": "support",
    "support:contact": "support",
    # catalog:product_detail est absent à dessein : la vue pose `nav_active` selon le type de produit.
}


def site_identity(request):
    """CompanyInfo et nom de marque pour chaque gabarit (`site_name` : nom commercial, à défaut la raison sociale)."""
    from core.models import CompanyInfo

    from core.constants import wilaya_choices

    company = CompanyInfo.get_solo()
    return {
        "company": company,
        # Bandeau d'annonce : la couverture annoncée = les wilayas actives (design system 5.2), jamais un chiffre figé.
        "active_wilaya_count": len(list(wilaya_choices())),
        "site_name": company.trade_name or company.legal_name,
        "site_tagline": company.tagline,
    }


def header_badges(request):
    cart_count = 0
    favorites_ids = []
    compare_ids = []

    if request.user.is_authenticated:
        cart = getattr(request.user, "cart", None)
        if cart is not None:
            cart_count = cart.item_count

        favorites = getattr(request.user, "favorites", None)
        if favorites is not None:
            favorites_ids = favorites.product_ids

        compare = getattr(request.user, "compare", None)
        if compare is not None:
            compare_ids = compare.product_ids

    elif request.session.session_key:
        from cart.models import Cart
        from catalog.models import Compare, Favorites

        cart = Cart.objects.filter(
            session_key=request.session.session_key, user__isnull=True
        ).first()
        if cart is not None:
            cart_count = cart.item_count

        favorites = Favorites.objects.filter(
            session_key=request.session.session_key, user__isnull=True
        ).first()
        if favorites is not None:
            favorites_ids = favorites.product_ids

        compare = Compare.objects.filter(
            session_key=request.session.session_key, user__isnull=True
        ).first()
        if compare is not None:
            compare_ids = compare.product_ids

    return {
        "header_cart_count": cart_count,
        "header_favorites_count": len(favorites_ids),
        "header_compare_count": len(compare_ids),
        # Ensembles d'identifiants : cœur / comparaison pleins ou vides sur toute carte produit, sans requête par carte.
        "header_favorites_ids": favorites_ids,
        "header_compare_ids": compare_ids,
    }


def nav_active_default(request):
    match = getattr(request, "resolver_match", None)
    key = f"{match.namespace}:{match.url_name}" if match and match.namespace else None
    return {"nav_active": NAV_ACTIVE_BY_URL_NAME.get(key, "")}


def mega_menu_catalog(request):
    """Menu : catégories de vêtements actives et trois pièces mises en avant (badge d'abord, puis les plus récentes) ;
    pied de page : catégories d'accessoires. Données réelles, éditables sans déploiement."""
    from catalog.models import Category, Product, ProductType

    clothing = Product.objects.filter(product_type=ProductType.CLOTHING, is_active=True)
    featured = list(clothing.exclude(badge="").order_by("-created_at")[:3])
    if len(featured) < 3:
        fill_ids = [p.pk for p in featured]
        featured += list(clothing.exclude(pk__in=fill_ids).order_by("-created_at")[: 3 - len(featured)])

    clothing_categories = Category.objects.filter(product_type=ProductType.CLOTHING, is_active=True)
    accessory_categories = Category.objects.filter(product_type=ProductType.ACCESSORY, is_active=True)

    return {
        "mega_menu_categories": clothing_categories,
        "mega_menu_featured_products": featured,
        "footer_accessory_categories": accessory_categories,
    }


def admin_shortcuts(request):
    """`can_see_statistics` : le lien « Statistiques » de l'index de l'administration (personnel seulement : aucune requête pour une cliente)."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated or not user.is_staff:
        return {"can_see_statistics": False}
    from core.metrics import can_view_statistics

    return {"can_see_statistics": can_view_statistics(user)}
