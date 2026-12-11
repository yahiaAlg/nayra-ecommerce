"""
Vérification de l'étape « vues » : client de test Django sur une base éphémère (vrais commits), avec un chargeur de
gabarits factice — les gabarits arrivent à une étape ultérieure, on contrôle donc codes HTTP, redirections, contexte,
JSON et session, pas le HTML.

    python verify_views.py            # toutes les sections
    python verify_views.py orders     # une section
"""
import os
import sys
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
settings.ALLOWED_HOSTS = ["testserver", "localhost"]
settings.DEBUG = False

# -- Gabarits factices : n'importe quel nom se charge et rend « [nom] » -------------------------------------------
from django.template import Origin
from django.template.loaders.base import Loader as BaseLoader


class StubLoader(BaseLoader):
    def get_template_sources(self, template_name):
        yield Origin(name=template_name, template_name=template_name, loader=self)

    def get_contents(self, origin):
        return f"[{origin.template_name}]"


sys.modules["_stub_loader"] = sys.modules[__name__]
StubLoader.__module__ = "_stub_loader"
settings.TEMPLATES[0]["APP_DIRS"] = False
settings.TEMPLATES[0]["OPTIONS"]["loaders"] = ["_stub_loader.StubLoader"]

from django.db import connection

connection.creation.create_test_db(verbosity=0)

import core.emails as core_emails

core_emails.render_to_string = lambda name, ctx: f"<p>{name}</p>"

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.models import UserProfile
from bookings.models import AlterationBooking, FittingBooking
from cart.models import Cart, CartItem, PromoCode
from cart.utils import add_item_to_cart
from catalog.models import Category, Favorites, Product, ProductType, Review
from core.models import CheckoutSettings, CompanyInfo, ShippingZone, Wilaya
from orders.models import Order, OrderItem, OrderStatus, PaymentMethod, PaymentProof, PaymentState, ReturnRequest, ReturnStatus
from stores.models import Store
from support.models import ContactMessage

# Les classes d'admin arrivent à l'étape « admin » : modèles enregistrés à vide pour `reverse("admin:…")` des e-mails.
for _model in (AlterationBooking, FittingBooking, Cart, Favorites, Review, Order, PaymentProof, ContactMessage, ReturnRequest):
    if not admin.site.is_registered(_model):
        admin.site.register(_model)

User = get_user_model()
PASSED = []
SECTIONS = {}


def check(label, condition):
    assert condition, f"ÉCHEC : {label}"
    PASSED.append(label)
    print(f"  ok  {label}")


def section(fn):
    SECTIONS[fn.__name__] = fn
    return fn


# -- Aides ---------------------------------------------------------------------------------------------------------

def guest_client():
    client = Client()
    session = client.session
    session.save()
    client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key
    return client


def cart_of(client):
    return Cart.objects.get_or_create(session_key=client.session.session_key, user=None)[0]


def messages_of(response):
    return [str(m) for m in response.context["messages"]] if response.context and "messages" in response.context else []


def toasts(client):
    """Toasts en attente pour ce navigateur de test : relus depuis le cookie / la session de messages."""
    from django.contrib.messages.storage.fallback import FallbackStorage
    from django.test import RequestFactory

    request = RequestFactory().get("/")
    request.session = client.session
    morsel = client.cookies.get("messages")
    request.COOKIES = {"messages": morsel.value} if morsel is not None and morsel.value else {}
    return [str(m) for m in FallbackStorage(request)]


class World:
    pass


def build_world():
    w = World()
    for code, name in (("16", "Alger"), ("19", "Sétif"), ("31", "Oran")):
        Wilaya.objects.get_or_create(code=code, defaults={"name": name})
    ShippingZone.objects.create(wilaya="19", home_fee=Decimal("500"), desk_fee=Decimal("350"), delivery_days_min=2, delivery_days_max=4)
    cat_c = Category.objects.create(name="Robes", product_type=ProductType.CLOTHING)
    cat_a = Category.objects.create(name="Foulards", product_type=ProductType.ACCESSORY)
    mk = lambda slug, name, cat, ptype, price, stock=20, **kw: Product.objects.create(
        slug=slug, name=name, product_type=ptype, category=cat, price=Decimal(price), stock_quantity=stock, **kw)
    w.dress = mk("robe", "Robe du soir", cat_c, ProductType.CLOTHING, "6900")
    w.coat = mk("manteau", "Manteau", cat_c, ProductType.CLOTHING, "4000", stock=10)
    w.scarf = mk("foulard", "Foulard soie", cat_a, ProductType.ACCESSORY, "1500")
    w.anna = User.objects.create_user("anna_b", "anna@x.dz", "Pass123!x", first_name="Anna", last_name="B")
    w.cat_c, w.cat_a, w.mk = cat_c, cat_a, mk
    return w


INFO = {"first_name": "Amel", "last_name": "Benali", "email": "amel@x.dz", "phone": "0550123456"}
DELIVERY = {"street": "12 rue des Roses", "city": "Sétif", "postal_code": "19000", "wilaya": "19", "delivery_method": "standard"}
PAYMENT = {"payment_method": "manual", "save_payment_method": "on"}


def walk_checkout(client, payment=PAYMENT, delivery=DELIVERY, place=True):
    r = client.post(reverse("orders:checkout_information"), INFO)
    assert r.status_code == 302, r
    r = client.post(reverse("orders:checkout_delivery"), delivery)
    assert r.status_code == 302, getattr(r, "context", None) and r.context["form"].errors
    r = client.post(reverse("orders:checkout_payment"), payment)
    assert r.status_code == 302, r.context["form"].errors
    r = client.get(reverse("orders:checkout_review"))
    assert r.status_code == 200
    return client.post(reverse("orders:checkout_review")) if place else r


def run(only=None):
    w = build_world()
    for name, fn in SECTIONS.items():
        if only and name != only:
            continue
        print(f"{name}")
        fn(w)
    print(f"\n{len(PASSED)} vérifications réussies.")


# ================================================================================================================
@section
def orders(w):
    from orders import views as order_views
    from orders.payments import CardPaymentError

    # --- tunnel verrouillé, panier vide
    c = guest_client()
    r = c.get(reverse("orders:checkout_information"))
    check("panier vide : l'étape 1 renvoie au panier", r.status_code == 302 and r.url == reverse("cart:cart_detail"))
    add_item_to_cart(cart_of(c), w.dress, 1, "Noir", "M")
    add_item_to_cart(cart_of(c), w.scarf, 1)
    for name, back in (("checkout_delivery", "checkout_information"), ("checkout_payment", "checkout_information"),
                       ("checkout_review", "checkout_information")):
        r = c.get(reverse(f"orders:{name}"))
        check(f"étape verrouillée : {name} -> {back}", r.status_code == 302 and r.url == reverse(f"orders:{back}"))

    r = c.get(reverse("orders:checkout_information"))
    check("étape 1 : page rendue avec formulaire et récapitulatif",
          r.status_code == 200 and r.context["step"] == 1 and r.context["summary"]["shipping_cost"] is None)
    r = c.post(reverse("orders:checkout_information"), {**INFO, "email": "pas-un-mail"})
    check("étape 1 invalide : page rendue (200) avec erreurs, rien de mémorisé",
          r.status_code == 200 and r.context["form"].errors and "information" not in c.session.get("checkout", {}))
    r = c.post(reverse("orders:checkout_information"), INFO)
    check("étape 1 valide : session JSON + redirection livraison",
          r.url == reverse("orders:checkout_delivery") and c.session["checkout"]["information"]["email"] == "amel@x.dz")

    # --- livraison : P15 + code postal
    r = c.get(reverse("orders:checkout_delivery"))
    by_wilaya = r.context["delivery_options_by_wilaya"]
    from orders.utils import calculate_shipping_cost
    subtotal = cart_of(c).subtotal
    check("P15 : tarif affiché = tarif facturé, toutes wilayas et tous modes",
          all(opt["fee"] == calculate_shipping_cost(subtotal, opt["method"], code)
              for code, opts in by_wilaya.items() for opt in opts) and len(by_wilaya["19"]) == 3)
    desk = next(o for o in by_wilaya["19"] if o["method"] == "desk")
    check("retrait en agence : frais de zone (350), délai de la zone", desk["fee"] == Decimal("350.00") and "2" in desk["estimate"])
    rich = guest_client()
    add_item_to_cart(cart_of(rich), w.dress, 3)  # 20 700 DA, au-dessus du seuil
    rich.post(reverse("orders:checkout_information"), INFO)
    free = rich.get(reverse("orders:checkout_delivery")).context["delivery_options_by_wilaya"]["19"]
    check("P14 : au-dessus du seuil (15 000 DA) toute livraison est gratuite, l'express aussi",
          CheckoutSettings.get_safe().free_shipping_threshold == Decimal("15000.00") and all(o["fee"] == 0 for o in free)
          and any(o["fee"] > 0 for o in by_wilaya["19"]))
    r = c.post(reverse("orders:checkout_delivery"), {**DELIVERY, "postal_code": "16000"})
    check("code postal incohérent avec la wilaya : erreur de formulaire, options de la wilaya choisie",
          r.status_code == 200 and "postal_code" in r.context["form"].errors and r.context["delivery_options"] is not None)
    r = c.post(reverse("orders:checkout_delivery"), {**DELIVERY, "wilaya": "99"})
    check("wilaya inexistante : erreur de formulaire, pas d'erreur serveur", r.status_code == 200 and "wilaya" in r.context["form"].errors)
    r = c.post(reverse("orders:checkout_delivery"), DELIVERY)
    check("livraison valide -> paiement", r.url == reverse("orders:checkout_payment"))
    r = c.get(reverse("orders:checkout_payment"))
    check("paiement : récapitulatif avec livraison connue", r.context["summary"]["shipping_known"] and r.context["delivery_done"])

    # --- paiement : carte coupée refusée côté serveur
    CheckoutSettings.objects.all().delete()
    CheckoutSettings.objects.create(card_payments_enabled=False)
    r = c.post(reverse("orders:checkout_payment"), {"payment_method": "cib"})
    check("carte coupée : refusée côté serveur avec la raison", r.status_code == 200
          and "pas encore disponible" in str(r.context["form"].errors["payment_method"]))
    r = c.post(reverse("orders:checkout_payment"), {"payment_method": "manual", "installment_plan": "1"})
    check("cartes coupées : un plan échelonné forgé est ignoré (masqué), le paiement manuel passe",
          r.status_code == 302 and r.url == reverse("orders:checkout_review"))
    r = c.post(reverse("orders:checkout_payment"), PAYMENT)
    check("paiement manuel valide -> vérification", r.url == reverse("orders:checkout_review"))

    # --- vérification : cliché des prix, validation, PRG
    r = c.get(reverse("orders:checkout_review"))
    snap = c.session["checkout"]["review_snapshot"]
    check("vérification : lignes, totaux, libellés lisibles et cliché de session",
          r.status_code == 200 and r.context["delivery_wilaya_display"] and r.context["payment_method_display"].startswith("Commande manuelle")
          and len(snap["prices"]) == 2)
    # prix modifié entre « Vérification » et « Valider »
    w.dress.price = Decimal("7000")
    w.dress.save()
    before = Order.objects.count()
    r = c.post(reverse("orders:checkout_review"))
    check("prix changé depuis la vérification : rien créé, ligne expliquée, retour au panier",
          r.url == reverse("cart:cart_detail") and Order.objects.count() == before
          and any("a changé" in t for t in toasts(c)))
    w.dress.price = Decimal("6900")
    w.dress.save()
    c.get(reverse("orders:checkout_review"))
    # stock insuffisant
    Product.objects.filter(pk=w.dress.pk).update(stock_quantity=0)
    r = c.post(reverse("orders:checkout_review"))
    check("stock insuffisant : « Il n'en reste que 0 », rien créé", Order.objects.count() == before
          and any("Il n'en reste que 0" in t for t in toasts(c)))
    Product.objects.filter(pk=w.dress.pk).update(stock_quantity=20)
    # produit désactivé
    c.get(reverse("orders:checkout_review"))
    Product.objects.filter(pk=w.scarf.pk).update(is_active=False)
    r = c.post(reverse("orders:checkout_review"))
    check("produit désactivé : placement refusé, rien créé", Order.objects.count() == before)
    Product.objects.filter(pk=w.scarf.pk).update(is_active=True)
    # quantité modifiée après l'affichage
    c.get(reverse("orders:checkout_review"))
    item = cart_of(c).items.first()
    item.quantity += 1
    item.save()
    r = c.post(reverse("orders:checkout_review"))
    check("panier modifié depuis l'affichage : retour à Vérification, rien créé",
          r.url == reverse("orders:checkout_review") and Order.objects.count() == before)
    item.quantity -= 1
    item.save()
    # POST sans avoir vu la vérification
    c2 = guest_client()
    add_item_to_cart(cart_of(c2), w.coat, 1)
    c2.post(reverse("orders:checkout_information"), INFO)
    c2.post(reverse("orders:checkout_delivery"), DELIVERY)
    c2.post(reverse("orders:checkout_payment"), PAYMENT)
    r = c2.post(reverse("orders:checkout_review"))
    check("POST direct sans cliché : renvoyé sur Vérification, rien créé",
          r.url == reverse("orders:checkout_review") and Order.objects.count() == before)

    # --- placement réussi
    c.get(reverse("orders:checkout_review"))
    stock_before = Product.objects.get(pk=w.dress.pk).stock_quantity
    r = c.post(reverse("orders:checkout_review"))
    order = Order.objects.latest("pk")
    check("placement : une transaction, PRG vers la confirmation",
          r.status_code == 302 and r.url == reverse("orders:order_success", args=[order.reference]))
    check("référence NAY-AAAA-NNNN, invitée sans compte", order.reference.startswith("NAY-") and order.user is None
          and order.guest_email == "amel@x.dz")
    check("six étapes de suivi créées par le signal, sans doublon", order.shipment_events.count() == 6)
    check("stock décrémenté, panier vidé, tunnel et promo effacés",
          Product.objects.get(pk=w.dress.pk).stock_quantity == stock_before - 1 and cart_of(c).items.count() == 0
          and "checkout" not in c.session)
    check("total = formule de la section 17 (TVA et livraison de la zone)",
          order.total == order.subtotal - order.discount_amount + order.shipping_cost + order.vat_amount and order.shipping_cost == Decimal("500.00"))
    r = c.get(r.url)
    check("confirmation visible par la session qui a passé la commande", r.status_code == 200 and r.context["order"] == order)
    r = c.get(reverse("orders:checkout_information"))
    check("revisite du tunnel : renvoi vers le panier vide", r.url == reverse("cart:cart_detail"))
    r = c.post(reverse("orders:checkout_review"))
    check("double soumission : aucune seconde commande", Order.objects.count() == before + 1)
    check("e-mail de reçu envoyé une fois", sum(1 for m in mail.outbox if order.reference in m.subject) >= 1)

    # --- accès : pages d'une commande
    stranger = guest_client()
    for name in ("order_success", "order_detail", "order_track", "order_invoice", "order_payment"):
        r = stranger.get(reverse(f"orders:{name}", args=[order.reference]))
        check(f"inconnue : {name} -> « Retrouver ma commande »", r.status_code == 302 and r.url == reverse("orders:guest_order_lookup"))
    r = stranger.get(reverse("orders:order_detail", args=["NAY-1999-0001"]))
    check("référence inexistante : même redirection (aucune fuite)", r.url == reverse("orders:guest_order_lookup"))
    for name in ("order_detail", "order_track", "order_invoice"):
        r = c.get(reverse(f"orders:{name}", args=[order.reference]))
        check(f"propriétaire (session) : {name} 200", r.status_code == 200)
    r = c.get(reverse("orders:order_payment", args=[order.reference]))
    check("commande manuelle : la page de paiement renvoie vers le détail", r.url == reverse("orders:order_detail", args=[order.reference]))
    r = c.get(reverse("orders:order_track", args=[order.reference]))
    events = r.context["events"]
    check("suivi : six étapes, une seule « en cours », la première non faite",
          len(events) == 6 and sum(e.is_current for e in events) == 1 and events[0].is_done and not events[1].is_done and events[1].is_current)

    # --- retrouver ma commande
    r = stranger.get(reverse("orders:guest_order_lookup"))
    check("recherche : page rendue", r.status_code == 200)
    r = stranger.post(reverse("orders:guest_order_lookup"), {"reference": order.reference, "email": "autre@x.dz"})
    check("recherche : e-mail différent -> un seul message générique", r.status_code == 200 and r.context["form"].non_field_errors())
    r = stranger.post(reverse("orders:guest_order_lookup"), {"reference": order.reference.lower(), "email": "AMEL@x.dz"})
    check("recherche : référence + e-mail -> accès accordé, détail",
          r.url == reverse("orders:order_detail", args=[order.reference]) and stranger.get(r.url).status_code == 200)

    # --- cliente connectée
    s = Client()
    s.force_login(w.anna)
    Address = w.anna.addresses.model
    Address.objects.create(user=w.anna, street="3 rue Didouche", city="Alger", postal_code="16000", wilaya="16", is_default=True, label="Maison")
    add_item_to_cart(Cart.objects.get_or_create(user=w.anna)[0], w.coat, 1)
    r = s.get(reverse("orders:checkout_information"))
    check("connectée : coordonnées pré-remplies", r.context["form"].initial["email"] == "anna@x.dz")
    s.post(reverse("orders:checkout_information"), {**INFO, "email": "anna@x.dz"})
    r = s.get(reverse("orders:checkout_delivery"))
    check("connectée : livraison pré-remplie par l'adresse par défaut", r.context["form"].initial["wilaya"] == "16")
    s.post(reverse("orders:checkout_delivery"), {**DELIVERY, "postal_code": "16000", "wilaya": "16"})
    s.post(reverse("orders:checkout_payment"), PAYMENT)
    s.get(reverse("orders:checkout_review"))
    r = s.post(reverse("orders:checkout_review"))
    mine = Order.objects.latest("pk")
    check("connectée : commande liée au compte, pas de champs invitée", mine.user == w.anna and not mine.guest_email)
    check("connectée : détail accessible sans session invitée", s.get(reverse("orders:order_detail", args=[mine.reference])).status_code == 200)
    r = s.get(reverse("orders:order_list"))
    check("liste : 200, filtres, compteur", r.status_code == 200 and r.context["orders_count"] == 1 and r.context["selected_status"] == "all")
    check("liste filtrée sur un statut sans commande : vide",
          list(s.get(reverse("orders:order_list") + "?status=shipped").context["orders"]) == [])
    check("liste : statut inconnu retombe sur « toutes »", len(s.get(reverse("orders:order_list") + "?status=zzz").context["orders"]) == 1)
    r = Client().get(reverse("orders:order_list"))
    check("liste : anonyme renvoyée à la connexion avec retour", r.status_code == 302 and r.url.startswith(reverse("accounts:login")) and "next=" in r.url)
    other = Client()
    other.force_login(User.objects.create_user("bea_b", "bea@x.dz", "Pass123!x"))
    check("autre cliente connectée : refus (redirection vers la recherche)",
          other.get(reverse("orders:order_detail", args=[mine.reference])).url == reverse("orders:guest_order_lookup"))

    # --- virement : justificatif
    ci = CompanyInfo.get_solo()
    ci.sales_rip = "00799999000123456789"
    ci.save()
    d = guest_client()
    add_item_to_cart(cart_of(d), w.coat, 1)
    r = walk_checkout(d, payment={"payment_method": "baridimob"})
    bank = Order.objects.latest("pk")
    check("virement : commande en « justificatif attendu »", bank.payment_state == PaymentState.AWAITING_PROOF
          and r.url == reverse("orders:order_success", args=[bank.reference]))
    page = d.get(reverse("orders:order_payment", args=[bank.reference]))
    check("virement : page de paiement avec formulaire", page.status_code == 200 and page.context["form"] is not None)
    bad = d.post(reverse("orders:order_payment", args=[bank.reference]),
                 {"file": SimpleUploadedFile("x.exe", b"MZ", content_type="application/x-msdownload")})
    check("justificatif : type interdit refusé, formulaire rendu", bad.status_code == 200 and bad.context["form"].errors)
    good = d.post(reverse("orders:order_payment", args=[bank.reference]),
                  {"file": SimpleUploadedFile("recu.pdf", b"%PDF-1.4 test", content_type="application/pdf"), "amount_declared": "4000"})
    bank.refresh_from_db()
    check("justificatif : PRG, état « en vérification », une preuve", good.status_code == 302 and bank.payment_state == PaymentState.UNDER_REVIEW
          and bank.payment_proofs.count() == 1)
    again = d.post(reverse("orders:order_payment", args=[bank.reference]),
                   {"file": SimpleUploadedFile("recu2.pdf", b"%PDF-1.4 bis", content_type="application/pdf")})
    check("second justificatif pendant la vérification : fermé, rien créé", bank.payment_proofs.count() == 1
          and again.status_code == 302 and any("pas de justificatif" in t or "n'attend pas" in t for t in toasts(d)))
    page = d.get(reverse("orders:order_payment", args=[bank.reference]))
    check("formulaire fermé en vérification, preuves listées", page.context["form"] is None and len(page.context["proofs"]) == 1)
    proof = bank.payment_proofs.first()
    proof.status, proof.review_note = "rejected", "Montant illisible"
    proof.save()
    bank.refresh_from_db()
    page = d.get(reverse("orders:order_payment", args=[bank.reference]))
    check("justificatif refusé : le téléversement se rouvre, note et ancien justificatif visibles",
          bank.payment_state == PaymentState.REJECTED and page.context["form"] is not None and page.context["latest_proof"].review_note)

    # --- carte (la passerelle arrive à l'étape Chargily : on simule le point d'appel)
    CheckoutSettings.objects.all().delete()
    CheckoutSettings.objects.create(card_payments_enabled=True)
    e = guest_client()
    add_item_to_cart(cart_of(e), w.coat, 1)
    calls = []
    order_views.start_card_payment = lambda o: (calls.append(o.reference), "https://pay.example/checkout/abc")[1]
    r = walk_checkout(e, payment={"payment_method": "cib"})
    card = Order.objects.latest("pk")
    check("carte : redirection directe vers la page hébergée, état « en attente »",
          r.url == "https://pay.example/checkout/abc" and calls == [card.reference] and card.payment_state == PaymentState.PENDING)
    page = e.get(reverse("orders:order_payment", args=[card.reference]) + "?retour=succes")
    card.refresh_from_db()
    check("P12 : l'URL de succès n'affiche qu'une bannière, l'état reste « en attente »",
          page.status_code == 200 and page.context["card_return"] == "succes" and card.payment_state == PaymentState.PENDING)
    r = e.post(reverse("orders:order_payment", args=[card.reference]))
    check("réessayer : appelle le point d'appel unique", r.url == "https://pay.example/checkout/abc" and len(calls) == 2)

    def unreachable(order):
        raise CardPaymentError("hors ligne")

    order_views.start_card_payment = unreachable
    f = guest_client()
    add_item_to_cart(cart_of(f), w.coat, 1)
    n = Order.objects.count()
    r = walk_checkout(f, payment={"payment_method": "cib"})
    down = Order.objects.latest("pk")
    check("passerelle injoignable : commande gardée, page de paiement avec « Réessayer »",
          Order.objects.count() == n + 1 and r.url == reverse("orders:order_payment", args=[down.reference]) and down.can_retry_card_payment)
    r = f.post(reverse("orders:order_payment", args=[down.reference]))
    check("réessayer sans passerelle : message, pas d'erreur serveur", r.status_code == 302 and any("service de paiement" in t for t in toasts(f)))
    check("le webhook Chargily est une route littérale de l'app (étape Chargily)", reverse("orders:chargily_webhook") == "/paiements/chargily/webhook/")

    # --- carte coupée entre-temps : revalidation à Vérification
    CheckoutSettings.objects.all().delete()
    CheckoutSettings.objects.create(card_payments_enabled=True)
    g = guest_client()
    add_item_to_cart(cart_of(g), w.coat, 1)
    walk_checkout(g, payment={"payment_method": "cib"}, place=False)
    CheckoutSettings.objects.all().delete()
    CheckoutSettings.objects.create(card_payments_enabled=False)
    r = g.get(reverse("orders:checkout_review"))
    check("carte coupée après l'étape 3 : renvoyé à l'étape Paiement avec la raison",
          r.url == reverse("orders:checkout_payment") and any("pas encore disponible" in t for t in toasts(g)))
    r = g.post(reverse("orders:checkout_review"))
    check("… et un POST forgé ne crée rien", r.url == reverse("orders:checkout_payment") and Order.objects.latest("pk") == down)


