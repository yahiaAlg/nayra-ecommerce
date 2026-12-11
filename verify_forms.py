"""
Vérification de l'étape « formulaires » : exerce chaque formulaire sur une base
de test éphémère (créée puis détruite par ce script) — règles de validation,
messages français, pré-remplissage, et le recoupement avec les utils.

    python verify_forms.py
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


def msgs(form, field=None):
    """Messages d'erreur d'un champ (ou de tout le formulaire, non-champ compris)."""
    if field is None:
        return [m for errs in form.errors.values() for m in errs]
    return list(form.errors.get(field, []))


def run():
    import json
    from datetime import timedelta

    from django import forms

    from accounts.forms import AddressForm, LOGIN_ERROR, LoginForm, PreferencesForm, ProfileForm, RegisterForm
    from bookings.forms import AlterationBookingForm, FittingBookingForm, owned_wardrobe_entries
    from cart.forms import AddToCartForm, CartItemUpdateForm, PROMO_INVALID_MESSAGE, PromoCodeForm
    from cart.models import PromoCode
    from catalog.forms import AccessoryFilterForm, ClothingFilterForm, ReviewForm, SearchForm
    from catalog.models import (
        Option, OptionGroup, ProductColor, ProductSize, ProductSpec,
    )
    from catalog.utils import filter_and_sort_products
    from content.forms import FAQSearchForm
    from core.forms import StyledFormMixin, flatten_errors, user_contact_initial, wilaya_field
    from core.models import CheckoutSettings, CompanyInfo
    from orders.forms import (
        BARIDIMOB_UNAVAILABLE_MESSAGE, CARD_UNAVAILABLE_MESSAGE, CheckoutDeliveryForm, CheckoutInformationForm,
        CheckoutPaymentForm, GuestOrderLookupForm, LOOKUP_ERROR, OrderStatusFilterForm, PaymentProofForm,
    )
    from programs.forms import InstallmentCalculatorForm
    from programs.models import InstallmentPlan, ProtectionTier
    from stores.forms import StoreSearchForm
    from support.forms import ContactForm, HelpContactForm
    from support.models import ContactDepartment

    Wilaya.objects.get_or_create(code="16", defaults={"name": "Alger"})
    Wilaya.objects.get_or_create(code="19", defaults={"name": "Sétif"})
    Wilaya.objects.get_or_create(code="31", defaults={"name": "Oran"})
    C, A = ProductType.CLOTHING, ProductType.ACCESSORY
    cat_c = Category.objects.create(name="Robes", product_type=C)
    cat_c2 = Category.objects.create(name="Abayas", product_type=C)
    cat_a = Category.objects.create(name="Foulards", product_type=A)
    mk = lambda slug, name, cat, ptype, price, stock=20, **kw: Product.objects.create(
        slug=slug, name=name, product_type=ptype, category=cat, price=Decimal(price), stock_quantity=stock, **kw)
    dress = mk("robe", "Robe du soir", cat_c, C, "6900")
    abaya = mk("abaya", "Abaya brodée", cat_c2, C, "12000", stock=3)
    pre = mk("manteau", "Manteau précommande", cat_c, C, "20000", stock=30, is_pre_order=True)
    gone = mk("epuisee", "Robe épuisée", cat_c, C, "5000", stock=0)
    hidden = mk("cachee", "Robe cachée", cat_c, C, "5000", is_active=False)
    scarf = mk("foulard", "Foulard soie", cat_a, A, "1500", stock=10)
    bag = mk("sac", "Sac", cat_a, A, "3000", stock=0)
    ProductSpec.objects.create(product=dress, key="Longueur (cm)", value="120 cm")
    ProductSpec.objects.create(product=abaya, key="Longueur (cm)", value="135")
    ProductSpec.objects.create(product=pre, key="Longueur (cm)", value="95")
    for product, name in ((dress, "Noir"), (dress, "Rouge"), (abaya, "Noir"), (pre, "Ivoire")):
        ProductColor.objects.create(product=product, name=name, hex_value="#000000")
    ProductSize.objects.create(product=dress, label="M")
    ProductSize.objects.create(product=dress, label="L")
    ProductSize.objects.create(product=scarf, label="Taille unique")
    lining = OptionGroup.objects.create(product=dress, name="Doublure")
    Option.objects.create(option_group=lining, label="Standard", price_delta=0, is_default=True)
    silk = Option.objects.create(option_group=lining, label="Soie", price_delta=Decimal("1200"))
    length = OptionGroup.objects.create(product=dress, name="Longueur")
    Option.objects.create(option_group=length, label="Mi-longue", price_delta=0, is_default=True)
    maxi = Option.objects.create(option_group=length, label="Maxi", price_delta=Decimal("800"))
    other = OptionGroup.objects.create(product=abaya, name="Broderie")
    foreign = Option.objects.create(option_group=other, label="Dorée", price_delta=Decimal("999"), is_default=True)

    anna = User.objects.create_user("anna_b", "Anna@X.dz", "Pass123!x", first_name="Anna", last_name="Benali")
    bea = User.objects.create_user("bea_b", "bea@x.dz", "Pass123!x")
    anna.profile.phone = "0550123456"
    anna.profile.save()
    anonymous = types.SimpleNamespace(is_authenticated=False, pk=None)

    def guest_request(user=None):
        request = RequestFactory().get("/")
        request.session = SessionStore()
        request.session.save()
        request.user = user or anonymous
        return request

    # ------------------------------------------------------------ core.forms
    print("core.forms : style, erreurs, wilaya, pré-remplissage")

    class Demo(StyledFormMixin, forms.Form):
        name = forms.CharField()
        phone = forms.CharField(required=False)
        wilaya = wilaya_field()
        flag = forms.BooleanField(required=False)

    demo = Demo({"name": "", "wilaya": "99"})
    check("style : .form-control / .form-select posés, case à cocher laissée", "form-control" in demo.fields["name"].widget.attrs["class"]
          and "form-select" in demo.fields["wilaya"].widget.attrs["class"] and "class" not in demo.fields["flag"].widget.attrs)
    check("style : téléphone type=tel, inputmode numérique, placeholder « 05 50 12 34 56 »",
          demo.fields["phone"].widget.attrs["type"] == "tel" and demo.fields["phone"].widget.attrs["inputmode"] == "numeric"
          and demo.fields["phone"].widget.attrs["placeholder"] == "05 50 12 34 56")
    demo.is_valid()
    check("style : champ en erreur reçoit .is-invalid", "is-invalid" in demo.fields["name"].widget.attrs["class"])
    check("wilaya : « 16 – Alger » dans les choix, entrée vide en tête",
          ("16", "16 – Alger") in list(demo.fields["wilaya"].choices) and list(demo.fields["wilaya"].choices)[0][0] == "")
    check("wilaya inconnue : message français, sans « Select a valid choice »",
          msgs(demo, "wilaya") == ["Cette wilaya n'est pas desservie. Choisissez-en une dans la liste."])
    check("flatten_errors : liste plate sans doublon", flatten_errors(demo) == msgs(demo, "name") + msgs(demo, "wilaya"))
    ctx = user_contact_initial(anna)
    check("pré-remplissage : cliente connectée (nom, e-mail, téléphone)",
          ctx == {"first_name": "Anna", "last_name": "Benali", "email": "Anna@x.dz", "phone": "0550123456"})
    check("pré-remplissage : invitée = {}", user_contact_initial(anonymous) == {} and user_contact_initial(None) == {})

    # -------------------------------------------------------------- accounts
    print("accounts : inscription, connexion, profil, préférences, adresses")
    good = {"full_name": "  Amina   Bensalem Haddad ", "email": "Amina@Test.dz", "password": "Secret12!", "confirm_password": "Secret12!"}
    form = RegisterForm(good)
    check("inscription valide", form.is_valid())
    user = form.save()
    check("inscription : prénom / nom scindés, e-mail en minuscules",
          (user.first_name, user.last_name, user.email) == ("Amina", "Bensalem Haddad", "amina@test.dz"))
    check("inscription : nom d'utilisateur généré (jamais l'e-mail)", user.username == "amina" and user.username != user.email)
    check("inscription : « nouveautés » décoché par défaut -> False", user.profile.marketing_opt_in is False)
    user2 = RegisterForm({**good, "email": "amina@other.dz", "marketing_opt_in": "on"})
    check("inscription : 2e « amina » -> username suffixé, nouveautés cochées",
          user2.is_valid() and user2.save().username == "amina2" and User.objects.get(email="amina@other.dz").profile.marketing_opt_in)
    form = RegisterForm({**good, "email": "ANNA@x.dz"})
    check("inscription : e-mail déjà pris (casse ignorée)", not form.is_valid() and msgs(form, "email") == ["Un compte existe déjà avec cette adresse e-mail."])
    form = RegisterForm({**good, "password": "abc", "confirm_password": "abc"})
    check("inscription : tous les critères manquants listés ensemble (4)", not form.is_valid() and len(msgs(form, "password")) == 4)
    form = RegisterForm({**good, "password": "abcdefgh", "confirm_password": "abcdefgh"})
    check("inscription : « 8 car. » satisfait, 3 critères restants", len(msgs(form, "password")) == 3)
    form = RegisterForm({**good, "confirm_password": "Autre12!"})
    check("inscription : confirmation différente", msgs(form, "confirm_password") == ["Les mots de passe ne correspondent pas."])
    form = RegisterForm({**good, "full_name": "A" * 151 + " B"})
    check("inscription : prénom trop long refusé", msgs(form, "full_name") == ["Ce nom est trop long."])
    check("inscription : aucune case « conditions » exigée (spéc. 6.18)", "terms_accepted" not in RegisterForm().fields)

    form = LoginForm({"email": "anna@x.dz", "password": "Pass123!x"}, request=guest_request())
    check("connexion par e-mail alors que username ≠ e-mail (P6)", form.is_valid() and form.get_user() == anna)
    wrong = LoginForm({"email": "anna@x.dz", "password": "mauvais"}, request=guest_request())
    unknown = LoginForm({"email": "nobody@x.dz", "password": "Pass123!x"}, request=guest_request())
    check("mauvais mot de passe et e-mail inconnu : même message générique",
          msgs(wrong) == msgs(unknown) == [LOGIN_ERROR])
    bea.is_active = False
    bea.save()
    inactive = LoginForm({"email": "bea@x.dz", "password": "Pass123!x"}, request=guest_request())
    check("compte désactivé : même message, rien ne fuite", msgs(inactive) == [LOGIN_ERROR])
    bea.is_active = True
    bea.save()
    check("connexion : « Rester connecté » facultatif", LoginForm({"email": "anna@x.dz", "password": "Pass123!x", "remember_me": "on"},
          request=guest_request()).is_valid())

    form = ProfileForm({"first_name": "Anne", "last_name": "B", "email": "anne@x.dz", "phone": "0661", "date_of_birth": "1990-05-01"}, instance=anna.profile)
    check("profil valide", form.is_valid())
    form.save()
    anna.refresh_from_db()
    check("profil : User et UserProfile réécrits", (anna.first_name, anna.email, anna.profile.phone) == ("Anne", "anne@x.dz", "0661"))
    form = ProfileForm({"first_name": "A", "last_name": "B", "email": "BEA@x.dz"}, instance=anna.profile)
    check("profil : e-mail d'un autre compte refusé", msgs(form, "email") == ["Un autre compte utilise déjà cette adresse e-mail."])
    form = ProfileForm({"first_name": "A", "last_name": "B", "email": "ANNE@x.dz"}, instance=anna.profile)
    check("profil : garder son propre e-mail est permis", form.is_valid())
    future = (timezone.localdate() + timedelta(days=1)).isoformat()
    form = ProfileForm({"first_name": "A", "last_name": "B", "email": "anne@x.dz", "date_of_birth": future}, instance=anna.profile)
    check("profil : naissance dans le futur refusée", msgs(form, "date_of_birth") == ["La date de naissance doit être dans le passé."])
    check("profil : champs pré-remplis depuis User", ProfileForm(instance=anna.profile).fields["email"].initial == "anne@x.dz")

    form = PreferencesForm({"preferred_language": "ar", "promo_opt_in": "on"}, instance=anna.profile)
    check("préférences : langue active + bascules", form.is_valid() and form.cleaned_data["promo_opt_in"] and not form.cleaned_data["marketing_opt_in"])
    form = PreferencesForm({"preferred_language": "zz"}, instance=anna.profile)
    check("préférences : langue inconnue refusée en français", msgs(form, "preferred_language") == ["Cette langue n'est pas proposée."])

    addr = {"label": "Domicile", "street": "1 rue X", "city": "Alger", "postal_code": "16000", "wilaya": "16"}
    check("adresse valide", AddressForm(addr).is_valid())
    form = AddressForm({**addr, "postal_code": "1600"})
    check("adresse : code postal à 4 chiffres", msgs(form, "postal_code") == ["Un code postal algérien comporte 5 chiffres."])
    form = AddressForm({**addr, "postal_code": "19000"})
    check("adresse : deux premiers chiffres ≠ wilaya", len(msgs(form, "postal_code")) == 1 and "wilaya (16)" in msgs(form, "postal_code")[0])
    form = AddressForm({**addr, "wilaya": "99"})
    check("adresse : wilaya inconnue", msgs(form, "wilaya") == ["Cette wilaya n'est pas desservie. Choisissez-en une dans la liste."])
    form = AddressForm({**addr, "postal_code": " 16000 "})
    check("adresse : code postal nettoyé des espaces", form.is_valid() and form.cleaned_data["postal_code"] == "16000")

    # Un ModelForm invalide modifie quand même l'instance en mémoire : on relit la cliente depuis la base.
    anna = User.objects.get(pk=anna.pk)

    # ------------------------------------------------------------------ cart
    print("cart : ajout au panier, quantité, code promo")
    base = {"product_id": dress.pk, "quantity": 2, "color": "Noir", "size": "M"}
    form = AddToCartForm(base)
    check("ajout valide", form.is_valid() and form.get_product() == dress)
    selected = form.get_selected_options()
    check("options : défaut de chaque groupe appliqué", {o["option"] for o in selected} == {"Standard", "Mi-longue"})
    form = AddToCartForm({**base, "options": [silk.pk, maxi.pk]})
    form.is_valid()
    selected = form.get_selected_options()
    check("options choisies + prix en texte (P1), sérialisable JSON",
          {o["option"]: o["price_delta"] for o in selected} == {"Soie": "1200.00", "Maxi": "800.00"} and json.dumps(selected))
    form = AddToCartForm({**base, "options": [silk.pk, Option.objects.get(label="Standard").pk]})
    check("deux options du même groupe refusées", msgs(form, "options") == ["Un seul choix est possible pour « Doublure »."])
    form = AddToCartForm({**base, "options": [foreign.pk]})
    check("option d'un autre produit refusée", not form.is_valid() and msgs(form, "options"))
    form = AddToCartForm({**base, "color": ""})
    check("couleur manquante : « Veuillez choisir une couleur. »", msgs(form, "color") == ["Veuillez choisir une couleur."])
    form = AddToCartForm({**base, "color": "Vert"})
    check("couleur inconnue refusée", msgs(form, "color") == ["Cette couleur n'existe pas pour cette pièce."])
    form = AddToCartForm({**base, "size": ""})
    check("taille manquante sur un VÊTEMENT : « Veuillez choisir une taille. » (BR-CAT-05)", msgs(form, "size") == ["Veuillez choisir une taille."])
    form = AddToCartForm({**base, "size": "XXL"})
    check("taille inconnue refusée", msgs(form, "size") == ["Cette taille n'existe pas pour cette pièce."])
    form = AddToCartForm({"product_id": scarf.pk, "quantity": 1})
    check("accessoire à tailles : taille exigée", msgs(form, "size") == ["Veuillez choisir une taille."])
    form = AddToCartForm({"product_id": abaya.pk, "quantity": 1, "color": "Noir", "size": "M"})
    check("pièce sans tailles : taille postée ignorée, pas d'erreur", form.is_valid() and form.cleaned_data["size"] == "")
    form = AddToCartForm({"product_id": abaya.pk, "quantity": 5, "color": "Noir"})
    check("stock insuffisant : « Il n'en reste que 3 »", msgs(form, "quantity") == ["Il n'en reste que 3 de « Abaya brodée »."])
    form = AddToCartForm({"product_id": gone.pk, "quantity": 1, "color": "Noir"})
    check("pièce épuisée : message dédié", msgs(form, "quantity") == ["« Robe épuisée » est épuisé."])
    form = AddToCartForm({"product_id": pre.pk, "quantity": 50, "color": "Ivoire"})
    check("précommande : pas de contrôle de stock", form.is_valid())
    check("pièce désactivée : « n'est plus disponible »", msgs(AddToCartForm({**base, "product_id": hidden.pk}), "product_id") == ["Cet article n'est plus disponible."])
    check("produit inconnu refusé", not AddToCartForm({**base, "product_id": 99999}).is_valid())
    check("quantité 0 refusée, en français", msgs(AddToCartForm({**base, "quantity": 0}), "quantity") == ["La quantité doit être d'au moins 1."])
    all_errors = flatten_errors(AddToCartForm({"product_id": dress.pk, "quantity": 1}))
    check("P4 : couleur ET taille manquantes -> deux messages à afficher", all_errors == ["Veuillez choisir une couleur.", "Veuillez choisir une taille."])
    check("quantité du stepper : plancher 1", not CartItemUpdateForm({"quantity": 0}).is_valid() and CartItemUpdateForm({"quantity": 3}).is_valid())

    now = timezone.now()
    ok_promo = PromoCode.objects.create(code="NAY10", discount_percent=Decimal("10"), valid_from=now - timedelta(days=1), valid_until=now + timedelta(days=1))
    PromoCode.objects.create(code="OLD", discount_percent=Decimal("10"), valid_from=now - timedelta(days=3), valid_until=now - timedelta(days=1))
    PromoCode.objects.create(code="OFF", discount_percent=Decimal("10"), valid_from=now - timedelta(days=1), valid_until=now + timedelta(days=1), is_active=False)
    PromoCode.objects.create(code="GROS", discount_percent=Decimal("5"), valid_from=now - timedelta(days=1), valid_until=now + timedelta(days=1), min_order_value=Decimal("50000"))
    cart = Cart.objects.create(session_key="s1")
    CartItem.objects.create(cart=cart, product=dress, quantity=1)
    form = PromoCodeForm({"code": " nay10 "}, cart=cart)
    check("promo : code valide, casse et espaces ignorés", form.is_valid() and form.get_promo_code() == ok_promo and form.cleaned_data["code"] == "NAY10")
    refusals = [msgs(PromoCodeForm({"code": c}, cart=cart), "code") for c in ("ZZZ", "OLD", "OFF", "GROS", "")]
    check("promo : inconnu / expiré / désactivé / minimum / vide -> « Ce code promo n'est pas valide. »",
          all(r == [PROMO_INVALID_MESSAGE] for r in refusals) and PROMO_INVALID_MESSAGE == "Ce code promo n'est pas valide.")

    # --------------------------------------------------------------- catalog
    print("catalog : filtres, recherche, avis")
    form = ClothingFilterForm({})
    kw = form.filter_kwargs()
    check("filtres vêtements : vide = aucun filtre, tri « Nouveautés »",
          kw == {"category_slugs": None, "max_price": None, "min_length_cm": None, "availability": None, "colors": None, "sort": "newest"} and not form.is_filtered())
    form = ClothingFilterForm({"category": [cat_c.slug], "max_price": "8000", "min_length": "110", "availability": ["in_stock"], "color": ["Noir"], "sort": "price_asc"})
    kw = form.filter_kwargs()
    check("filtres vêtements : traduits pour le moteur", kw == {"category_slugs": [cat_c.slug], "max_price": Decimal("8000"),
          "min_length_cm": 110, "availability": ["in_stock"], "colors": ["Noir"], "sort": "price_asc"} and form.is_filtered())
    found = filter_and_sort_products(Product.objects.filter(product_type=C, is_active=True), **kw)
    check("filtres vêtements : branchés sur filter_and_sort_products", [p.slug for p in found] == ["robe"])
    form = ClothingFilterForm({"max_price": "abc", "sort": "zzz", "min_length": "7", "category": ["nope"]})
    check("chaîne de requête bricolée : ignorée, jamais d'erreur", form.filter_kwargs()["max_price"] is None
          and form.filter_kwargs()["sort"] == "newest" and form.filter_kwargs()["min_length_cm"] is None and form.filter_kwargs()["category_slugs"] is None)
    check("filtres : couleurs construites depuis les couleurs utilisées",
          [c[0] for c in ClothingFilterForm().fields["color"].choices] == ["Ivoire", "Noir", "Rouge"])
    check("filtres : catégorie accessoire refusée côté vêtements", not ClothingFilterForm({"category": [cat_a.slug]}).filter_kwargs()["category_slugs"])
    check("filtres : disponibilité par défaut cochée (initial)", ClothingFilterForm().fields["availability"].initial == ["in_stock", "pre_order"])
    check("filtres : les deux cases cochées = non filtré", not ClothingFilterForm({"availability": ["in_stock", "pre_order"]}).is_filtered())
    check("filtres : les deux cases cochées = aucun filtre de disponibilité (la pièce épuisée reste visible)",
          ClothingFilterForm({"availability": ["in_stock", "pre_order"]}).filter_kwargs()["availability"] is None
          and ClothingFilterForm({"availability": ["pre_order"]}).filter_kwargs()["availability"] == ["pre_order"])
    from django.http import QueryDict
    bare = ClothingFilterForm.from_query(QueryDict(""))
    check("filtres : sans paramètre, formulaire lié aux défauts (disponibilité cochée) et non filtré",
          bare.is_bound and bare["availability"].value() == ["in_stock", "pre_order"] and not bare.is_filtered())
    check("filtres : avec des paramètres, une case décochée le reste",
          ClothingFilterForm.from_query(QueryDict("sort=price_asc")).valid_data().get("availability") == [])
    check("filtres accessoires : sans paramètre, lié et non filtré", not AccessoryFilterForm.from_query(QueryDict("")).is_filtered())
    check("filtres : longueurs 90 / 110 / 130", [c[0] for c in ClothingFilterForm().fields["min_length"].choices][1:] == ["90", "110", "130"])
    check("tri vêtements : 5 choix dont « Plus longues »", [c[0] for c in ClothingFilterForm().fields["sort"].choices][-1] == "longest")

    form = AccessoryFilterForm({"in_stock_only": "on", "max_price": "2000", "sort": "longest"})
    kw = form.filter_kwargs()
    check("filtres accessoires : en stock, prix, « Plus longues » non proposé (retombe sur défaut)",
          kw["in_stock_only"] and kw["max_price"] == Decimal("2000") and kw["sort"] == "newest" and "colors" not in kw and "min_length_cm" not in kw)
    check("tri accessoires : 4 choix", len(AccessoryFilterForm().fields["sort"].choices) == 4)
    check("filtres accessoires : catégories de type accessoire seulement",
          list(AccessoryFilterForm().fields["category"].queryset) == [cat_a])
    found = filter_and_sort_products(Product.objects.filter(product_type=A, is_active=True), **kw)
    check("filtres accessoires : branchés sur le moteur (sac épuisé écarté)", [p.slug for p in found] == ["foulard"])

    check("recherche : texte + type", SearchForm({"q": "  robe ", "type": "clothing"}).search_kwargs() == ("robe", "clothing"))
    check("recherche : « Tout » -> pas de type", SearchForm({"q": "x", "type": "all"}).search_kwargs() == ("x", None))
    check("recherche : type inconnu -> « Tout », vide -> chaîne vide", SearchForm({"q": "x", "type": "motorcycle"}).search_kwargs() == ("x", None)
          and SearchForm({}).search_kwargs() == ("", None))
    check("recherche : pastilles « Tout / Vêtements / Accessoires »", [c[1] for c in SearchForm().fields["type"].choices] == ["Tout", "Vêtements", "Accessoires"])

    check("avis : une simple note suffit", ReviewForm({"rating": "4"}).is_valid())
    check("avis : note manquante, message français", msgs(ReviewForm({"title": "x"}), "rating") == ["Veuillez choisir une note."])
    check("avis : note 6 ou 0 refusée", not ReviewForm({"rating": "6"}).is_valid() and not ReviewForm({"rating": "0"}).is_valid())
    form = ReviewForm({"rating": "5", "title": "Superbe", "body": "Très belle robe", "is_verified_purchase": "on", "user": bea.pk, "is_approved": ""})
    check("avis : « Achat vérifié », auteur et approbation ne sont pas des champs du formulaire",
          set(form.fields) == {"rating", "title", "body"} and form.is_valid() and form.cleaned_data["rating"] == 5)
    first = Review.objects.create(product=dress, user=anna, author_name="Anne", rating=3)
    form = ReviewForm.for_customer(anna, dress, {"rating": "5"})
    check("avis : renvoyer le formulaire MODIFIE l'avis existant (un par cliente et produit)", form.instance.pk == first.pk)
    check("avis : première fois = instance vierge", ReviewForm.for_customer(bea, dress).instance.pk is None)

    # ---------------------------------------------------------------- orders
    print("orders : coordonnées, livraison, paiement, recherche invitée, justificatif")
    info = {"first_name": " Amel ", "last_name": "B", "email": "Amel@X.dz", "phone": "0550123456"}
    form = CheckoutInformationForm(info)
    check("coordonnées valides, nettoyées", form.is_valid() and form.cleaned_data["first_name"] == "Amel" and form.cleaned_data["email"] == "amel@x.dz")
    check("coordonnées : tout est obligatoire (4 messages)", len(msgs(CheckoutInformationForm({}))) == 4)

    delivery = {"street": "1 rue X", "city": "Alger", "postal_code": "16000", "wilaya": "16", "delivery_method": "standard"}
    check("livraison valide", CheckoutDeliveryForm(delivery).is_valid())
    form = CheckoutDeliveryForm({**delivery, "postal_code": "19000"})
    check("livraison : code postal ≠ wilaya (même règle que les adresses)", len(msgs(form, "postal_code")) == 1)
    form = CheckoutDeliveryForm({**delivery, "postal_code": "160"})
    check("livraison : code postal trop court", msgs(form, "postal_code") == ["Un code postal algérien comporte 5 chiffres."])
    Wilaya.objects.filter(code="31").update(is_active=False)
    from core.constants import clear_choice_cache
    clear_choice_cache()
    form = CheckoutDeliveryForm({**delivery, "wilaya": "31", "postal_code": "31000"})
    check("livraison : wilaya retirée depuis l'ouverture de la page = erreur de formulaire", msgs(form, "wilaya") == ["Cette wilaya n'est pas desservie. Choisissez-en une dans la liste."])
    Wilaya.objects.filter(code="31").update(is_active=True)
    clear_choice_cache()
    check("livraison : les trois modes", [c[0] for c in CheckoutDeliveryForm().fields["delivery_method"].choices] == ["standard", "express", "desk"])
    check("livraison : mode inconnu refusé", msgs(CheckoutDeliveryForm({**delivery, "delivery_method": "drone"}), "delivery_method") == ["Ce mode de livraison n'existe pas."])

    cs = CheckoutSettings.get_solo()
    company = CompanyInfo.get_solo()
    plan = InstallmentPlan.objects.create(term_months=3, apr=Decimal("0"))
    InstallmentPlan.objects.create(term_months=6, apr=Decimal("0"), is_active=False)
    tier = ProtectionTier.objects.create(name="essential", price=Decimal("2000"))
    cs.card_payments_enabled = False
    cs.save()
    company.sales_rip = company.sales_ccp_number = ""
    company.save()
    form = CheckoutPaymentForm({"payment_method": "manual"})
    check("paiement : défaut = commande manuelle, « Mémoriser » coché par défaut",
          form.fields["payment_method"].initial == "manual" and form.fields["save_payment_method"].initial is True)
    check("paiement (cartes coupées, pas de RIP) : seul « manuel » est un choix",
          [c[0] for c in form.fields["payment_method"].choices] == ["manual"] and form.is_valid())
    by = {o["value"]: o for o in form.payment_options}
    check("paiement : carte grisée avec sa note, BaridiMob masquée",
          not by["cib"]["enabled"] and by["cib"]["note"] == cs.card_payments_unavailable_note and not by["cib"]["hidden"]
          and not by["baridimob"]["enabled"] and by["baridimob"]["hidden"] and by["manual"]["enabled"])
    form = CheckoutPaymentForm({"payment_method": "cib"})
    check("onglet périmé : carte refusée avec la raison, pas « choix invalide »", msgs(form, "payment_method") == [CARD_UNAVAILABLE_MESSAGE]
          and CARD_UNAVAILABLE_MESSAGE.startswith("Le paiement par carte n'est pas encore disponible"))
    form = CheckoutPaymentForm({"payment_method": "baridimob"})
    check("BaridiMob sans RIP / CCP : refusée côté serveur", msgs(form, "payment_method") == [BARIDIMOB_UNAVAILABLE_MESSAGE])
    form = CheckoutPaymentForm({"payment_method": "manual", "installment_plan": plan.pk})
    check("cartes coupées : plan échelonné masqué et ignoré", form.is_valid() and form.cleaned_data["installment_plan"] is None
          and form.fields["installment_plan"].disabled)
    form = CheckoutPaymentForm({"payment_method": "manual", "protection_tier": tier.pk})
    check("protection NAYRA : permise avec tout mode", form.is_valid() and form.cleaned_data["protection_tier"] == tier)
    check("protection : formule inconnue refusée", not CheckoutPaymentForm({"payment_method": "manual", "protection_tier": 9999}).is_valid())

    cs.card_payments_enabled = True
    cs.save()
    company.sales_rip = "00799999000123456789"
    company.save()
    form = CheckoutPaymentForm({"payment_method": "manual", "installment_plan": plan.pk})
    check("plan échelonné + mode non carte : erreur", msgs(form, "installment_plan") == ["Le paiement échelonné n'est possible qu'avec une carte CIB / Edahabia."])
    form = CheckoutPaymentForm({"payment_method": "cib", "installment_plan": plan.pk})
    check("plan échelonné + carte : accepté", form.is_valid() and form.cleaned_data["installment_plan"] == plan)
    check("plan inactif non proposé", not CheckoutPaymentForm({"payment_method": "cib", "installment_plan": InstallmentPlan.objects.get(term_months=6).pk}).is_valid())
    form = CheckoutPaymentForm({"payment_method": "baridimob"})
    check("RIP renseigné : BaridiMob proposée et valide", form.is_valid() and [c[0] for c in form.fields["payment_method"].choices] == ["cib", "baridimob", "manual"])
    check("tous les modes activés : aucune note ni masquage", all(o["enabled"] and not o["hidden"] for o in form.payment_options))
    cs.card_payments_enabled = False
    cs.save()
    company.sales_rip = ""
    company.save()

    guest_order = make_order(guest_email="Invitee@x.dz")
    member_order = make_order(user=anna)
    form = GuestOrderLookupForm({"reference": f"  {guest_order.reference.lower()} ", "email": "INVITEE@x.dz"})
    check("recherche invitée : référence normalisée, e-mail sans casse", form.is_valid() and form.get_order() == guest_order)
    results = [GuestOrderLookupForm(d).errors.get("__all__") for d in (
        {"reference": guest_order.reference, "email": "autre@x.dz"},
        {"reference": "NAY-0000-0000", "email": "invitee@x.dz"},
        {"reference": member_order.reference, "email": member_order.contact_email},
    )]
    check("recherche invitée : un seul message pour e-mail faux / référence inconnue / commande d'un compte",
          all(r == [LOOKUP_ERROR] for r in results))
    check("recherche invitée : e-mail invalide signalé en français", "Cette adresse e-mail n'est pas valide." in msgs(GuestOrderLookupForm({"reference": "X", "email": "pas-un-mail"}), "email"))

    form = OrderStatusFilterForm({"status": "shipped"})
    check("filtre statut : valeur valide", form.selected_status() == "shipped")
    check("filtre statut : « all », vide ou inconnu -> tous", OrderStatusFilterForm({"status": "all"}).selected_status() is None
          and OrderStatusFilterForm({}).selected_status() is None and OrderStatusFilterForm({"status": "bidon"}).selected_status() is None)
    check("filtre statut : libellé « Toutes les commandes »", OrderStatusFilterForm().fields["status"].choices[0] == ("all", "Toutes les commandes"))

    # --- retours (2c) : ReturnRequestForm, ReturnStatusFilterForm
    from django.core.files.uploadedfile import SimpleUploadedFile as _Upload

    from orders.forms import RETURN_NO_LINE_ERROR, RETURN_PHOTO_REASON_ERROR, ReturnRequestForm, ReturnStatusFilterForm
    from orders.models import ReturnReason, ReturnStatus
    from orders.returns import build_return_pricing, returnable_lines

    ret_order = make_order(lines=[(dress, 2), (scarf, 1)])
    Order.objects.filter(pk=ret_order.pk).update(subtotal=Decimal("15300"), shipping_cost=Decimal("500"), total=Decimal("15800"))
    ret_order.refresh_from_db()
    ret_lines = returnable_lines(ret_order)
    d_line, s_line = ret_lines[0][0], ret_lines[1][0]
    rform = lambda data=None, files=None: ReturnRequestForm(data, files, order=ret_order, lines=ret_lines)
    png = lambda: _Upload("defaut.png", b"\x89PNG\r\n", content_type="image/png")

    form = rform()
    check("retour : motif, précisions, photo et un champ de quantité par ligne retournable (maximum = unités restantes)",
          list(form.fields) == ["reason", "comment", "photo", f"qty_{d_line.pk}", f"qty_{s_line.pk}"]
          and form.fields[f"qty_{d_line.pk}"].max_value == 2 and form.fields[f"qty_{s_line.pk}"].max_value == 1
          and [n for _, n, _ in form.quantity_fields] == [2, 1])
    check("retour : champs stylés du design system, motif en cartes (radio), photo facultative limitée aux formats du justificatif",
          "form-control" in form.fields["comment"].widget.attrs["class"] and "qty-field" in form.fields[f"qty_{d_line.pk}"].widget.attrs["class"]
          and isinstance(form.fields["reason"].widget, forms.RadioSelect) and not form.fields["photo"].required
          and "image/png" in form.fields["photo"].widget.attrs["accept"] and len(form.fields["reason"].choices) == 5)
    form = rform({"reason": "size", f"qty_{d_line.pk}": "1"})
    check("retour : demande valide -> quantités retenues sans les zéros, commentaire facultatif",
          form.is_valid() and form.chosen_quantities() == {d_line.pk: 1} and form.cleaned_data["comment"] == "")
    form = rform({"reason": "size", f"qty_{d_line.pk}": "0", f"qty_{s_line.pk}": ""})
    check("retour : aucune quantité -> une seule erreur, en français", not form.is_valid() and form.non_field_errors() == [RETURN_NO_LINE_ERROR])
    form = rform({"reason": "size", f"qty_{d_line.pk}": "3"})
    check("retour : quantité au-delà de l'achat -> erreur sur la ligne, sans doublon « aucun article »",
          f"qty_{d_line.pk}" in form.errors and "Il reste 2 unité(s) retournable(s)" in form.errors[f"qty_{d_line.pk}"][0] and not form.non_field_errors())
    form = rform({"reason": "size", f"qty_{d_line.pk}": "-1"})
    check("retour : quantité négative refusée en français", form.errors.get(f"qty_{d_line.pk}") == ["La quantité ne peut pas être négative."])
    form = rform({"reason": "size", f"qty_{d_line.pk}": "x"})
    check("retour : quantité non numérique refusée en français", form.errors.get(f"qty_{d_line.pk}") == ["Indiquez une quantité sous forme de nombre entier."])
    form = rform({f"qty_{d_line.pk}": "1"})
    check("retour : motif obligatoire, motif inconnu refusé", form.errors.get("reason") == ["Choisissez un motif de retour."]
          and "reason" in rform({"reason": "zzz", f"qty_{d_line.pk}": "1"}).errors)
    form = rform({"reason": "size", f"qty_{d_line.pk}": "1"}, {"photo": png()})
    check("retour : photo refusée avec un motif qui n'est pas « défectueux »", form.errors.get("photo") == [RETURN_PHOTO_REASON_ERROR])
    form = rform({"reason": "defect", f"qty_{d_line.pk}": "1"}, {"photo": png()})
    check("retour : photo acceptée pour un défaut", form.is_valid() and form.cleaned_data["photo"].name == "defaut.png")
    form = rform({"reason": "defect", f"qty_{d_line.pk}": "1"}, {"photo": _Upload("virus.exe", b"MZ", content_type="application/octet-stream")})
    check("retour : photo exécutable refusée (mêmes règles que le justificatif de paiement)", "photo" in form.errors and "ne sont pas acceptés" in form.errors["photo"][0])
    form = rform({"reason": "size", f"qty_{d_line.pk}": "2", f"qty_{s_line.pk}": "1"})
    form.is_valid()
    quote = form.pricing()
    check("retour : aperçu = build_return_pricing (une seule formule), articles seuls pour un motif sans faute du vendeur",
          quote == build_return_pricing(ret_order, [(d_line, 2), (s_line, 1)], "size") and quote["shipping_amount"] == Decimal("0.00")
          and quote["items_amount"] == Decimal("15300.00") and quote["total"] == Decimal("15300.00"))
    form = rform({"reason": "defect", f"qty_{d_line.pk}": "1"})
    form.is_valid()
    quote = form.pricing()
    check("retour : motif « défectueux » -> part de livraison ajoutée (prorata, jamais plus que la livraison payée)",
          quote["shipping_amount"] == Decimal("225.49") and quote["total"] == quote["items_amount"] + quote["shipping_amount"] <= Decimal("15800"))
    form = rform({"reason": "size"})
    form.is_valid()
    check("retour : aucun aperçu sans sélection", form.pricing() is None)
    check("filtre retours : valeur valide, « all », vide ou inconnue -> tous",
          ReturnStatusFilterForm({"status": "approved"}).selected_status() == "approved"
          and all(ReturnStatusFilterForm(d).selected_status() is None for d in ({"status": "all"}, {}, {"status": "bidon"})))
    check("filtre retours : « Tous les retours » puis les six statuts", ReturnStatusFilterForm().fields["status"].choices[0] == ("all", "Tous les retours")
          and len(ReturnStatusFilterForm().fields["status"].choices) == 1 + len(ReturnStatus.choices))

    transfer = make_order(method=PaymentMethod.BARIDIMOB)
    check("(préalable) commande virement : justificatif attendu", transfer.can_upload_payment_proof)
    png = lambda name="recu.png", ctype="image/png", data=b"\x89PNG\r\n": SimpleUploadedFile(name, data, content_type=ctype)
    form = PaymentProofForm({"amount_declared": "1000", "transaction_reference": "T1"}, {"file": png()}, order=transfer)
    check("justificatif valide", form.is_valid())
    form = PaymentProofForm({}, {}, order=transfer)
    check("justificatif : fichier obligatoire, message français", msgs(form, "file") == ["Veuillez joindre votre justificatif de paiement."])
    form = PaymentProofForm({}, {"file": png("virus.exe", "application/octet-stream")}, order=transfer)
    check("justificatif : extension .exe refusée", not form.is_valid() and "file" in form.errors)
    form = PaymentProofForm({}, {"file": png("recu.png", "application/zip")}, order=transfer)
    check("justificatif : contenu déclaré ≠ image refusé (extension ET type)", not form.is_valid() and "file" in form.errors)
    form = PaymentProofForm({}, {"file": png("gros.pdf", "application/pdf", b"x" * (10 * 1024 * 1024 + 1))}, order=transfer)
    check("justificatif : plus de 10 Mo refusé", not form.is_valid() and "file" in form.errors)
    form = PaymentProofForm({"amount_declared": "0"}, {"file": png()}, order=transfer)
    check("justificatif : montant ≤ 0 refusé", msgs(form, "amount_declared") == ["Indiquez le montant que vous avez réellement viré."])
    check("justificatif : montant, référence et message facultatifs", PaymentProofForm({}, {"file": png()}, order=transfer).is_valid())
    check("justificatif : attribut accept posé sur le champ", "application/pdf" in PaymentProofForm().fields["file"].widget.attrs["accept"])
    proof = PaymentProof(order=transfer)
    saved = PaymentProofForm({}, {"file": png()}, instance=proof, order=transfer)
    check("justificatif : se sauvegarde sur l'instance posée par la vue", saved.is_valid() and saved.save().pk is not None)
    transfer.refresh_from_db()
    check("justificatif : après dépôt, 2e justificatif refusé (une seule vérification à la fois)",
          msgs(PaymentProofForm({}, {"file": png()}, order=transfer)) == ["Cette commande n'attend pas de justificatif de paiement pour le moment."])
    check("justificatif : commande sans virement refusée", not PaymentProofForm({}, {"file": png()}, order=guest_order).is_valid())

    # -------------------------------------------------------------- bookings
    print("bookings : essayage, retouche")
    s1 = Store.objects.create(name="NAYRA Alger Centre", city="Alger", wilaya="16", address="12 rue Didouche Mourad, Alger",
                              phone="021", latitude=Decimal("36.7538"), longitude=Decimal("3.0588"), hours="9h-19h")
    closed = Store.objects.create(name="NAYRA Fermé", city="Oran", wilaya="31", address="Oran", phone="041",
                                  latitude=Decimal("35.7"), longitude=Decimal("-0.63"), hours="-", is_active=False)
    tomorrow = timezone.localdate() + timedelta(days=1)
    fit = {"product": dress.pk, "store": s1.pk, "date": tomorrow.isoformat(), "time_slot": "morning", "first_name": "Amel", "last_name": "B",
           "email": "amel@x.dz", "phone": "0550", "usual_size": "M", "terms_acknowledged": "on"}
    form = FittingBookingForm(fit)
    check("essayage valide", form.is_valid())
    booking = form.save(commit=False)
    booking.user = anna
    booking.save()
    check("essayage : statut « Demandé » à la création", booking.status == BookingStatus.REQUESTED)
    for label, bad_date in (("aujourd'hui", timezone.localdate()), ("hier", timezone.localdate() - timedelta(days=1))):
        form = FittingBookingForm({**fit, "date": bad_date.isoformat(), "time_slot": "afternoon"})
        check(f"essayage : date {label} refusée, UNE seule fois (pas de doublon formulaire + modèle)",
              msgs(form, "date") == ["La date doit être au plus tôt demain."])
    form = FittingBookingForm({k: v for k, v in fit.items() if k != "terms_acknowledged"} | {"time_slot": "afternoon"})
    check("essayage : conditions non acceptées -> un seul message, sans « BR-BK »", msgs(form, "terms_acknowledged") == ["Veuillez accepter les conditions d'essayage pour réserver."])
    form = FittingBookingForm(fit)
    check("essayage : créneau déjà demandé -> erreur de formulaire, pas d'erreur serveur", msgs(form, "time_slot") == [
        "Ce magasin a déjà une réservation à cette date et sur ce créneau. Choisissez un autre créneau."])
    booking.status = BookingStatus.CANCELLED
    booking.save()
    check("essayage : créneau libéré après annulation", FittingBookingForm(fit).is_valid())
    check("essayage : autre créneau du même jour libre", FittingBookingForm({**fit, "time_slot": "afternoon"}).is_valid())
    check("essayage : accessoire refusé (vêtements seulement)", "product" in FittingBookingForm({**fit, "product": scarf.pk, "time_slot": "afternoon"}).errors)
    check("essayage : magasin fermé refusé", msgs(FittingBookingForm({**fit, "store": closed.pk}), "store") == ["Ce magasin n'est pas disponible."])
    check("essayage : créneau inconnu refusé", msgs(FittingBookingForm({**fit, "time_slot": "night"}), "time_slot") == ["Ce créneau n'est pas proposé."])
    check("essayage : pièce désactivée refusée", "product" in FittingBookingForm({**fit, "product": hidden.pk, "time_slot": "afternoon"}).errors)
    prefilled = FittingBookingForm(user=anna)
    check("essayage : cliente connectée pré-remplie", (prefilled.initial["first_name"], prefilled.initial["email"], prefilled.initial["phone"]) == ("Anne", "anne@x.dz", "0661"))
    check("essayage : invitée non pré-remplie", FittingBookingForm(user=anonymous).initial.get("first_name") is None)
    check("essayage : champ date min = demain", f'min="{tomorrow.isoformat()}"' in str(FittingBookingForm()["date"]))

    tier_hem = AlterationTier.objects.get_or_create(name="hem", defaults={"price": Decimal("800")})[0]
    entry = WardrobeEntry.objects.create(user=anna, product=dress, piece_code="NAYTESTCODE000001")
    other_entry = WardrobeEntry.objects.create(user=bea, product=abaya, piece_code="NAYTESTCODE000002")
    alt = {"store": s1.pk, "alteration_tier": tier_hem.pk, "date": tomorrow.isoformat(), "time_slot": "morning",
           "contact_first_name": "Anne", "contact_last_name": "B", "contact_email": "anne@x.dz", "contact_phone": "0661"}
    form = AlterationBookingForm({**alt, "wardrobe_entry": entry.pk, "product": abaya.pk}, user=anna)
    check("retouche depuis la garde-robe : pièce déduite de l'entrée, `product` posté ignoré", form.is_valid() and form.cleaned_data["product"] == dress)
    booking = form.save(commit=False)
    booking.user = anna
    booking.save()
    check("retouche : enregistrée avec la pièce de l'entrée", booking.product == dress and booking.wardrobe_entry == entry)
    form = AlterationBookingForm({**alt, "time_slot": "afternoon", "wardrobe_entry": other_entry.pk}, user=anna)
    check("retouche : entrée d'une autre cliente refusée côté serveur", msgs(form, "wardrobe_entry") == ["Cette pièce n'appartient pas à votre garde-robe."])
    form = AlterationBookingForm({**alt, "time_slot": "afternoon", "wardrobe_entry": entry.pk}, user=anonymous)
    check("retouche : une invitée ne peut pas réserver sur une entrée",
          msgs(form, "wardrobe_entry") == ["Connectez-vous pour réserver une retouche depuis votre garde-robe."])
    form = AlterationBookingForm({**alt, "time_slot": "afternoon", "product": dress.pk}, user=anonymous)
    check("retouche : invitée avec une pièce du catalogue", form.is_valid() and form.cleaned_data["product"] == dress)
    form = AlterationBookingForm({**alt, "time_slot": "afternoon"}, user=anonymous)
    check("retouche : ni entrée ni pièce -> « Veuillez choisir la pièce à retoucher. »", msgs(form, "product") == ["Veuillez choisir la pièce à retoucher."])
    form = AlterationBookingForm({**{k: v for k, v in alt.items() if k != "alteration_tier"}, "time_slot": "afternoon", "product": dress.pk}, user=anonymous)
    check("retouche : formule (champ caché) obligatoire", msgs(form, "alteration_tier") == ["Veuillez choisir une formule de retouche."]
          and isinstance(form.fields["alteration_tier"].widget, forms.HiddenInput))
    form = AlterationBookingForm({**alt, "product": dress.pk}, user=anonymous)
    check("retouche : créneau pris -> erreur de formulaire", msgs(form, "time_slot") == [
        "Ce magasin a déjà une réservation à cette date et sur ce créneau. Choisissez un autre créneau."])
    form = AlterationBookingForm({**alt, "time_slot": "afternoon", "product": dress.pk, "date": timezone.localdate().isoformat()}, user=anonymous)
    check("retouche : date du jour refusée, une seule fois", msgs(form, "date") == ["La date doit être au plus tôt demain."])
    check("retouche : pièce d'accessoire refusée", "product" in AlterationBookingForm({**alt, "time_slot": "afternoon", "product": scarf.pk}, user=anonymous).errors)
    check("retouche : formules actives seulement", list(AlterationBookingForm().fields["alteration_tier"].queryset) == [tier_hem])
    check("retouche : liste « garde-robe » = ses entrées seulement", list(AlterationBookingForm(user=anna).fields["wardrobe_entry"].queryset) == [entry])
    check("retouche : invitée -> aucune entrée proposée", not AlterationBookingForm(user=anonymous).fields["wardrobe_entry"].queryset.exists())
    pre_alt = AlterationBookingForm(user=anna)
    check("retouche : cliente connectée pré-remplie", pre_alt.initial["contact_first_name"] == "Anne" and pre_alt.initial["contact_email"] == "anne@x.dz")
    order_for_entry = make_order(user=anna, lines=[(dress, 1)])
    cancelled_entry = WardrobeEntry.objects.filter(user=anna, order_item__order=order_for_entry).first()
    check("(préalable) l'achat a créé une entrée de garde-robe", cancelled_entry is not None)
    order_for_entry.status = OrderStatus.CANCELLED
    order_for_entry.save()
    check("retouche : entrées d'une commande annulée écartées, entrée manuelle conservée",
          cancelled_entry not in owned_wardrobe_entries(anna) and entry in owned_wardrobe_entries(anna))

    # ------------------------------------------------------ programs & autres
    print("programs, stores, content, support")
    plan6 = InstallmentPlan.objects.get(term_months=6)
    plan6.is_active, plan6.apr = True, Decimal("0")
    plan6.save()
    form = InstallmentCalculatorForm({"product": abaya.pk, "down_payment": "3000", "term_months": 3})
    check("calculette : saisie valide, durée choisie par nombre de mois", form.is_valid() and form.cleaned_data["term_months"] == plan)
    result = form.calculate()
    check("calculette : 12 000 − 3 000 sur 3 mois = 3 000 / mois (formule des utils)",
          result["monthly_payment"] == Decimal("3000.00") and result["amount_financed"] == Decimal("9000"))
    form = InstallmentCalculatorForm({"product": abaya.pk, "down_payment": "13000", "term_months": 3})
    check("calculette : apport > prix refusé", msgs(form, "down_payment") == ["L'apport ne peut pas dépasser le prix de la pièce."])
    check("calculette : apport négatif refusé", msgs(InstallmentCalculatorForm({"product": abaya.pk, "down_payment": "-1", "term_months": 3}), "down_payment")
          == ["L'apport ne peut pas être négatif."])
    check("calculette : durée inconnue refusée", msgs(InstallmentCalculatorForm({"product": abaya.pk, "down_payment": "0", "term_months": 99}), "term_months") == ["Cette durée n'est pas proposée."])
    check("calculette : accessoire refusé (pièces seulement)", "product" in InstallmentCalculatorForm({"product": scarf.pk, "down_payment": "0", "term_months": 3}).errors)
    check("calculette : apport vide refusé en français", "Indiquez un apport" in msgs(InstallmentCalculatorForm({"product": abaya.pk, "term_months": 3}), "down_payment")[0])

    check("magasins : recherche nettoyée", StoreSearchForm({"q": "  sétif "}).query() == "sétif" and StoreSearchForm({}).query() == "")
    check("magasins : requête trop longue -> tous les magasins", StoreSearchForm({"q": "x" * 101}).query() == "")
    check("aide : recherche nettoyée", FAQSearchForm({"q": " livraison "}).query() == "livraison" and FAQSearchForm({"q": "x" * 151}).query() == "")

    contact = {"department": "press", "name": "Sara", "email": "sara@x.dz", "subject": "Dossier", "message": "Bonjour"}
    form = ContactForm(contact)
    msg = form.save()
    check("contact : service posté (onglet Presse) conservé", msg.pk and msg.department == ContactDepartment.PRESS)
    check("contact : sans service -> Support (onglet par défaut)", ContactForm({**contact, "department": ""}).save().department == ContactDepartment.SUPPORT)
    check("contact : service inconnu refusé", msgs(ContactForm({**contact, "department": "rh"}), "department") == ["Ce service n'existe pas."])
    check("contact : objet facultatif (le modèle l'autorise)", ContactForm({**contact, "subject": ""}).is_valid())
    check("contact : nom, e-mail, message obligatoires, en français",
          sorted(msgs(ContactForm({"department": "sales"}))) == sorted(["Veuillez indiquer votre nom.", "Veuillez indiquer votre adresse e-mail.", "Veuillez écrire votre message."]))
    check("contact : service en champ caché", isinstance(ContactForm().fields["department"].widget, forms.HiddenInput))
    prefill = ContactForm(user=anna)
    check("contact : cliente connectée pré-remplie (nom complet, e-mail)", prefill.initial["name"] == "Anne B" and prefill.initial["email"] == "anne@x.dz")
    help_form = HelpContactForm({"name": "Sara", "email": "sara@x.dz", "subject": "Aide", "message": "Question", "department": "press"})
    saved = help_form.save()
    check("centre d'aide : formulaire sans service, message classé « Support » même si un service est posté",
          "department" not in help_form.fields and saved.department == ContactDepartment.SUPPORT and saved.pk)
    required = {f.name for f in ContactMessage._meta.fields if not f.blank and not f.has_default() and not f.auto_created and f.editable and f.name != "user"}
    check("P11 : tout champ obligatoire du modèle est dans le formulaire embarqué (ou posé par lui)", required - set(help_form.fields) <= {"department"})
    check("centre d'aide : cliente connectée pré-remplie sans erreur", HelpContactForm(user=anna).initial["email"] == "anne@x.dz")

    # --- mot de passe oublié (tranche 23)
    from accounts.forms import PasswordResetRequestForm, SetNewPasswordForm

    ask = PasswordResetRequestForm({"email": "  Anne@X.dz "})
    check("mot de passe oublié : e-mail normalisé (espaces, casse), aucune vérification d'existence dans le formulaire",
          ask.is_valid() and ask.cleaned_data["email"] == "anne@x.dz" and PasswordResetRequestForm({"email": "inconnue@x.dz"}).is_valid())
    check("mot de passe oublié : e-mail vide ou invalide -> phrases françaises",
          PasswordResetRequestForm({"email": ""}).errors["email"] == ["Veuillez indiquer votre adresse e-mail."]
          and PasswordResetRequestForm({"email": "pas-un-email"}).errors["email"] == ["Cette adresse e-mail n'est pas valide."])
    weak = SetNewPasswordForm({"password": "abc", "confirm_password": "abc"})
    reg_weak = RegisterForm({"full_name": "A B", "email": "neuf@x.dz", "password": "abc", "confirm_password": "abc"})
    check("réinitialisation : mot de passe faible -> les quatre critères manquants listés d'un coup, mêmes phrases qu'à l'inscription (BR-ACC-03)",
          not weak.is_valid() and len(weak.errors["password"]) == 4 and weak.errors["password"] == reg_weak.errors["password"])
    check("réinitialisation : confirmation différente refusée en français",
          SetNewPasswordForm({"password": "Abcdef1!", "confirm_password": "Abcdef2!"}).errors["confirm_password"] == ["Les mots de passe ne correspondent pas."])
    check("réinitialisation : mot de passe conforme accepté ; champs vides -> messages « obligatoire »",
          SetNewPasswordForm({"password": "Abcdef1!", "confirm_password": "Abcdef1!"}).is_valid()
          and SetNewPasswordForm({}).errors["password"] == ["Veuillez choisir un mot de passe."]
          and SetNewPasswordForm({}).errors["confirm_password"] == ["Veuillez confirmer votre mot de passe."])
    check("inscription : toujours les mêmes champs dans le même ordre (refonte NewPasswordForm sans effet visible)",
          list(RegisterForm().fields) == ["full_name", "email", "password", "confirm_password", "marketing_opt_in"]
          and RegisterForm().fields["password"].widget.attrs["autocomplete"] == "new-password")

    print(f"\n{len(PASSED)} vérifications réussies.")


if __name__ == "__main__":
    try:
        run()
    finally:
        connection.creation.destroy_test_db(":memory:", verbosity=0)
