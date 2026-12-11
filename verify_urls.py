"""
Vérification de l'étape « urls » : chaque route nommée se résout, aucune route littérale n'est avalée par une route
dynamique (P3), les chemins publics sont ceux de la spéc. 2.3, les noms que les notifications appellent existent.

    python verify_urls.py            # contrôle d'étape (signale les vues encore factices)
    python verify_urls.py --final    # échoue s'il reste une vue factice
"""
import importlib
import os
import sys

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.conf import settings
from django.contrib import admin
from django.test.utils import override_settings
from django.urls import resolve, reverse
from django.urls.converters import IntConverter, SlugConverter

settings.ALLOWED_HOSTS = ["testserver"]
PASSED = []


def check(label, condition):
    assert condition, f"ÉCHEC : {label}"
    PASSED.append(label)
    print(f"  ok  {label}")


# Les classes d'admin arrivent à l'étape « admin » : modèles enregistrés à vide pour reverse("admin:…").
from bookings.models import AlterationBooking as _AB, FittingBooking as _FB
from cart.models import Cart as _Cart
from catalog.models import Favorites as _Fav, Review as _Rev
from orders.models import Order as _Order, PaymentProof as _PP
from support.models import ContactMessage as _CM

for _model in (_AB, _FB, _Cart, _Fav, _Rev, _Order, _PP, _CM):
    if not admin.site.is_registered(_model):
        admin.site.register(_model)

APPS = ["content", "catalog", "cart", "orders", "accounts", "bookings", "stores", "programs", "support"]


def sample(converter):
    if isinstance(converter, IntConverter):
        return 1
    if isinstance(converter, SlugConverter):
        return "robe-du-soir"
    return "NAY-2026-0001"


def routes(app):
    module = importlib.import_module(f"{app}.urls")
    return module.app_name, module.urlpatterns


print("urls : chaque route nommée se résout vers elle-même")
total = 0
for app in APPS:
    ns, patterns = routes(app)
    check(f"{app} : espace de noms « {ns} »", ns == app)
    for p in patterns:
        kwargs = {name: sample(conv) for name, conv in p.pattern.converters.items()}
        url = reverse(f"{ns}:{p.name}", kwargs=kwargs)
        match = resolve(url)
        assert match.view_name == f"{ns}:{p.name}", f"ÉCHEC : {url} se résout vers {match.view_name}, pas {ns}:{p.name}"
        total += 1
check(f"{total} routes : reverse puis resolve retombent sur le même nom", total > 0)

print("urls : une route littérale précède toute route dynamique qui pourrait l'avaler (P3)")
for app in APPS:
    ns, patterns = routes(app)
    for j, later in enumerate(patterns):
        if later.pattern.converters:
            continue
        path_ = str(later.pattern)
        for earlier in patterns[:j]:
            if earlier.pattern.converters:
                assert earlier.pattern.match(path_) is None, f"ÉCHEC : {ns}:{earlier.name} avale la route littérale {path_}"
    check(f"{app} : aucune route littérale avalée", True)
check("P3 : composer-ma-tenue/total/ -> JSON, pas le slug",
      resolve("/composer-ma-tenue/total/").view_name == "catalog:look_total"
      and resolve("/composer-ma-tenue/robe-du-soir/").view_name == "catalog:look_builder_piece")
check("P3 : commandes/suivi/ n'est pas une référence", resolve("/commandes/suivi/").view_name == "orders:guest_order_lookup")
check("P3 : recherche/suggestions/ propre", resolve("/recherche/suggestions/").view_name == "catalog:search_suggest")

print("urls : chemins publics français de la spéc. 2.3")
expected = {
    "content:home": "/", "content:about": "/a-propos/", "content:story_list": "/journal/",
    "catalog:shop": "/boutique/", "catalog:accessories": "/accessoires/", "catalog:search": "/recherche/",
    "catalog:look_builder": "/composer-ma-tenue/", "catalog:compare": "/comparer/", "catalog:favorites": "/favoris/",
    "cart:cart_detail": "/panier/",
    "orders:checkout_information": "/commande/coordonnees/", "orders:checkout_delivery": "/commande/livraison/",
    "orders:checkout_payment": "/commande/paiement/", "orders:checkout_review": "/commande/verification/",
    "orders:order_list": "/commandes/", "orders:guest_order_lookup": "/commandes/suivi/",
    "orders:chargily_webhook": "/paiements/chargily/webhook/",
    "statistiques": "/admin/statistiques/",
    "accounts:password_reset": "/mot-de-passe-oublie/", "accounts:password_reset_sent": "/mot-de-passe-oublie/envoye/",
    "accounts:password_reset_done": "/reinitialisation/terminee/",
    "accounts:login": "/connexion/", "accounts:register": "/inscription/", "accounts:account": "/compte/",
    "stores:store_list": "/magasins/", "bookings:fitting": "/reservations/essayage/",
    "bookings:alteration": "/reservations/retouches/", "bookings:store_queue": "/reservations/file-magasin/",
    "programs:installment": "/paiement-echelonne/", "programs:protection": "/protection/",
    "content:support": "/aide/", "support:contact": "/contact/",
    "content:terms": "/conditions-generales/", "content:privacy": "/confidentialite/",
}
check("tous les chemins de la table du plan du site", all(reverse(name) == path_ for name, path_ in expected.items()))
check("mot de passe oublié : /reinitialisation/<uidb64>/<jeton>/ ; « terminee » n'est pas pris pour un jeton (P3)",
      reverse("accounts:password_reset_confirm", kwargs={"uidb64": "Mg", "token": "abc-123"}) == "/reinitialisation/Mg/abc-123/"
      and resolve("/reinitialisation/terminee/").view_name == "accounts:password_reset_done"
      and resolve("/reinitialisation/Mg/abc-123/").view_name == "accounts:password_reset_confirm")