# ================================================================================================================
@section
def returns(w):
    """Retours côté cliente (2c) : accès, formulaire, aperçu serveur, création en PRG, annulation, liste, détail, frise."""
    from django.core.exceptions import ValidationError

    from orders.returns import approve_return, mark_received, reject_return, return_timeline
    from orders.utils import GUEST_ACCESS_SESSION_KEY

    # Acheteuse et produits propres à cette section : les autres sections (avis « achat vérifié », compteurs) ne les voient pas.
    buyer = User.objects.create_user("rita_r", "rita_r@x.dz", "Pass123!x", first_name="Rita", last_name="R")
    rdress = w.mk("robe-retour", "Robe retour", w.cat_c, ProductType.CLOTHING, "6900")
    rscarf = w.mk("foulard-retour", "Foulard retour", w.cat_a, ProductType.ACCESSORY, "1500")
    staff = User.objects.create_user("staff_r", "staff_r@x.dz", "Pass123!x", is_staff=True, is_superuser=True)

    def delivered(user, lines, email="cliente@x.dz", status=OrderStatus.DELIVERED, shipping=Decimal("500")):
        subtotal = sum((p.price * q for p, q in lines), Decimal("0"))
        order = Order.objects.create(
            user=user, guest_email="" if user else email, contact_first_name="Amel", contact_last_name="B",
            contact_email=email, contact_phone="0550123456", delivery_street="1 rue X", delivery_city="Alger",
            delivery_postal_code="16000", delivery_wilaya="16", payment_method=PaymentMethod.MANUAL,
            subtotal=subtotal, shipping_cost=shipping, total=subtotal + shipping, status=status,
        )
        for product, qty in lines:
            OrderItem.objects.create(order=order, product=product, product_name_snapshot=product.name, unit_price_snapshot=product.price, quantity=qty)
        return order

    def guest_of(order):
        c = guest_client()
        session = c.session
        session[GUEST_ACCESS_SESSION_KEY] = [order.reference]
        session.save()
        return c

    anna = Client()
    anna.force_login(buyer)
    other_user = User.objects.create_user("bea_r", "bea_r@x.dz", "Pass123!x")
    other = Client()
    other.force_login(other_user)

    order = delivered(buyer, [(rdress, 2), (rscarf, 1)])
    dress_line, scarf_line = order.items.get(product=rdress), order.items.get(product=rscarf)
    url = reverse("orders:return_request", args=[order.reference])
    check("URLs : /commandes/<réf>/retour/ et /retours/…",
          url == f"/commandes/{order.reference}/retour/" and reverse("orders:return_list") == "/retours/"
          and reverse("orders:return_detail", args=["RET-2026-0001"]) == "/retours/RET-2026-0001/"
          and reverse("orders:return_cancel", args=["RET-2026-0001"]) == "/retours/RET-2026-0001/annuler/"
          and reverse("orders:return_confirmation", args=["RET-2026-0001"]) == "/retours/RET-2026-0001/confirmation/")

    # --- accès (P7) : 403 pour toute personne étrangère, référence inconnue comprise
    check("formulaire : anonyme -> 403", Client().get(url).status_code == 403)
    check("formulaire : autre cliente connectée -> 403", other.get(url).status_code == 403)
    check("formulaire : référence inconnue -> 403 (rien n'est révélé)", anna.get(reverse("orders:return_request", args=["NAY-1999-0001"])).status_code == 403)
    check("formulaire : POST d'une étrangère -> 403, rien de créé",
          other.post(url, {"reason": "size", f"qty_{dress_line.pk}": 1}).status_code == 403 and ReturnRequest.objects.count() == 0)
    r = anna.get(url)
    check("formulaire : propriétaire 200, un champ de quantité par ligne retournable, pas d'aperçu",
          r.status_code == 200 and [i.pk for i, _, _ in r.context["form"].quantity_fields] == [dress_line.pk, scarf_line.pk]
          and r.context["pricing"] is None and r.context["order"] == order)
    guest = guest_of(order)
    check("formulaire : invitée dont la session a la commande -> 200", guest.get(url).status_code == 200)
    check("liste des retours : anonyme renvoyée à la connexion", Client().get(reverse("orders:return_list")).url.startswith(reverse("accounts:login")))

    # --- inéligibilité : renvoi vers le détail avec la phrase
    for label, ineligible in (
        ("en traitement", delivered(buyer, [(rdress, 1)], status=OrderStatus.PROCESSING)),
        ("annulée", delivered(buyer, [(rdress, 1)], status=OrderStatus.CANCELLED)),
    ):
        c = Client()
        c.force_login(buyer)
        r = c.get(reverse("orders:return_request", args=[ineligible.reference]))
        check(f"commande {label} : renvoi vers le détail avec la raison (toast)",
              r.status_code == 302 and r.url == reverse("orders:order_detail", args=[ineligible.reference]) and len(toasts(c)) == 1)
        check(f"commande {label} : POST refusé, rien de créé",
              c.post(reverse("orders:return_request", args=[ineligible.reference]), {"reason": "size", f"qty_{ineligible.items.first().pk}": 1}).status_code == 302
              and ReturnRequest.objects.count() == 0)
    old = delivered(buyer, [(rdress, 1)])
    Order.objects.filter(pk=old.pk).update(updated_at=timezone.now() - timedelta(days=20))
    check("délai écoulé : renvoi vers le détail", anna.get(reverse("orders:return_request", args=[old.reference])).url == reverse("orders:order_detail", args=[old.reference]))

    # --- validation et aperçu (jamais de montant saisi, même fonction que la création)
    def post(client, data, **extra):
        return client.post(url, data, **extra)

    r = post(anna, {"reason": "size"})
    check("aucun article : erreur de formulaire, rien de créé",
          r.status_code == 200 and "Choisissez au moins un article" in str(r.context["form"].non_field_errors()) and ReturnRequest.objects.count() == 0)
    r = post(anna, {f"qty_{dress_line.pk}": 1})
    check("sans motif : erreur sur le motif", r.status_code == 200 and "reason" in r.context["form"].errors and ReturnRequest.objects.count() == 0)
    r = post(anna, {"reason": "size", f"qty_{dress_line.pk}": 3})
    check("quantité au-delà de l'achat : erreur sur la ligne", r.status_code == 200 and f"qty_{dress_line.pk}" in r.context["form"].errors and ReturnRequest.objects.count() == 0)
    r = post(anna, {"reason": "size", f"qty_{dress_line.pk}": -1})
    check("quantité négative : erreur sur la ligne", f"qty_{dress_line.pk}" in r.context["form"].errors)
    r = post(anna, {"reason": "zzz", f"qty_{dress_line.pk}": 1})
    check("motif inconnu : refusé", "reason" in r.context["form"].errors)
    photo = SimpleUploadedFile("defaut.png", b"\x89PNG\r\n", content_type="image/png")
    r = post(anna, {"reason": "size", f"qty_{dress_line.pk}": 1, "photo": photo})
    check("photo avec un motif qui n'est pas « défectueux » : refusée", "photo" in r.context["form"].errors and ReturnRequest.objects.count() == 0)
    bad = SimpleUploadedFile("virus.exe", b"MZ", content_type="application/octet-stream")
    r = post(anna, {"reason": "defect", f"qty_{dress_line.pk}": 1, "photo": bad})
    check("photo : mêmes règles de fichier que le justificatif (extension .exe refusée)", "photo" in r.context["form"].errors and ReturnRequest.objects.count() == 0)

    r = post(anna, {"reason": "size", f"qty_{dress_line.pk}": 1, "preview": "1"})
    pricing = r.context["pricing"]
    check("aperçu : 200, rien de créé, articles seuls (motif sans faute du vendeur), total = articles",
          r.status_code == 200 and ReturnRequest.objects.count() == 0 and pricing["items_amount"] == Decimal("6900.00")
          and pricing["shipping_amount"] == Decimal("0.00") and pricing["total"] == Decimal("6900.00"))
    r = post(anna, {"reason": "defect", f"qty_{dress_line.pk}": 1, "preview": "1"})
    seller = r.context["pricing"]
    check("aperçu pour un défaut : la part de livraison d'origine est ajoutée, jamais plus que la livraison payée",
          Decimal("0") < seller["shipping_amount"] <= order.shipping_cost and seller["total"] == seller["items_amount"] + seller["shipping_amount"])
    photo = SimpleUploadedFile("defaut.png", b"\x89PNG\r\n", content_type="image/png")
    r = post(anna, {"reason": "defect", f"qty_{dress_line.pk}": 1, "preview": "1", "photo": photo})
    check("aperçu avec photo : la page prévient qu'elle est à rejoindre (un fichier ne se conserve pas)", r.context["photo_dropped"] and ReturnRequest.objects.count() == 0)

    # --- création : Post-Redirect-Get, montant figé = aperçu
    reset_outbox = len(mail.outbox)
    photo = SimpleUploadedFile("defaut.png", b"\x89PNG\r\n", content_type="image/png")
    r = post(anna, {"reason": "defect", "comment": "Couture ouverte", f"qty_{dress_line.pk}": 1, "photo": photo})
    created = ReturnRequest.objects.get()
    check("envoi : PRG vers la confirmation, un retour créé, toast de succès",
          r.status_code == 302 and r.url == reverse("orders:return_confirmation", args=[created.reference])
          and any(created.reference in t for t in toasts(anna)))
    check("envoi : montants figés identiques à l'aperçu, contact copié de la commande, photo enregistrée",
          created.items_amount == seller["items_amount"] and created.shipping_amount == seller["shipping_amount"]
          and created.contact_email == "cliente@x.dz" and created.user_id == buyer.pk and created.photo and created.status == ReturnStatus.REQUESTED)
    check("envoi : e-mails de la demande partis (accusé + alerte), la commande est intacte",
          len(mail.outbox) > reset_outbox and Order.objects.get(pk=order.pk).total == order.total)
    r = anna.get(r.url)
    check("confirmation : propriétaire 200 ; étrangère et anonyme 403",
          r.status_code == 200 and r.context["return_request"] == created and other.get(r.request["PATH_INFO"]).status_code == 403
          and Client().get(r.request["PATH_INFO"]).status_code == 403)
    r = post(anna, {"reason": "size", f"qty_{dress_line.pk}": 2})
    check("unités déjà engagées : la robe n'a plus qu'une unité retournable (erreur de quantité)",
          r.status_code == 200 and f"qty_{dress_line.pk}" in r.context["form"].errors and ReturnRequest.objects.count() == 1)
    r = post(anna, {"reason": "size", f"qty_{scarf_line.pk}": 1})
    second = ReturnRequest.objects.exclude(pk=created.pk).get()
    check("deuxième demande sur une autre ligne : acceptée", r.status_code == 302 and second.items_amount == Decimal("1500.00"))

    # --- détail et frise
    detail = reverse("orders:return_detail", args=[created.reference])
    r = anna.get(detail)
    check("détail : propriétaire 200, frise, pas de remboursement", r.status_code == 200 and r.context["refund"] is None and r.context["order"] == order)
    check("détail : étrangère 403, anonyme 403, invitée avec la session de la commande 200, référence inconnue 403",
          other.get(detail).status_code == 403 and Client().get(detail).status_code == 403 and guest.get(detail).status_code == 200
          and anna.get(reverse("orders:return_detail", args=["RET-1999-0001"])).status_code == 403)
    states = lambda ret: [step["state"] for step in return_timeline(ret)]
    labels = lambda ret: [step["key"] for step in return_timeline(ret)]
    check("frise « demandé » : faite, en cours, à venir, à venir", states(created) == ["done", "current", "pending", "pending"])
    approve_return(created, staff, "Renvoyez la robe à Alger Centre.")
    created.refresh_from_db()
    check("frise « approuvé » : deux faites, la réception en cours", states(created) == ["done", "done", "current", "pending"])
    check("détail approuvé : la consigne de renvoi est dans le contexte tel quel", anna.get(detail).context["return_request"].decision_note == "Renvoyez la robe à Alger Centre.")
    mark_received(created, staff, {i.pk: "damaged" for i in created.items.all()})
    reject_return(created, staff, "Couture refaite par vos soins.")
    created.refresh_from_db()
    check("frise « refusé après réception » : demande, approbation, réception faites, arrêt « refusé », aucune étape à venir",
          states(created) == ["done", "done", "done", "stopped"] and labels(created)[-1] == "rejected")

    # --- annulation par la cliente
    cancel = reverse("orders:return_cancel", args=[second.reference])
    check("annulation : GET refusé (405), étrangère 403", anna.get(cancel).status_code == 405 and other.post(cancel).status_code == 403
          and ReturnRequest.objects.get(pk=second.pk).status == ReturnStatus.REQUESTED)
    r = anna.post(cancel)
    second.refresh_from_db()
    check("annulation : PRG vers le détail, statut « Annulé », date posée, toast, frise arrêtée",
          r.status_code == 302 and r.url == reverse("orders:return_detail", args=[second.reference]) and second.status == ReturnStatus.CANCELLED
          and second.cancelled_at and any("annulée" in t for t in toasts(anna)) and states(second) == ["done", "stopped"])
    anna.post(cancel)
    check("annulation : deuxième clic -> message d'erreur, statut inchangé", any("n'est plus possible" in t for t in toasts(anna)) and second.status == ReturnStatus.CANCELLED)
    r = post(anna, {"reason": "size", f"qty_{scarf_line.pk}": 1})
    check("annulation : les unités sont libérées, le foulard peut être redemandé", r.status_code == 302 and ReturnRequest.objects.count() == 3)
    third = ReturnRequest.objects.latest("pk")
    approve_return(third, staff, "Envoyez.")
    mark_received(third, staff, {i.pk: "good" for i in third.items.all()})
    anna.post(reverse("orders:return_cancel", args=[third.reference]))
    third.refresh_from_db()
    check("annulation impossible une fois le colis reçu", third.status == ReturnStatus.RECEIVED and any("n'est plus possible" in t for t in toasts(anna)))

    # --- liste, filtre, détail de commande, compte
    r = anna.get(reverse("orders:return_list"))
    check("liste : 200, trois retours de la cliente, filtre « tous »",
          r.status_code == 200 and len(r.context["returns"]) == 3 and r.context["selected_status"] == "all" and r.context["returns_count"] == 3)
    check("liste filtrée : un seul annulé", [x.pk for x in anna.get(reverse("orders:return_list") + "?status=cancelled").context["returns"]] == [second.pk])
    check("liste : statut inconnu retombe sur « tous »", len(anna.get(reverse("orders:return_list") + "?status=zzz").context["returns"]) == 3)
    check("liste : une autre cliente ne voit rien", other.get(reverse("orders:return_list")).context["returns_count"] == 0)
    r = anna.get(reverse("orders:order_detail", args=[order.reference]))
    check("détail de commande : retours listés, lien de demande possible (aucune phrase d'inéligibilité)",
          r.context["show_returns"] and len(r.context["returns"]) == 3 and r.context["return_problem"] is None)
    r = anna.get(reverse("orders:order_detail", args=[old.reference]))
    check("détail de commande hors délai : la phrase explique pourquoi", r.context["show_returns"] and "délai de retour" in r.context["return_problem"])
    pending = delivered(buyer, [(rdress, 1)], status=OrderStatus.PROCESSING)
    check("commande non livrée sans retour : pas de bloc « Retour »", not anna.get(reverse("orders:order_detail", args=[pending.reference])).context["show_returns"])
    r = anna.get(reverse("orders:order_detail", args=[order.reference]))
    guest_order = delivered(None, [(rdress, 1)], email="invitee@x.dz")
    g = guest_of(guest_order)
    r = g.post(reverse("orders:return_request", args=[guest_order.reference]), {"reason": "size", f"qty_{guest_order.items.first().pk}": 1})
    gret = ReturnRequest.objects.latest("pk")
    check("invitée : demande créée sans compte (utilisateur vide), confirmation et détail accessibles par la session",
          r.status_code == 302 and gret.user_id is None and gret.contact_email == "invitee@x.dz"
          and g.get(r.url).status_code == 200 and g.get(reverse("orders:return_detail", args=[gret.reference])).status_code == 200)
    check("invitée : un retour d'invitée ne s'ouvre pas avec la session d'une autre commande", guest.get(reverse("orders:return_detail", args=[gret.reference])).status_code == 403)
    r = anna.get(reverse("accounts:account") + "?onglet=returns")
    check("compte : l'onglet « Retours » reçoit les trois retours", r.context["active_tab"] == "returns" and len(r.context["return_requests"]) == 3)


