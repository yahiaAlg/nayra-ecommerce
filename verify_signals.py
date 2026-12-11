"""
Vérification de l'étape « signaux » : exerce les récepteurs de chaque app sur
une base de test éphémère (créée puis détruite par ce script). Contrairement
à verify_models.py, rien n'est enveloppé dans une transaction annulée : les
signaux d'e-mail partent *après commit*, il faut donc de vrais commits.

    python verify_signals.py

Les e-mails sont capturés par le backend mémoire de Django ; le rendu des
gabarits (étape ultérieure) est remplacé ici par un corps minimal, ce qui
vérifie destinataires, sujets, pièces jointes et nombre d'envois.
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
from orders.models import Order as _Order, PaymentProof as _PP, ReturnRequest as _RR
from support.models import ContactMessage as _CM

for _model in (_AB, _FB, _Cart, _Fav, _Rev, _Order, _PP, _CM, _RR):
    if not admin.site.is_registered(_model):
        admin.site.register(_model)

_urls = types.ModuleType("_stub_root_urls")
_urls.urlpatterns = [
    path("admin/", admin.site.urls),
    path("c/", _namespace("orders", ("order_track", "<str:ref>/suivi/"), ("order_payment", "<str:ref>/paiement/"), ("return_detail", "<str:ref>/retour/"))),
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
from django.core.exceptions import ValidationError

from orders.models import (
    ItemCondition, Order, OrderItem, OrderStatus, PaymentMethod, PaymentProof, PaymentProofStatus, PaymentState,
    RefundMethod, RefundRecord, ReturnRequest, ReturnStatus, ShipmentEvent, ShipmentStage,
)
from orders.returns import (
    approve_return, cancel_by_customer, create_return_request, mark_received, record_refund, reject_return,
)
from stores.models import Store
from support.models import ContactMessage

User = get_user_model()
PASSED = []


def check(label, condition):
    assert condition, f"ÉCHEC : {label}"
    PASSED.append(label)
    print(f"  ok  {label}")


def outbox():
    return [(m.to, m.subject) for m in mail.outbox]


def subjects(*fragments):
    """Nombre de messages dont le sujet contient chacun des fragments, dans l'ordre demandé."""
    return [sum(1 for m in mail.outbox if f in m.subject) for f in fragments]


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


def login_request(session_key, user):
    request = RequestFactory().get("/")
    request.session = SessionStore()
    request._pre_login_session_key = session_key
    user_logged_in.send(sender=User, request=request, user=user)