check("fiche produit, suivi, facture, confirmation, paiement",
      reverse("catalog:product_detail", kwargs={"slug": "x"}) == "/produits/x/"
      and reverse("orders:order_success", args=["NAY-2026-0001"]) == "/commandes/NAY-2026-0001/confirmation/"
      and reverse("orders:order_track", args=["R"]) == "/commandes/R/suivi/"
      and reverse("orders:order_invoice", args=["R"]) == "/commandes/R/facture/"
      and reverse("orders:order_payment", args=["R"]) == "/commandes/R/paiement/"
      and reverse("orders:order_detail", args=["R"]) == "/commandes/R/")
check("retours : /commandes/<réf>/retour/ avant <réf>/, /retours/, confirmation, annulation, détail ; « confirmation » et « annuler » ne sont pas des références (P3)",
      reverse("orders:return_request", args=["R"]) == "/commandes/R/retour/" and reverse("orders:return_list") == "/retours/"
      and reverse("orders:return_confirmation", args=["RET-2026-0001"]) == "/retours/RET-2026-0001/confirmation/"
      and reverse("orders:return_cancel", args=["RET-2026-0001"]) == "/retours/RET-2026-0001/annuler/"
      and reverse("orders:return_detail", args=["RET-2026-0001"]) == "/retours/RET-2026-0001/"
      and resolve("/commandes/R/retour/").view_name == "orders:return_request" and resolve("/retours/").view_name == "orders:return_list"
      and resolve("/retours/RET-2026-0001/annuler/").view_name == "orders:return_cancel"
      and resolve("/retours/RET-2026-0001/").view_name == "orders:return_detail")
check("composer-ma-tenue/<slug>/", reverse("catalog:look_builder_piece", kwargs={"slug": "robe"}) == "/composer-ma-tenue/robe/")
check("aucun chemin anglais hérité du bike",
      not any(seg in str(reverse(n)) for n in expected for seg in ("shop", "cart", "wishlist", "dealers", "test-ride", "financing", "insurance", "stories")))
check("aucune route pour retirer un code promo (spéc. 6.8)", not any(p.name == "remove_promo" for p in routes("cart")[1]))

print("urls : noms appelés par les notifications")
check("orders:order_track / order_payment / catalog:product_detail",
      reverse("orders:order_track", args=["NAY-2026-0001"]) and reverse("orders:order_payment", args=["NAY-2026-0001"])
      and reverse("catalog:product_detail", kwargs={"slug": "robe"}))
for name, args in (("admin:orders_order_change", [1]), ("admin:orders_paymentproof_changelist", []),
                   ("admin:support_contactmessage_change", [1]), ("admin:bookings_fittingbooking_change", [1]),
                   ("admin:bookings_alterationbooking_change", [1]), ("admin:auth_user_change", [1]),
                   ("admin:cart_cart_change", [1]), ("admin:catalog_favorites_change", [1]),
                   ("admin:catalog_review_change", [1])):
    check(f"{name}", reverse(name, args=args).startswith("/admin/"))
check("settings : LOGIN_URL / retour nommés et existants",
      reverse(settings.LOGIN_URL) == "/connexion/" and reverse(settings.LOGIN_REDIRECT_URL) == "/compte/"
      and reverse(settings.LOGOUT_REDIRECT_URL) == "/")

print("urls : racine")
import config.urls as root

check("handler404 branché", root.handler404 == "content.views.page_not_found_view")
check("2e handler403 branché (page d'accès refusé en français)", root.handler403 == "content.views.permission_denied_view")
with override_settings(DEBUG=True):
    importlib.reload(root)
    check("DEBUG : médias servis par Django", any("media/" in str(p.pattern) for p in root.urlpatterns))
with override_settings(DEBUG=False):
    importlib.reload(root)
    check("hors DEBUG : pas de route média (WhiteNoise s'en charge)", not any("media/" in str(p.pattern) for p in root.urlpatterns))
importlib.reload(root)

print("urls : vues")
stubs = []
for app in APPS:
    module = importlib.import_module(f"{app}.views")
    stubs += [f"{app}.{n}" for n, f in vars(module).items() if callable(f) and getattr(f, "__code__", None) and "# STUB" in open(module.__file__).read().split(f"def {n}")[-1].split("\n")[0]]
if "--final" in sys.argv:
    check("aucune vue factice restante", not stubs)
else:
    by_app = {a: sum(1 for n in stubs if n.startswith(a + ".")) for a in APPS}
    print(f"  --  {len(stubs)} vue(s) encore factice(s) : " + (", ".join(f"{a} {n}" for a, n in by_app.items() if n) or "aucune"))

print(f"\n{len(PASSED)} vérifications réussies.")