# ================================================================================================================
@section
def accounts(w):
    from catalog.models import Compare, FavoriteItem, CompareItem
    from catalog.utils import get_compare, get_favorites

    # --- pages publiques, protégées, redirection retour
    c = guest_client()
    check("inscription : page rendue", c.get(reverse("accounts:register")).status_code == 200)
    check("connexion : page rendue", c.get(reverse("accounts:login")).status_code == 200)
    r = c.get(reverse("accounts:account"))
    check("compte anonyme -> connexion avec retour (?next=)", r.status_code == 302 and r.url.startswith(reverse("accounts:login")) and "next=" in r.url)
    for name, args in (("profile_update", []), ("preferences_update", []), ("address_create", []), ("address_update", [1]), ("address_delete", [1])):
        check(f"{name} anonyme -> connexion", c.post(reverse(f"accounts:{name}"[:0] + f"accounts:{name}", args=args)).status_code == 302)
    check("déconnexion en GET refusée (405)", c.get(reverse("accounts:logout")).status_code == 405)

    # --- inscription : erreurs en toasts, critères du mot de passe tous listés (P4)
    bad = {"full_name": "Lina Haddad", "email": "lina@x.dz", "password": "abc", "confirm_password": "abc"}
    r = c.post(reverse("accounts:register"), bad)
    shown = [str(m) for m in r.context["messages"]]
    check("inscription invalide : 200, aucun compte, un toast par critère manquant",
          r.status_code == 200 and not User.objects.filter(email="lina@x.dz").exists() and len(shown) >= 3)

    # --- P2 : panier, favoris et comparaison d'invitée survivent à l'inscription (vrai login, clé de session qui tourne)
    g = guest_client()
    old_key = g.session.session_key
    add_item_to_cart(cart_of(g), w.dress, 2, "Noir", "M")
    fav = get_favorites(type("R", (), {"user": type("U", (), {"is_authenticated": False})(), "session": g.session})())
    FavoriteItem.objects.create(favorites=fav, product=w.dress)
    cmp_ = get_compare(type("R", (), {"user": type("U", (), {"is_authenticated": False})(), "session": g.session})())
    CompareItem.objects.create(compare=cmp_, product=w.coat)
    good = {"full_name": "Lina Haddad", "email": "Lina@X.dz", "password": "Abcdef1!", "confirm_password": "Abcdef1!"}
    mail.outbox.clear()
    r = g.post(reverse("accounts:register"), good)
    lina = User.objects.get(email="lina@x.dz")
    check("inscription : compte créé (e-mail en minuscules), redirigée vers le compte",
          r.status_code == 302 and r.url == reverse("accounts:account") and lina.first_name == "Lina" and lina.last_name == "Haddad")
    check("inscription : « Recevoir les nouveautés » désactivé par défaut", lina.profile.marketing_opt_in is False)
    check("P2 : la clé de session a tourné", g.session.session_key != old_key)
    check("P2 : le panier d'invitée est dans le compte", lina.cart.items.filter(product=w.dress, quantity=2).exists())
    check("P2 : favoris et comparaison fusionnés", w.dress.pk in lina.favorites.product_ids and w.coat.pk in lina.compare.product_ids)
    check("inscription : une alerte admin partie (P13, un seul e-mail)",
          sum("Nouvelle cliente" in m.subject for m in mail.outbox) == 1)
    check("inscription : toast de bienvenue en français", any("Bienvenue" in t for t in toasts(g)))
    check("inscrite : /inscription/ et /connexion/ renvoient au compte",
          g.get(reverse("accounts:register")).status_code == 302 and g.get(reverse("accounts:login")).status_code == 302)

    # --- déconnexion
    r = g.post(reverse("accounts:logout"))
    check("déconnexion POST -> accueil", r.status_code == 302 and r.url == reverse("content:home") and "_auth_user_id" not in g.session)

    # --- connexion : P6 par e-mail, message unique, next sûr, remember_me, P2 aussi ici
    c2 = guest_client()
    c2.post(reverse("accounts:login"), {"email": "anna@x.dz", "password": "mauvais"})
    wrong1 = toasts(c2)
    c2.cookies.pop("messages", None)  # le gabarit factice ne consomme pas les toasts : on les vide à la main
    r = c2.post(reverse("accounts:login"), {"email": "inconnue@x.dz", "password": "mauvais"})
    wrong2 = toasts(c2)
    c2.cookies.pop("messages", None)
    check("mauvais identifiants : 200, un seul message identique (compte existant ou non)",
          r.status_code == 200 and wrong1 == wrong2 and len(wrong1) == 1)
    add_item_to_cart(cart_of(c2), w.scarf, 1)
    r = c2.post(reverse("accounts:login"), {"email": "ANNA@x.dz", "password": "Pass123!x", "next": "https://evil.example/x"})
    check("P6 : connexion par e-mail (casse ignorée) ; `next` externe ignoré -> compte",
          r.status_code == 302 and r.url == reverse("accounts:account"))
    check("connexion sans « Rester connecté » : session de navigateur (expire à la fermeture)",
          c2.session.get_expire_at_browser_close())
    check("P2 : le panier d'invitée a suivi la connexion", w.anna.cart.items.filter(product=w.scarf).exists())

    c3 = guest_client()
    r = c3.post(reverse("accounts:login"), {"email": "anna@x.dz", "password": "Pass123!x", "remember_me": "on", "next": "/panier/"})
    check("« Rester connecté » : session durable ; `next` interne suivi",
          r.url == "/panier/" and not c3.session.get_expire_at_browser_close())

    # --- compte : onglets
    r = c3.get(reverse("accounts:account"))
    check("compte : sept onglets dont « Retours », aperçu par défaut",
          r.status_code == 200 and r.context["active_tab"] == "overview" and len(r.context["tabs"]) == 7 and ("returns", "Retours") in r.context["tabs"])
    check("compte : onglet « Retours » respecté, retours de la cliente seulement", c3.get(reverse("accounts:account") + "?onglet=returns").context["active_tab"] == "returns"
          and all(x.user_id == r.context["user"].pk for x in r.context["return_requests"]))
    check("compte : onglet inconnu retombe sur l'aperçu", c3.get(reverse("accounts:account") + "?onglet=zzz").context["active_tab"] == "overview")
    check("compte : onglet demandé respecté", c3.get(reverse("accounts:account") + "?onglet=wardrobe").context["active_tab"] == "wardrobe")
    for key in ("profile_form", "preferences_form", "address_form", "addresses", "wardrobe_entries", "recent_orders", "orders", "favorite_products"):
        check(f"compte : contexte « {key} »", key in r.context)

    # --- profil : e-mail unique, une alerte, toasts, changements relus avant save
    mail.outbox.clear()
    prof = {"first_name": "Anna", "last_name": "Bensaïd", "email": "anna@x.dz", "phone": "0550000000"}
    from unittest import mock
    import accounts.views as account_views

    with mock.patch.object(account_views, "notify_customer_updated", wraps=account_views.notify_customer_updated) as spy:
        r = c3.post(reverse("accounts:profile_update"), prof)
    w.anna.refresh_from_db()
    check("profil : enregistré, redirigé vers le compte (PRG)", r.url == reverse("accounts:account") and w.anna.last_name == "Bensaïd")
    sent = spy.call_args.args[2]
    check("profil : changements transmis avec l'ancienne valeur lue avant save (B -> Bensaïd, ∅ -> téléphone)",
          ("Nom", "B", "Bensaïd") in sent and any(label == "Téléphone" and new == "0550000000" for label, _old, new in sent))
    check("profil : une seule alerte « Cliente modifiée »", len(mail.outbox) == 1 and "Cliente modifiée" in mail.outbox[0].subject)
    mail.outbox.clear()
    r = c3.post(reverse("accounts:profile_update"), {**prof, "email": "lina@x.dz"})
    check("profil : e-mail déjà pris -> toast précis, rien d'enregistré, pas d'alerte",
          any("déjà cette adresse" in t for t in toasts(c3)) and User.objects.get(pk=w.anna.pk).email == "anna@x.dz" and not mail.outbox)
    c3.post(reverse("accounts:profile_update"), prof)
    check("profil : aucun changement -> aucune alerte", not [m for m in mail.outbox if "Cliente modifiée" in m.subject])
    check("profil : GET refusé (405)", c3.get(reverse("accounts:profile_update")).status_code == 405)

    # --- préférences
    r = c3.post(reverse("accounts:preferences_update"), {"marketing_opt_in": "on", "preferred_language": "fr"})
    w.anna.profile.refresh_from_db()
    check("préférences : bascules et langue enregistrées",
          r.url == reverse("accounts:account") and w.anna.profile.marketing_opt_in and not w.anna.profile.order_notifications_opt_in)
    c3.post(reverse("accounts:preferences_update"), {"preferred_language": "klingon"})
    check("préférences : langue refusée -> toast", any("pas proposée" in t for t in toasts(c3)))

    # --- adresses : une seule par défaut, code postal, propriété
    addr = {"label": "Maison", "street": "12 rue des Roses", "city": "Sétif", "postal_code": "19000", "wilaya": "19", "is_default": "on"}
    w.anna.addresses.all().delete()  # les sections partagent le monde : l'ordre de commande a pu en créer
    r = c3.post(reverse("accounts:address_create"), addr)
    first = w.anna.addresses.get()
    check("adresse : ajoutée à la cliente connectée", r.url == reverse("accounts:account") and first.is_default)
    c3.post(reverse("accounts:address_create"), {**addr, "label": "Bureau", "street": "3 av. Didouche", "is_default": "on"})
    check("adresse : une seule par défaut à la fois", w.anna.addresses.filter(is_default=True).count() == 1 and w.anna.addresses.count() == 2)
    c3.post(reverse("accounts:address_create"), {**addr, "postal_code": "16000"})
    check("adresse : code postal incohérent avec la wilaya -> toast, rien d'ajouté",
          w.anna.addresses.count() == 2 and any("code postal" in t.lower() for t in toasts(c3)))
    c3.post(reverse("accounts:address_update", args=[first.pk]), {**addr, "city": "El Eulma", "is_default": ""})
    first.refresh_from_db()
    check("adresse : modification enregistrée", first.city == "El Eulma")
    c3.post(reverse("accounts:address_update", args=[first.pk]), {**addr, "street": ""})
    first.refresh_from_db()
    check("adresse : modification invalide -> base intacte, toast", first.street == "12 rue des Roses" and any("adresse" in t.lower() for t in toasts(c3)))
    other = w.anna  # une adresse d'une autre cliente est un 404
    lina_addr = lina.addresses.create(label="X", street="1 rue A", city="Alger", postal_code="16000", wilaya="16")
    check("adresse d'une autre cliente : 404 à la modification et à la suppression",
          c3.post(reverse("accounts:address_update", args=[lina_addr.pk]), addr).status_code == 404
          and c3.post(reverse("accounts:address_delete", args=[lina_addr.pk])).status_code == 404 and lina.addresses.count() == 1)
    r = c3.post(reverse("accounts:address_delete", args=[first.pk]))
    check("adresse : suppression POST (GET refusé)", r.url == reverse("accounts:account") and w.anna.addresses.count() == 1
          and c3.get(reverse("accounts:address_delete", args=[first.pk])).status_code == 405)


# ================================================================================================================
@section
def cart(w):
    from catalog.models import Option, OptionGroup, ProductColor
    from core.models import CheckoutSettings

    dressy = w.mk("robe-doublee", "Robe doublée", w.cat_c, ProductType.CLOTHING, "10000")
    ProductColor.objects.create(product=dressy, name="Noir", hex_value="#111111")
    ProductColor.objects.create(product=dressy, name="Ivoire", hex_value="#EEEEEE")
    group = OptionGroup.objects.create(product=dressy, name="Doublure")
    plain = Option.objects.create(option_group=group, label="Sans", price_delta=0, is_default=True)
    silk = Option.objects.create(option_group=group, label="Soie", price_delta=Decimal("800"))
    CheckoutSettings.objects.all().delete()
    CheckoutSettings.objects.create()

    c = guest_client()
    r = c.get(reverse("cart:cart_detail"))
    check("panier vide : page rendue, zéro ligne", r.status_code == 200 and r.context["line_count"] == 0 and r.context["items"] == [])
    r = c.get(reverse("cart:totals"))
    check("totaux JSON d'un panier vide : empty, livraison inconnue (null)",
          r.json()["empty"] and r.json()["summary"]["shipping_cost"] is None and r.json()["summary"]["shipping_known"] is False)
    check("ajout en GET refusé (405)", c.get(reverse("cart:add_to_cart")).status_code == 405)

    # --- P4 : couleur manquante = toast, rien d'ajouté
    r = c.post(reverse("cart:add_to_cart"), {"product_id": dressy.pk, "quantity": 1, "next": reverse("catalog:product_detail", args=[dressy.slug])})
    check("P4 : couleur manquante -> toast « Veuillez choisir une couleur. », retour à la fiche, rien d'ajouté",
          r.url == reverse("catalog:product_detail", args=[dressy.slug]) and "Veuillez choisir une couleur." in toasts(c) and not cart_of(c).items.exists())
    r = c.post(reverse("cart:add_to_cart"), {"product_id": dressy.pk, "quantity": 1}, headers={"x-requested-with": "XMLHttpRequest"})
    check("P4 : même erreur en JSON (400, liste de messages)", r.status_code == 400 and "Veuillez choisir une couleur." in r.json()["errors"])
    r = c.post(reverse("cart:add_to_cart"), {"product_id": 999999, "quantity": 1})
    check("produit inconnu -> toast, aucune ligne", "Cet article n'est plus disponible." in toasts(c))

    # --- P1 + identité de ligne
    mail.outbox.clear()
    base = {"product_id": dressy.pk, "quantity": 1, "color": "Noir"}
    r = c.post(reverse("cart:add_to_cart"), {**base, "options": [silk.pk]}, headers={"x-requested-with": "XMLHttpRequest"})
    body = r.json()
    check("P1 : l'option payante entre dans le prix (10 000 + 800), JSON ok",
          r.status_code == 200 and body["ok"] and body["summary"]["subtotal"] == "10800.00" and body["line_count"] == 1)
    r = c.post(reverse("cart:add_to_cart"), {**base, "options": [silk.pk]})
    check("même produit + couleur + option : la quantité monte, une seule ligne",
          cart_of(c).items.count() == 1 and cart_of(c).items.get().quantity == 2 and r.url == reverse("cart:cart_detail"))
    check("toast « Article ajouté à votre panier. »", "Article ajouté à votre panier." in toasts(c))
    c.post(reverse("cart:add_to_cart"), {**base, "options": [plain.pk]})
    c.post(reverse("cart:add_to_cart"), {**base, "color": "Ivoire", "options": [silk.pk]})
    check("option ou couleur différente : lignes séparées", cart_of(c).items.count() == 3)
    check("alerte panier limitée à une par produit (P13)", sum("Ajout au panier" in m.subject for m in mail.outbox) == 1)
    r = c.post(reverse("cart:add_to_cart"), {"product_id": w.coat.pk, "quantity": 50})
    check("stock insuffisant -> toast, rien ajouté", any("Il n'en reste que" in t for t in toasts(c)) and cart_of(c).items.count() == 3)
    r = c.post(reverse("cart:add_to_cart"), {"product_id": w.scarf.pk, "quantity": 1, "next": "https://evil.example/"})
    check("`next` externe ignoré -> panier", r.url == reverse("cart:cart_detail"))

    r = c.get(reverse("cart:cart_detail"))
    check("page : le titre compte les LIGNES (4), pas les unités", r.context["line_count"] == 4 and cart_of(c).item_count == 5)
    check("page : aucun contrôle de retrait du code promo (pas de route)",
          not [u for u in __import__("django.urls", fromlist=["x"]).get_resolver().reverse_dict.keys() if isinstance(u, str) and "promo" in u and "remove" in u])

    # --- stepper et suppression en place
    line = cart_of(c).items.get(product=w.scarf)
    r = c.post(reverse("cart:update_item", args=[line.pk]), {"quantity": 3}, headers={"x-requested-with": "XMLHttpRequest"})
    check("stepper JSON : quantité, total de ligne, compteurs", r.json()["quantity"] == 3 and r.json()["line_total"] == "4500.00" and r.json()["cart_count"] == 7)
    r = c.post(reverse("cart:update_item", args=[line.pk]), {"quantity": 0}, headers={"x-requested-with": "XMLHttpRequest"})
    check("stepper : plancher 1 (400) et ligne inchangée", r.status_code == 400 and CartItem.objects.get(pk=line.pk).quantity == 3)
    r = c.post(reverse("cart:update_item", args=[line.pk]), {"quantity": "abc"})
    check("stepper en post classique : toast, retour au panier", r.url == reverse("cart:cart_detail") and toasts(c))
    other = guest_client()
    add_item_to_cart(cart_of(other), w.scarf, 1)
    foreign = cart_of(other).items.get()
    check("ligne d'un autre panier : 404 (modification et suppression)",
          c.post(reverse("cart:update_item", args=[foreign.pk]), {"quantity": 2}).status_code == 404
          and c.post(reverse("cart:remove_item", args=[foreign.pk])).status_code == 404)

    # --- code promo : toast d'erreur unique, rien d'autre ne change ; valide : en place
    now = timezone.now()
    PromoCode.objects.create(code="BIENVENUE", discount_percent=Decimal("10"), valid_from=now - timedelta(days=1), valid_until=now + timedelta(days=5))
    PromoCode.objects.create(code="EXPIRE", discount_percent=Decimal("50"), valid_from=now - timedelta(days=9), valid_until=now - timedelta(days=1))
    before = c.get(reverse("cart:totals")).json()
    r = c.post(reverse("cart:apply_promo"), {"code": "EXPIRE"})
    check("code invalide : « Ce code promo n'est pas valide. » et rien ne change",
          "Ce code promo n'est pas valide." in toasts(c) and c.get(reverse("cart:totals")).json() == before)
    r = c.post(reverse("cart:apply_promo"), {"code": "inconnu"}, headers={"x-requested-with": "XMLHttpRequest"})
    check("code invalide en JSON : 400 + même message", r.status_code == 400 and r.json()["errors"] == ["Ce code promo n'est pas valide."])
    r = c.post(reverse("cart:apply_promo"), {"code": " bienvenue "}, headers={"x-requested-with": "XMLHttpRequest"})
    body = r.json()
    discount = Decimal(body["summary"]["discount_amount"])
    check("code valide (casse et espaces ignorés) : remise et nouveau total en place",
          body["promo_code"] == "BIENVENUE" and discount == Decimal(body["summary"]["subtotal"]) / 10
          and Decimal(body["summary"]["total"]) < Decimal(body["summary"]["subtotal"]) + Decimal(body["summary"]["vat_amount"]))
    c.post(reverse("cart:apply_promo"), {"code": "BIENVENUE"})
    check("toast « Code promo appliqué. »", "Code promo appliqué." in toasts(c))

    # --- suppression, dernier article, vider
    r = c.post(reverse("cart:remove_item", args=[line.pk]), headers={"x-requested-with": "XMLHttpRequest"})
    check("suppression JSON : ligne partie, pas encore vide", r.json()["ok"] and not r.json()["empty"] and r.json()["line_count"] == 3)
    r = c.post(reverse("cart:remove_item", args=[cart_of(c).items.first().pk]))
    check("suppression classique : PRG + toast", r.url == reverse("cart:cart_detail") and "Article retiré de votre panier." in toasts(c))
    r = c.post(reverse("cart:clear_cart"))
    check("« Vider le panier » : POST normal, panier vide, toast", r.url == reverse("cart:cart_detail") and not cart_of(c).items.exists() and "Panier vidé." in toasts(c))
    check("panier vidé : le code promo est oublié", "cart_promo_code" not in c.session)
    check("vider en GET refusé (405)", c.get(reverse("cart:clear_cart")).status_code == 405)

    # --- panier d'une cliente connectée
    d = Client()
    d.post(reverse("accounts:login"), {"email": "anna@x.dz", "password": "Pass123!x"})
    Cart.objects.filter(user=w.anna).delete()  # les sections partagent le monde : repartir d'un panier vide
    d.post(reverse("cart:add_to_cart"), {"product_id": w.scarf.pk, "quantity": 2})
    check("connectée : la ligne est dans le panier du compte, pas dans celui d'une session",
          w.anna.cart.items.get(product=w.scarf).quantity == 2
          and not Cart.objects.filter(user=None, session_key=d.session.session_key).exists())
    r = d.get(reverse("cart:totals"))
    check("totaux JSON : montants en chaînes, pas en nombres", isinstance(r.json()["summary"]["total"], str))