def run():
    Wilaya.objects.get_or_create(code="16", defaults={"name": "Alger"})
    cat_c = Category.objects.create(name="Robes", product_type=ProductType.CLOTHING)
    cat_a = Category.objects.create(name="Foulards", product_type=ProductType.ACCESSORY)
    dress = Product.objects.create(
        slug="robe", name="Robe", product_type=ProductType.CLOTHING, category=cat_c, price=Decimal("6900"), stock_quantity=20,
    )
    dress2 = Product.objects.create(
        slug="robe-2", name="Robe 2", product_type=ProductType.CLOTHING, category=cat_c, price=Decimal("8000"), stock_quantity=20,
    )
    scarf = Product.objects.create(
        slug="foulard", name="Foulard", product_type=ProductType.ACCESSORY, category=cat_a, price=Decimal("1500"), stock_quantity=10,
    )
    anna = User.objects.create_user("anna@x.dz", "anna@x.dz", "Pass123!x", first_name="Anna")
    bea = User.objects.create_user("bea@x.dz", "bea@x.dz", "Pass123!x", first_name="Bea")

    print("Comptes")
    check("UserProfile créé avec l'utilisateur", UserProfile.objects.filter(user=anna).exists())
    from accounts.utils import generate_unique_piece_code
    code = generate_unique_piece_code()
    check("code pièce : 17 caractères, préfixe NAY", len(code) == 17 and code.startswith("NAY"))
    check("code pièce : alphabet sans I, O, Q sur 200 tirages", all(
        not set(generate_unique_piece_code()[3:]) & set("IOQ") for _ in range(200)
    ))

    print("Groupe Commercial")
    group = Group.objects.get(name=settings.COMMERCIAL_GROUP_NAME)
    codenames = set(group.permissions.values_list("codename", flat=True))
    check("Commercial : voir / modifier les commandes", {"view_order", "change_order"} <= codenames)
    check("Commercial : gérer le suivi", {"add_shipmentevent", "change_shipmentevent"} <= codenames)
    check("Commercial : confirmer les réservations", {"change_fittingbooking", "change_alterationbooking"} <= codenames)
    check("Commercial : ni suppression de commande ni justificatifs",
          "delete_order" not in codenames and not any("paymentproof" in c for c in codenames))

    print("Cache des choix (core)")
    before = len(wilaya_choices())
    Wilaya.objects.create(code="99", name="Test")
    check("nouvelle wilaya visible aussitôt dans les choix", len(wilaya_choices()) == before + 1)
    Wilaya.objects.filter(code="99").delete()
    check("wilaya supprimée retirée des choix", len(wilaya_choices()) == before)

    print("Commande : stock, garde-robe, suivi, e-mails")
    reset()
    order = make_order(user=anna, lines=[(dress, 2), (scarf, 3)])
    check("stock décrémenté (BR-ORD-03)", stock(dress) == 18 and stock(scarf) == 7)
    entries = WardrobeEntry.objects.filter(user=anna)
    check("BR-ORD-05 : une entrée de garde-robe par unité de vêtement", entries.count() == 2)
    check("BR-ORD-05 : aucune entrée pour un accessoire", not entries.filter(product=scarf).exists())
    check("codes pièce uniques et bien formés", len({e.piece_code for e in entries}) == 2 and all(len(e.piece_code) == 17 for e in entries))
    events = list(order.shipment_events.all())
    check("six étapes de suivi créées", [e.stage for e in events] == list(ShipmentStage.values))
    check("« Commande passée » faite et horodatée, les autres en attente",
          events[0].is_complete and events[0].occurred_at and not any(e.is_complete for e in events[1:]))
    check("manuelle : payment_state = not_required", order.payment_state == PaymentState.NOT_REQUIRED)
    check("reçu client + alerte équipes, rien d'autre",
          len(mail.outbox) == 2 and subjects("Commande confirmée", "Nouvelle commande") == [1, 1])
    customer_mail = next(m for m in mail.outbox if "Commande confirmée" in m.subject)
    staff_mail = next(m for m in mail.outbox if "Nouvelle commande" in m.subject)
    check("reçu envoyé à l'adresse de contact", customer_mail.to == ["cliente@x.dz"])
    check("alerte : admin + Commercial, réponse vers la cliente",
          settings.ADMIN_NOTIFICATION_EMAIL in staff_mail.to and "commercial@nayra.dz" in staff_mail.to
          and staff_mail.reply_to == ["cliente@x.dz"])

    guest_order = make_order(lines=[(dress2, 1)])
    check("invitée : aucune entrée de garde-robe", not WardrobeEntry.objects.filter(product=dress2).exists())

    transfer = make_order(user=anna, method=PaymentMethod.BARIDIMOB, lines=[(scarf, 1)])
    card = make_order(user=anna, method=PaymentMethod.CIB, lines=[(scarf, 1)])
    check("virement : payment_state = awaiting_proof", transfer.payment_state == PaymentState.AWAITING_PROOF)
    check("carte : payment_state = pending", card.payment_state == PaymentState.PENDING)

    reset()
    transfer2 = make_order(user=anna, method=PaymentMethod.BARIDIMOB, lines=[(scarf, 1)])
    check("virement : reçu + instructions de paiement + alerte équipes",
          subjects("Commande confirmée", "Instructions de paiement", "Nouvelle commande") == [1, 1, 1])

    print("Statut : e-mails et garde-fous")
    reset()
    order.status = OrderStatus.SHIPPED
    order.save()
    check("changement de statut : un seul e-mail à la cliente", len(mail.outbox) == 1 and "Expédiée" in mail.outbox[0].subject)
    check("marqueur _status_mail_queued posé pour l'admin", getattr(order, "_status_mail_queued", False))
    reset()
    order.save()
    check("save sans changement de statut : aucun e-mail", len(mail.outbox) == 0)
    order.refresh_from_db()
    check("pas de recréation du suivi au second save", order.shipment_events.count() == 6)

    reset()
    anna.profile.order_notifications_opt_in = False
    anna.profile.save()
    order = Order.objects.get(pk=order.pk)
    order.status = OrderStatus.DELIVERED
    order.save()
    check("cliente désabonnée : pas d'e-mail de statut", len(mail.outbox) == 0)
    anna.profile.order_notifications_opt_in = True
    anna.profile.save()

    reset()
    g = Order.objects.get(pk=guest_order.pk)
    g.status = OrderStatus.SHIPPED
    g.save()
    check("invitée : toujours notifiée", len(mail.outbox) == 1 and mail.outbox[0].to == ["cliente@x.dz"])

    print("Annulation et suppression : stock")
    c = make_order(user=bea, lines=[(dress, 3)])
    check("stock avant annulation", stock(dress) == 15)
    reset()
    c.status = OrderStatus.CANCELLED
    c.save()
    check("annulation : stock restauré", stock(dress) == 18)
    check("annulation : cancelled_at horodaté", Order.objects.get(pk=c.pk).cancelled_at is not None)
    check("annulation : e-mail « Annulée » à la cliente", len(mail.outbox) == 1 and "Annulée" in mail.outbox[0].subject)
    c.save()
    check("re-save d'une commande annulée : stock inchangé", stock(dress) == 18)
    c.status = OrderStatus.PROCESSING
    c.save()
    c.status = OrderStatus.CANCELLED
    c.save()
    check("ré-annulation après réouverture : stock restauré une seule fois", stock(dress) == 18)
    c.delete()
    check("suppression d'une commande annulée : stock inchangé", stock(dress) == 18)
    d = make_order(user=bea, lines=[(dress, 2)])
    check("stock avant suppression", stock(dress) == 16)
    d.delete()
    check("suppression d'une commande « En traitement » : stock restauré", stock(dress) == 18)
    e = make_order(user=bea, lines=[(dress, 1)])
    e.status = OrderStatus.SHIPPED
    e.save()
    before = stock(dress)
    e.delete()
    check("suppression d'une commande expédiée : stock inchangé", stock(dress) == before)
    low = make_order(user=bea, lines=[(scarf, 1)])
    Product.objects.filter(pk=scarf.pk).update(stock_quantity=0)
    low.status = OrderStatus.CANCELLED
    low.save()
    check("stock jamais négatif (plancher à zéro)",
          Product.objects.get(pk=scarf.pk).stock_quantity >= 0)
    Product.objects.filter(pk=scarf.pk).update(stock_quantity=10)
    q = make_order(user=bea, lines=[(scarf, 4)])
    Product.objects.filter(pk=scarf.pk).update(stock_quantity=1)
    q2 = make_order(user=bea, lines=[(scarf, 5)])
    check("décrément plancher à zéro (BR-CAT-07)", Product.objects.get(pk=scarf.pk).stock_quantity == 0)

    print("Justificatifs (virement)")
    po = make_order(user=anna, method=PaymentMethod.BARIDIMOB, lines=[(scarf, 1)])
    Product.objects.filter(pk=scarf.pk).update(stock_quantity=10)
    reset()
    proof = PaymentProof.objects.create(
        order=po, file=SimpleUploadedFile("recu.pdf", b"%PDF-1.4 test", content_type="application/pdf"),
        amount_declared=Decimal("1000"),
    )
    po.refresh_from_db()
    check("téléversement : payment_state = under_review", po.payment_state == PaymentState.UNDER_REVIEW)
    check("téléversement : accusé cliente + alerte admin",
          subjects("Justificatif reçu", "Justificatif à vérifier") == [1, 1] and len(mail.outbox) == 2)
    admin_alert = next(m for m in mail.outbox if "à vérifier" in m.subject)
    check("alerte justificatif : admin seul, fichier en pièce jointe",
          admin_alert.to == [settings.ADMIN_NOTIFICATION_EMAIL] and len(admin_alert.attachments) == 1
          and admin_alert.attachments[0][2] == "application/pdf")

    reset()
    proof.review_note = "Montant incorrect"
    proof.save()
    check("note corrigée sans verdict : aucun e-mail", len(mail.outbox) == 0)
    proof.status = PaymentProofStatus.REJECTED
    proof.save()
    po.refresh_from_db()
    check("refus : payment_state = rejected, reviewed_at horodaté",
          po.payment_state == PaymentState.REJECTED and proof.reviewed_at is not None)
    check("refus : un seul e-mail, sans e-mail de statut (BR-PAY-09)",
          len(mail.outbox) == 1 and "Justificatif à corriger" in mail.outbox[0].subject)
    proof.save()
    check("re-save du justificatif refusé : pas de doublon", len(mail.outbox) == 1)
    check("refus : téléversement ré-ouvert", po.can_upload_payment_proof)

    reset()
    proof2 = PaymentProof.objects.create(
        order=po, file=SimpleUploadedFile("recu2.png", b"\x89PNG test", content_type="image/png"),
    )
    po.refresh_from_db()
    check("nouveau justificatif après refus : retour à under_review", po.payment_state == PaymentState.UNDER_REVIEW)
    check("l'ancien justificatif refusé est conservé", po.payment_proofs.count() == 2)
    check("pièce jointe PNG : type MIME déduit du nom",
          next(m for m in mail.outbox if "à vérifier" in m.subject).attachments[0][2] == "image/png")

    reset()
    proof2.status = PaymentProofStatus.CONFIRMED
    proof2.save()
    po.refresh_from_db()
    check("confirmation : payment_state = confirmed", po.payment_state == PaymentState.CONFIRMED)
    check("confirmation : un seul e-mail « Paiement confirmé », statut intact",
          len(mail.outbox) == 1 and "Paiement confirmé" in mail.outbox[0].subject and po.status == OrderStatus.PROCESSING)

    print("Paiement par carte (webhook)")
    cd = make_order(user=anna, method=PaymentMethod.CIB, lines=[(scarf, 1)])
    reset()
    cd.payment_state = PaymentState.CONFIRMED
    cd.save(update_fields=["payment_state"])
    check("carte : confirmation -> un e-mail « Paiement confirmé »",
          len(mail.outbox) == 1 and "Paiement confirmé" in mail.outbox[0].subject)
    cd.save(update_fields=["payment_state"])
    check("événement rejoué (même état) : aucun e-mail", len(mail.outbox) == 1)
    cd.payment_state = PaymentState.FAILED
    cd.save(update_fields=["payment_state"])
    check("FAILED tardif après CONFIRMED : aucun e-mail", len(mail.outbox) == 1)

    cf = make_order(user=anna, method=PaymentMethod.CIB, lines=[(scarf, 1)])
    reset()
    cf.payment_state = PaymentState.EXPIRED
    cf.save(update_fields=["payment_state"])
    check("carte : EXPIRED -> « Paiement non abouti »",
          len(mail.outbox) == 1 and "Paiement non abouti" in mail.outbox[0].subject)
    check("carte : réessai proposé", Order.objects.get(pk=cf.pk).can_retry_card_payment)

    print("Instance périmée (piège P13)")
    po2 = make_order(user=anna, method=PaymentMethod.BARIDIMOB, lines=[(scarf, 1)])
    stale = Order.objects.get(pk=po2.pk)
    fresh = Order.objects.get(pk=po2.pk)
    fresh.status = OrderStatus.SHIPPED
    fresh.save()
    reset()
    stale.payment_state = PaymentState.CONFIRMED
    stale.save(update_fields=["payment_state"])
    check("save partiel d'une instance périmée : pas d'e-mail de statut parasite", len(mail.outbox) == 0)
    check("save partiel : le statut en base n'est pas écrasé", Order.objects.get(pk=po2.pk).status == OrderStatus.SHIPPED)

    print("Fusion à la connexion (piège P2)")
    key = "guestkey123"
    gcart = Cart.objects.create(session_key=key)
    CartItem.objects.create(cart=gcart, product=dress, quantity=1, selected_color="Noir", selected_size="M")
    CartItem.objects.create(cart=gcart, product=scarf, quantity=2, selected_color="Rose")
    acart = Cart.objects.create(user=bea)
    CartItem.objects.create(cart=acart, product=dress, quantity=2, selected_color="Noir", selected_size="M")
    gfav = Favorites.objects.create(session_key=key)
    FavoriteItem.objects.create(favorites=gfav, product=dress)
    FavoriteItem.objects.create(favorites=gfav, product=scarf)
    afav = Favorites.objects.create(user=bea)
    FavoriteItem.objects.create(favorites=afav, product=dress)
    clothes = [
        Product.objects.create(
            slug=f"c{i}", name=f"C{i}", product_type=ProductType.CLOTHING, category=cat_c, price=Decimal("1000"), stock_quantity=5,
        ) for i in range(6)
    ]
    gcmp = Compare.objects.create(session_key=key)
    for p in clothes[:3]:
        CompareItem.objects.create(compare=gcmp, product=p)
    acmp = Compare.objects.create(user=bea)
    for p in clothes[3:5]:
        CompareItem.objects.create(compare=acmp, product=p)

    login_request(key, bea)
    acart = Cart.objects.get(user=bea)
    line = acart.items.get(product=dress)
    check("panier : lignes identiques additionnées", line.quantity == 3)
    check("panier : ligne distincte ajoutée", acart.items.count() == 2 and acart.items.filter(product=scarf).exists())
    check("panier invité supprimé", not Cart.objects.filter(session_key=key).exists())
    check("favoris : fusion sans doublon", set(Favorites.objects.get(user=bea).items.values_list("product_id", flat=True)) == {dress.pk, scarf.pk})
    check("favoris invités supprimés", not Favorites.objects.filter(session_key=key).exists())
    check("comparaison : plafonnée à 4 à la fusion", Compare.objects.get(user=bea).items.count() == 4)
    check("comparaison invitée supprimée", not Compare.objects.filter(session_key=key).exists())

    request = RequestFactory().get("/")
    request.session = SessionStore()
    request.session.save()
    gc2 = Cart.objects.create(session_key=request.session.session_key)
    CartItem.objects.create(cart=gc2, product=scarf, quantity=1)
    user_logged_in.send(sender=User, request=request, user=anna)
    check("repli sur request.session.session_key sans clé pré-connexion", Cart.objects.get(user=anna).items.filter(product=scarf).exists())
    user_logged_in.send(sender=User, request=None, user=anna)
    check("connexion sans requête : aucun plantage", True)

    print("Avis et note")
    Review.objects.all().delete()
    buyer = make_order(user=anna, lines=[(dress2, 1)])
    r1 = Review.objects.create(product=dress2, user=anna, author_name="Anna", rating=5, is_verified_purchase=False)
    check("BR-REV-02 : achat vérifié calculé côté serveur (acheteuse)", r1.is_verified_purchase)
    r2 = Review.objects.create(product=dress2, user=bea, author_name="Bea", rating=3, is_verified_purchase=True)
    check("BR-REV-02 : non-acheteuse jamais « vérifiée », même si soumis", not r2.is_verified_purchase)
    buyer.status = OrderStatus.CANCELLED
    buyer.save()
    r1.save()
    check("commande annulée : plus d'achat vérifié", not Review.objects.get(pk=r1.pk).is_verified_purchase)
    p = Product.objects.get(pk=dress2.pk)
    check("note en cache : moyenne et nombre", p.rating_cached == Decimal("4.00") and p.review_count_cached == 2)
    r2.is_approved = False
    r2.save()
    check("avis masqué : retiré de la moyenne", Product.objects.get(pk=dress2.pk).review_count_cached == 1)
    r1.delete()
    p = Product.objects.get(pk=dress2.pk)
    check("avis supprimé : cache rafraîchi", p.review_count_cached == 0 and p.rating_cached == Decimal("0"))

    print("Réservations")
    store = Store.objects.create(
        name="NAYRA Alger", city="Alger", wilaya="16", address="1 rue Didouche, Alger", phone="021000000",
        email="alger@nayra.dz", latitude=Decimal("36.75"), longitude=Decimal("3.06"), hours="9h-18h",
    )
    from core.constants import time_slot_choices
    slot = time_slot_choices()[0][0]
    reset()
    fitting = FittingBooking.objects.create(
        product=dress, store=store, date=timezone.localdate() + timedelta(days=2), time_slot=slot,
        first_name="Lina", last_name="K", email="lina@x.dz", phone="0550", usual_size="M", terms_acknowledged=True,
    )
    check("essayage demandé : e-mail cliente + alerte personnel",
          subjects("Essayage — demande reçue", "Nouvel essayage") == [1, 1])
    staff = next(m for m in mail.outbox if "Nouvel essayage" in m.subject)
    check("alerte réservation : inclut la boîte du magasin", "alger@nayra.dz" in staff.to and settings.ADMIN_NOTIFICATION_EMAIL in staff.to)
    reset()
    fitting.status = BookingStatus.CONFIRMED
    fitting.save()
    check("confirmation : un e-mail « Confirmé » à la cliente", len(mail.outbox) == 1 and "Confirmé" in mail.outbox[0].subject and mail.outbox[0].to == ["lina@x.dz"])
    fitting.save()
    check("save sans changement : aucun e-mail", len(mail.outbox) == 1)

    entry = WardrobeEntry.objects.filter(user=anna).first()
    hem, _ = AlterationTier.objects.get_or_create(name="hem", defaults={"price": Decimal("800")})
    full, _ = AlterationTier.objects.get_or_create(name="full", defaults={"price": Decimal("4000")})
    ab = AlterationBooking.objects.create(
        wardrobe_entry=entry, product=entry.product, store=store, alteration_tier=hem,
        date=timezone.localdate() + timedelta(days=3), time_slot=slot, user=anna,
        contact_first_name="Anna", contact_last_name="B", contact_email="anna@x.dz", contact_phone="0550",
    )
    check("retouche demandée : alerte « Nouvelle retouche »", subjects("Nouvelle retouche") == [1])
    check("retouche : care_due_at inchangé avant « Terminé »", WardrobeEntry.objects.get(pk=entry.pk).care_due_at is None)
    ab.status = BookingStatus.CONFIRMED
    ab.save()
    check("retouche confirmée : care_due_at inchangé", WardrobeEntry.objects.get(pk=entry.pk).care_due_at is None)
    ab.status = BookingStatus.COMPLETED
    ab.save()
    from bookings.utils import add_months
    expected = add_months(timezone.localdate(), 12)
    check("BR-BK-05 : ourlet terminé -> entretien dans 12 mois", WardrobeEntry.objects.get(pk=entry.pk).care_due_at == expected)
    WardrobeEntry.objects.filter(pk=entry.pk).update(care_due_at=None)
    ab.save()
    check("re-save d'une retouche déjà terminée : pas de recalcul", WardrobeEntry.objects.get(pk=entry.pk).care_due_at is None)
    ab2 = AlterationBooking.objects.create(
        wardrobe_entry=entry, product=entry.product, store=store, alteration_tier=full,
        date=timezone.localdate() + timedelta(days=4), time_slot=slot, user=anna,
        contact_first_name="Anna", contact_last_name="B", contact_email="anna@x.dz", contact_phone="0550",
    )
    ab2.status = BookingStatus.COMPLETED
    ab2.save()
    check("BR-BK-05 : retouche complète -> entretien dans 24 mois",
          WardrobeEntry.objects.get(pk=entry.pk).care_due_at == add_months(timezone.localdate(), 24))
    ab3 = AlterationBooking.objects.create(
        product=dress, store=store, alteration_tier=hem, date=timezone.localdate() + timedelta(days=5), time_slot=slot,
        contact_first_name="X", contact_last_name="Y", contact_email="x@x.dz", contact_phone="0550",
    )
    ab3.status = BookingStatus.COMPLETED
    ab3.save()
    check("retouche sans pièce liée : terminée sans erreur", True)
    from bookings.utils import calculate_next_care_due
    from datetime import date
    check("fin de mois : 31 janvier + 12 mois = 31 janvier", calculate_next_care_due(date(2026, 1, 31), "hem") == date(2027, 1, 31))
    check("fin de mois : 29 février 2028 + 12 mois = 28 février 2029", calculate_next_care_due(date(2028, 2, 29), "fit") == date(2029, 2, 28))

    print("Contact")
    reset()
    ContactMessage.objects.create(department="sales", name="Sara", email="sara@x.dz", subject="Prix", message="Bonjour")
    check("contact : accusé + alerte personnel", subjects("Nous avons bien reçu", "Nouveau message — Ventes") == [1, 1])
    ack = next(m for m in mail.outbox if "bien reçu" in m.subject)
    alert = next(m for m in mail.outbox if "Nouveau message" in m.subject)
    check("contact : accusé à l'expéditrice, alerte avec réponse directe",
          ack.to == ["sara@x.dz"] and alert.reply_to == ["sara@x.dz"] and settings.ADMIN_NOTIFICATION_EMAIL in alert.to)

    print("Après commit, jamais avant")
    reset()
    try:
        with transaction.atomic():
            make_order(user=anna, lines=[(scarf, 1)])
            check("dans la transaction : aucun e-mail encore parti", len(mail.outbox) == 0)
            raise RuntimeError("annulation")
    except RuntimeError:
        pass
    check("transaction annulée : aucun e-mail", len(mail.outbox) == 0)

    print("Destinataires du personnel")
    commercial = User.objects.create_user("com@x.dz", "com@x.dz", "Pass123!x", is_staff=True)
    commercial.groups.add(group)
    from core.emails import is_commercial, staff_recipients
    recipients = staff_recipients(["ALGER@nayra.dz", "alger@nayra.dz"])
    check("staff_recipients : admin + boîtes + membres du groupe, sans doublon",
          settings.ADMIN_NOTIFICATION_EMAIL in recipients and "com@x.dz" in recipients
          and len(recipients) == len({r.lower() for r in recipients}))
    check("is_commercial : membre non-superuser", is_commercial(commercial) and not is_commercial(anna))


    print("Retours et remboursements (BR-RET-06 … 11)")
    anna.profile.order_notifications_opt_in = False  # ces e-mails ignorent l'option
    anna.profile.save()

    def delivered(user, lines, email="cliente@x.dz", shipping=Decimal("500")):
        subtotal = sum((p.price * q for p, q in lines), Decimal("0"))
        with transaction.atomic():
            order = Order.objects.create(
                user=user, guest_email="" if user else email, contact_first_name="Amel", contact_last_name="B",
                contact_email=email, contact_phone="0550123456", delivery_street="1 rue X", delivery_city="Alger",
                delivery_postal_code="16000", delivery_wilaya="16", payment_method=PaymentMethod.MANUAL,
                subtotal=subtotal, shipping_cost=shipping, total=subtotal + shipping, status=OrderStatus.DELIVERED,
            )
            for product, qty in lines:
                OrderItem.objects.create(
                    order=order, product=product, product_name_snapshot=product.name,
                    unit_price_snapshot=product.price, quantity=qty,
                )
        return order

    def order_row(order):
        return Order.objects.filter(pk=order.pk).values().get()

    def fails(call):
        try:
            call()
        except ValidationError:
            return True
        return False

    def conds(ret, value):
        return {i.pk: value for i in ret.items.all()}

    ret_order = delivered(anna, [(dress, 2), (scarf, 1)])
    dress_line, scarf_line = ret_order.items.get(product=dress), ret_order.items.get(product=scarf)
    reset()
    before_row, stock_before, scarf_before = order_row(ret_order), stock(dress), stock(scarf)
    first = create_return_request(ret_order, {dress_line.pk: 1}, reason="size", comment="Trop petite")
    check("demande : accusé à la cliente (e-mail du contact) et alerte à l'administration + Commercial, une fois chacun",
          subjects("Demande de retour reçue", "Nouvelle demande de retour") == [1, 1]
          and any(m.to == ["cliente@x.dz"] and "Demande de retour reçue" in m.subject for m in mail.outbox)
          and any(settings.ADMIN_NOTIFICATION_EMAIL in m.to and "com@x.dz" in m.to for m in mail.outbox if "Nouvelle demande" in m.subject))
    check("demande : le stock ne bouge pas, la commande est intacte (BR-RET-12)",
          stock(dress) == stock_before and order_row(ret_order) == before_row and first.status == ReturnStatus.REQUESTED)

    reset()
    stale = ReturnRequest.objects.get(pk=first.pk)  # instance périmée : deux onglets
    approve_return(first, commercial, "Renvoyez la robe à Alger Centre.")
    check("approbation : statut, décideur, date et note enregistrés ; un seul e-mail « Retour approuvé » malgré l'option désactivée",
          first.status == ReturnStatus.APPROVED and first.reviewed_by_id == commercial.pk and first.reviewed_at and first.decision_note.startswith("Renvoyez")
          and subjects("Retour approuvé") == [1] and mail.outbox[-1].to == ["cliente@x.dz"] and len(mail.outbox) == 1)
    reset()
    check("deux clics : l'instance périmée ne ré-approuve pas, aucun second e-mail",
          fails(lambda: approve_return(stale, commercial, "x")) and len(mail.outbox) == 0)
    check("un retour approuvé ne peut plus être refusé (graphe BR-RET-06)", fails(lambda: reject_return(first, commercial, "Non")))

    missing = {}
    check("réception sans état d'article : refusée, rien d'écrit", fails(lambda: mark_received(first, commercial, missing))
          and ReturnRequest.objects.get(pk=first.pk).status == ReturnStatus.APPROVED and not first.items.exclude(condition="").exists())
    check("réception : valeur d'état inconnue refusée", fails(lambda: mark_received(first, commercial, conds(first, "neuf"))))
    reset()
    mark_received(first, commercial, conds(first, ItemCondition.GOOD))
    item = first.items.get()
    check("réception en bon état (motif taille) : stock +1 une seule fois, restocked_at posé, réceptionnaire et date enregistrés, aucun e-mail",
          stock(dress) == stock_before + 1 and item.restocked_at is not None and first.status == ReturnStatus.RECEIVED
          and first.received_by_id == commercial.pk and first.received_at and len(mail.outbox) == 0)
    from orders.signals import restock_returned_items
    check("remise en stock rejouée : 0 article, stock inchangé (BR-RET-09, jamais deux fois)",
          restock_returned_items(first) == 0 and stock(dress) == stock_before + 1)
    first.save()  # un enregistrement sans transition ne rejoue rien
    check("un enregistrement sans changement de statut ne remet rien en stock ni n'envoie rien",
          stock(dress) == stock_before + 1 and len(mail.outbox) == 0)

    check("remboursement : un montant au-dessus de l'estimation est refusé, retour toujours « Reçu », aucun enregistrement ni e-mail",
          fails(lambda: record_refund(first, commercial, method=RefundMethod.CCP, reference="R1", amount=first.estimated_refund + 1))
          and ReturnRequest.objects.get(pk=first.pk).status == ReturnStatus.RECEIVED and not RefundRecord.objects.exists() and len(mail.outbox) == 0)
    check("remboursement : référence obligatoire", fails(lambda: record_refund(first, commercial, method=RefundMethod.CCP, reference="  ")))
    check("remboursement : mode inconnu refusé", fails(lambda: record_refund(first, commercial, method="cheque", reference="R1")))
    reset()
    payment_before = order_row(ret_order)["payment_state"]
    record_refund(first, commercial, method=RefundMethod.CCP, reference="CCP-0001")
    refund = first.refund
    check("remboursement : enregistrement (montant = estimation, mode, référence), statut « Remboursé », horodaté ; un seul e-mail « Remboursement effectué »",
          refund.amount == first.estimated_refund == Decimal("6900.00") and first.status == ReturnStatus.REFUNDED and first.refunded_at
          and subjects("Remboursement effectué") == [1] and len(mail.outbox) == 1 and mail.outbox[0].to == ["cliente@x.dz"])
    entries = list(WardrobeEntry.objects.filter(order_item=dress_line).order_by("added_at", "id"))
    check("garde-robe : une entrée sur deux (la plus ancienne) marquée « Retournée », l'autre intacte, aucune supprimée",
          len(entries) == 2 and entries[0].is_returned and not entries[1].is_returned)
    check("la commande n'a pas bougé : mêmes valeurs, payment_state et statut, aucun e-mail de statut de commande (BR-PAY-09, BR-RET-12)",
          order_row(ret_order) == before_row and order_row(ret_order)["payment_state"] == payment_before
          and subjects("Commande " + ret_order.reference) == [0])
    check("un retour remboursé est définitif", fails(lambda: cancel_by_customer(first)) and fails(lambda: reject_return(first, commercial, "Non")))

    # Défaut : livraison remboursée, jamais remise en stock même reçu « en bon état ».
    reset()
    stock_mid = stock(dress)
    defect = create_return_request(ret_order, {dress_line.pk: 1}, reason="defect", photo=None)
    check("seconde unité de la ligne retournable seule (la première est remboursée) : plus rien à demander ensuite",
          dress_line.returnable_quantity == 0 and fails(lambda: create_return_request(ret_order, {dress_line.pk: 1}, reason="size")))
    check("motif défaut : livraison au prorata (500 DA × 6 900 / 15 300 = 225,49) incluse dans l'estimation",
          defect.shipping_amount == Decimal("225.49") and defect.estimated_refund == Decimal("7125.49"))
    approve_return(defect, commercial, "")
    mark_received(defect, commercial, conds(defect, ItemCondition.GOOD))
    check("défaut reçu « en bon état » : jamais remis en stock (BR-RET-09)", stock(dress) == stock_mid and defect.items.get().restocked_at is None)
    record_refund(defect, commercial, method=RefundMethod.BANK_TRANSFER, reference="VIR-9", amount=defect.estimated_refund - Decimal("1.00"))
    entries = list(WardrobeEntry.objects.filter(order_item=dress_line).order_by("added_at", "id"))
    check("garde-robe : la seconde entrée est marquée à son tour ; remboursement partiel (montant ≤ estimation) accepté",
          all(e.is_returned for e in entries) and defect.refund.amount == defect.estimated_refund - Decimal("1.00"))

    # Refus : note obligatoire, unités libérées, e-mail verbatim, rien en stock.
    reset()
    rej = create_return_request(ret_order, {scarf_line.pk: 1}, reason="changed_mind")
    reset()
    check("refus sans note : refusé, retour toujours « Demandé »", fails(lambda: reject_return(rej, commercial, "   ")) and ReturnRequest.objects.get(pk=rej.pk).status == ReturnStatus.REQUESTED)
    reject_return(rej, commercial, "Article porté.")
    check("refus avec note : statut, note, décideur ; un seul e-mail « Retour refusé » ; unités libérées ; stock intact",
          rej.status == ReturnStatus.REJECTED and rej.decision_note == "Article porté." and subjects("Retour refusé") == [1]
          and scarf_line.returnable_quantity == 1 and stock(scarf) == scarf_before)

    # Annulation par la cliente : avant réception seulement, sans e-mail.
    reset()
    cancelled = create_return_request(ret_order, {scarf_line.pk: 1}, reason="size")
    reset()
    cancel_by_customer(cancelled)
    check("annulation par la cliente : statut, horodatage, aucun e-mail, unités libérées",
          cancelled.status == ReturnStatus.CANCELLED and cancelled.cancelled_at and len(mail.outbox) == 0 and scarf_line.returnable_quantity == 1)
    late = create_return_request(ret_order, {scarf_line.pk: 1}, reason="size")
    approve_return(late, commercial, "ok")
    mark_received(late, commercial, conds(late, ItemCondition.DAMAGED))
    check("annulation impossible une fois le colis reçu ; reçu abîmé : aucune remise en stock", fails(lambda: cancel_by_customer(late)) and stock(scarf) == scarf_before)
    reject_return(late, commercial, "Article abîmé par la cliente.")
    check("reçu puis refusé : permis (article non conforme), unités libérées, stock intact", late.status == ReturnStatus.REJECTED and stock(scarf) == scarf_before)

    # Invitée : pas de garde-robe, retour remboursable sans compte.
    dress2_before = stock(dress2)
    guest_order = delivered(None, [(dress2, 1)], email="invitee-retour@x.dz")
    reset()
    guest_ret = create_return_request(guest_order, {guest_order.items.get().pk: 1}, reason="size")
    approve_return(guest_ret, commercial, "")
    mark_received(guest_ret, commercial, conds(guest_ret, ItemCondition.GOOD))
    record_refund(guest_ret, commercial, method=RefundMethod.CASH_STORE, reference="REC-5")
    check("invitée : retour remboursé sans erreur, e-mails à l'adresse du contact, stock remis, aucune garde-robe",
          guest_ret.status == ReturnStatus.REFUNDED and stock(dress2) == dress2_before and not WardrobeEntry.objects.filter(order_item__order=guest_order).exists()
          and all(m.to == ["invitee-retour@x.dz"] for m in mail.outbox if "Nouvelle demande" not in m.subject)
          and subjects("Retour approuvé", "Remboursement effectué") == [1, 1])

    # Transaction annulée : aucun e-mail, aucun effet.
    reset()
    stock_tx = stock(dress2)
    try:
        with transaction.atomic():
            g2 = delivered(None, [(dress2, 1)], email="tx@x.dz")
            r2 = create_return_request(g2, {g2.items.get().pk: 1}, reason="size")
            approve_return(r2, commercial, "")
            mark_received(r2, commercial, conds(r2, ItemCondition.GOOD))
            raise RuntimeError("annulation")
    except RuntimeError:
        pass
    check("transaction annulée : aucun e-mail, stock inchangé, aucun retour", len(mail.outbox) == 0 and stock(dress2) == stock_tx and not ReturnRequest.objects.filter(contact_email="tx@x.dz").exists())

    print(f"\n{len(PASSED)} vérifications réussies.")


if __name__ == "__main__":
    try:
        run()
    finally:
        connection.creation.destroy_test_db(":memory:", verbosity=0)
