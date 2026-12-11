"""
Vérification de l'étape « utils » : exerce les utilitaires de chaque app sur
une base de test éphémère (créée puis détruite par ce script). De vrais
commits sont nécessaires : create_order_from_cart déclenche les signaux
d'e-mail, qui partent après commit.

    python verify_utils.py
"""
import os
import tempfile
from datetime import timedelta
from decimal import Decimal

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.conf import settings
from django.test.utils import setup_test_environment

setup_test_environment()
settings.MEDIA_ROOT = tempfile.mkdtemp(prefix="nayra_media_")

from django.db import connection

connection.creation.create_test_db(verbosity=0)

import core.emails as core_emails

core_emails.render_to_string = lambda name, ctx: f"<p>{name}</p>"  # gabarits : étape ultérieure

# Les URL des apps arrivent à l'étape « urls » ; on branche ici des routes
# factices aux noms que les notifications résolvent (liens des e-mails).
import sys
import types

from django.contrib import admin
from django.http import HttpResponse
from django.urls import include, path


def _stub(request, *args, **kwargs):
    return HttpResponse("")


def _namespace(app_name, *routes):
    module = types.ModuleType(f"_stub_{app_name}")
    module.app_name = app_name
    module.urlpatterns = [path(route, _stub, name=name) for name, route in routes]
    sys.modules[module.__name__] = module
    return include(module)


# Les classes d'admin arrivent à l'étape « admin » ; on enregistre ici des
# ModelAdmin vides pour que reverse("admin:<app>_<modèle>_change") fonctionne.
from accounts.models import WardrobeEntry as _W  # noqa: F401
from bookings.models import AlterationBooking as _AB, FittingBooking as _FB
from cart.models import Cart as _Cart
from catalog.models import Favorites as _Fav, Review as _Rev
from orders.models import Order as _Order, PaymentProof as _PP
from support.models import ContactMessage as _CM

for _model in (_AB, _FB, _Cart, _Fav, _Rev, _Order, _PP, _CM):
    if not admin.site.is_registered(_model):
        admin.site.register(_model)

_urls = types.ModuleType("_stub_root_urls")
_urls.urlpatterns = [
    path("admin/", admin.site.urls),
    path("c/", _namespace("orders", ("order_track", "<str:ref>/suivi/"), ("order_payment", "<str:ref>/paiement/"))),
    path("p/", _namespace("catalog", ("product_detail", "<slug:slug>/"))),
]
sys.modules["_stub_root_urls"] = _urls
settings.ROOT_URLCONF = "_stub_root_urls"

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.signals import user_logged_in
from django.contrib.sessions.backends.db import SessionStore
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import RequestFactory
from django.utils import timezone

from accounts.models import UserProfile, WardrobeEntry
from bookings.models import AlterationBooking, AlterationTier, BookingStatus, FittingBooking
from cart.models import Cart, CartItem
from catalog.models import (
    Category, Compare, CompareItem, FavoriteItem, Favorites, Product, ProductType, Review,
)
from core.constants import wilaya_choices
from core.models import Wilaya
from orders.models import (
    Order, OrderItem, OrderStatus, PaymentMethod, PaymentProof, PaymentProofStatus, PaymentState,
    ShipmentEvent, ShipmentStage,
)
from stores.models import Store
from support.models import ContactMessage

User = get_user_model()
PASSED = []


def check(label, condition):
    assert condition, f"ÉCHEC : {label}"
    PASSED.append(label)
    print(f"  ok  {label}")


def check(label, condition):
    assert condition, f"ÉCHEC : {label}"
    PASSED.append(label)
    print(f"  ok  {label}")


def reset():
    mail.outbox.clear()


def make_order(user=None, method=PaymentMethod.MANUAL, lines=(), guest_email="invitee@x.dz", email="cliente@x.dz"):
    with transaction.atomic():
        order = Order.objects.create(
            user=user, guest_email="" if user else guest_email,
            contact_first_name="Amel", contact_last_name="B", contact_email=email, contact_phone="0550123456",
            delivery_street="1 rue X", delivery_city="Alger", delivery_postal_code="16000", delivery_wilaya="16",
            payment_method=method, subtotal=Decimal("1000"), total=Decimal("1000"),
        )
        for product, qty in lines:
            OrderItem.objects.create(
                order=order, product=product, product_name_snapshot=product.name,
                unit_price_snapshot=product.price, quantity=qty,
            )
    return order


def stock(product):
    return Product.objects.get(pk=product.pk).stock_quantity