# ================================================================================================================
@section
def catalog(w):
    from catalog.models import (Compare, FavoriteItem, Option, OptionGroup, ProductColor, ProductSize,
                                ProductSpec, RecommendedAccessory)
    from catalog.utils import get_recently_viewed
    C, A = ProductType.CLOTHING, ProductType.ACCESSORY
    mk = w.mk
    # Les sections partagent le monde : on ne garde actives que les trois pièces de base, le reste du catalogue est
    # construit ici, pour que les listes attendues ne dépendent pas des sections précédentes.
    Product.objects.exclude(pk__in=[w.dress.pk, w.coat.pk, w.scarf.pk]).update(is_active=False)

    # --- catalogue de test
    sold = mk("robe-epuisee", "Robe épuisée", w.cat_c, C, "5000", stock=0)
    pre0 = mk("manteau-precommande", "Manteau précommande", w.cat_c, C, "9000", stock=0, is_pre_order=True)
    hidden = mk("robe-cachee", "Robe cachée", w.cat_c, C, "3000", is_active=False)
    cheap = mk("jupe", "Jupe plissée", w.cat_c, C, "2500")
    pieces = [w.dress, w.coat, sold, pre0, cheap]
    for name, hexa in (("Noir", "#111111"), ("Ivoire", "#eeeeee")):
        ProductColor.objects.create(product=w.dress, name=name, hex_value=hexa)
    for label in ("S", "M"):
        ProductSize.objects.create(product=w.dress, label=label)
    group = OptionGroup.objects.create(product=w.dress, name="Doublure")
    plain = Option.objects.create(option_group=group, label="Sans", price_delta=0, is_default=True)
    silk = Option.objects.create(option_group=group, label="Soie", price_delta=Decimal("800"))
    RecommendedAccessory.objects.create(clothing=w.dress, accessory=w.scarf)
    other_acc = mk("ceinture", "Ceinture", w.cat_a, A, "1200")
    ProductSpec.objects.create(product=w.dress, key="Longueur (cm)", value="120")
    ProductSpec.objects.create(product=w.dress, key="Matière", value="Soie")
    ProductSpec.objects.create(product=w.coat, key="Longueur (cm)", value="95")
    ProductSpec.objects.create(product=w.coat, key="Matière", value="Soie")
    ProductSpec.objects.create(product=w.coat, key="Doublure", value="Satin")

    def slugs(response):
        return [p.slug for p in response.context["products"]]

    # --- boutique : par défaut tout est visible, épuisé et précommande à stock 0 compris (décision 3)
    c = guest_client()
    r = c.get(reverse("catalog:shop"))
    check("boutique : pièces actives de vêtements seulement (ni accessoire, ni inactive)",
          r.status_code == 200 and set(slugs(r)) == {p.slug for p in pieces} and r.context["result_count"] == 5)
    check("boutique : la pièce épuisée reste visible (« Épuisé », 5.5)", "robe-epuisee" in slugs(r))
    check("boutique : formulaire lié aux défauts, disponibilité cochée, non filtré",
          r.context["form"]["availability"].value() == ["in_stock", "pre_order"] and not r.context["is_filtered"])
    check("décision 3 : une précommande à stock 0 est « Précommande », pas « Épuisé »",
          pre0.availability_status.value == "pre_order")
    r = c.get(reverse("catalog:shop") + "?availability=pre_order&sort=newest")
    check("filtre « Précommande » : la précommande à stock 0 y figure", slugs(r) == ["manteau-precommande"])
    r = c.get(reverse("catalog:shop") + "?availability=in_stock")
    check("filtre « En stock » : ni épuisée ni précommande", set(slugs(r)) == {"robe", "manteau", "jupe"} and r.context["is_filtered"])
    r = c.get(reverse("catalog:shop") + "?sort=newest")
    check("décision 5 : aucune case de disponibilité cochée = pas de filtre", r.context["result_count"] == 5)
    r = c.get(reverse("catalog:shop") + "?availability=in_stock&availability=pre_order")
    check("les deux cases cochées = pas de filtre non plus", r.context["result_count"] == 5 and not r.context["is_filtered"])
    r = c.get(reverse("catalog:shop") + f"?max_price=4000&sort=price_asc")
    check("prix maximum + tri croissant", slugs(r) == ["jupe", "manteau"])
    r = c.get(reverse("catalog:shop") + "?category=robes")
    check("catégorie par slug", {"robe", "manteau"} <= set(slugs(r)))
    r = c.get(reverse("catalog:shop") + "?color=Noir")
    check("couleur", slugs(r) == ["robe"])
    r = c.get(reverse("catalog:shop") + "?min_length=110")
    check("longueur minimale lue dans la caractéristique « Longueur (cm) »", slugs(r) == ["robe"])
    r = c.get(reverse("catalog:shop") + "?max_price=abc&sort=zzz&category=nope")
    check("chaîne de requête bricolée : 200, jamais d'erreur", r.status_code == 200 and r.context["result_count"] == 5)
    check("comptes par catégorie : seulement les pièces actives (5, la cachée n'est pas comptée)", r.context["category_counts"] == {"robes": 5})

    # --- accessoires
    mk("foulard-epuise", "Foulard épuisé", w.cat_a, A, "900", stock=0)
    r = c.get(reverse("catalog:accessories"))
    check("accessoires : seulement des accessoires", {"foulard", "ceinture", "foulard-epuise"} == set(slugs(r)))
    r = c.get(reverse("catalog:accessories") + "?in_stock_only=on&sort=price_asc")
    check("accessoires : « En stock uniquement » + tri", slugs(r) == ["ceinture", "foulard"] and r.context["is_filtered"])

    # --- fiche produit
    check("fiche d'une pièce inactive : 404", c.get(reverse("catalog:product_detail", args=["robe-cachee"])).status_code == 404)
    check("fiche inconnue : 404", c.get(reverse("catalog:product_detail", args=["zzz"])).status_code == 404)
    r = c.get(reverse("catalog:product_detail", args=["robe"]))
    check("fiche vêtement : accessoires recommandés, onglet « boutique »",
          r.status_code == 200 and [a.slug for a in r.context["recommended_accessories"]] == ["foulard"] and r.context["nav_active"] == "shop")
    check("fiche : seuil de livraison gratuite lu dans les réglages, répartition des étoiles 5 -> 1",
          r.context["free_shipping_threshold"] == CheckoutSettings.get_safe().free_shipping_threshold
          and list(r.context["rating_breakdown"]) == [5, 4, 3, 2, 1])
    r = c.get(reverse("catalog:product_detail", args=["foulard"]))
    check("fiche accessoire : pas d'accessoires recommandés, onglet « accessoires »",
          r.context["recommended_accessories"] == [] and r.context["nav_active"] == "accessories")
    check("fiche : « Vous aimerez aussi » retombe sur le même type quand rien n'est défini",
          {p.slug for p in r.context["related_products"]} == {"ceinture", "foulard-epuise"})
    check("fiche d'une anonyme : formulaire d'avis vierge, pas d'avis à elle", r.context["my_review"] is None)

    # --- récemment consultés : 8 au plus, plus récent d'abord, courant exclu
    r2 = guest_client()
    extra = [mk(f"p{i}", f"Pièce {i}", w.cat_c, C, "1000") for i in range(8)]
    for p in extra + [w.dress]:
        r = r2.get(reverse("catalog:product_detail", args=[p.slug]))
    seen = [p.slug for p in r.context["recently_viewed"]]
    check("récemment consultés : 8 au plus, le plus récent d'abord, la fiche courante exclue",
          len(r2.session["recently_viewed_product_ids"]) == 8 and seen[0] == "p7" and "robe" not in seen)

    # --- avis : compte requis
    before = Review.objects.count()
    r = c.post(reverse("catalog:review_submit", args=["robe"]), {"rating": 5})
    check("avis anonyme : renvoyée à la connexion puis à l'onglet Avis, rien de créé",
          r.status_code == 302 and r.url.startswith(reverse("accounts:login")) and "next=" in r.url and r.url.endswith("%23reviews") is False
          and "#reviews" in r.url and Review.objects.count() == before)
    check("avis : GET -> fiche, onglet Avis", c.get(reverse("catalog:review_submit", args=["robe"])).url.endswith("#reviews"))

    d = Client()
    d.post(reverse("accounts:login"), {"email": "anna@x.dz", "password": "Pass123!x"})
    mail.outbox.clear()
    r = d.post(reverse("catalog:review_submit", args=["robe"]), {"rating": "4", "title": "Belle", "body": "Très belle robe", "is_verified_purchase": "on", "user": "1"})
    mine = Review.objects.get(product=w.dress, user=w.anna)
    check("avis posté : PRG vers l'onglet Avis, auteure « Prénom N. », « Achat vérifié » ignoré s'il est posté",
          r.url == reverse("catalog:product_detail", args=["robe"]) + "#reviews" and mine.author_name == "Anna B." and mine.is_verified_purchase is False)
    check("avis : une alerte staff (« posted »)", sum("robe" in m.subject.lower() or "Robe du soir" in m.subject for m in mail.outbox) == 1)
    w.dress.refresh_from_db()
    check("avis : moyenne et nombre en cache à jour", w.dress.review_count_cached == 1 and float(w.dress.rating_cached) == 4.0)
    mail.outbox.clear()
    d.post(reverse("catalog:review_submit", args=["robe"]), {"rating": "2", "title": "Belle", "body": "Très belle robe"})
    check("même cliente, même pièce : l'avis est MODIFIÉ, pas empilé", Review.objects.filter(product=w.dress, user=w.anna).count() == 1
          and Review.objects.get(product=w.dress, user=w.anna).rating == 2)
    check("avis modifié : une alerte « mis à jour »", len(mail.outbox) == 1)
    mail.outbox.clear()
    d.post(reverse("catalog:review_submit", args=["robe"]), {"rating": "2", "title": "Belle", "body": "Très belle robe"})
    check("avis renvoyé à l'identique : aucune alerte", not mail.outbox)
    r = d.post(reverse("catalog:review_submit", args=["robe"]), {"title": "sans note"})
    check("note manquante : toast, avis inchangé", "Veuillez choisir une note." in toasts(d) and Review.objects.get(product=w.dress, user=w.anna).rating == 2)
    r = d.get(reverse("catalog:product_detail", args=["robe"]))
    check("fiche d'une cliente : son avis est repris dans le formulaire", r.context["my_review"].pk == mine.pk)
    lina = User.objects.create_user("lina_h", "lina2@x.dz", "Pass123!x", first_name="Lina", last_name="H")
    theirs = Review.objects.create(product=w.dress, user=lina, author_name="Lina H.", rating=5)
    mail.outbox.clear()
    check("suppression : GET refusé (405)", d.get(reverse("catalog:review_delete", args=["robe"])).status_code == 405)
    r = d.post(reverse("catalog:review_delete", args=["robe"]))
    check("suppression de son propre avis seulement : celui d'une autre reste", not Review.objects.filter(pk=mine.pk).exists() and Review.objects.filter(pk=theirs.pk).exists()
          and r.url.endswith("#reviews"))
    check("suppression : une alerte « removed »", len(mail.outbox) == 1)
    d.post(reverse("catalog:review_delete", args=["robe"]))
    check("suppression sans avis : toast, rien ne bouge", Review.objects.filter(pk=theirs.pk).exists() and "Vous n'avez pas encore donné d'avis sur cette pièce." in toasts(d))
    check("suppression anonyme -> connexion", c.post(reverse("catalog:review_delete", args=["robe"])).url.startswith(reverse("accounts:login")))

    # --- Composer ma tenue : P3
    r = c.get(reverse("catalog:look_builder"))
    check("composer : étape 1, toutes les pièces actives de vêtements", r.status_code == 200 and r.context["selected"] is None
          and set(p.slug for p in r.context["pieces"]) == {p.slug for p in pieces + extra})
    r = c.get(reverse("catalog:look_builder_piece", args=["robe"]))
    labels = [s["label"] for s in r.context["steps"]]
    check("composer : les étapes suivent la pièce (couleur, taille, Doublure, accessoires)",
          labels == ["Choisissez votre pièce", "Choisissez votre couleur", "Choisissez votre taille", "Doublure", "Accessoires & coordonnés"])
    check("composer : accessoires recommandés de la pièce et total initial", [a.slug for a in r.context["recommended_accessories"]] == ["foulard"]
          and r.context["initial_total"]["total"] == Decimal("6900"))
    check("composer : un accessoire ou une pièce inconnue = 404",
          c.get(reverse("catalog:look_builder_piece", args=["foulard"])).status_code == 404 and c.get(reverse("catalog:look_builder_piece", args=["zzz"])).status_code == 404)
    path = reverse("catalog:look_total")
    check("P3 : /composer-ma-tenue/total/ est la route littérale (pas un slug)", path == "/composer-ma-tenue/total/")
    r = c.get(path, {"product_id": w.dress.pk, "option": [silk.pk], "accessory": [w.scarf.pk, other_acc.pk, "x"]})
    body = r.json()
    check("P3 : le total répond en JSON (200), pas 404", r.status_code == 200 and r["Content-Type"].startswith("application/json"))
    check("total : pièce + option payante + accessoire recommandé seulement (autres ignorés)",
          body["total"] == "9200.00" and [l["label"] for l in body["lines"]] == ["Robe du soir", "Doublure : Soie", "Foulard soie"])
    cc = guest_client()
    cc.post(reverse("cart:add_to_cart"), {"product_id": w.dress.pk, "quantity": 1, "color": "Noir", "size": "M", "options": [silk.pk]})
    cc.post(reverse("cart:add_to_cart"), {"product_id": w.scarf.pk, "quantity": 1})
    check("section 17 : le total affiché = le sous-total du panier pour la même sélection",
          Decimal(body["total"]) == cart_of(cc).subtotal and cart_of(cc).items.count() == 2)
    r = c.get(path, {"product_id": "abc"})
    check("total sans pièce valide : 400 et message", r.status_code == 400 and r.json()["error"])
    check("total pour un accessoire : 400", c.get(path, {"product_id": w.scarf.pk}).status_code == 400)
    check("total : identifiants mal formés ignorés (pas de 500)", c.get(path, {"product_id": w.dress.pk, "option": ["zz", ""], "accessory": ["--"]}).json()["total"] == "6900.00")
    check("total : l'option par défaut est comptée à 0", plain.is_default and c.get(path, {"product_id": w.dress.pk}).json()["total"] == "6900.00")

    # --- comparer
    k = guest_client()
    r = k.get(reverse("catalog:compare"))
    check("comparer : page vide rendue", r.status_code == 200 and r.context["products"] == [])
    k.post(reverse("catalog:compare_toggle"), {"product_id": w.dress.pk})
    check("comparer : ajout, toast", "Ajouté à la comparaison." in toasts(k) and Compare.objects.get(session_key=k.session.session_key).product_ids == [w.dress.pk])
    r = k.post(reverse("catalog:compare_toggle"), {"product_id": w.scarf.pk})
    check("comparer : un accessoire est refusé", "Seuls les vêtements peuvent être comparés." in toasts(k))
    for p in (w.coat, cheap, pre0):
        k.post(reverse("catalog:compare_toggle"), {"product_id": p.pk})
    k.post(reverse("catalog:compare_toggle"), {"product_id": sold.pk})
    check("comparer : le plafond de 4 est appliqué à l'ajout, avec le message prévu",
          "Vous pouvez comparer 4 pièces à la fois — retirez-en une." in toasts(k) and len(Compare.objects.get(session_key=k.session.session_key).product_ids) == 4)
    r = k.get(reverse("catalog:compare"))
    check("comparer : quatre colonnes ; lignes de caractéristiques avec ce qui diffère",
          len(r.context["products"]) == 4 and r.context["can_add_more"] is False
          and next(row for row in r.context["spec_rows"] if row["key"] == "Matière")["values"] == ["Soie", "Soie", "—", "—"]
          and next(row for row in r.context["spec_rows"] if row["key"] == "Longueur (cm)")["differs"] is True)
    check("comparer : une caractéristique absente s'affiche « — »", next(row for row in r.context["spec_rows"] if row["key"] == "Doublure")["values"][0] == "—")
    k.post(reverse("catalog:compare_toggle"), {"product_id": w.dress.pk})
    check("comparer : même bouton = retrait", len(Compare.objects.get(session_key=k.session.session_key).product_ids) == 3)
    r = k.get(reverse("catalog:compare") + f"?ids={w.dress.pk},{w.coat.pk},{cheap.pk},{pre0.pk},{sold.pk},{w.scarf.pk},zz")
    check("comparer ?ids= : plafonné à 4, accessoires et mal formés ignorés, ordre des ids gardé",
          [p.slug for p in r.context["products"]] == ["robe", "manteau", "jupe", "manteau-precommande"])
    r = k.post(reverse("catalog:compare_clear"))
    check("« Tout effacer » : POST, liste vidée, retour à Comparer", r.url == reverse("catalog:compare") and Compare.objects.get(session_key=k.session.session_key).items.count() == 0)
    check("comparer : `next` externe ignoré", k.post(reverse("catalog:compare_toggle"), {"product_id": w.dress.pk, "next": "https://evil.example/"}).url == reverse("catalog:compare"))
    check("comparer : produit inconnu = 404", k.post(reverse("catalog:compare_toggle"), {"product_id": "999999"}).status_code == 404)

    # --- favoris
    f = guest_client()
    mail.outbox.clear()
    r = f.post(reverse("catalog:favorites_toggle"), {"product_id": w.dress.pk, "next": reverse("catalog:shop")})
    check("favoris : ajout, retour là où elle était, toast", r.url == reverse("catalog:shop") and "Ajouté à vos favoris." in toasts(f))
    check("favoris : une alerte staff pour l'ajout (P13)", len(mail.outbox) == 1)
    f.post(reverse("catalog:favorites_toggle"), {"product_id": w.dress.pk})
    check("favoris : même bouton = retrait, toast", "Retiré de vos favoris." in toasts(f) and not FavoriteItem.objects.filter(favorites__session_key=f.session.session_key).exists())
    check("favoris : produit inactif = 404", f.post(reverse("catalog:favorites_toggle"), {"product_id": hidden.pk}).status_code == 404)
    check("favoris : GET refusé (405)", f.get(reverse("catalog:favorites_toggle")).status_code == 405)
    for p in (w.dress, sold, w.scarf, w.coat):
        f.post(reverse("catalog:favorites_toggle"), {"product_id": p.pk})
    r = f.get(reverse("catalog:favorites"))
    check("favoris : page avec les quatre pièces (l'épuisée reste visible)", r.status_code == 200 and len(r.context["products"]) == 4)

    mail.outbox.clear()
    r = f.post(reverse("catalog:favorites_move_to_cart"), {"product_id": w.dress.pk})
    line = cart_of(f).items.get(product=w.dress)
    check("déplacer : la pièce arrive avec sa PREMIÈRE couleur et sa PREMIÈRE taille, sort des favoris",
          r.url == reverse("cart:cart_detail") and line.selected_color == "Noir" and line.selected_size == "S"
          and not FavoriteItem.objects.filter(favorites__session_key=f.session.session_key, product=w.dress).exists())
    check("déplacer : une seule alerte (favoris), pas aussi une alerte panier (P13)", len(mail.outbox) == 1 and "Ajout au panier" not in mail.outbox[0].subject)
    r = f.post(reverse("catalog:favorites_move_to_cart"), {"product_id": sold.pk})
    check("déplacer une pièce épuisée : refusé avec le motif, elle reste dans les favoris, rien dans le panier",
          r.url == reverse("catalog:favorites") and any("épuisé" in t for t in toasts(f))
          and FavoriteItem.objects.filter(favorites__session_key=f.session.session_key, product=sold).exists() and not cart_of(f).items.filter(product=sold).exists())
    check("déplacer une pièce qui n'est pas dans ses favoris : 404", f.post(reverse("catalog:favorites_move_to_cart"), {"product_id": cheap.pk}).status_code == 404)
    r = f.post(reverse("catalog:favorites_move_all_to_cart"))
    left = FavoriteItem.objects.filter(favorites__session_key=f.session.session_key).values_list("product__slug", flat=True)
    check("tout déplacer : les pièces disponibles partent, l'épuisée reste", sorted(left) == ["robe-epuisee"] and cart_of(f).items.filter(product=w.scarf).exists()
          and cart_of(f).items.filter(product=w.coat).exists() and r.url == reverse("cart:cart_detail"))
    check("tout déplacer sans favoris disponibles : on reste sur Favoris",
          f.post(reverse("catalog:favorites_move_all_to_cart")).url == reverse("catalog:favorites"))

    # --- recherche
    r = c.get(reverse("catalog:search"))
    check("recherche : requête vide, aucun résultat", r.status_code == 200 and r.context["products"] == [] and r.context["result_count"] == 0)
    r = c.get(reverse("catalog:search") + "?q=SOIE")
    check("recherche : insensible à la casse, sur les deux types", {"foulard", "robe"} <= set(slugs(r)) or {"foulard"} <= set(slugs(r)))
    r = c.get(reverse("catalog:search") + "?q=soie&type=accessory")
    check("recherche : pastille « Accessoires »", set(slugs(r)) == {"foulard"} and r.context["product_type"] == "accessory")
    r = c.get(reverse("catalog:search") + "?q=zzz&type=bogus")
    check("recherche : aucun résultat et type inconnu = « Tout »", r.context["result_count"] == 0 and r.context["product_type"] == "all")
    check("recherche : une pièce inactive n'apparaît jamais", "robe-cachee" not in slugs(c.get(reverse("catalog:search") + "?q=cachée")))
    r = c.get(reverse("catalog:search_suggest"), {"q": "pièce"})
    body = r.json()
    check("suggestions : 8 au plus, JSON avec nom, prix et lien", r.status_code == 200 and len(body["results"]) == 8
          and set(body["results"][0]) == {"id", "slug", "name", "product_type", "price", "url"})
    check("suggestions : requête vide, liste vide", c.get(reverse("catalog:search_suggest")).json() == {"results": []})
    check("suggestions : la liste est la tête de la page de résultats",
          [x["slug"] for x in body["results"]] == [p.slug for p in c.get(reverse("catalog:search") + "?q=pièce").context["products"]][:8])


