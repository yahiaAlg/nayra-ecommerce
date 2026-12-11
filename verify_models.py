"""
Vérification de l'étape « modèles » : exerce les règles métier portées par les
modèles eux-mêmes (pas les vues ; les signaux sont vérifiés par verify_signals.py). À lancer sur une base migrée :

    python manage.py migrate && python verify_models.py

Tout s'exécute dans une transaction annulée à la fin : aucune donnée persistante.
"""
import os
from datetime import timedelta
from decimal import Decimal

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import Address, UserProfile, UserRole, WardrobeEntry
from bookings.models import AlterationBooking, AlterationTier, BookingStatus, FittingBooking
from cart.models import Cart, CartItem, PromoCode
from catalog.models import (
    AvailabilityStatus, Category, Compare, CompareItem, Option, OptionGroup, Product, ProductType,
    RecommendedAccessory, Review,
)
from core.constants import time_slot_choices, wilaya_choices
from core.models import CheckoutSettings, CompanyInfo, ShippingZone, Wilaya
from orders.models import (
    Order, OrderItem, OrderStatus, PaymentMethod, PaymentState, ShipmentEvent, ShipmentStage,
    latest_reached_event,
)
from stores.models import Store

User = get_user_model()
PASSED = []


def check(label, condition):
    assert condition, f"ÉCHEC : {label}"
    PASSED.append(label)
    print(f"  ok  {label}")


def expect_invalid(label, fn):
    try:
        fn()
    except ValidationError:
        check(label, True)
    else:
        check(label, False)


class Rollback(Exception):
    pass