def run():
    from django.core.exceptions import ValidationError

    Wilaya.objects.get_or_create(code="16", defaults={"name": "Alger"})
    Wilaya.objects.get_or_create(code="19", defaults={"name": "Sétif"})
    Wilaya.objects.get_or_create(code="31", defaults={"name": "Oran"})
    cat_c = Category.objects.create(name="Robes", product_type=ProductType.CLOTHING)
    cat_c2 = Category.objects.create(name="Abayas", product_type=ProductType.CLOTHING)
    cat_a = Category.objects.create(name="Foulards", product_type=ProductType.ACCESSORY)
    mk = lambda slug, name, cat, ptype, price, stock=20, **kw: Product.objects.create(
        slug=slug, name=name, product_type=ptype, category=cat, price=Decimal(price), stock_quantity=stock, **kw)
    C, A = ProductType.CLOTHING, ProductType.ACCESSORY
    dress = mk("robe", "Robe du soir", cat_c, C, "6900", description="Satin fluide")
    abaya = mk("abaya", "Abaya brodée", cat_c2, C, "12000", stock=3)           # stock limité (seuil 5)
    pre = mk("manteau", "Manteau précommande", cat_c, C, "20000", stock=30, is_pre_order=True)
    gone = mk("epuisee", "Robe épuisée", cat_c, C, "5000", stock=0)
    scarf = mk("foulard", "Foulard soie", cat_a, A, "1500", stock=10)
    belt = mk("ceinture", "Ceinture", cat_a, A, "900", stock=0)
    from catalog.models import (
        Option, OptionGroup, ProductColor, ProductImage, ProductSpec, RecommendedAccessory, RelatedProduct,
    )
    ProductSpec.objects.create(product=dress, key="Longueur (cm)", value="120 cm")
    ProductSpec.objects.create(product=abaya, key="Longueur (cm)", value="135")
    ProductSpec.objects.create(product=pre, key="Longueur (cm)", value="95")
    ProductColor.objects.create(product=dress, name="Noir", hex_value="#000000")
    ProductColor.objects.create(product=dress, name="Rouge", hex_value="#CC0000")
    ProductColor.objects.create(product=abaya, name="Noir", hex_value="#000000")
    ProductColor.objects.create(product=pre, name="Ivoire", hex_value="#FFFFF0")
    lining = OptionGroup.objects.create(product=dress, name="Doublure")
    Option.objects.create(option_group=lining, label="Standard", price_delta=0, is_default=True)
    silk = Option.objects.create(option_group=lining, label="Soie", price_delta=Decimal("1200"))
    length = OptionGroup.objects.create(product=dress, name="Longueur")
    Option.objects.create(option_group=length, label="Mi-longue", price_delta=0, is_default=True)
    maxi = Option.objects.create(option_group=length, label="Maxi", price_delta=Decimal("800"))
    other = OptionGroup.objects.create(product=abaya, name="Broderie")
    foreign = Option.objects.create(option_group=other, label="Dorée", price_delta=Decimal("999"), is_default=True)
    RecommendedAccessory.objects.create(clothing=dress, accessory=scarf)
    RecommendedAccessory.objects.create(clothing=dress, accessory=belt)

    anna = User.objects.create_user("anna_b", "Anna@X.dz", "Pass123!x", first_name="Anna")
    bea = User.objects.create_user("bea_b", "bea@x.dz", "Pass123!x")

    def guest_request(user=None):
        request = RequestFactory().get("/")
        request.session = SessionStore()
        request.session.save()
        request.user = user or types.SimpleNamespace(is_authenticated=False, pk=None)
        return request

    # ---------------------------------------------------------------- core
    print("core : livraison, TVA, code postal")
    from core.models import CheckoutSettings, CompanyInfo, ShippingZone, VATRate
    from core.utils import (
        get_delivery_estimate, get_delivery_options, get_shipping_cost, get_vat_rate, validate_postal_code,
    )
    CompanyInfo.get_solo()
    cs = CheckoutSettings.get_safe()
    check("réglages : seuil 15 000, standard 800, express +700",
          (cs.free_shipping_threshold, cs.standard_shipping_fee, cs.express_shipping_surcharge)
          == (Decimal("15000"), Decimal("800"), Decimal("700")))
    ship = lambda sub, method, w: get_shipping_cost(subtotal=Decimal(sub), delivery_method=method, wilaya_code=w)
    check("sans zone : standard 800 (spéc. 7.5)", ship("9900", "standard", "16") == Decimal("800.00"))
    check("sans zone : express 1 500 (800 + 700)", ship("9900", "express", "16") == Decimal("1500.00"))
    check("sans zone : retrait en agence = tarif standard", ship("9900", "desk", "16") == Decimal("800.00"))
    check("gratuit au seuil exact, sans supplément express",
          ship("15000", "standard", "16") == 0 and ship("20000", "express", "16") == 0)
    ShippingZone.objects.create(wilaya="19", home_fee=Decimal("600"), desk_fee=Decimal("350"),
                                delivery_days_min=2, delivery_days_max=4)
    ShippingZone.objects.create(wilaya="31", home_fee=Decimal("900"), desk_fee=None,
                                delivery_days_min=3, delivery_days_max=3)
    check("zone : domicile 600, express 1 300", ship("5000", "standard", "19") == 600 and ship("5000", "express", "19") == 1300)
    check("zone : retrait en agence = desk_fee 350 (écart n° 1)", ship("5000", "desk", "19") == 350)
    check("zone sans desk_fee : retrait = home_fee", ship("5000", "desk", "31") == 900)
    options = {o["method"]: o for o in get_delivery_options(subtotal=Decimal("5000"), wilaya_code="19")}
    check("options : trois modes, tarif affiché = tarif facturé",
          set(options) == {"standard", "express", "desk"}
          and all(options[m]["fee"] == ship("5000", m, "19") for m in options))
    check("options : libellés français et délai de la zone",
          options["desk"]["label"] == "Retrait en agence (stop desk)" and options["standard"]["estimate"] == "2-4 jours")
    check("délai : jours identiques -> « 3 jours »", get_delivery_estimate("31") == "3 jours")
    check("délai : sans zone -> « Estimée à la confirmation »", get_delivery_estimate("16") == "Estimée à la confirmation")
    check("TVA : taux par défaut 19 %", get_vat_rate("16") == Decimal("19.00"))
    VATRate.objects.create(wilaya="31", rate_percent=Decimal("9"))
    check("TVA : ligne active de la wilaya prioritaire", get_vat_rate("31") == Decimal("9") and get_vat_rate("19") == Decimal("19.00"))

    def bad_postal(code, wilaya):
        try:
            validate_postal_code(code, wilaya)
        except ValidationError:
            return True
        return False
    check("code postal : 5 chiffres, préfixe = wilaya", validate_postal_code(" 19000 ", "19") == "19000")
    check("code postal : 4 chiffres, lettres, préfixe faux refusés",
          bad_postal("1900", "19") and bad_postal("19A00", "19") and bad_postal("16000", "19"))

    # ------------------------------------------------------------ accounts
    print("accounts : mot de passe, connexion par e-mail")
    from accounts.utils import (
        authenticate_by_email, find_user_by_email, generate_unique_username, password_criteria,
        split_full_name, validate_password_strength,
    )
    try:
        validate_password_strength("abc")
        listed = []
    except ValidationError as exc:
        listed = exc.messages
    check("mot de passe faible : les 4 critères non satisfaits listés ensemble", len(listed) == 4)
    try:
        validate_password_strength("abcdefgh1")
        listed = []
    except ValidationError as exc:
        listed = exc.messages
    check("mot de passe : seuls les critères manquants (majuscule, spécial)", len(listed) == 2)
    validate_password_strength("Abcdef1!")
    check("mot de passe valide accepté ; critères dans l'ordre fixe", [ok for _, ok in password_criteria("Abcdef1!")] == [True] * 4)
    check("P6 : le compte se retrouve par e-mail, casse ignorée, username différent",
          find_user_by_email("anna@x.DZ") == anna and anna.username != anna.email)
    check("P6 : connexion par e-mail réussie", authenticate_by_email(None, "ANNA@x.dz", "Pass123!x") == anna)
    check("connexion : mauvais mot de passe et e-mail inconnu -> même None",
          authenticate_by_email(None, "anna@x.dz", "faux") is None and authenticate_by_email(None, "zz@x.dz", "x") is None)
    check("nom complet scindé", split_full_name("Amina Bensalem Haddad") == ("Amina", "Bensalem Haddad") and split_full_name("Amina") == ("Amina", ""))
    User.objects.create_user("lina", "lina@x.dz", "Pass123!x")
    check("username généré : unique, dérivé de l'e-mail", generate_unique_username("lina@y.dz") == "lina2"
          and generate_unique_username("neuve@y.dz") == "neuve")

    # ---------------------------------------------------------------- cart
    print("cart : options, identité de ligne, promo")
    from cart.models import PromoCode
    from cart.utils import (
        add_item_to_cart, apply_promo_to_session, build_selected_options, clear_promo_from_session,
        get_applied_promo_code, get_cart,
    )
    defaults = build_selected_options(dress)
    check("options : défaut de chaque groupe, un seul choix par groupe",
          [(o["option_group"], o["option"]) for o in defaults] == [("Doublure", "Standard"), ("Longueur", "Mi-longue")])
    picked = build_selected_options(dress, [silk.pk, maxi.pk, foreign.pk])
    check("options : choix appliqués, option d'un autre produit ignorée",
          {(o["option_group"], o["option"]) for o in picked} == {("Doublure", "Soie"), ("Longueur", "Maxi")}
          and all(isinstance(o["price_delta"], str) for o in picked))
    request = guest_request()
    cart = get_cart(request)
    check("panier invitée : lié à la session, réutilisé", get_cart(request).pk == cart.pk and cart.session_key)
    check("panier connectée : lié au compte", get_cart(guest_request(anna)).user_id == anna.pk)
    l1 = add_item_to_cart(cart, dress, 1, "Noir", "M", picked)
    l2 = add_item_to_cart(cart, dress, 2, "Noir", "M", list(reversed(picked)))
    check("BR-CART-01 : même identité (options dans un autre ordre) -> quantité cumulée",
          l1.pk == l2.pk and cart.items.count() == 1 and cart.items.get().quantity == 3)
    add_item_to_cart(cart, dress, 1, "Rouge", "M", picked)
    add_item_to_cart(cart, dress, 1, "Noir", "M", defaults)
    check("BR-CART-01 : couleur ou options différentes -> lignes séparées", cart.items.count() == 3)
    check("BR-CART-04 : prix unitaire = base + deltas (6900 + 1200 + 800)", l1.unit_price == Decimal("8900"))
    try:
        add_item_to_cart(cart, dress, 0, "Noir", "L", [])
        zero = False
    except ValidationError:
        zero = True
    check("BR-CART-05 : quantité 0 refusée", zero)

    now = timezone.now()
    promo = PromoCode.objects.create(code="NAY10", discount_percent=Decimal("10"),
                                     valid_from=now - timedelta(days=1), valid_until=now + timedelta(days=1))
    apply_promo_to_session(request, promo)
    check("promo en session retrouvée", get_applied_promo_code(request) == promo)
    promo.is_active = False
    promo.save()
    check("promo désactivée : abandonnée en silence", get_applied_promo_code(request) is None
          and "cart_promo_code" not in request.session)
    promo.is_active = True
    promo.valid_until = now - timedelta(hours=1)
    promo.save()
    apply_promo_to_session(request, promo)
    check("promo expirée : abandonnée en silence", get_applied_promo_code(request) is None)
    promo.valid_until = now + timedelta(days=1)
    promo.save()

    # -------------------------------------------------------------- orders
    print("orders : prix, validation, création, accès invitée")
    from orders.models import DeliveryMethod
    from orders.utils import (
        CheckoutValidationError, build_order_pricing, can_access_order, create_order_from_cart,
        get_cart_summary, grant_guest_order_access, validate_cart_for_checkout,
    )
    ten = PromoCode.objects.get(code="NAY10")
    price = lambda sub, promo_=None, method="standard", w="16": build_order_pricing(
        subtotal=Decimal(sub), promo_code=promo_, delivery_method=method, destination_wilaya=w)
    p = price("9900", ten)
    check("section 17 : 9 900 − 10 % + 800 + TVA 1 692,90 = 11 402,90",
          (p["discount_amount"], p["shipping_cost"], p["vat_amount"], p["total"])
          == (Decimal("990.00"), Decimal("800.00"), Decimal("1692.90"), Decimal("11402.90")))
    check("section 17 : express -> 12 102,90", price("9900", ten, "express")["total"] == Decimal("12102.90"))
    p = price("20000")
    check("section 17 : 20 000 -> livraison 0, TVA 3 800, total 23 800", (p["shipping_cost"], p["vat_amount"], p["total"])
          == (Decimal("0.00"), Decimal("3800.00"), Decimal("23800.00")))
    check("promo sous son minimum -> remise 0",
          price("100", PromoCode.objects.create(code="GROS", discount_percent=Decimal("5"), min_order_value=Decimal("5000"),
                                               valid_from=now - timedelta(days=1), valid_until=now + timedelta(days=1)))["discount_amount"] == 0)
    check("TVA : wilaya à taux réduit", price("1000", w="31")["vat_amount"] == Decimal("90.00"))

    summary = get_cart_summary(cart, promo_code=ten)
    check("panier sans wilaya : livraison inconnue (None), TVA et total calculés sans elle",
          summary["shipping_cost"] is None and summary["shipping_known"] is False
          and summary["total"] == summary["subtotal"] - summary["discount_amount"] + summary["vat_amount"])
    small = Cart.objects.create(session_key="petit-panier")
    add_item_to_cart(small, scarf, 1)
    known = get_cart_summary(small, promo_code=ten, wilaya_code="19", delivery_method="desk")
    check("panier avec wilaya : même formule que la commande",
          known["shipping_known"] and known["shipping_cost"] == Decimal("350.00")
          and known["total"] == known["subtotal"] - known["discount_amount"] + known["shipping_cost"] + known["vat_amount"])

    scart = Cart.objects.create(user=bea)
    low = add_item_to_cart(scart, abaya, 5)          # stock 3
    add_item_to_cart(scart, scarf, 1)
    issues = validate_cart_for_checkout(scart)
    check("BR-CHK-01 : stock insuffisant signalé en français",
          [i.issue_type for i in issues] == ["out_of_stock"] and "Il n'en reste que 3" in issues[0].message)
    low.quantity = 2
    low.save()
    check("panier valide : aucun problème", validate_cart_for_checkout(scart) == [])
    check("BR-CHK-01 : prix changé détecté via la carte des prix attendus",
          [i.issue_type for i in validate_cart_for_checkout(scart, {low.pk: Decimal("11000")})] == ["price_changed"])
    scarf.is_active = False
    scarf.save()
    check("BR-CHK-01 : produit désactivé signalé", [i.issue_type for i in validate_cart_for_checkout(scart)] == ["inactive"])
    before_orders = Order.objects.count()
    try:
        create_order_from_cart(scart, user=bea, contact_first_name="B", contact_last_name="B", contact_email="bea@x.dz",
                               contact_phone="0550", delivery_street="1 rue", delivery_city="Sétif",
                               delivery_postal_code="19000", delivery_wilaya="19", payment_method=PaymentMethod.MANUAL)
        refused = False
    except CheckoutValidationError as exc:
        refused = bool(exc.issues)
    check("placement refusé : rien créé, panier intact, stock intact",
          refused and Order.objects.count() == before_orders and scart.items.count() == 2 and stock(abaya) == 3)
    scarf.is_active = True
    scarf.save()

    reset()
    order = create_order_from_cart(
        scart, user=bea, contact_first_name="Bea", contact_last_name="B", contact_email="bea@x.dz",
        contact_phone="0550", delivery_street="1 rue", delivery_city="Sétif", delivery_postal_code="19000",
        delivery_wilaya="19", delivery_method=DeliveryMethod.DESK, payment_method=PaymentMethod.MANUAL,
        promo_code=ten,
    )
    check("commande : référence NAY-AAAA-NNNN", order.reference.startswith(f"NAY-{timezone.localdate().year}-"))
    expected = build_order_pricing(subtotal=Decimal("25500"), promo_code=ten, delivery_method="desk", destination_wilaya="19")
    check("commande : montants = formule unique (retrait en agence gratuit au-delà du seuil)",
          order.total == expected["total"] and order.shipping_cost == 0 and order.subtotal == Decimal("25500.00"))
    item = order.items.get(product=abaya)
    check("instantané : nom, prix, clés color / size / options",
          item.product_name_snapshot == "Abaya brodée" and item.unit_price_snapshot == Decimal("12000.00")
          and set(item.selected_options_snapshot) == {"color", "size", "options"})
    check("stock décrémenté par les signaux, panier vidé",
          stock(abaya) == 1 and scart.items.count() == 0)
    check("six étapes de suivi créées par le signal (une seule fois)", order.shipment_events.count() == 6)
    check("garde-robe : une entrée par unité de vêtement", WardrobeEntry.objects.filter(user=bea, product=abaya).count() == 2)

    # accès invitée (P7)
    guest = guest_request()
    guest_order = make_order(lines=[(dress, 1)])
    check("accès : une invitée sans permission est refusée", not can_access_order(guest, guest_order))
    grant_guest_order_access(guest, guest_order)
    check("accès : l'invitée qui a passé la commande y accède", can_access_order(guest, guest_order))
    check("accès : une autre session reste refusée", not can_access_order(guest_request(), guest_order))
    check("accès : connectée propriétaire oui, autre cliente non",
          can_access_order(guest_request(anna), order) is False and can_access_order(guest_request(bea), order))

    # ------------------------------------------------------------- catalog
    print("catalog : filtres, tris, recherche, collections")
    from catalog.utils import (
        ACCESSORY_SORT_CHOICES, RECENTLY_VIEWED_MAX, add_to_compare, compute_look_total, filter_and_sort_products,
        get_available_colors, get_compare, get_favorites, get_publish_blockers, get_recently_viewed,
        get_related_products, rating_breakdown, record_recently_viewed, search_products, search_suggestions,
    )
    clothing = Product.objects.filter(product_type=C, is_active=True)
    names = lambda products: [p.slug for p in products]
    check("tri par défaut « Nouveautés » : plus récent d'abord",
          names(filter_and_sort_products(clothing))[0] == "epuisee")
    check("tri prix croissant / décroissant",
          names(filter_and_sort_products(clothing, sort="price_asc"))[:2] == ["epuisee", "robe"]
          and names(filter_and_sort_products(clothing, sort="price_desc"))[0] == "manteau")
    check("catégorie + prix maximum (ET entre groupes)",
          set(names(filter_and_sort_products(clothing, category_slugs=[cat_c.slug], max_price=Decimal("10000")))) == {"epuisee", "robe"})
    check("longueur minimale 110+ : lue dans « Longueur (cm) » (« 120 cm » et « 135 »)",
          set(names(filter_and_sort_products(clothing, min_length_cm=110))) == {"robe", "abaya"})
    check("tri « Plus longues » : 135, 120, 95",
          names(filter_and_sort_products(clothing, min_length_cm=90, sort="longest")) == ["abaya", "robe", "manteau"])
    check("disponibilité « En stock » inclut stock limité, exclut précommande et épuisé",
          set(names(filter_and_sort_products(clothing, availability=["in_stock"]))) == {"robe", "abaya"})
    check("disponibilité « Précommande » seule",
          names(filter_and_sort_products(clothing, availability=["pre_order"])) == ["manteau"])
    check("couleur : OU au sein du groupe, ET avec la longueur",
          set(names(filter_and_sort_products(clothing, colors=["Noir", "Ivoire"]))) == {"robe", "abaya", "manteau"}
          and names(filter_and_sort_products(clothing, colors=["Noir", "Ivoire"], min_length_cm=130)) == ["abaya"])
    check("pastilles de couleur : sans doublon, vêtements actifs", [c.name for c in get_available_colors()] == ["Ivoire", "Noir", "Rouge"])
    Review.objects.create(product=dress, user=anna, rating=5)
    Review.objects.create(product=dress, user=bea, rating=3)
    Review.objects.create(product=abaya, user=anna, rating=5)
    check("tri « Mieux notés » : abaya 5,0, robe 4,0, puis sans avis dans l'ordre Nouveautés (tri stable)",
          names(filter_and_sort_products(clothing, sort="top_rated")) == ["abaya", "robe", "epuisee", "manteau"])
    acc = Product.objects.filter(product_type=A, is_active=True)
    check("accessoires : « En stock uniquement » écarte l'épuisé", names(filter_and_sort_products(acc, in_stock_only=True)) == ["foulard"])
    check("accessoires : quatre tris, pas de « Plus longues »",
          [k for k, _ in ACCESSORY_SORT_CHOICES] == ["newest", "price_asc", "price_desc", "top_rated"])

    bd = rating_breakdown(dress)
    check("répartition des notes : 5 → 1, parts de 50 %", list(bd) == [5, 4, 3, 2, 1] and bd[5]["percent"] == 50 and bd[3]["count"] == 1)

    check("recherche : nom, catégorie, description, insensible à la casse",
          {p.slug for p in search_products("SATIN")} == {"robe"}
          and {p.slug for p in search_products("foulards")} == {"foulard", "ceinture"}
          and {p.slug for p in search_products("robe")} >= {"robe", "epuisee"})
    check("recherche : requête vide -> aucun résultat ; pastille de type respectée",
          search_products("  ").count() == 0 and {p.slug for p in search_products("o", A)} <= {"foulard", "ceinture"})
    for i in range(10):
        mk(f"zzz-{i}", f"Zzz {i}", cat_a, A, "100")
    check("suggestions : huit au plus", len(search_suggestions("Zzz")) == 8)
    inactive = mk("zzz-off", "Zzz off", cat_a, A, "100", is_active=False)
    check("recherche : produits inactifs exclus", inactive not in search_products("Zzz off"))

    related = get_related_products(dress)
    check("« Vous aimerez aussi » sans association : autres produits du même type",
          dress not in related and all(p.product_type == C for p in related) and related)
    RelatedProduct.objects.create(product=dress, related_product=abaya)
    check("« Vous aimerez aussi » : les pièces associées d'abord", get_related_products(dress) == [abaya])

    total = compute_look_total(dress, [silk.pk, maxi.pk], [scarf.pk, belt.pk, mk("hors", "Hors liste", cat_a, A, "50").pk])
    check("Composer ma tenue : pièce + options à supplément + accessoires recommandés choisis seulement",
          total["total"] == Decimal("6900") + 1200 + 800 + 1500 + 900 and len(total["lines"]) == 5)
    lcart = get_cart(guest_request(anna))
    add_item_to_cart(lcart, dress, 1, "Noir", "M", build_selected_options(dress, [silk.pk, maxi.pk]))
    add_item_to_cart(lcart, scarf, 1)
    add_item_to_cart(lcart, belt, 1)
    check("section 17 : total du look = sous-total du panier pour la même sélection", lcart.subtotal == total["total"])

    # blockers
    blockers = get_publish_blockers(abaya)
    check("publication : image manquante signalée", "Le produit doit avoir au moins une image." in blockers)
    foreign.is_default = False
    foreign.save()
    check("publication : groupe sans option par défaut signalé",
          any("« Broderie »" in b for b in get_publish_blockers(abaya)))

    # recently viewed
    rv = guest_request()
    for pid in [dress.pk, abaya.pk, dress.pk]:
        record_recently_viewed(rv, pid)
    check("récemment consultés : sans doublon, le plus récent d'abord",
          [p.pk for p in get_recently_viewed(rv)] == [dress.pk, abaya.pk]
          and [p.pk for p in get_recently_viewed(rv, exclude_id=dress.pk)] == [abaya.pk])
    for p in Product.objects.all()[:12]:
        record_recently_viewed(rv, p.pk)
    check("récemment consultés : plafonné à 8", len(rv.session["recently_viewed_product_ids"]) == RECENTLY_VIEWED_MAX == 8)

    # favorites / compare
    g = guest_request()
    fav, cmp_ = get_favorites(g), get_compare(g)
    check("favoris / comparaison invitée : liées à la session, réutilisées",
          fav.session_key == g.session.session_key and get_favorites(g).pk == fav.pk and get_compare(g).pk == cmp_.pk)
    check("favoris / comparaison connectée : liées au compte",
          get_favorites(guest_request(anna)).user_id == anna.pk and get_compare(guest_request(anna)).user_id == anna.pk)
    check("comparaison : accessoire refusé", add_to_compare(cmp_, scarf) == "not_clothing")
    check("comparaison : ajout puis doublon", add_to_compare(cmp_, dress) == "added" and add_to_compare(cmp_, dress) == "already")
    for prod in (abaya, pre, gone):
        add_to_compare(cmp_, prod)
    extra = mk("cinq", "Cinquième", cat_c, C, "100")
    check("comparaison : plafond de quatre", cmp_.items.count() == 4 and add_to_compare(cmp_, extra) == "full")

    # -------------------------------------------------------------- stores
    print("stores : recherche, carte, itinéraire")
    from stores.utils import directions_url, get_store_directory, map_pin_position, search_stores
    s1 = Store.objects.create(name="NAYRA Alger Centre", city="Alger", wilaya="16", address="12 rue Didouche Mourad, 16000 Alger, Alger",
                              phone="021", latitude=Decimal("36.753800"), longitude=Decimal("3.058800"), hours="9h-19h")
    s2 = Store.objects.create(name="NAYRA Sétif", city="Sétif", wilaya="19", address="Cité 8 Mai 45, Sétif",
                              phone="036", latitude=Decimal("36.190000"), longitude=Decimal("5.410000"), hours="9h-19h")
    Store.objects.create(name="NAYRA Fermé", city="Oran", wilaya="31", address="Oran", phone="041", latitude=Decimal("35.7"),
                         longitude=Decimal("-0.63"), hours="-", is_active=False)
    x, y = map_pin_position(s1)
    check("pin : formule Algérie x=(lng+9)/21, y=(38−lat)/19", round(x, 1) == 57.4 and round(y, 1) == 6.6)
    far = Store(longitude=Decimal("40"), latitude=Decimal("-10"))
    check("pin : borné à 5–95", map_pin_position(far) == (95, 95) and map_pin_position(Store(longitude=Decimal("-30"), latitude=Decimal("60"))) == (5, 5))
    check("itinéraire : sur la ligne d'adresse seule, encodée", directions_url(s2) == "https://maps.google.com/?q=Cit%C3%A9%208%20Mai%2045%2C%20S%C3%A9tif")
    check("recherche : nom, ville, adresse", {s.pk for s in search_stores("alger")} == {s1.pk} and {s.pk for s in search_stores("8 mai")} == {s2.pk})
    check("recherche : nom de wilaya et numéro de wilaya", {s.pk for s in search_stores("Sétif")} == {s2.pk} and {s.pk for s in search_stores("19")} == {s2.pk})
    check("magasins inactifs jamais listés", all(s.is_active for s in search_stores("")) and search_stores("Oran").count() == 0)
    directory = get_store_directory("Sétif")
    check("titre de carte : total des magasins actifs, quelle que soit la recherche",
          directory["total_store_count"] == 2 and len(directory["stores"]) == 1 and hasattr(directory["stores"][0], "map_x"))

    # ------------------------------------------------------------ bookings
    print("bookings : conflits, dates, accès, entretien")
    from bookings.models import AlterationTierName
    from bookings.utils import (
        calculate_next_care_due, can_access_booking, can_staff_manage_booking, check_slot_conflict,
        earliest_booking_date, grant_booking_access,
    )
    from core.models import Wilaya as _W2  # noqa: F401
    from bookings.models import TimeSlot
    TimeSlot.objects.get_or_create(code="morning", defaults={"label": "Matin"})
    check("date minimale : demain", earliest_booking_date() == timezone.localdate() + timedelta(days=1))
    day = earliest_booking_date()
    fit = FittingBooking.objects.create(product=dress, store=s1, date=day, time_slot="morning", first_name="A", last_name="B",
                                        email="a@x.dz", phone="05", usual_size="M", terms_acknowledged=True, user=anna)
    check("conflit : créneau DEMANDÉ déjà pris", check_slot_conflict(FittingBooking, s1, day, "morning"))
    check("conflit : on peut s'exclure soi-même, autre magasin libre",
          not check_slot_conflict(FittingBooking, s1, day, "morning", exclude_pk=fit.pk)
          and not check_slot_conflict(FittingBooking, s2, day, "morning"))
    fit.status = BookingStatus.CANCELLED
    fit.save()
    check("conflit : une réservation annulée libère le créneau", not check_slot_conflict(FittingBooking, s1, day, "morning"))
    check("entretien : retouche complète +24 mois, ourlet +12 mois",
          calculate_next_care_due(timezone.localdate().replace(month=1, day=31), AlterationTierName.FULL).year == timezone.localdate().year + 2
          and calculate_next_care_due(timezone.localdate().replace(month=1, day=31), AlterationTierName.HEM).year == timezone.localdate().year + 1)
    owner_req, stranger, anon = guest_request(anna), guest_request(bea), guest_request()
    check("P7 : propriétaire accède, étrangère non (403 côté vue)",
          can_access_booking(owner_req, fit) and not can_access_booking(stranger, fit) and not can_access_booking(anon, fit))
    grant_booking_access(anon, fit)
    check("P7 : la session créatrice accède ; l'identifiant n'ouvre rien d'autre",
          can_access_booking(anon, fit) and not can_access_booking(guest_request(), fit))
    alt = AlterationBooking.objects.create(product=dress, store=s1, alteration_tier=AlterationTier.objects.get_or_create(
        name=AlterationTierName.HEM, defaults={"price": Decimal("500")})[0], date=day, time_slot="morning", user=anna,
        contact_first_name="A", contact_last_name="B", contact_email="a@x.dz", contact_phone="05")
    check("P7 : les clés fitting / alteration sont distinctes", not can_access_booking(anon, alt))
    staff = User.objects.create_user("staff1", "s1@x.dz", "Pass123!x")
    UserProfile.objects.filter(user=staff).update(role="store_staff", store=s1)
    staff2 = User.objects.create_user("staff2", "s2@x.dz", "Pass123!x")
    UserProfile.objects.filter(user=staff2).update(role="store_staff", store=s2)
    commercial = User.objects.create_user("com", "c@x.dz", "Pass123!x")
    commercial.groups.add(Group.objects.get(name=settings.COMMERCIAL_GROUP_NAME))
    staff, staff2, commercial = (User.objects.get(pk=u.pk) for u in (staff, staff2, commercial))
    check("personnel de magasin : seulement son magasin", can_staff_manage_booking(staff, fit) and not can_staff_manage_booking(staff2, fit))
    check("Commercial voit tout ; cliente jamais", can_staff_manage_booking(commercial, fit) and not can_staff_manage_booking(anna, fit))

    # ------------------------------------------------------------ programs
    print("programs : calculette")
    from programs.models import InstallmentPlan
    from programs.utils import calculate_monthly_payment, format_apr, installment_calculator_data, is_zero_rate
    r = calculate_monthly_payment("30000", "6000", 6)
    check("0 % : (30 000 − 6 000) ÷ 6 = 4 000", r["monthly_payment"] == Decimal("4000.00") and r["amount_financed"] == Decimal("24000")
          and r["total_cost"] == Decimal("30000.00"))
    r = calculate_monthly_payment("10000", "99999", 3)
    check("apport > prix : plafonné au prix, rien à financer", r["down_payment"] == Decimal("10000") and r["monthly_payment"] == 0)
    r = calculate_monthly_payment("10000", "0", 3)
    check("arrondi demi supérieur : 10 000 ÷ 3 = 3 333,33", r["monthly_payment"] == Decimal("3333.33"))
    r = calculate_monthly_payment("12000", "0", 12, apr="12")
    check("taux > 0 : mensualité amortie (12 000 à 12 % sur 12 mois ≈ 1 066,19)", r["monthly_payment"] == Decimal("1066.19")
          and r["total_cost"] > Decimal("12000"))
    plan0 = InstallmentPlan.objects.create(term_months=3, apr=Decimal("0"), zero_down_option=True)
    plan1 = InstallmentPlan.objects.create(term_months=6, apr=Decimal("4.50"))
    check("« 0 % » vient du vrai taux du plan", is_zero_rate(plan0) and not is_zero_rate(plan1))
    check("taux affiché à la française", format_apr(plan0) == "0 %" and format_apr(plan1) == "4,5 %")
    data = installment_calculator_data([plan0, plan1])
    check("données de la page : chaînes JSON-compatibles", data[1] == {"id": plan1.pk, "term_months": 6, "apr": "4.50", "zero_down": False})
    try:
        calculate_monthly_payment("1000", "0", 0)
        zero_term = False
    except ValueError:
        zero_term = True
    check("durée nulle refusée", zero_term)

    # ------------------------------------------------------------- content
    print("content : champs de fusion")
    from content.utils import merge_company_fields, merge_store_count, safe_format
    check("accolade égarée : texte brut, pas d'erreur", safe_format("Prix {x", x=1) == "Prix {x" and safe_format("{inconnu}", x=1) == "{inconnu}")
    check("{store_count} = magasins actifs", merge_store_count("Dans nos {store_count} magasins") == "Dans nos 2 magasins"
          and merge_store_count("{store_count}", 7) == "7")
    company = CompanyInfo.get_solo()
    company.legal_name, company.trade_name, company.vat_number = "NAYRA SARL", "", "0001"
    check("identité de l'entreprise fusionnée ; nom commercial -> raison sociale",
          merge_company_fields("{trade_name} / {vat_number}", company) == "NAYRA SARL / 0001")
    company.legal_name, company.trade_name, company.street = 'Dupont & Fils <script>alert(1)</script>', "", 'Rue "A" \'B\''
    merged = merge_company_fields("<p>{legal_name}</p><p>{trade_name}</p><p>{street}</p>", company)
    check("fusion légale : valeurs échappées (pas de balise injectée)", "<script>" not in merged and "&lt;script&gt;" in merged)
    check("fusion légale : & guillemets et apostrophes échappés ; HTML du corps intact",
          "Dupont &amp; Fils" in merged and "&quot;A&quot;" in merged and "&#x27;B&#x27;" in merged
          and merged.startswith("<p>") and merged.count("<p>") == 3)
    check("fusion légale : nom commercial vide -> raison sociale échappée", merged.count("&lt;script&gt;") == 2)

    # --- mot de passe oublié : limite par e-mail et par IP (tranche 23)
    from django.core.cache import cache

    from accounts.utils import can_receive_password_reset, password_reset_throttled

    limit = settings.PASSWORD_RESET_LIMIT
    cache.clear()
    by_mail = [password_reset_throttled("limite@x.dz", f"10.0.0.{i}") for i in range(limit + 1)]
    check(f"limite par e-mail : {limit} demandes passent, la suivante est refusée (IP toutes différentes)", by_mail == [False] * limit + [True])
    check("limite par e-mail : casse et espaces ne contournent pas le compteur",
          password_reset_throttled("  LIMITE@X.DZ ", "10.9.9.9") is True)
    check("limite par e-mail : une autre adresse, une autre IP n'est pas touchée", password_reset_throttled("autre@x.dz", "10.8.8.8") is False)
    cache.clear()
    by_ip = [password_reset_throttled(f"u{i}@x.dz", "10.1.1.1") for i in range(limit + 1)]
    check(f"limite par IP : {limit} adresses différentes passent, la suivante est refusée", by_ip == [False] * limit + [True])
    cache.clear()
    check("limite : un compteur expiré repart de zéro (aucune erreur sur la clé disparue)",
          [password_reset_throttled("exp@x.dz", "10.2.2.2") for _ in range(2)] == [False, False])
    cache.clear()
    ok_user = User.objects.create_user("pr_ok", "pr_ok@x.dz", "Abcdef1!")
    off_user = User.objects.create_user("pr_off", "pr_off@x.dz", "Abcdef1!", is_active=False)
    none_user = User.objects.create_user("pr_none", "pr_none@x.dz")
    check("compte éligible : actif avec mot de passe utilisable ; inactif, sans mot de passe ou absent : non",
          can_receive_password_reset(ok_user) and not can_receive_password_reset(off_user)
          and not none_user.has_usable_password() and not can_receive_password_reset(none_user) and not can_receive_password_reset(None))

    print(f"\n{len(PASSED)} vérifications réussies.")


if __name__ == "__main__":
    try:
        run()
    finally:
        connection.creation.destroy_test_db(":memory:", verbosity=0)