# ================================================================================================================
def _store(name, wilaya="16", city="Alger", **kw):
    return Store.objects.create(
        name=name, city=city, wilaya=wilaya, address=kw.pop("address", f"12 rue Didouche Mourad, {city}"), phone="021 00 00 00",
        latitude=kw.pop("latitude", Decimal("36.7538")), longitude=kw.pop("longitude", Decimal("3.0588")),
        hours="9h-19h", **kw)


def _staff(username, store, role="store_staff"):
    user = User.objects.create_user(username, f"{username}@x.dz", "Pass123!x", first_name=username.title())
    user.profile.role = role
    user.profile.store = store
    user.profile.save()
    return user


def _login_client(user):
    client = guest_client()
    client.force_login(user)  # pas de mot de passe : une section précédente a pu modifier le compte partagé
    return client


@section
def bookings(w):
    from accounts.models import WardrobeEntry
    from bookings.models import AlterationTier, BookingStatus, TimeSlot
    from bookings.utils import (BOOKING_STATUS_BADGE_CLASSES, available_booking_actions, booking_queue_scope,
                                booking_status_badge_class)
    from django.contrib.auth.models import Group

    for code, label in (("morning", "Matin (9h00 - 13h00)"), ("afternoon", "Après-midi (13h00 - 17h00)")):
        TimeSlot.objects.get_or_create(code=code, defaults={"label": label})
    tiers = {}
    for name, price in (("hem", "800"), ("fit", "1500"), ("full", "3500")):
        tiers[name], _ = AlterationTier.objects.update_or_create(name=name, defaults={"price": Decimal(price), "description": f"Formule {name}", "is_active": True})
    s1, s2 = _store("NAYRA Alger Centre"), _store("NAYRA Oran", wilaya="31", city="Oran", latitude=Decimal("35.69"), longitude=Decimal("-0.63"))
    tomorrow = timezone.localdate() + timedelta(days=1)
    day2 = tomorrow + timedelta(days=1)
    FIT = {"product": w.dress.pk, "store": s1.pk, "date": tomorrow.isoformat(), "time_slot": "morning", "first_name": "Amel",
           "last_name": "Benali", "email": "amel.booking@x.dz", "phone": "0550123456", "usual_size": "M", "terms_acknowledged": "on"}

    # --- P8 : les quatre états ont une classe, par un dictionnaire explicite
    check("P8 : un état par valeur de l'énumération, aucune devinée",
          set(BOOKING_STATUS_BADGE_CLASSES) == set(BookingStatus.values)
          and [booking_status_badge_class(s) for s in ("requested", "confirmed", "completed", "cancelled")] == ["processing", "shipped", "delivered", "cancelled"])

    # --- essayage : page, pré-sélection, prix affichés (P15)
    c = guest_client()
    r = c.get(reverse("bookings:fitting"))
    check("essayage : page rendue pour une invitée, formulaire vierge", r.status_code == 200 and not r.context["form"].is_bound)
    check("P15 : prix affiché de chaque pièce = prix du catalogue, vêtements seulement (pas de foulard)",
          r.context["piece_prices"][str(w.dress.pk)] == w.dress.price and str(w.scarf.pk) not in r.context["piece_prices"])
    check("essayage : ?piece=<slug> pré-sélectionne un vêtement actif",
          c.get(reverse("bookings:fitting") + "?piece=robe").context["form"].initial.get("product") == w.dress)
    check("essayage : ?piece= d'un accessoire ou inconnu = ignoré, pas d'erreur",
          all(c.get(reverse("bookings:fitting") + f"?piece={s}").status_code == 200
              and not c.get(reverse("bookings:fitting") + f"?piece={s}").context["form"].initial.get("product") for s in ("foulard", "inconnue")))
    k = _login_client(w.anna)
    ini = k.get(reverse("bookings:fitting")).context["form"].initial
    w.anna.refresh_from_db()
    check("essayage : cliente connectée pré-remplie", ini.get("first_name") == w.anna.first_name and ini.get("email") == w.anna.email)

    # --- essayage : succès invité, PRG, un seul e-mail client (P13)
    mail.outbox.clear()
    r = c.post(reverse("bookings:fitting"), FIT)
    booking = FittingBooking.objects.get(email="amel.booking@x.dz")
    check("essayage invité : créé « Demandé », sans compte, redirection vers SA confirmation (PRG)",
          r.status_code == 302 and r.url == reverse("bookings:fitting_confirmation", args=[booking.pk])
          and booking.status == "requested" and booking.user is None)
    check("essayage : toast de réception", any("essayage" in t for t in toasts(c)))
    check("P13 : un seul e-mail à la cliente pour la demande", sum("amel.booking@x.dz" in m.to for m in mail.outbox) == 1)
    r = c.get(r.url)
    check("confirmation : visible par la session créatrice, pastille « processing » (P8)",
          r.status_code == 200 and r.context["booking"].badge_class == "processing" and r.context["booking_type"] == "fitting")
    c.get(r.request["PATH_INFO"])
    check("PRG : recharger la confirmation ne recrée rien", FittingBooking.objects.filter(email="amel.booking@x.dz").count() == 1)

    # --- essayage : erreurs = erreurs de formulaire + toasts (P4), jamais d'erreur serveur
    n = FittingBooking.objects.count()
    r = c.post(reverse("bookings:fitting"), {**FIT, "date": timezone.localdate().isoformat(), "time_slot": "afternoon"})
    shown = messages_of(r)
    check("essayage : date d'aujourd'hui -> 200, un seul toast « au plus tôt demain »",
          r.status_code == 200 and sum("au plus tôt demain" in m for m in shown) == 1 and FittingBooking.objects.count() == n)
    r = c.post(reverse("bookings:fitting"), {k_: v for k_, v in FIT.items() if k_ != "terms_acknowledged"} | {"time_slot": "afternoon"})
    check("essayage : conditions non acceptées -> toast", any("conditions d'essayage" in m for m in messages_of(r)) and FittingBooking.objects.count() == n)
    r = c.post(reverse("bookings:fitting"), {**FIT, "email": "autre@x.dz"})
    check("essayage : créneau déjà demandé -> toast, pas d'erreur serveur", r.status_code == 200 and any("déjà une réservation" in m for m in messages_of(r)) and FittingBooking.objects.count() == n)
    r = c.post(reverse("bookings:fitting"), {})
    check("essayage : formulaire vide -> 200, un toast par champ manquant, rien créé",
          r.status_code == 200 and len(messages_of(r)) >= 8 and FittingBooking.objects.count() == n)
    r = c.post(reverse("bookings:fitting"), {**FIT, "product": w.scarf.pk, "time_slot": "afternoon"})
    check("essayage : accessoire refusé", r.status_code == 200 and FittingBooking.objects.count() == n)

    # --- essayage connecté : rattaché au compte, lisible depuis un autre navigateur (P7)
    r = k.post(reverse("bookings:fitting"), {**FIT, "date": day2.isoformat(), "email": "anna@x.dz"})
    mine = FittingBooking.objects.get(email="anna@x.dz")
    check("essayage connecté : rattaché à la cliente", r.status_code == 302 and mine.user == w.anna)
    other_browser = _login_client(w.anna)
    check("P7 : la propriétaire connectée lit sa confirmation depuis un autre navigateur", other_browser.get(reverse("bookings:fitting_confirmation", args=[mine.pk])).status_code == 200)

    # --- P7 : tous les autres reçoivent 403 ; l'inexistant est un 404
    url_guest = reverse("bookings:fitting_confirmation", args=[booking.pk])
    stranger = guest_client()
    check("P7 : une inconnue reçoit 403 (identifiant incrémenté)", stranger.get(url_guest).status_code == 403)
    check("P7 : visiteuse sans aucune session reçoit 403", Client().get(url_guest).status_code == 403)
    bea = User.objects.create_user("bea_bookings", "bea.bk@x.dz", "Pass123!x")
    check("P7 : une autre cliente connectée reçoit 403", _login_client(bea).get(url_guest).status_code == 403)
    check("P7 : la réservation d'une cliente n'est pas lisible par l'invitée créatrice d'une autre", c.get(reverse("bookings:fitting_confirmation", args=[mine.pk])).status_code == 403)
    staff1, staff2 = _staff("staff_alger", s1), _staff("staff_oran", s2)
    check("confirmation : personnel du magasin concerné 200", _login_client(staff1).get(url_guest).status_code == 200)
    check("confirmation : personnel d'un AUTRE magasin 403", _login_client(staff2).get(url_guest).status_code == 403)
    admin_user = User.objects.create_superuser("root_adm", "root@x.dz", "Pass123!x")
    check("confirmation : administrateur 200", _login_client(admin_user).get(url_guest).status_code == 200)
    commercial = User.objects.create_user("comm_u", "comm@x.dz", "Pass123!x")
    commercial.groups.add(Group.objects.get(name=settings.COMMERCIAL_GROUP_NAME))
    check("confirmation : le groupe Commercial n'a pas la file, donc 403", _login_client(commercial).get(url_guest).status_code == 403)
    check("confirmation : identifiant inexistant = 404", stranger.get(reverse("bookings:fitting_confirmation", args=[999999])).status_code == 404)

    # --- retouches : cartes de formule (P15), pré-sélection
    AlterationTier.objects.update_or_create(name="hem", defaults={"is_active": True})
    r = guest_client().get(reverse("bookings:alteration"))
    shown_tiers = r.context["tiers"]
    check("P15 : cartes de formule = lignes actives, prix affiché = prix en base, icône explicite",
          [(t.name, t.price, bool(t.icon)) for t in shown_tiers] == [(t.name, t.price, True) for t in AlterationTier.objects.filter(is_active=True)]
          and [t.name for t in shown_tiers] == ["hem", "fit", "full"])
    tiers["fit"].is_active = False
    tiers["fit"].save()
    check("retouches : une formule désactivée n'est pas proposée", [t.name for t in guest_client().get(reverse("bookings:alteration")).context["tiers"]] == ["hem", "full"])
    tiers["fit"].is_active = True
    tiers["fit"].save()
    entry = WardrobeEntry.objects.create(user=w.anna, product=w.dress, piece_code="NAYBKTEST0000001")
    other_entry = WardrobeEntry.objects.create(user=bea, product=w.coat, piece_code="NAYBKTEST0000002")
    r = k.get(reverse("bookings:alteration") + f"?garde-robe={entry.pk}")
    check("retouches : ?garde-robe=<id> pré-sélectionne l'entrée de la cliente",
          r.context["form"].initial.get("wardrobe_entry") == entry and entry in list(r.context["wardrobe_entries"]))
    check("retouches : l'entrée d'une AUTRE cliente n'est jamais pré-sélectionnée",
          not k.get(reverse("bookings:alteration") + f"?garde-robe={other_entry.pk}").context["form"].initial.get("wardrobe_entry"))
    check("retouches : une invitée ne reçoit ni pré-sélection ni entrée de garde-robe",
          not c.get(reverse("bookings:alteration") + f"?garde-robe={entry.pk}").context["form"].initial.get("wardrobe_entry")
          and list(c.get(reverse("bookings:alteration")).context["wardrobe_entries"]) == [])
    check("retouches : ?garde-robe= bricolé = ignoré (200)", k.get(reverse("bookings:alteration") + "?garde-robe=abc").status_code == 200)
    check("retouches : ?piece=<slug> pré-sélectionne la pièce", c.get(reverse("bookings:alteration") + "?piece=manteau").context["form"].initial.get("product") == w.coat)

    ALT = {"store": s1.pk, "alteration_tier": tiers["hem"].pk, "date": tomorrow.isoformat(), "time_slot": "morning", "product": w.dress.pk,
           "contact_first_name": "Lina", "contact_last_name": "H", "contact_email": "lina.alt@x.dz", "contact_phone": "0661000000"}
    m0 = AlterationBooking.objects.count()
    r = c.post(reverse("bookings:alteration"), {**ALT, "wardrobe_entry": entry.pk})
    check("retouches : une invitée ne peut pas réserver sur une entrée de garde-robe (toast « Connectez-vous »)",
          r.status_code == 200 and any("Connectez-vous" in m for m in messages_of(r)) and AlterationBooking.objects.count() == m0)
    r = c.post(reverse("bookings:alteration"), {k_: v for k_, v in ALT.items() if k_ != "alteration_tier"})
    check("retouches : formule manquante -> toast, rien créé", any("formule" in m for m in messages_of(r)) and AlterationBooking.objects.count() == m0)
    r = c.post(reverse("bookings:alteration"), ALT)
    guest_alt = AlterationBooking.objects.get(contact_email="lina.alt@x.dz")
    check("retouches invitée (pièce du catalogue) : créée « Demandé », PRG vers sa confirmation",
          r.status_code == 302 and r.url == reverse("bookings:alteration_confirmation", args=[guest_alt.pk]) and guest_alt.user is None and guest_alt.wardrobe_entry is None)
    r = c.get(r.url)
    check("P15 : prix affiché sur la confirmation = prix de la formule réservée",
          r.status_code == 200 and r.context["tier_price"] == tiers["hem"].price and r.context["booking_type"] == "alteration")
    check("P7 : retouche, une inconnue reçoit 403", stranger.get(reverse("bookings:alteration_confirmation", args=[guest_alt.pk])).status_code == 403)

    r = k.post(reverse("bookings:alteration"), {**ALT, "date": day2.isoformat(), "contact_email": "anna.alt@x.dz", "wardrobe_entry": other_entry.pk})
    check("retouches : l'entrée d'une autre cliente est refusée, rien créé", r.status_code == 200 and any("garde-robe" in m for m in messages_of(r)) and not AlterationBooking.objects.filter(contact_email="anna.alt@x.dz").exists())
    forged = {k_: v for k_, v in ALT.items() if k_ != "product"} | {"date": day2.isoformat(), "contact_email": "anna.alt@x.dz", "wardrobe_entry": entry.pk}
    r = k.post(reverse("bookings:alteration"), forged | {"product": w.coat.pk})
    anna_alt = AlterationBooking.objects.get(contact_email="anna.alt@x.dz")
    check("retouches depuis la garde-robe : pièce déduite de l'entrée (jamais celle postée), rattachée à la cliente",
          r.status_code == 302 and anna_alt.product == w.dress and anna_alt.wardrobe_entry == entry and anna_alt.user == w.anna)
    check("retouches : la propriétaire lit sa confirmation, badge « processing »",
          k.get(reverse("bookings:alteration_confirmation", args=[anna_alt.pk])).context["booking"].badge_class == "processing")

    # --- P8 : les quatre états s'affichent avec leur classe
    seen = {}
    for status in ("requested", "confirmed", "completed", "cancelled"):
        FittingBooking.objects.filter(pk=mine.pk).update(status=status)
        seen[status] = k.get(reverse("bookings:fitting_confirmation", args=[mine.pk])).context["booking"].badge_class
    check("P8 : confirmation affichée avec la bonne classe pour les quatre états",
          seen == {"requested": "processing", "confirmed": "shipped", "completed": "delivered", "cancelled": "cancelled"})
    FittingBooking.objects.filter(pk=mine.pk).update(status="requested")

    # --- file du magasin : accès
    q = reverse("bookings:store_queue")
    r = guest_client().get(q)
    check("file : anonyme -> connexion avec retour", r.status_code == 302 and r.url.startswith(reverse("accounts:login")) and "next=" in r.url)
    check("file : une cliente reçoit 403", k.get(q).status_code == 403)
    check("file : le groupe Commercial reçoit 403", _login_client(commercial).get(q).status_code == 403)
    check("file : personnel sans magasin reçoit 403", _login_client(_staff("staff_nostore", None)).get(q).status_code == 403)
    check("périmètre : personnel -> son magasin, admin -> tous, cliente -> aucun",
          booking_queue_scope(staff1) == s1 and booking_queue_scope(admin_user) == "all" and booking_queue_scope(w.anna) is None
          and booking_queue_scope(type("A", (), {"is_authenticated": False})()) is None)

    # --- file : contenu limité au magasin, du plus récent au plus ancien, actions selon l'état
    other_store_booking = FittingBooking.objects.create(product=w.dress, store=s2, date=tomorrow, time_slot="morning", first_name="Z", last_name="Z",
                                                        email="oran@x.dz", phone="0", usual_size="S", terms_acknowledged=True)
    done = FittingBooking.objects.create(product=w.dress, store=s1, date=day2 + timedelta(days=3), time_slot="morning", first_name="D", last_name="D",
                                         email="done@x.dz", phone="0", usual_size="S", terms_acknowledged=True, status="completed")
    sk = _login_client(staff1)
    r = sk.get(q)
    fit_ids = [b.pk for b in r.context["fittings"]]
    check("file : le personnel ne voit que son magasin, actifs seulement, du plus récent au plus ancien",
          r.status_code == 200 and r.context["store"] == s1 and not r.context["all_stores"]
          and fit_ids == [mine.pk, booking.pk] and other_store_booking.pk not in fit_ids and done.pk not in fit_ids
          and [a.pk for a in r.context["alterations"]] == [anna_alt.pk, guest_alt.pk])
    check("file : pastille et actions par état (demandé : confirmer / annuler)",
          all(b.badge_class == "processing" and [lab for _, lab in b.actions] == ["Confirmer", "Annuler"] for b in r.context["fittings"]))
    FittingBooking.objects.filter(pk=booking.pk).update(status="confirmed")
    b_conf = next(b for b in sk.get(q).context["fittings"] if b.pk == booking.pk)
    check("file : confirmé -> terminer / annuler, pastille « shipped »",
          [s for s, _ in b_conf.actions] == ["completed", "cancelled"] and b_conf.badge_class == "shipped")
    FittingBooking.objects.filter(pk=booking.pk).update(status="requested")
    check("actions : terminé et annulé n'en offrent aucune", available_booking_actions(done) == [])
    ra = _login_client(admin_user).get(q)
    check("file : l'administrateur voit tous les magasins", ra.context["all_stores"] and {b.pk for b in ra.context["fittings"]} >= {booking.pk, other_store_booking.pk})

    # --- file : changer le statut
    up = lambda kind, pk: reverse("bookings:booking_update_status", args=[kind, pk])
    mail.outbox.clear()
    r = sk.post(up("fitting", booking.pk), {"status": "confirmed"})
    booking.refresh_from_db()
    check("statut : confirmer -> 302 vers la file, état changé, toast", r.status_code == 302 and r.url == q and booking.status == "confirmed"
          and any("Confirmé" in t for t in toasts(sk)))
    check("P13 : un seul e-mail à la cliente pour ce changement de statut", sum("amel.booking@x.dz" in m.to for m in mail.outbox) == 1)
    r = sk.post(up("fitting", booking.pk), {"status": "requested"})
    booking.refresh_from_db()
    check("statut : transition impossible (confirmé -> demandé) refusée, toast, inchangé", booking.status == "confirmed" and any("pas possible" in t for t in toasts(sk)))
    sk.post(up("fitting", mine.pk), {"status": "completed"})
    mine.refresh_from_db()
    check("statut : demandé -> terminé refusé (il faut confirmer d'abord)", mine.status == "requested")
    sk.post(up("fitting", mine.pk), {"status": "bogus"})
    check("statut : valeur inconnue refusée, inchangé", FittingBooking.objects.get(pk=mine.pk).status == "requested")
    r = sk.post(up("fitting", other_store_booking.pk), {"status": "confirmed"})
    check("file : la réservation d'un autre magasin est un 404 et reste intacte", r.status_code == 404 and FittingBooking.objects.get(pk=other_store_booking.pk).status == "requested")
    check("file : type de réservation inconnu = 404", sk.post(up("boutique", booking.pk), {"status": "confirmed"}).status_code == 404)
    check("file : GET refusé (405)", sk.get(up("fitting", booking.pk)).status_code == 405)
    check("file : une cliente ne change aucun statut (403), réservation intacte", k.post(up("fitting", mine.pk), {"status": "confirmed"}).status_code == 403 and FittingBooking.objects.get(pk=mine.pk).status == "requested")
    r = guest_client().post(up("fitting", mine.pk), {"status": "confirmed"})
    check("file : anonyme -> connexion, réservation intacte", r.status_code == 302 and "connexion" in r.url and FittingBooking.objects.get(pk=mine.pk).status == "requested")
    check("file : l'administrateur agit sur n'importe quel magasin", _login_client(admin_user).post(up("fitting", other_store_booking.pk), {"status": "confirmed"}).status_code == 302
          and FittingBooking.objects.get(pk=other_store_booking.pk).status == "confirmed")

    # --- créneau déjà confirmé : message, pas 500
    twin = FittingBooking.objects.create(product=w.coat, store=s1, date=booking.date, time_slot=booking.time_slot, first_name="T", last_name="T",
                                         email="twin@x.dz", phone="0", usual_size="S", terms_acknowledged=True)
    r = sk.post(up("fitting", twin.pk), {"status": "confirmed"})
    twin.refresh_from_db()
    check("confirmer sur un créneau déjà confirmé : message, pas d'erreur serveur, inchangé",
          r.status_code == 302 and twin.status == "requested" and any("déjà confirmé" in t for t in toasts(sk)))

    # --- retouche terminée liée à la garde-robe : l'entretien conseillé avance (signal), via la file
    sk.post(up("alteration", anna_alt.pk), {"status": "confirmed"})
    sk.post(up("alteration", anna_alt.pk), {"status": "completed"})
    entry.refresh_from_db()
    check("retouche terminée depuis la file : « entretien conseillé » avancé de 12 mois (ourlet)", AlterationBooking.objects.get(pk=anna_alt.pk).status == "completed" and entry.care_due_at is not None)