def run():
    # ---- Fixtures --------------------------------------------------------
    cat_c = Category.objects.create(name="Robes", product_type=ProductType.CLOTHING)
    cat_a = Category.objects.create(name="Foulards", product_type=ProductType.ACCESSORY)
    dress = Product.objects.create(
        slug="robe-test", name="Robe test", product_type=ProductType.CLOTHING, category=cat_c,
        price=Decimal("6900.00"), stock_quantity=20,
    )
    scarf = Product.objects.create(
        slug="foulard-test", name="Foulard test", product_type=ProductType.ACCESSORY, category=cat_a,
        price=Decimal("1500.00"), stock_quantity=3, low_stock_threshold=5,
    )

    print("Catalogue")
    check("slug de catégorie généré", cat_c.slug == "robes")
    check("type : is_clothing / is_accessory", dress.is_clothing and scarf.is_accessory)
    check("disponibilité : en stock", dress.availability_status == AvailabilityStatus.IN_STOCK)
    check("disponibilité : stock limité (≤ seuil)", scarf.availability_status == AvailabilityStatus.LOW_STOCK)
    check("classe CSS : stock limité se replie sur in-stock", scarf.availability_css_class == "in-stock")
    scarf.stock_quantity = 0
    check("disponibilité : épuisé + classe out-stock", scarf.availability_status == AvailabilityStatus.OUT_OF_STOCK and scarf.availability_css_class == "out-stock")
    scarf.stock_quantity, scarf.is_pre_order = 40, True
    check("disponibilité : précommande", scarf.availability_status == AvailabilityStatus.PRE_ORDER and scarf.availability_css_class == "pre-order")
    scarf.is_pre_order, scarf.stock_quantity = False, 40
    scarf.save()
    try:
        Product(slug="x", name="x", product_type=ProductType.CLOTHING, category=cat_c, price=1, stock_quantity=-1).full_clean()
    except ValidationError:
        check("BR-CAT-07 : stock négatif refusé", True)
    else:
        check("BR-CAT-07 : stock négatif refusé", False)
    scarf.video_trailer_url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    expect_invalid("film refusé sur un accessoire", scarf.clean)
    scarf.video_trailer_url = ""
    dress.video_trailer_url = "https://youtu.be/dQw4w9WgXcQ"
    dress.clean()
    check("film YouTube accepté sur un vêtement", dress.video_source and dress.video_source["kind"] == "youtube")
    dress.video_trailer_url = "https://example.com/une-page"
    expect_invalid("lien vidéo non intégrable refusé", dress.clean)
    dress.video_trailer_url = ""

    group = OptionGroup.objects.create(product=dress, name="Doublure")
    check("BR-CAT-04 : groupe sans option par défaut détecté", not group.has_default_option())
    Option.objects.create(option_group=group, label="Sans doublure", price_delta=0, is_default=True)
    lining = Option.objects.create(option_group=group, label="Avec doublure", price_delta=Decimal("1200.00"))
    check("BR-CAT-04 : option par défaut détectée", group.has_default_option())
    check("libellé d'option avec supplément", "+1\u202f200 DA" in str(lining))
    expect_invalid("BR-CAT-05 : groupe interdit sur un accessoire", OptionGroup(product=scarf, name="x").clean)
    RecommendedAccessory(clothing=dress, accessory=scarf).clean()
    expect_invalid("accessoire recommandé : le vêtement doit être un vêtement", RecommendedAccessory(clothing=scarf, accessory=scarf).clean)

    print("Avis et note")
    u1 = User.objects.create_user("a@x.dz", "a@x.dz", "Pass123!x")
    u2 = User.objects.create_user("b@x.dz", "b@x.dz", "Pass123!x")
    Review.objects.create(product=dress, user=u1, author_name="A", rating=5)
    Review.objects.create(product=dress, user=u2, author_name="B", rating=4)
    Review.objects.create(product=dress, author_name="C", rating=1, is_approved=False)
    dress.refresh_rating_cache()
    check("note = moyenne des avis approuvés seulement", dress.rating_cached == Decimal("4.50") and dress.review_count_cached == 2)
    expect_invalid("note hors 1–5 refusée", Review(product=dress, author_name="D", rating=6).clean)

    print("Panier")
    cart = Cart.objects.create(session_key="s1")
    opts = [{"option_group": "Doublure", "option": "Avec doublure", "price_delta": "1200.00"}]
    l1 = CartItem.objects.create(cart=cart, product=dress, quantity=1, selected_color="Noir", selected_size="M", selected_options=opts)
    check("BR-CART-04 : prix unitaire = base + deltas (Decimal exact)", l1.unit_price == Decimal("8100.00"))
    l2 = CartItem.objects.create(cart=cart, product=dress, quantity=2, selected_color="Noir", selected_size="L", selected_options=opts)
    check("BR-CART-01 : taille différente = identité différente", l1.options_key != l2.options_key)
    twin = CartItem(cart=cart, product=dress, quantity=1, selected_color="Noir", selected_size="M", selected_options=list(reversed(opts)))
    check("clé d'options indépendante de l'ordre", twin.compute_options_key() == l1.options_key)
    try:
        with transaction.atomic():
            CartItem.objects.create(cart=cart, product=dress, quantity=1, selected_color="Noir", selected_size="M", selected_options=opts)
    except IntegrityError:
        check("BR-CART-01 : doublon d'identité refusé par la base", True)
    else:
        check("BR-CART-01 : doublon d'identité refusé par la base", False)
    check("sous-total du panier", cart.subtotal == Decimal("8100.00") + Decimal("16200.00") and cart.item_count == 3)
    expect_invalid("BR-CART-05 : quantité 0 refusée", CartItem(cart=cart, product=scarf, quantity=0).clean)
    expect_invalid("panier sans propriétaire refusé", Cart().clean)

    print("Code promo")
    now = timezone.now()
    promo = PromoCode.objects.create(code="bienvenue10", discount_percent=10, valid_from=now - timedelta(days=1), valid_until=now + timedelta(days=1), min_order_value=5000)
    check("code mis en majuscules", promo.code == "BIENVENUE10")
    check("BR-CHK-05 : valide au-dessus du minimum", promo.is_valid_for(Decimal("9900")))
    check("BR-CHK-05 : refusé sous le minimum", not promo.is_valid_for(Decimal("4000")))
    check("BR-CHK-05 : refusé hors fenêtre", not promo.is_valid_for(Decimal("9900"), at=now + timedelta(days=3)))
    promo.discount_percent = 0
    expect_invalid("BR-CHK-05 : pourcentage 0 refusé", promo.clean)

    print("Singletons et configuration")
    cs1, cs2 = CheckoutSettings.get_solo(), CheckoutSettings.get_solo()
    check("CheckoutSettings : une seule ligne (pk=1)", cs1.pk == cs2.pk == 1 and CheckoutSettings.objects.count() == 1)
    check("seuil de livraison gratuite par défaut = 15 000 DA", cs1.free_shipping_threshold == Decimal("15000.00"))
    check("paiement par carte désactivé par défaut", cs1.card_payments_enabled is False)
    cs1.delete()
    check("singleton non supprimable", CheckoutSettings.objects.count() == 1)
    ci = CompanyInfo.get_solo()
    check("CompanyInfo : marque NAYRA, TVA 19 %", ci.trade_name == "NAYRA" and ci.default_vat_rate == Decimal("19.00"))
    check("compte de ventes absent => BaridiMob indisponible", ci.has_sales_account is False)
    ci.sales_rip = "00799999000000000000"
    check("compte de ventes présent", ci.has_sales_account is True)
    zone = ShippingZone.objects.create(wilaya="16", home_fee=600, desk_fee=400, delivery_days_min=1, delivery_days_max=3)
    check("estimation de livraison", zone.delivery_estimate == "1-3 jours")
    check("listes de choix : repli sur 58 wilayas + 2 créneaux", len(wilaya_choices()) == 58 and len(time_slot_choices()) == 2)
    Wilaya.objects.create(code="16", name="Alger")
    from core.constants import clear_choice_cache
    clear_choice_cache()
    check("liste de wilayas pilotée par la table (1 active)", len(wilaya_choices()) == 1)
    Wilaya.objects.all().delete()
    clear_choice_cache()

    print("Comptes, garde-robe, magasins")
    store = Store.objects.create(name="NAYRA Sétif", city="Sétif", wilaya="19", address="Rue 1, Sétif", phone="036000000", latitude=36.19, longitude=5.41, hours="Dim–Jeu 9h–18h")
    check("slug de magasin généré", store.slug == "nayra-setif")
    profile = u1.profile  # créé par accounts.signals ; on ne fait que changer son rôle
    profile.role = UserRole.STORE_STAFF
    expect_invalid("BR-ACC-04 : personnel sans magasin refusé", profile.clean)
    profile.store = store
    profile.clean()
    profile.role = UserRole.CUSTOMER
    expect_invalid("BR-ACC-04 : cliente avec magasin refusée", profile.clean)
    check("préférences par défaut (notif. on, promo off, fr)", u2 and UserProfile(user=u2).marketing_opt_in and UserProfile(user=u2).order_notifications_opt_in and not UserProfile(user=u2).promo_opt_in and UserProfile(user=u2).preferred_language == "fr")
    a1 = Address.objects.create(user=u2, street="r1", city="c", postal_code="19000", wilaya="19", is_default=True)
    a2 = Address.objects.create(user=u2, street="r2", city="c", postal_code="19000", wilaya="19", is_default=True)
    a1.refresh_from_db()
    check("BR-ACC-05 : une seule adresse par défaut", a2.is_default and not a1.is_default)
    expect_invalid("garde-robe : accessoire refusé", WardrobeEntry(user=u2, product=scarf, piece_code="NAYX").clean)
    WardrobeEntry(user=u2, product=dress, piece_code="NAYABCDEFGHJKLMNP").clean()
    check("garde-robe : code pièce unique et ≤ 17 caractères", WardrobeEntry._meta.get_field("piece_code").unique and WardrobeEntry._meta.get_field("piece_code").max_length == 17)

    print("Commandes")
    o = Order.objects.create(
        contact_first_name="A", contact_last_name="B", contact_email="a@x.dz", contact_phone="0550", guest_email="a@x.dz",
        delivery_street="r", delivery_city="c", delivery_postal_code="16000", delivery_wilaya="16",
        payment_method=PaymentMethod.BARIDIMOB, subtotal=Decimal("8910.00"), shipping_cost=Decimal("800.00"),
        vat_amount=Decimal("1692.90"), discount_amount=Decimal("0"), total=0,
    )
    check("BR-ORD-06 : référence NAY-AAAA-0001", o.reference == f"NAY-{timezone.localdate().year}-0001")
    o2 = Order.objects.create(
        contact_first_name="A", contact_last_name="B", contact_email="a@x.dz", contact_phone="0550", guest_email="a@x.dz",
        delivery_street="r", delivery_city="c", delivery_postal_code="16000", delivery_wilaya="16",
        payment_method=PaymentMethod.CIB, subtotal=1, total=1,
    )
    check("référence séquentielle", o2.reference.endswith("-0002"))
    check("BR-CHK-06 : total = sous-total − remise + livraison + TVA", o.recompute_total() == Decimal("11402.90"))
    expect_invalid("BR-ORD-04 : commande invitée sans e-mail refusée", Order(contact_first_name="x", delivery_wilaya="16", payment_method="manual", subtotal=1, total=1).clean)
    o.payment_state = PaymentState.AWAITING_PROOF
    check("BR-PAY-05 : téléversement ouvert en justificatif attendu", o.can_upload_payment_proof)
    for state, expected in [(PaymentState.UNDER_REVIEW, False), (PaymentState.CONFIRMED, False), (PaymentState.REJECTED, True)]:
        o.payment_state = state
        check(f"BR-PAY-05 : téléversement {'ouvert' if expected else 'fermé'} en « {state} »", o.can_upload_payment_proof is expected)
    o.payment_state, o.status = PaymentState.AWAITING_PROOF, OrderStatus.CANCELLED
    check("BR-PAY-05 : fermé sur commande annulée", not o.can_upload_payment_proof)
    # Carte
    o2.payment_state, o2.chargily_checkout_url = PaymentState.PENDING, ""
    check("BR-PAY-07 : carte PENDING sans URL => nouvel essai", o2.can_retry_card_payment and not o2.can_resume_card_checkout)
    o2.chargily_checkout_url = "https://pay.example/c/1"
    check("BR-PAY-07 : carte PENDING avec URL => reprise, pas de nouvel essai", o2.can_resume_card_checkout and not o2.can_retry_card_payment)
    for st in (PaymentState.FAILED, PaymentState.CANCELED, PaymentState.EXPIRED):
        o2.payment_state = st
        check(f"BR-PAY-07 : carte {st} => nouvel essai", o2.can_retry_card_payment)
    o2.payment_state = PaymentState.CONFIRMED
    check("BR-PAY-07 : carte confirmée => pas d'essai", not o2.can_retry_card_payment)
    check("seule CIB passe par la passerelle", o2.uses_card_gateway and not o.uses_card_gateway)

    item = OrderItem.objects.create(order=o, product=dress, product_name_snapshot="Robe test", unit_price_snapshot=Decimal("6900"), quantity=2, selected_options_snapshot={"color": "Noir", "size": "M", "options": []})
    check("ligne de commande : total de ligne", item.line_total == Decimal("13800"))
    dress_id = dress.pk
    dress.delete()  # SET_NULL côté commande, mais la garde-robe PROTÈGE ; ici aucune entrée enregistrée
    item.refresh_from_db()
    check("BR-ORD-01 : l'instantané survit à la suppression du produit", item.product_id is None and item.product_name_snapshot == "Robe test" and dress_id)

    print("Chronologie d'expédition")
    now = timezone.now()
    evs = list(o.shipment_events.all())  # les six étapes sont créées par orders.signals
    check("six étapes, la première est « Commande passée »", len(evs) == 6 and evs[0].stage == ShipmentStage.ORDER_PLACED and ShipmentStage.PREPARATION in dict(ShipmentStage.choices))
    try:
        with transaction.atomic():
            ShipmentEvent.objects.create(order=o, stage=ShipmentStage.SHIPPED)
    except IntegrityError:
        check("une seule ligne par étape et par commande", True)
    else:
        check("une seule ligne par étape et par commande", False)
    evs[0].is_complete, evs[0].occurred_at = True, now - timedelta(days=3)
    check("rien d'autre atteint : « Commande passée » compte", latest_reached_event(evs) is evs[0])
    evs[1].occurred_at = now - timedelta(days=2)
    evs[2].occurred_at = now + timedelta(days=1)
    check("une date future est un calendrier, pas un événement", evs[1].is_reached and not evs[2].is_reached)
    check("dernière étape atteinte = préparation", latest_reached_event(evs) is evs[1])
    evs[3].is_complete, evs[3].occurred_at = True, now - timedelta(hours=1)
    check("dernière étape atteinte = expédiée", latest_reached_event(evs) is evs[3])

    print("Retours (BR-RET-*)")
    from accounts.models import WardrobeEntry as _WE
    from orders.models import (
        RETURN_STATUS_BADGE_CLASSES, RETURN_TRANSITIONS, SELLER_SIDE_REASONS, ItemCondition, RefundMethod, RefundRecord,
        ReturnItem, ReturnReason, ReturnRequest, ReturnStatus,
    )
    from orders.returns import build_return_pricing, create_return_request, return_ineligibility, returnable_lines

    robe_r = Product.objects.create(slug="robe-ret", name="Robe retour", product_type=ProductType.CLOTHING, category=cat_c, price=Decimal("6900"), stock_quantity=10)
    foulard_r = Product.objects.create(slug="foulard-ret", name="Foulard retour", product_type=ProductType.ACCESSORY, category=cat_a, price=Decimal("1500"), stock_quantity=10)
    sous_vet = Product.objects.create(slug="sv-ret", name="Pièce non retournable", product_type=ProductType.ACCESSORY, category=cat_a, price=Decimal("500"), stock_quantity=10, is_returnable=False)
    check("Product.is_returnable vaut vrai par défaut", robe_r.is_returnable and not sous_vet.is_returnable)
    check("CheckoutSettings : délai de retour par défaut = 14 jours", CheckoutSettings.get_solo().return_window_days == 14)
    expect_invalid("CheckoutSettings : délai de retour de 0 refusé", lambda: CheckoutSettings(return_window_days=0).full_clean(exclude=["free_shipping_threshold", "standard_shipping_fee", "express_shipping_surcharge"]))
    expect_invalid("CheckoutSettings : délai de retour de 400 jours refusé", lambda: CheckoutSettings(return_window_days=400).full_clean(exclude=["free_shipping_threshold", "standard_shipping_fee", "express_shipping_surcharge"]))

    # Commande de l'exemple de la spécification 7.5 : 6 900 + 2 x 1 500 = 9 900, code -10 % (990), livraison 800, TVA 1 692,90.
    ro = Order.objects.create(
        contact_first_name="Rym", contact_last_name="B", contact_email="rym@x.dz", contact_phone="0550", user=u1,
        delivery_street="r", delivery_city="c", delivery_postal_code="16000", delivery_wilaya="16", payment_method=PaymentMethod.MANUAL,
        subtotal=Decimal("9900"), discount_amount=Decimal("990"), shipping_cost=Decimal("800"), vat_amount=Decimal("1692.90"), total=Decimal("11402.90"),
    )
    i_robe = OrderItem.objects.create(order=ro, product=robe_r, product_name_snapshot="Robe retour", unit_price_snapshot=Decimal("6900"), quantity=1, selected_options_snapshot={"color": "Noir", "size": "M", "options": []})
    i_fou = OrderItem.objects.create(order=ro, product=foulard_r, product_name_snapshot="Foulard retour", unit_price_snapshot=Decimal("1500"), quantity=2, selected_options_snapshot={"color": "Rose", "size": "", "options": []})
    i_sv = OrderItem.objects.create(order=ro, product=sous_vet, product_name_snapshot="Pièce non retournable", unit_price_snapshot=Decimal("500"), quantity=1, selected_options_snapshot={})
    i_cust = OrderItem.objects.create(order=ro, product=robe_r, product_name_snapshot="Robe sur mesure", unit_price_snapshot=Decimal("8100"), quantity=1,
                                      selected_options_snapshot={"color": "Noir", "size": "M", "options": [{"option_group": "Longueur", "option": "Raccourcie", "price_delta": "1200.00"}]})
    check("ligne personnalisée détectée (option payante, delta en texte)", i_cust.is_customised and not i_robe.is_customised)
    check("BR-RET-03 : ligne personnalisée non retournable", not i_cust.is_returnable_line and i_cust.returnable_quantity == 0)
    check("BR-RET-03 : produit marqué non retournable exclu", not i_sv.is_returnable_line)
    check("ligne sans options dans l'instantané : retournable", i_robe.is_returnable_line and i_fou.returnable_quantity == 2)
    i_orphan = OrderItem.objects.create(order=ro, product=None, product_name_snapshot="Pièce retirée", unit_price_snapshot=Decimal("100"), quantity=1, selected_options_snapshot={})
    check("ligne dont le produit a disparu : reste retournable (instantané)", i_orphan.is_returnable_line)
    i_orphan.delete()

    # BR-RET-01 : livrée + délai
    check("BR-RET-01 : commande en traitement non éligible", return_ineligibility(ro) == "Un retour se demande une fois la commande livrée." and ro.return_deadline is None)
    ro.status = OrderStatus.DELIVERED
    ro.save(update_fields=["status"])
    delivered_event = ro.shipment_events.get(stage=ShipmentStage.DELIVERED)
    delivered_event.is_complete, delivered_event.occurred_at = True, timezone.now()
    delivered_event.save()
    ro = Order.objects.get(pk=ro.pk)
    check("BR-RET-01 : livrée aujourd'hui, dans le délai", ro.is_return_window_open and return_ineligibility(ro) is None)
    check("BR-RET-01 : date limite = livraison + 14 jours", ro.return_deadline == timezone.localdate() + timedelta(days=14))
    delivered_event.occurred_at = timezone.now() - timedelta(days=15)
    delivered_event.save()
    ro = Order.objects.get(pk=ro.pk)
    check("BR-RET-01 : livrée il y a 15 jours, hors délai", not ro.is_return_window_open and "écoulé" in return_ineligibility(ro))
    cs = CheckoutSettings.get_solo()
    cs.return_window_days = 30
    cs.save()
    check("BR-RET-01 : délai éditable (30 jours) rouvre la fenêtre", Order.objects.get(pk=ro.pk).is_return_window_open)
    cs.return_window_days = 14
    cs.save()
    delivered_event.occurred_at = timezone.now() - timedelta(days=14)
    delivered_event.save()
    check("BR-RET-01 : le 14e jour est encore dans le délai", Order.objects.get(pk=ro.pk).is_return_window_open)
    delivered_event.occurred_at = timezone.now()
    delivered_event.save()
    ro = Order.objects.get(pk=ro.pk)
    check("lignes retournables : robe 1, foulard 2 (ni sur mesure ni non retournable)", {i.pk: q for i, q in returnable_lines(ro)} == {i_robe.pk: 1, i_fou.pk: 2})
    ro.status = OrderStatus.CANCELLED
    check("commande annulée non éligible", "annulée" in return_ineligibility(ro))
    ro.status = OrderStatus.DELIVERED

    # BR-RET-05 : une seule formule de montant
    ratio = (Decimal("9900") - Decimal("990") + Decimal("1692.90")) / Decimal("9900")
    robe_paid = (Decimal("6900") * ratio).quantize(Decimal("0.01"))
    check("calcul indépendant : 6 900 − 10 % + 19 % de TVA = 7 389,90 DA", robe_paid == Decimal("7389.90"))
    p = build_return_pricing(ro, [(i_robe, 1)], ReturnReason.SIZE)
    check("BR-RET-05 : article = prix payé (part de remise et de TVA)", p["items_amount"] == Decimal("7389.90") and p["lines"][0]["refund_amount"] == Decimal("7389.90"))
    check("BR-RET-05 : motif client => livraison non remboursée", p["shipping_amount"] == 0 and p["total"] == Decimal("7389.90") and not p["seller_side"])
    p = build_return_pricing(ro, [(i_robe, 1)], ReturnReason.DEFECT)
    check("BR-RET-05 : motif vendeur => livraison au prorata (800 × 6 900 / 9 900 = 557,58)", p["shipping_amount"] == Decimal("557.58") and p["total"] == Decimal("7947.48") and p["seller_side"])
    p = build_return_pricing(ro, [(i_robe, 1), (i_fou, 2)], ReturnReason.NOT_AS_DESCRIBED)
    check("BR-RET-05 : commande entière, motif vendeur => remboursement = total payé", p["items_amount"] == Decimal("10602.90") and p["shipping_amount"] == Decimal("800.00") and p["total"] == ro.total)
    p = build_return_pricing(ro, [(i_fou, 1)], ReturnReason.CHANGED_MIND)
    check("BR-RET-05 : une unité de foulard (1 500 → 1 606,50)", p["items_amount"] == Decimal("1606.50"))
    check("motifs imputables au vendeur : défaut et erreur seulement", set(SELLER_SIDE_REASONS) == {ReturnReason.DEFECT, ReturnReason.NOT_AS_DESCRIBED})

    # Création
    before = {f.name: getattr(ro, f.name) for f in Order._meta.concrete_fields if f.name not in ("updated_at", "status")}
    expect_invalid("demande vide refusée", lambda: create_return_request(ro, {}, reason=ReturnReason.SIZE))
    expect_invalid("motif inconnu refusé", lambda: create_return_request(ro, {i_robe.pk: 1}, reason="nimporte"))
    expect_invalid("BR-RET-02 : quantité au-delà de la ligne refusée", lambda: create_return_request(ro, {i_fou.pk: 3}, reason=ReturnReason.SIZE))
    expect_invalid("BR-RET-03 : ligne personnalisée refusée", lambda: create_return_request(ro, {i_cust.pk: 1}, reason=ReturnReason.SIZE))
    expect_invalid("BR-RET-03 : produit non retournable refusé", lambda: create_return_request(ro, {i_sv.pk: 1}, reason=ReturnReason.SIZE))
    expect_invalid("ligne d'une autre commande refusée", lambda: create_return_request(ro, {o.items.first().pk: 1}, reason=ReturnReason.SIZE))
    expect_invalid("photo refusée hors motif « défaut »", lambda: create_return_request(ro, {i_robe.pk: 1}, reason=ReturnReason.SIZE, photo="x.png"))
    check("aucune demande créée par les refus", ReturnRequest.objects.count() == 0)
    r1 = create_return_request(ro, {i_fou.pk: 1, i_robe.pk: 1}, reason=ReturnReason.SIZE, comment="  Trop petite.  ")
    check("référence RET-AAAA-0001", r1.reference == f"RET-{timezone.localdate().year}-0001")
    check("demande : statut « Demandé », commentaire nettoyé, contact copié", r1.status == ReturnStatus.REQUESTED and r1.comment == "Trop petite." and r1.contact_email == "rym@x.dz" and r1.user_id == u1.pk)
    check("articles : 2 lignes, instantanés de nom, prix et montant", r1.items.count() == 2 and {i.product_name_snapshot for i in r1.items.all()} == {"Robe retour", "Foulard retour"}
          and r1.items_amount == sum(i.refund_amount for i in r1.items.all()) == Decimal("8996.40"))
    check("BR-RET-12 : la commande n'est pas modifiée par le retour", all(getattr(Order.objects.get(pk=ro.pk), k) == v for k, v in before.items()))
    check("BR-RET-02 : unités engagées (foulard 1 sur 2, robe 1 sur 1)", i_fou.returned_quantity == 1 and i_fou.returnable_quantity == 1 and i_robe.returnable_quantity == 0)
    expect_invalid("BR-RET-02 : la robe déjà engagée ne se retourne pas deux fois", lambda: create_return_request(ro, {i_robe.pk: 1}, reason=ReturnReason.SIZE))
    r2 = create_return_request(ro, {i_fou.pk: 1}, reason=ReturnReason.DEFECT)
    check("BR-RET-02 : la dernière unité du foulard part dans un second retour", r2.reference.endswith("-0002") and i_fou.returnable_quantity == 0)
    check("lignes retournables épuisées => commande non éligible", "Aucun article" in return_ineligibility(ro))
    # Libération des unités : annulé / refusé
    r2.status = ReturnStatus.CANCELLED
    r2.save()
    check("BR-RET-02 : un retour annulé libère ses unités", i_fou.returnable_quantity == 1)
    r1.status = ReturnStatus.REJECTED
    r1.decision_note = "Porté."
    r1.save()
    check("BR-RET-02 : un retour refusé libère ses unités", i_robe.returnable_quantity == 1 and i_fou.returnable_quantity == 2)

    # BR-RET-06 : statuts
    check("graphe des statuts : refusé, annulé, remboursé définitifs", all(not RETURN_TRANSITIONS[s] for s in (ReturnStatus.REJECTED, ReturnStatus.CANCELLED, ReturnStatus.REFUNDED)))
    check("graphe des statuts : tous les statuts couverts", set(RETURN_TRANSITIONS) == set(ReturnStatus.values))
    r1 = ReturnRequest.objects.get(pk=r1.pk)
    r1.status = ReturnStatus.REQUESTED
    expect_invalid("BR-RET-06 : un retour refusé ne rouvre pas", r1.save)
    r3 = create_return_request(ro, {i_robe.pk: 1}, reason=ReturnReason.NOT_AS_DESCRIBED)
    r3.status = ReturnStatus.RECEIVED
    expect_invalid("BR-RET-06 : « Demandé » ne saute pas à « Reçu »", r3.save)
    r3 = ReturnRequest.objects.get(pk=r3.pk)
    r3.status = ReturnStatus.APPROVED
    r3.save()
    r3.status = ReturnStatus.REQUESTED
    expect_invalid("BR-RET-06 : pas de retour en arrière", r3.save)
    r3 = ReturnRequest.objects.get(pk=r3.pk)
    check("transition valide : « Approuvé » enregistré", r3.status == ReturnStatus.APPROVED and r3.can_move_to(ReturnStatus.RECEIVED) and not r3.can_move_to(ReturnStatus.REFUNDED))
    check("annulation par la cliente possible avant réception seulement", r3.can_be_cancelled_by_customer and not ReturnRequest(status=ReturnStatus.RECEIVED).can_be_cancelled_by_customer)
    rej = ReturnRequest(status=ReturnStatus.REJECTED, decision_note="  ")
    expect_invalid("BR-RET-08 : un refus exige une note", rej.clean)
    check("badges : un dict explicite couvre tous les statuts, avec les quatre classes de commande",
          set(RETURN_STATUS_BADGE_CLASSES) == set(ReturnStatus.values) and set(RETURN_STATUS_BADGE_CLASSES.values()) <= {"processing", "shipped", "delivered", "cancelled"})
    check("badge_class du modèle suit le dict", [ReturnRequest(status=s).badge_class for s in ReturnStatus.values] == [RETURN_STATUS_BADGE_CLASSES[s] for s in ReturnStatus.values])

    # BR-RET-07 : écriture unique
    r3.items_amount = Decimal("1")
    expect_invalid("BR-RET-07 : montant estimé en écriture unique", r3.save)
    r3 = ReturnRequest.objects.get(pk=r3.pk)
    r3.contact_email = "autre@x.dz"
    expect_invalid("BR-RET-07 : contact en écriture unique", r3.save)
    r3 = ReturnRequest.objects.get(pk=r3.pk)
    ri = r3.items.first()
    ri.unit_price_snapshot = Decimal("1")
    expect_invalid("BR-RET-07 : prix d'un article retourné en écriture unique", ri.save)
    ri = r3.items.first()
    ri.quantity = 5
    expect_invalid("BR-RET-07 : quantité d'un article retourné en écriture unique", ri.save)

    # Restock (règle portée par le modèle ; l'effet vit dans les signaux, 2b)
    ri = ReturnItem.objects.get(pk=r3.items.first().pk)
    check("BR-RET-09 : sans état de réception, pas de remise en stock", not ri.should_restock)
    ri.condition = ItemCondition.GOOD
    check("BR-RET-09 : « reçu en bon état » (motif non-défaut) => remise en stock", ri.should_restock)
    ri.condition = ItemCondition.DAMAGED
    check("BR-RET-09 : abîmé => jamais de remise en stock", not ri.should_restock)
    r2b = ReturnRequest.objects.get(pk=r2.pk)
    d_item = ReturnItem.objects.filter(return_request=r2b).first()
    d_item.condition = ItemCondition.GOOD
    check("BR-RET-09 : motif « défaut » => pas de remise en stock même en bon état", not d_item.should_restock)
    ri.condition, ri.restocked_at = ItemCondition.GOOD, timezone.now()
    check("BR-RET-09 : jamais deux fois (restocked_at posé)", not ri.should_restock)

    # RefundRecord
    r3 = ReturnRequest.objects.get(pk=r3.pk)
    expect_invalid("BR-RET-10 : remboursement refusé tant que le retour n'est pas « Reçu »", RefundRecord(return_request=r3, amount=Decimal("100"), method=RefundMethod.CCP, reference="X").full_clean)
    r3.status = ReturnStatus.RECEIVED
    r3.save()
    r3 = ReturnRequest.objects.get(pk=r3.pk)
    expect_invalid("BR-RET-10 : la référence du remboursement est obligatoire", RefundRecord(return_request=r3, amount=Decimal("100"), method=RefundMethod.CCP, reference=" ").full_clean)
    expect_invalid("BR-RET-05 : remboursement au-delà du payé refusé", RefundRecord(return_request=r3, amount=r3.estimated_refund + Decimal("0.01"), method=RefundMethod.CCP, reference="X").full_clean)
    expect_invalid("remboursement nul refusé", RefundRecord(return_request=r3, amount=Decimal("0"), method=RefundMethod.CCP, reference="X").full_clean)
    check("modes de remboursement : virement, CCP, espèces en magasin", set(RefundMethod.values) == {"bank_transfer", "ccp", "cash_store"})
    refund = RefundRecord.objects.create(return_request=r3, amount=r3.estimated_refund, method=RefundMethod.BANK_TRANSFER, reference="VIR-001", recorded_by=u1)
    check("remboursement enregistré (au plafond, avec référence)", refund.amount == Decimal("7947.48") and r3.refund == refund)
    refund.amount = Decimal("1")
    expect_invalid("BR-RET-07 : montant remboursé figé", refund.save)
    try:
        with transaction.atomic():
            RefundRecord.objects.create(return_request=r3, amount=Decimal("1"), method=RefundMethod.CCP, reference="Y")
    except (ValidationError, IntegrityError):
        check("un seul remboursement par retour", True)
    else:
        check("un seul remboursement par retour", False)
    r3.status = ReturnStatus.REFUNDED
    r3.save()
    check("BR-RET-06 : remboursé est définitif", ReturnRequest.objects.get(pk=r3.pk).is_final and ReturnRequest.objects.get(pk=r3.pk).allowed_next_statuses == ())
    check("BR-RET-02 : un retour remboursé garde ses unités", i_robe.returnable_quantity == 0)
    # Plafond cumulé : un second retour de la même commande ne dépasse jamais ce qui reste de payé
    p = build_return_pricing(ro, [(i_fou, 2)], ReturnReason.NOT_AS_DESCRIBED)
    check("BR-RET-05 : le plafond tient compte des retours déjà engagés", p["items_amount"] + r3.items_amount <= ro.total - ro.shipping_cost
          and p["shipping_amount"] + r3.shipping_amount <= ro.shipping_cost)
    entry = _WE.objects.create(user=u1, product=robe_r, piece_code="NAYZZZZZZZZZZZZZZ")
    check("garde-robe : pièce non retournée par défaut", not entry.is_returned)
    entry.returned_at = timezone.now()
    check("garde-robe : is_returned suit returned_at", entry.is_returned)

    print("Réservations")
    tomorrow = timezone.localdate() + timedelta(days=1)
    dress2 = Product.objects.create(slug="robe-2", name="Robe 2", product_type=ProductType.CLOTHING, category=cat_c, price=5000, stock_quantity=5)
    base = dict(product=dress2, store=store, date=tomorrow, time_slot="morning", first_name="A", last_name="B", email="a@x.dz", phone="0550", usual_size="M", terms_acknowledged=True)
    FittingBooking(**base).clean()
    expect_invalid("BR-BK-01 : date d'aujourd'hui refusée", FittingBooking(**{**base, "date": timezone.localdate()}).clean)
    expect_invalid("BR-BK-07 : conditions non acceptées refusées", FittingBooking(**{**base, "terms_acknowledged": False}).clean)
    expect_invalid("BR-BK-07 : essayage d'un accessoire refusé", FittingBooking(**{**base, "product": scarf}).clean)
    f1 = FittingBooking.objects.create(**base, status=BookingStatus.CONFIRMED)
    try:
        with transaction.atomic():
            FittingBooking.objects.create(**base, status=BookingStatus.CONFIRMED)
    except IntegrityError:
        check("BR-BK-02 : deux essayages confirmés sur le même créneau refusés", True)
    else:
        check("BR-BK-02 : deux essayages confirmés sur le même créneau refusés", False)
    FittingBooking.objects.create(**base, status=BookingStatus.REQUESTED)
    FittingBooking.objects.create(**base, status=BookingStatus.REQUESTED)
    check("BR-BK-02 : plusieurs demandes (non confirmées) autorisées en base", FittingBooking.objects.filter(store=store).count() == 3)
    check("BR-BK-06 : magasin avec réservations en cours", store.has_pending_bookings())
    FittingBooking.objects.all().update(status=BookingStatus.COMPLETED)
    check("BR-BK-06 : plus de réservation en cours", not store.has_pending_bookings())
    tier = AlterationTier.objects.create(name="hem", price=Decimal("1500"))
    check("formule de retouche : libellé", str(tier).startswith("Ourlet (1\u202f500 DA)"))
    entry = WardrobeEntry.objects.create(user=u2, product=dress2, piece_code="NAYAAAAAAAAAAAAAA")
    ab = AlterationBooking(wardrobe_entry=entry, product=dress2, store=store, alteration_tier=tier, date=tomorrow, time_slot="afternoon", user=u1, contact_first_name="A", contact_last_name="B", contact_email="a@x.dz", contact_phone="0550")
    expect_invalid("retouche : pièce d'une autre cliente refusée", ab.clean)
    ab.user = u2
    ab.clean()
    check("retouche : pièce de la propriétaire acceptée", True)

    print(f"\n{len(PASSED)} vérifications réussies.")
    raise Rollback


try:
    with transaction.atomic():
        run()
except Rollback:
    pass