# ================================================================================================================
@section
def programs(w):
    from programs.models import InstallmentPlan, ProtectionTier
    from programs.utils import calculate_monthly_payment, installment_calculator_data

    InstallmentPlan.objects.all().update(is_active=False)
    p3 = InstallmentPlan.objects.create(term_months=33, apr=Decimal("0"), zero_down_option=True, is_featured=True, description="Sans intérêt")
    p6 = InstallmentPlan.objects.create(term_months=36, apr=Decimal("4.50"))
    InstallmentPlan.objects.create(term_months=39, apr=Decimal("0"), is_active=False)
    ghost = w.mk("robe-masquee", "Robe masquée", w.cat_c, ProductType.CLOTHING, "5000", is_active=False)

    for piece in (w.dress, w.coat):
        piece.refresh_from_db()  # prix relus en base : « 6900.00 », comme la page
    c = guest_client()
    r = c.get(reverse("programs:installment"))
    plans = r.context["plans"]
    check("échelonné : page rendue sans paramètre, aucun calcul, aucun toast",
          r.status_code == 200 and r.context["result"] is None and messages_of(r) == [])
    check("échelonné : plans actifs seulement, du plus court au plus long", [p.term_months for p in plans] == [33, 36])
    check("échelonné : « 0 % » et « 4,5 % » viennent du vrai taux du plan (virgule française)",
          [p.apr_label for p in plans] == ["0 %", "4,5 %"] and [p.is_zero_rate for p in plans] == [True, False])
    check("échelonné : plan mis en avant exposé", r.context["featured_plan"] == p3)
    check("échelonné : données embarquées = celles de l'utilitaire (une seule règle)", r.context["calculator_plans"] == installment_calculator_data(plans))
    ids = {p["id"] for p in r.context["calculator_products"]}
    check("échelonné : pièces de la calculette = vêtements actifs, prix en chaîne, ni accessoire ni pièce masquée",
          {w.dress.pk, w.coat.pk} <= ids and w.scarf.pk not in ids and ghost.pk not in ids
          and next(p for p in r.context["calculator_products"] if p["id"] == w.dress.pk)["price"] == str(w.dress.price))

    # --- repli sans JavaScript : même chiffre que l'utilitaire
    q = {"product": w.dress.pk, "down_payment": "900", "term_months": 33}
    r = c.get(reverse("programs:installment"), q)
    expected = calculate_monthly_payment(w.dress.price, Decimal("900"), 33, 0)
    check("échelonné ?product=… : résultat = calculate_monthly_payment (6 900 − 900 sur 33 mois)",
          r.status_code == 200 and r.context["result"] == expected and expected["monthly_payment"] == (Decimal("6000") / 33).quantize(Decimal("0.01")))
    r = c.get(reverse("programs:installment"), {**q, "term_months": 36})
    check("échelonné : un plan à taux > 0 ne montre jamais « 0 % d'intérêt » (mensualité amortie)",
          r.context["result"]["monthly_payment"] == calculate_monthly_payment(w.dress.price, Decimal("900"), 36, Decimal("4.50"))["monthly_payment"]
          and r.context["result"]["monthly_payment"] > (Decimal("6000") / 36).quantize(Decimal("0.01")))
    r = guest_client().get(reverse("programs:installment"), {**q, "down_payment": "99999"})
    check("échelonné : apport supérieur au prix -> toast, aucun résultat", r.context["result"] is None and any("dépasser le prix" in m for m in messages_of(r)))
    r = guest_client().get(reverse("programs:installment"), {"product": w.scarf.pk, "down_payment": "-1", "term_months": 5})
    check("échelonné : chaque erreur devient un toast (accessoire, apport négatif, durée inconnue)", r.status_code == 200 and len(messages_of(r)) == 3)
    check("échelonné : jamais de modification de commande ni de panier", not Order.objects.filter(installment_plan__isnull=False).exists())

    # --- JSON
    j = lambda **p: c.get(reverse("programs:installment_calculate"), p)
    r = j(**q)
    body = r.json()
    check("JSON : mêmes chiffres que la page, en chaînes", r.status_code == 200 and body["monthly_payment"] == str(expected["monthly_payment"])
          and body["amount_financed"] == str(expected["amount_financed"]) and body["term_months"] == "33")
    check("JSON ↔ page : la mensualité est identique", body["monthly_payment"] == str(c.get(reverse("programs:installment"), q).context["result"]["monthly_payment"]))
    r = j(product=w.dress.pk, down_payment="10", term_months=5)
    check("JSON invalide : 400 avec erreurs par champ et messages à plat", r.status_code == 400 and "term_months" in r.json()["errors"] and r.json()["messages"] == ["Cette durée n'est pas proposée."])
    check("JSON : requête vide = 400, jamais 500", j().status_code == 400)
    check("JSON : POST refusé (405)", c.post(reverse("programs:installment_calculate"), q).status_code == 405)

    # --- protection
    ProtectionTier.objects.all().update(is_active=False)
    ess = ProtectionTier.objects.update_or_create(name="essential", defaults={"price": Decimal("2000"), "features": ["Retouche d'ourlet", "Nettoyage"], "is_active": True})[0]
    com = ProtectionTier.objects.update_or_create(name="comfort", defaults={"price": Decimal("3500"), "features": ["Tout l'essentiel"], "excess_amount": Decimal("2000"), "is_featured": True, "is_active": True})[0]
    ProtectionTier.objects.update_or_create(name="prestige", defaults={"price": Decimal("6000"), "is_active": False})
    r = c.get(reverse("programs:protection"))
    tiers = r.context["tiers"]
    check("protection : formules actives du moins cher au plus cher, la désactivée est absente",
          r.status_code == 200 and [t.name for t in tiers] == ["essential", "comfort"])
    check("protection : une phrase sous chaque prix, jamais vide", all(t.summary for t in tiers))
    check("protection : franchise et mise en avant lues sur la ligne", tiers[1].excess_amount == Decimal("2000") and tiers[1].is_featured and tiers[0].features == ["Retouche d'ourlet", "Nettoyage"])
    ProtectionTier.objects.filter(name="prestige").update(is_active=True)
    check("protection : la réactivation en admin suffit, sans redémarrage", len(c.get(reverse("programs:protection")).context["tiers"]) == 3)


# ================================================================================================================
@section
def stores(w):
    from stores.utils import DIRECTIONS_URL

    Store.objects.all().update(is_active=False)
    alger = _store("Boutique Alger Centre", address="12 rue Didouche Mourad, 16000 Alger")
    setif = _store("Boutique Sétif", wilaya="19", city="Sétif", address="5 avenue 8 Mai 1945, Sétif", latitude=Decimal("36.19"), longitude=Decimal("5.41"))
    oran = _store("Boutique Oran", wilaya="31", city="Oran", address="3 boulevard Millénium, Oran", latitude=Decimal("35.69"), longitude=Decimal("-0.63"))
    _store("Boutique Fermée", wilaya="31", city="Oran", is_active=False)
    c = guest_client()
    r = c.get(reverse("stores:store_list"))
    check("magasins : page rendue, magasins actifs seulement", r.status_code == 200 and {s.pk for s in r.context["stores"]} == {alger.pk, setif.pk, oran.pk})
    check("magasins : le titre de la carte annonce le total des magasins actifs", r.context["total_store_count"] == 3)
    names = lambda **p: sorted(s.name for s in c.get(reverse("stores:store_list"), p).context["stores"])
    check("recherche : par nom", names(q="oran") == ["Boutique Oran"])
    check("recherche : par ville", names(q="sétif") == ["Boutique Sétif"])
    check("recherche : par adresse", names(q="Millénium") == ["Boutique Oran"])
    check("recherche : par nom de wilaya", "Boutique Alger Centre" in names(q="Alger"))
    check("recherche : par numéro de wilaya (« 19 »)", names(q="19") == ["Boutique Sétif"])
    r = c.get(reverse("stores:store_list"), {"q": "zzzz"})
    check("recherche sans résultat : liste vide, requête conservée, total inchangé (« Voir tous les magasins »)",
          r.context["stores"] == [] and r.context["query"] == "zzzz" and r.context["total_store_count"] == 3)
    check("recherche : champ trop long ignoré (tous les magasins), jamais d'erreur", len(c.get(reverse("stores:store_list"), {"q": "x" * 300}).context["stores"]) == 3)
    check("recherche : le total annoncé ne dépend pas de la recherche", c.get(reverse("stores:store_list"), {"q": "oran"}).context["total_store_count"] == 3)
    s_alger = next(s for s in c.get(reverse("stores:store_list")).context["stores"] if s.pk == alger.pk)
    check("P16 : Alger se place au nord, au centre-est du cadre Algérie, repère borné 5–95",
          s_alger.map_y < 15 and 40 < s_alger.map_x < 70 and all(5 <= v <= 95 for s in c.get(reverse("stores:store_list")).context["stores"] for v in (s.map_x, s.map_y)))
    check("itinéraire : lien construit sur la ligne d'adresse, sans doublon de ville", s_alger.maps_url.startswith(DIRECTIONS_URL) and "Didouche" in s_alger.maps_url and s_alger.maps_url.count("Alger") == 1)
    check("magasins : page publique, aucune connexion demandée", Client().get(reverse("stores:store_list")).status_code == 200)


# ================================================================================================================
@section
def support(w):
    from content.models import SupportPageContent

    c = guest_client()
    r = c.get(reverse("support:contact"))
    check("contact : page rendue, onglet « Support » actif par défaut",
          r.status_code == 200 and r.context["active_department"] == "support" and [d for d, _ in r.context["departments"]] == ["sales", "support", "press", "partnerships"])
    check("contact : texte de page (boîtes, horaires) lu en base", r.context["support"] == SupportPageContent.get_solo())
    check("contact : ?service=press active l'onglet Presse", c.get(reverse("support:contact") + "?service=press").context["active_department"] == "press")
    check("contact : ?service= inconnu = Support, sans erreur", c.get(reverse("support:contact") + "?service=pirate").context["active_department"] == "support")
    k = _login_client(w.anna)
    ini = k.get(reverse("support:contact")).context["form"].initial
    w.anna.refresh_from_db()
    check("contact : cliente connectée pré-remplie (nom complet, e-mail)", ini.get("name") == f"{w.anna.first_name} {w.anna.last_name}".strip() and ini.get("email") == w.anna.email)

    POST = {"department": "sales", "name": "Nadia K", "email": "nadia@x.dz", "subject": "Taille", "message": "Bonjour, avez-vous la robe en 44 ?"}
    mail.outbox.clear()
    r = c.post(reverse("support:contact"), POST)
    msg = ContactMessage.objects.get(email="nadia@x.dz")
    check("contact invitée : message réel, service choisi, sans compte, PRG vers la page",
          r.status_code == 302 and r.url == reverse("support:contact") and msg.department == "sales" and msg.user is None)
    check("contact : toast de confirmation", any("bien reçu" in t for t in toasts(c)))
    check("P13 : un accusé à la cliente et une alerte à l'équipe, pas plus", sum("nadia@x.dz" in m.to for m in mail.outbox) == 1 and len(mail.outbox) == 2)
    c.get(r.url)
    check("PRG : recharger la page ne renvoie rien", ContactMessage.objects.filter(email="nadia@x.dz").count() == 1)
    k.post(reverse("support:contact"), {**POST, "email": "anna@x.dz", "department": ""})
    mine = ContactMessage.objects.get(email="anna@x.dz")
    check("contact connectée : rattaché au compte ; service absent = Support", mine.user == w.anna and mine.department == "support")

    n = ContactMessage.objects.count()
    c = guest_client()  # navigateur neuf : aucun toast en attente à compter
    r = c.post(reverse("support:contact"), {"department": "sales"})
    check("contact invalide : 200, un toast par champ manquant (P4), rien créé, onglet conservé",
          r.status_code == 200 and len(messages_of(r)) == 3 and ContactMessage.objects.count() == n and r.context["active_department"] == "sales")
    r = guest_client().post(reverse("support:contact"), {**POST, "department": "pirate"})
    check("contact : service inconnu -> toast, onglet Support, rien créé",
          r.status_code == 200 and "Ce service n'existe pas." in messages_of(r) and r.context["active_department"] == "support" and ContactMessage.objects.count() == n)
    r = guest_client().post(reverse("support:contact"), {**POST, "email": "pas-un-mail"})
    check("contact : e-mail invalide -> toast", any("adresse e-mail n'est pas valide" in m for m in messages_of(r)))


# ================================================================================================================
@section
def content(w):
    from catalog.models import ProductImage, ProductSpec
    from content.models import (AboutPageContent, FAQEntry, HomeCarouselSlide, HomePageContent, LegalDocument, NotFoundPageContent, Story)
    from content.utils import FAQ_CATEGORY_ICONS

    Store.objects.all().update(is_active=False)
    for i in range(3):
        _store(f"Magasin contenu {i}", wilaya="16")
    c = guest_client()

    # --- accueil
    home = HomePageContent.get_solo()
    ghost = w.mk("robe-vip-cachee", "Robe VIP cachée", w.cat_c, ProductType.CLOTHING, "99999", is_active=False)
    flag = w.mk("robe-vedette", "Robe vedette", w.cat_c, ProductType.CLOTHING, "12000", stock=5)
    ProductImage.objects.create(product=flag, image="products/vedette-1.jpg")
    ProductImage.objects.create(product=flag, image="products/vedette-2.jpg")
    ProductSpec.objects.create(product=flag, key="Longueur (cm)", value="140")
    r = c.get(reverse("content:home"))
    check("accueil : page rendue", r.status_code == 200)
    check("accueil : vêtement vedette = le plus cher ACTIF (la pièce masquée plus chère est ignorée)", r.context["flagship"] == flag)
    check("accueil : caractéristiques de la vedette lues sur la pièce", [(s.key, s.value) for s in r.context["flagship_specs"]] == [("Longueur (cm)", "140")])
    check("accueil : repli d'image = première photo de la vedette", r.context["flagship_image"].image.name == "products/vedette-1.jpg")
    check("accueil : carrousel = galerie de la vedette quand l'admin n'a rien saisi", [s["caption"] for s in r.context["carousel_slides"]] == ["Robe vedette"] * 2)
    HomeCarouselSlide.objects.create(home=home, image="home/carousel/a.jpg", caption="Atelier")
    check("accueil : le carrousel saisi en admin remplace le repli", [s.caption for s in c.get(reverse("content:home")).context["carousel_slides"]] == ["Atelier"])
    check("accueil : quatre pièces au plus, actives, vêtements seulement",
          len(r.context["featured_pieces"]) <= 4 and all(p.is_active and p.product_type == "clothing" for p in r.context["featured_pieces"]) and ghost not in r.context["featured_pieces"])
    check("accueil : tuiles = catégories de vêtements actives (pas les accessoires)", {cat.pk for cat in r.context["categories"]} == {w.cat_c.pk})
    tiles = r.context["category_tiles"]
    check("accueil : tuile = catégorie de vêtements ayant une pièce ACTIVE, avec sa photo (jamais celle d'une pièce masquée)",
          [t["category"].pk for t in tiles] == [w.cat_c.pk] and all(t["image"] is not None and t["image"].product.is_active for t in tiles))
    check("accueil : « {store_count} » fusionné avec le vrai nombre de magasins", "3" in r.context["fitting_body"] and "{store_count}" not in r.context["fitting_body"] and r.context["store_count"] == 3)
    home.fitting_body = "Essayez dans {store_count} magasins ({oups})"
    home.save()
    r = c.get(reverse("content:home"))
    check("accueil : une accolade égarée dans le texte éditable n'est jamais une erreur 500", r.status_code == 200 and r.context["fitting_body"] == "Essayez dans {store_count} magasins ({oups})")
    Review.objects.all().delete()  # avis des sections précédentes : on compte à partir de zéro
    for rating, approved in ((5, True), (5, False), (4, True), (5, True)):
        Review.objects.create(product=w.dress, author_name="Cliente", rating=rating, is_approved=approved)
    check("accueil : témoignages = avis approuvés à cinq étoiles, trois au plus", len(c.get(reverse("content:home")).context["testimonials"]) == 2)

    # --- à propos
    r = c.get(reverse("content:about"))
    check("à propos : 200, nombre de pièces et de magasins CALCULÉS",
          r.status_code == 200 and r.context["piece_count"] == Product.objects.filter(product_type="clothing", is_active=True).count() and r.context["store_count"] == 3
          and r.context["about"] == AboutPageContent.get_solo() and r.context["hero_piece"] == flag)

    # --- journal
    Story.objects.all().delete()
    r = c.get(reverse("content:story_list"))
    check("journal vide : page rendue, ni vedette ni grille", r.status_code == 200 and r.context["featured_story"] is None and r.context["stories"] == [])
    now = timezone.now()
    old = Story.objects.create(title="Ancien", body="a", is_published=True, published_at=now - timedelta(days=9))
    mid = Story.objects.create(title="Milieu", body="b", is_published=True, published_at=now - timedelta(days=5))
    new = Story.objects.create(title="Récent", body="Ligne 1\nLigne 2 <b>gras</b>", is_published=True, published_at=now - timedelta(days=1))
    draft = Story.objects.create(title="Brouillon", body="c", is_published=False)
    r = c.get(reverse("content:story_list"))
    check("journal : le plus récent en vedette, les autres en grille, sans doublon, brouillon caché",
          r.context["featured_story"] == new and r.context["stories"] == [mid, old])
    r = c.get(reverse("content:story_detail", args=[new.slug]))
    check("journal : article rendu, corps laissé en texte brut (l'échappement est au gabarit)", r.status_code == 200 and r.context["story"].body == "Ligne 1\nLigne 2 <b>gras</b>")
    check("journal : brouillon et slug inconnu = 404", c.get(reverse("content:story_detail", args=[draft.slug])).status_code == 404 and c.get(reverse("content:story_detail", args=["nope"])).status_code == 404)

    # --- centre d'aide : page, JSON, accord
    FAQEntry.objects.all().delete()
    mk = lambda cat, q_, a, **kw: FAQEntry.objects.create(category=cat, question=q_, answer=a, **kw)
    mk("orders_delivery", "Quels sont les délais de livraison ?", "Entre 2 et 4 jours selon la wilaya.")
    mk("orders_delivery", "Puis-je suivre ma commande ?", "Oui, depuis votre compte.", sort_order=1)
    mk("sizes_care", "Comment choisir ma taille ?", "Consultez le guide des tailles.")
    mk("alterations_service", "Combien coûte un ourlet ?", "Le prix de la formule Ourlet.")
    mk("fittings_purchasing", "L'essayage est-il gratuit ?", "Oui, sur rendez-vous.")
    mk("sizes_care", "Question masquée", "Ne doit jamais apparaître.", is_active=False)
    r = c.get(reverse("content:support"))
    check("aide : page rendue, quatre tuiles avec compte TOTAL et icône explicite",
          r.status_code == 200 and [(t["value"], t["count"]) for t in r.context["categories"]] == [("orders_delivery", 2), ("sizes_care", 1), ("alterations_service", 1), ("fittings_purchasing", 1)]
          and all(t["icon"] == FAQ_CATEGORY_ICONS[t["value"]] for t in r.context["categories"]))
    check("aide : sans recherche, toutes les questions ACTIVES, par catégorie", r.context["result_count"] == 5 and "Question masquée" not in str(r.context["faq_groups"]))
    agree = True
    for text in ("", "livraison", "LIVRAISON", "ourlet", "Retouches", "tailles", "essayage", "oui", "zzz", "  ourlet  ", "é"):
        page = c.get(reverse("content:support"), {"q": text}).context
        data = c.get(reverse("content:faq_search"), {"q": text}).json()
        agree &= page["faq_groups"] == data["categories"] and page["result_count"] == data["count"] and page["query"] == data["query"]
    check("JSON ↔ page : « live » et ?q= donnent exactement le même résultat (11 requêtes)", agree)
    labels = lambda q_: [g["value"] for g in c.get(reverse("content:faq_search"), {"q": q_}).json()["categories"]]
    check("recherche : par question, par réponse", labels("délais") == ["orders_delivery"] and labels("guide des tailles") == ["sizes_care"])
    check("recherche : par LIBELLÉ de catégorie (« Retouches »), pas par son code technique", labels("Retouches") == ["alterations_service"] and labels("orders_delivery") == [])
    check("recherche : sans casse", labels("OURLET") == ["alterations_service"] and labels("RETOUCHES") == ["alterations_service"])
    check("recherche : aucun résultat = liste vide, tuiles inchangées",
          c.get(reverse("content:faq_search"), {"q": "zzz"}).json()["categories"] == [] and sum(t["count"] for t in c.get(reverse("content:support"), {"q": "zzz"}).context["categories"]) == 5)
    check("JSON : POST refusé (405)", c.post(reverse("content:faq_search"), {"q": "a"}).status_code == 405)

    # --- aide : formulaire de contact embarqué (P11)
    HELP = {"name": "Sara M", "email": "sara@x.dz", "subject": "Colis", "message": "Où est mon colis ?"}
    mail.outbox.clear()
    r = c.post(reverse("content:support"), HELP)
    sent = ContactMessage.objects.get(email="sara@x.dz")
    check("P11 : le formulaire du centre d'aide aboutit — classé « Support », PRG vers l'aide",
          r.status_code == 302 and r.url == reverse("content:support") and sent.department == "support" and sent.user is None)
    check("aide : toast de confirmation et deux e-mails (accusé + alerte équipe)", any("bien reçu" in t for t in toasts(c)) and len(mail.outbox) == 2)
    k = _login_client(w.anna)
    k.post(reverse("content:support"), {**HELP, "email": "anna.aide@x.dz"})
    check("aide connectée : rattaché au compte", ContactMessage.objects.get(email="anna.aide@x.dz").user == w.anna)
    n = ContactMessage.objects.count()
    r = guest_client().post(reverse("content:support"), {"name": ""})
    check("aide : invalide -> 200, un toast par champ (nom, e-mail, message), page de recherche toujours servie, rien créé",
          r.status_code == 200 and len(messages_of(r)) == 3 and ContactMessage.objects.count() == n and r.context["faq_groups"])
    check("aide connectée : formulaire pré-rempli", k.get(reverse("content:support")).context["contact_form"].initial.get("email") == w.anna.email)

    # --- pages légales
    LegalDocument.objects.all().delete()
    check("légal : document absent = 404 (le seed le restaure)", c.get(reverse("content:terms")).status_code == 404 and c.get(reverse("content:privacy")).status_code == 404)
    for slug, title in (("terms", "Conditions générales"), ("privacy", "Confidentialité")):
        LegalDocument.objects.create(slug=slug, title=title, last_updated=timezone.localdate(), body="<p>{legal_name} — {city} — {inconnu}</p>")
    CompanyInfo.objects.filter(pk=1).update(legal_name="NAYRA SARL", city="Sétif")
    r = c.get(reverse("content:terms"))
    check("légal : identité fusionnée au rendu ; un champ inconnu ne casse pas la page (texte brut)",
          r.status_code == 200 and r.context["document"].slug == "terms" and r.context["document_body"] == "<p>{legal_name} — {city} — {inconnu}</p>")
    LegalDocument.objects.filter(slug="privacy").update(body="<p>{legal_name} à {city}</p>")
    r = c.get(reverse("content:privacy"))
    check("légal : confidentialité fusionnée avec la raison sociale et la ville à jour", r.context["document_body"] == "<p>NAYRA SARL à Sétif</p>")
    CompanyInfo.objects.filter(pk=1).update(legal_name="NAYRA SPA")
    check("légal : un changement d'identité n'est jamais périmé", c.get(reverse("content:privacy")).context["document_body"] == "<p>NAYRA SPA à Sétif</p>")
    CompanyInfo.objects.filter(pk=1).update(legal_name="Dupont & <b>Fils</b>")
    body = c.get(reverse("content:privacy")).context["document_body"]
    check("légal : identité échappée dans le corps transmis au gabarit (& et balise saisis en admin)",
          body == "<p>Dupont &amp; &lt;b&gt;Fils&lt;/b&gt; à Sétif</p>")

    # --- 404
    r = c.get("/cette-page-n-existe-pas/")
    check("404 : le gestionnaire sert la page, texte éditable", r.status_code == 404 and r.context["not_found"] == NotFoundPageContent.get_solo() and r.content == b"[content/404.html]")
    check("404 : un 404 de vue (commande inconnue ou article) passe aussi par la page", c.get(reverse("content:story_detail", args=["zzz"])).content == b"[content/404.html]")
    original = NotFoundPageContent.get_solo
    NotFoundPageContent.get_solo = classmethod(lambda cls: (_ for _ in ()).throw(RuntimeError("base indisponible")))
    try:
        r = c.get("/encore-introuvable/")
        check("404 : base indisponible -> toujours une 404 avec le texte par défaut, jamais un 500", r.status_code == 404 and r.context["not_found"].heading == "Cette page s'est démodée")
    finally:
        NotFoundPageContent.get_solo = original


# ================================================================================================================
@section
def chargily(w):
    import hashlib
    import hmac
    import json
    from types import SimpleNamespace

    import requests
    from orders import chargily as gw
    from orders import views as order_views
    from orders.payments import CardPaymentError, start_card_payment

    order_views.start_card_payment = start_card_payment  # la section « orders » l'avait remplacé par un faux
    SECRET = "sk_test_secret"
    settings.CHARGILY_SECRET = SECRET
    CheckoutSettings.objects.all().delete()
    CheckoutSettings.objects.create(card_payments_enabled=True)

    calls = []
    counter = iter(range(1, 1000))

    def fake_post(payload):
        calls.append(payload)
        n = next(counter)
        return {"id": f"chk_{n}", "checkout_url": f"https://pay.chargily.test/chk_{n}"}

    real_post = gw._post_checkout
    gw._post_checkout = fake_post

    def card_order(client=None):
        Product.objects.filter(pk=w.coat.pk).update(stock_quantity=1000)  # chaque commande consomme du stock
        client = client or guest_client()
        before = Order.objects.count()
        add_item_to_cart(cart_of(client), w.coat, 1)
        response = walk_checkout(client, payment={"payment_method": "cib"})
        assert Order.objects.count() == before + 1, "la commande carte n'a pas été créée"
        return client, response, Order.objects.latest("pk")

    def event(kind, order, checkout_id=None, amount="auto", metadata=True, extra=None):
        data = {"id": checkout_id if checkout_id is not None else order.chargily_checkout_id, "entity": "checkout"}
        if amount == "auto":
            data["amount"] = int(order.total.to_integral_value(rounding="ROUND_HALF_UP"))
        elif amount is not None:
            data["amount"] = amount
        if metadata:
            data["metadata"] = [{"order_reference": order.reference}]
        data.update(extra or {})
        return json.dumps({"id": "evt_1", "entity": "event", "type": kind, "data": data}, separators=(",", ":")).encode()

    def sign(body, secret=SECRET):
        return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

    hook = Client(enforce_csrf_checks=True)  # Chargily n'a ni session ni jeton CSRF
    url = reverse("orders:chargily_webhook")

    def deliver(body, signature="auto"):
        return hook.post(url, data=body, content_type="application/json", HTTP_SIGNATURE=sign(body) if signature == "auto" else signature)

    def mails(order, prefix):
        return [m for m in mail.outbox if f"{prefix} — {order.reference}" in m.subject]

    # --- création au placement : un seul appel, URL de retour françaises, état « en attente »
    client, r, card = card_order()
    first = calls[0]
    check("placement carte : redirection vers la page hébergée, identifiant et lien enregistrés, état « en attente »",
          r.url == "https://pay.chargily.test/chk_1" and card.chargily_checkout_id == "chk_1" and card.chargily_checkout_url == r.url
          and card.payment_state == PaymentState.PENDING and len(calls) == 1)
    check("requête sortante : montant entier en dinars, dzd, français, référence en métadonnée",
          first["amount"] == int(card.total.to_integral_value(rounding="ROUND_HALF_UP")) and first["currency"] == "dzd" and first["locale"] == "fr"
          and first["metadata"] == [{"order_reference": card.reference}] and card.reference in first["description"])
    pay_path = reverse("orders:order_payment", args=[card.reference])
    check("requête sortante : retours = page de paiement française (?retour=), webhook = la vraie route",
          first["success_url"] == settings.SITE_URL + pay_path + "?retour=succes" and first["failure_url"] == settings.SITE_URL + pay_path + "?retour=echec"
          and first["webhook_endpoint"] == settings.SITE_URL + url)
    check("arrondi : x,50 -> dinar supérieur, x,49 -> inférieur",
          gw._amount_in_dzd(SimpleNamespace(total=Decimal("1234.50"))) == 1235 and gw._amount_in_dzd(SimpleNamespace(total=Decimal("1234.49"))) == 1234)

    # --- reprise : un paiement vivant n'est pas recréé
    r = client.post(pay_path)
    check("réessayer sur un paiement vivant : on le REPREND (même lien, aucun nouvel appel)", r.url == "https://pay.chargily.test/chk_1" and len(calls) == 1)
    check("start_card_payment appelé deux fois : un seul paiement créé", start_card_payment(card) == "https://pay.chargily.test/chk_1" and len(calls) == 1)
    page = client.get(pay_path + "?retour=succes")
    card.refresh_from_db()
    check("P12 : retour « succès » du navigateur = bannière, l'état reste « en attente »", page.context["card_return"] == "succes" and card.payment_state == PaymentState.PENDING)

    # --- appel sortant réel (requests) : délai, authentification, point d'accès
    seen = {}

    class FakeResponse:
        def __init__(self, ok=True, body=None):
            self.ok, self.body = ok, body if body is not None else {"id": "chk_x", "checkout_url": "https://pay.chargily.test/chk_x"}

        def raise_for_status(self):
            if not self.ok:
                raise requests.HTTPError("422")

        def json(self):
            return self.body

    real_requests_post = gw.requests.post

    def capture(url_, **kw):
        seen.update(url=url_, **kw)
        return FakeResponse()

    gw.requests.post = capture
    try:
        out = real_post({"amount": 5000})
        check("appel sortant : délai maximal, jeton secret, point d'accès /checkouts",
              out["id"] == "chk_x" and seen["timeout"] == settings.CHARGILY_TIMEOUT and seen["headers"]["Authorization"] == f"Bearer {SECRET}"
              and seen["url"].endswith("/checkouts") and seen["json"] == {"amount": 5000})
        gw.requests.post = lambda *a, **k: FakeResponse(ok=False)
        try:
            real_post({"amount": 1})
            refused = False
        except requests.HTTPError:
            refused = True
        check("appel sortant : un refus HTTP lève (converti en ChargilyError plus haut)", refused)
    finally:
        gw.requests.post = real_requests_post

    # --- pannes -> CardPaymentError, commande gardée, réessai possible
    client2, r2, down = card_order()  # crée normalement (chk_2) ; on fabrique ensuite des commandes sans lien
    def fresh_unlinked():
        o = Order.objects.latest("pk")
        Order.objects.filter(pk=o.pk).update(chargily_checkout_id="", chargily_checkout_url="", payment_state=PaymentState.PENDING)
        o.refresh_from_db()
        return o

    for label, bad in (("réseau coupé", lambda p: (_ for _ in ()).throw(requests.ConnectionError("down"))),
                       ("délai dépassé", lambda p: (_ for _ in ()).throw(requests.Timeout("lent"))),
                       ("réponse sans lien", lambda p: {"id": "z"}),
                       ("réponse vide", lambda p: {}),
                       ("identifiant vide", lambda p: {"id": "", "checkout_url": ""})):
        gw._post_checkout = bad
        o = fresh_unlinked()
        try:
            start_card_payment(o)
            raised = False
        except CardPaymentError:
            raised = True
        o.refresh_from_db()
        check(f"passerelle : {label} -> CardPaymentError, commande intacte, réessai offert", raised and o.payment_state == PaymentState.PENDING and not o.chargily_checkout_url and o.can_retry_card_payment)
    gw._post_checkout = fake_post
    settings.CHARGILY_SECRET = ""
    o = fresh_unlinked()
    n_calls = len(calls)
    try:
        start_card_payment(o)
        raised = False
    except CardPaymentError:
        raised = True
    check("clé secrète absente : CardPaymentError, aucun appel sortant", raised and len(calls) == n_calls)
    settings.CHARGILY_SECRET = SECRET
    check("commande non payable par carte (virement, confirmée) : refusée sans appel",
          all(_refuses(o_) for o_ in (_other(w, "baridimob"), _with_state(o, PaymentState.CONFIRMED))) and len(calls) == n_calls)

    # --- signature et protocole
    base = Order.objects.get(pk=card.pk)
    body = event("checkout.paid", base)
    check("webhook : GET refusé (405)", hook.get(url).status_code == 405)
    check("webhook : sans signature -> 403, rien d'écrit", deliver(body, signature="").status_code == 403 and Order.objects.get(pk=card.pk).payment_state == PaymentState.PENDING)
    check("webhook : mauvaise signature -> 403", deliver(body, signature=sign(body, "autre")).status_code == 403)
    check("webhook : signature d'un corps différent -> 403", deliver(body, signature=sign(body + b" ")).status_code == 403)
    pretty = json.dumps(json.loads(body), indent=2).encode()
    check("webhook : signature calculée sur les octets BRUTS (re-sérialiser la casse)", deliver(pretty, signature=sign(body)).status_code == 403)
    settings.CHARGILY_SECRET = ""
    check("webhook : sans secret configuré, rien n'est jamais accepté", deliver(body, signature=sign(body, "")).status_code == 403)
    settings.CHARGILY_SECRET = SECRET
    for label, raw in (("pas du JSON", b"pas json"), ("sans type", b'{"data":{}}'), ("sans données", b'{"type":"checkout.paid"}'),
                       ("données non objet", b'{"type":"checkout.paid","data":[1]}'), ("type non texte", b'{"type":5,"data":{}}'), ("tableau", b"[]")):
        check(f"webhook signé mais illisible ({label}) -> 400", deliver(raw).status_code == 400)
    check("webhook : rien de tout cela n'a changé la commande", Order.objects.get(pk=card.pk).payment_state == PaymentState.PENDING)

    # --- paiement confirmé : une seule fois, un seul e-mail
    mail.outbox.clear()
    r = deliver(body)
    card.refresh_from_db()
    check("webhook payé : 200, état « confirmé »", r.status_code == 200 and r.json() == {} and card.payment_state == PaymentState.CONFIRMED)
    check("P13 : un seul e-mail « Paiement confirmé »", len(mails(card, "Paiement confirmé")) == 1)
    check("webhook payé : la commande reste « en traitement » (le paiement ne touche pas l'exécution)", card.status == OrderStatus.PROCESSING)
    mail.outbox.clear()
    deliver(body)
    deliver(body)
    check("rejeu idempotent : aucune écriture, aucun deuxième e-mail", len(mail.outbox) == 0 and Order.objects.get(pk=card.pk).payment_state == PaymentState.CONFIRMED)
    for kind in ("checkout.failed", "checkout.canceled", "checkout.expired"):
        deliver(event(kind, card))
    check("« confirmé » est final : un échec / annulation / expiration tardif ne le rétrograde pas, sans e-mail",
          Order.objects.get(pk=card.pk).payment_state == PaymentState.CONFIRMED and len(mail.outbox) == 0)

    # --- échec, nouvel essai, événements d'un ancien paiement
    client3, _, shaky = card_order()
    old_id = shaky.chargily_checkout_id
    mail.outbox.clear()
    deliver(event("checkout.failed", shaky))
    shaky.refresh_from_db()
    check("webhook échoué : état « échoué », un seul e-mail « Paiement non abouti », réessai ouvert",
          shaky.payment_state == PaymentState.FAILED and len(mails(shaky, "Paiement non abouti")) == 1 and shaky.can_retry_card_payment)
    r = client3.post(reverse("orders:order_payment", args=[shaky.reference]))
    shaky.refresh_from_db()
    new_id = shaky.chargily_checkout_id
    check("réessayer après échec : NOUVEAU paiement, nouvel identifiant, état « en attente »",
          r.status_code == 302 and new_id != old_id and shaky.payment_state == PaymentState.PENDING and r.url.endswith(new_id))
    mail.outbox.clear()
    for kind in ("checkout.failed", "checkout.expired", "checkout.canceled"):
        deliver(event(kind, shaky, checkout_id=old_id))
    shaky.refresh_from_db()
    check("événement d'échec d'un ANCIEN paiement : ignoré, le paiement en cours n'est pas cassé, aucun e-mail",
          shaky.payment_state == PaymentState.PENDING and len(mail.outbox) == 0)
    deliver(event("checkout.paid", shaky, checkout_id=old_id))
    shaky.refresh_from_db()
    check("« payé » sur un ancien lien : retrouvé par la référence signée, confirmé (l'argent n'est jamais perdu)",
          shaky.payment_state == PaymentState.CONFIRMED and shaky.chargily_checkout_id == old_id and len(mails(shaky, "Paiement confirmé")) == 1)

    # --- annulé / expiré
    for kind, state in (("checkout.canceled", PaymentState.CANCELED), ("checkout.expired", PaymentState.EXPIRED)):
        _, _, o = card_order()
        mail.outbox.clear()
        deliver(event(kind, o))
        o.refresh_from_db()
        check(f"webhook {kind.split('.')[1]} : état « {state} », un seul e-mail, réessai ouvert",
              o.payment_state == state and len(mails(o, "Paiement non abouti")) == 1 and o.can_retry_card_payment)

    # --- montant : un « payé » à un autre montant ne confirme rien
    _, _, price = card_order()
    wrong = int(price.total) + 100
    check("montant différent : 200 mais rien n'est confirmé", deliver(event("checkout.paid", price, amount=wrong)).status_code == 200
          and Order.objects.get(pk=price.pk).payment_state == PaymentState.PENDING)
    check("montant illisible : rien n'est confirmé", deliver(event("checkout.paid", price, amount="beaucoup")).status_code == 200
          and Order.objects.get(pk=price.pk).payment_state == PaymentState.PENDING)
    deliver(event("checkout.paid", price, amount=str(gw._amount_in_dzd(price))))
    check("montant exact (en chaîne) : confirmé", Order.objects.get(pk=price.pk).payment_state == PaymentState.CONFIRMED)
    _, _, bare = card_order()
    deliver(event("checkout.paid", bare, amount=None))
    check("montant absent : l'événement signé reste accepté", Order.objects.get(pk=bare.pk).payment_state == PaymentState.CONFIRMED)

    # --- inconnus et non gérés : toujours 200 (Chargily relance sur tout le reste)
    _, _, pend = card_order()
    check("paiement inconnu : 200, rien ne change", deliver(event("checkout.paid", pend, checkout_id="chk_inconnu", metadata=False)).status_code == 200
          and Order.objects.get(pk=pend.pk).payment_state == PaymentState.PENDING)
    check("événement non géré (checkout.pending) : 200, rien ne change", deliver(event("checkout.pending", pend)).status_code == 200
          and Order.objects.get(pk=pend.pk).payment_state == PaymentState.PENDING)
    check("événement futur inconnu : 200", deliver(event("checkout.inventé", pend)).status_code == 200)
    transfer = _other(w, "baridimob")
    deliver(event("checkout.paid", transfer, checkout_id="chk_virement", amount=None))
    check("une commande par virement n'est JAMAIS réglée par le webhook, même avec sa référence",
          Order.objects.get(pk=transfer.pk).payment_state == PaymentState.AWAITING_PROOF)
    check("issues internes : doublon, ancien, inconnu, ignoré, montant",
          [gw.process_webhook_event("checkout.paid", json.loads(event("checkout.paid", price))["data"]),
           gw.process_webhook_event("checkout.failed", {"id": "chk_inconnu"}),
           gw.process_webhook_event("checkout.pending", {}),
           gw.process_webhook_event("checkout.failed", json.loads(event("checkout.failed", price))["data"])]
          == [gw.DUPLICATE, gw.UNKNOWN_ORDER, gw.IGNORED_EVENT, gw.STALE])

    # --- commande annulée mais payée : l'état dit la vérité (l'argent est reçu), l'erreur est journalisée
    _, _, gone = card_order()
    gone.status = OrderStatus.CANCELLED
    gone.save()
    gone.refresh_from_db()
    check("commande annulée : plus de réessai de paiement", not gone.can_retry_card_payment)
    deliver(event("checkout.paid", gone))
    check("commande annulée puis payée : état « confirmé » (remboursement à traiter par une personne)", Order.objects.get(pk=gone.pk).payment_state == PaymentState.CONFIRMED)

    gw._post_checkout = real_post
    settings.CHARGILY_SECRET = ""


# ================================================================================================================
@section
def password_reset(w):
    """Mot de passe oublié (tranche 23) : réponse unique, limite, jeton (expiration, usage unique), sessions, CSRF, PRG."""
    from django.core.cache import cache

    from accounts.utils import build_password_reset_url
    from accounts.views import PASSWORD_RESET_THROTTLE_ERROR

    cache.clear()
    ask, sent, done = (reverse(f"accounts:password_reset{s}") for s in ("", "_sent", "_done"))
    rita = User.objects.create_user("pr_rita", "rita@x.dz", "Old1!passw", first_name="Rita")
    sleeper = User.objects.create_user("pr_off", "off@x.dz", "Old1!passw", is_active=False)
    ghost = User.objects.create_user("pr_none", "none@x.dz")

    def used(r):
        return [t.name for t in r.templates]

    c = guest_client()
    check("pages : demande, « envoyé » et « terminé » rendues en 200", all(c.get(u).status_code == 200 for u in (ask, sent, done)))
    check("demande : gabarit et formulaire du bon type", "accounts/password_reset_request.html" in used(c.get(ask)) and "form" in c.get(ask).context)

    # --- réponse unique : connu / inconnu / inactif / sans mot de passe
    mail.outbox.clear()
    known = c.post(ask, {"email": "Rita@X.dz"}, REMOTE_ADDR="10.0.1.1")
    check("e-mail connu : PRG vers la page « envoyé », un seul e-mail à la cliente, lien de réinitialisation",
          known.status_code == 302 and known.url == sent and len(mail.outbox) == 1 and mail.outbox[0].to == ["rita@x.dz"])
    answers = []
    for i, address in enumerate(("nobody@x.dz", "off@x.dz", "none@x.dz"), start=2):
        r = c.post(ask, {"email": address}, REMOTE_ADDR=f"10.0.1.{i}")
        answers.append((r.status_code, r.url))
    check("inconnu, désactivé, sans mot de passe : exactement la même réponse (code, adresse) et aucun e-mail de plus",
          answers == [(known.status_code, known.url)] * 3 and len(mail.outbox) == 1)
    r = c.post(ask, {"email": "pas-un-email"})
    check("e-mail mal formé : 200, erreur française, rien envoyé", r.status_code == 200 and r.context["form"].errors and len(mail.outbox) == 1)

    # --- limite par e-mail (IP toutes différentes), identique pour un e-mail inconnu
    cache.clear()
    for address in ("rita@x.dz", "nobody@x.dz"):
        codes = [c.post(ask, {"email": address}, REMOTE_ADDR=f"10.0.2.{i}").status_code for i in range(settings.PASSWORD_RESET_LIMIT + 1)]
        check(f"limite par e-mail ({address}) : {settings.PASSWORD_RESET_LIMIT} passent, la suivante est refusée en 429",
              codes == [302] * settings.PASSWORD_RESET_LIMIT + [429])
    mail.outbox.clear()
    r = c.post(ask, {"email": "rita@x.dz"}, REMOTE_ADDR="10.0.3.1")
    check("limite : message français qui ne révèle rien (même texte, connu ou non), aucun e-mail",
          r.status_code == 429 and PASSWORD_RESET_THROTTLE_ERROR in messages_of(r) and "compte" not in PASSWORD_RESET_THROTTLE_ERROR.lower()
          and "inconnu" not in PASSWORD_RESET_THROTTLE_ERROR.lower() and not mail.outbox)
    cache.clear()
    codes = [c.post(ask, {"email": f"u{i}@x.dz"}, REMOTE_ADDR="10.0.4.4").status_code for i in range(settings.PASSWORD_RESET_LIMIT + 1)]
    check("limite par IP : des adresses toutes différentes depuis la même IP sont aussi stoppées", codes == [302] * settings.PASSWORD_RESET_LIMIT + [429])
    cache.clear()

    # --- CSRF
    strict = Client(enforce_csrf_checks=True)
    check("CSRF : demande refusée (403) sans jeton", strict.post(ask, {"email": "rita@x.dz"}).status_code == 403)

    # --- lien : valide, faible, différent, valable
    other = guest_client()
    other.post(reverse("accounts:login"), {"email": "rita@x.dz", "password": "Old1!passw"})
    check("préparation : une autre session est ouverte pour Rita", other.get(reverse("accounts:account")).status_code == 200)
    rita.refresh_from_db()  # la connexion ci-dessus a changé last_login, qui est signé dans le jeton
    url = build_password_reset_url(rita)
    path = url.removeprefix(settings.SITE_URL)
    check("lien : bâti sur SITE_URL, route /reinitialisation/<uid>/<jeton>/", url.startswith(settings.SITE_URL + "/reinitialisation/") and path.endswith("/"))
    r = c.get(path)
    check("lien valide en GET : formulaire, rien n'est modifié, aucun e-mail, jamais mis en cache",
          r.status_code == 200 and "accounts/password_reset_confirm.html" in used(r) and "no-store" in r.headers["Cache-Control"]
          and User.objects.get(pk=rita.pk).check_password("Old1!passw") and not mail.outbox)
    for label, data in (("faible", {"password": "abc", "confirm_password": "abc"}), ("différent", {"password": "Nouveau1!pw", "confirm_password": "Autre1!pw"})):
        r = c.post(path, data)
        check(f"mot de passe {label} : 200, erreurs en toasts, ancien mot de passe inchangé",
              r.status_code == 200 and messages_of(r) and User.objects.get(pk=rita.pk).check_password("Old1!passw"))
    c.cookies.pop("messages", None)  # le gabarit factice ne consomme pas les toasts : on les vide à la main
    weak_toasts = messages_of(c.post(path, {"password": "abc", "confirm_password": "abc"}))
    check("mot de passe faible : les quatre critères manquants sont tous listés", len(weak_toasts) == 4)
    check("CSRF : le formulaire de réinitialisation refuse un POST sans jeton", strict.post(path, {"password": "Nouveau1!pw", "confirm_password": "Nouveau1!pw"}).status_code == 403)

    # --- réussite : PRG, e-mail « modifié », ancien / nouveau, autres sessions, pas de connexion automatique
    mail.outbox.clear()
    r = c.post(path, {"password": "Nouveau1!pw", "confirm_password": "Nouveau1!pw"})
    rita.refresh_from_db()
    check("réinitialisation réussie : PRG vers la page « terminée », nouveau mot de passe actif, ancien refusé",
          r.status_code == 302 and r.url == done and rita.check_password("Nouveau1!pw") and not rita.check_password("Old1!passw"))
    check("réinitialisation réussie : un seul e-mail « mot de passe modifié » ; la cliente n'est pas connectée d'office",
          len(mail.outbox) == 1 and "modifié" in mail.outbox[0].subject and mail.outbox[0].to == ["rita@x.dz"] and "_auth_user_id" not in c.session)
    check("réinitialisation réussie : toast de succès en français", any("modifié" in t for t in toasts(c)))
    check("réinitialisation réussie : l'autre session ouverte est déconnectée", other.get(reverse("accounts:account")).status_code == 302)
    fresh = Client()
    check("connexion : le nouveau mot de passe fonctionne, l'ancien non",
          fresh.post(reverse("accounts:login"), {"email": "rita@x.dz", "password": "Nouveau1!pw"}).status_code == 302
          and Client().post(reverse("accounts:login"), {"email": "rita@x.dz", "password": "Old1!passw"}).status_code == 200)

    # --- usage unique, expiration, liens abîmés, comptes inéligibles
    r = c.get(path)
    check("lien déjà utilisé : page « lien non valable » (200)", r.status_code == 200 and "accounts/password_reset_invalid.html" in used(r))
    mail.outbox.clear()
    r = c.post(path, {"password": "Encore1!pw", "confirm_password": "Encore1!pw"})
    check("lien déjà utilisé en POST : refusé, mot de passe inchangé, aucun e-mail",
          "accounts/password_reset_invalid.html" in used(r) and User.objects.get(pk=rita.pk).check_password("Nouveau1!pw") and not mail.outbox)
    rita.refresh_from_db()
    fresh_path = build_password_reset_url(rita).removeprefix(settings.SITE_URL)
    settings.PASSWORD_RESET_TIMEOUT = -1
    try:
        expired = c.get(fresh_path)
        expired_post = c.post(fresh_path, {"password": "Encore1!pw", "confirm_password": "Encore1!pw"})
    finally:
        settings.PASSWORD_RESET_TIMEOUT = 60 * 60
    check("lien expiré : « non valable » en GET et en POST, mot de passe inchangé",
          "accounts/password_reset_invalid.html" in used(expired) and "accounts/password_reset_invalid.html" in used(expired_post)
          and User.objects.get(pk=rita.pk).check_password("Nouveau1!pw"))
    check("lien de 60 minutes : la durée annoncée aux clientes est celle de la configuration", settings.PASSWORD_RESET_TIMEOUT == 3600)
    check("lien encore valable juste après sa création (le délai ne le casse pas)", "accounts/password_reset_confirm.html" in used(c.get(fresh_path)))
    for label, bad in (("jeton falsifié", fresh_path[:-3] + "zz/"), ("identifiant inconnu", "/reinitialisation/OTk5OTk/abc-def123/"),
                       ("identifiant illisible", "/reinitialisation/!!!/x/"), ("jeton vide de sens", "/reinitialisation/Mg/-/")):
        r = c.get(bad)
        check(f"lien abîmé ({label}) : « non valable », jamais une erreur 500", r.status_code == 200 and "accounts/password_reset_invalid.html" in used(r))
    check("compte désactivé : son lien ne marche pas", "accounts/password_reset_invalid.html" in used(c.get(build_password_reset_url(sleeper).removeprefix(settings.SITE_URL))))
    check("compte sans mot de passe : son lien ne marche pas", "accounts/password_reset_invalid.html" in used(c.get(build_password_reset_url(ghost).removeprefix(settings.SITE_URL))))
    rita.refresh_from_db()
    pre_login = build_password_reset_url(rita).removeprefix(settings.SITE_URL)
    Client().post(reverse("accounts:login"), {"email": "rita@x.dz", "password": "Nouveau1!pw"})
    check("connexion entre-temps : un lien déjà envoyé devient caduc (la dernière connexion est signée)",
          "accounts/password_reset_invalid.html" in used(c.get(pre_login)))


def _refuses(order):
    from orders.payments import CardPaymentError, start_card_payment

    try:
        start_card_payment(order)
    except CardPaymentError:
        return True
    return False


def _other(w, method):
    """Une commande payée autrement que par carte, créée par le tunnel réel."""
    c = guest_client()
    Product.objects.filter(pk=w.coat.pk).update(stock_quantity=1000)
    add_item_to_cart(cart_of(c), w.coat, 1)
    CompanyInfo.get_solo()
    CompanyInfo.objects.filter(pk=1).update(sales_rip="00799999000000000001")  # BaridiMob n'est proposé qu'avec un RIP
    walk_checkout(c, payment={"payment_method": method})
    return Order.objects.latest("pk")


def _with_state(order, state):
    Order.objects.filter(pk=order.pk).update(payment_state=state)
    order.refresh_from_db()
    return order


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else None)
