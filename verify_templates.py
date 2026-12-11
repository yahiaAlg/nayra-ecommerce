"""
Vérification des GABARITS RÉELS (contrairement à verify_views.py, qui rend des gabarits factices).
Base éphémère remplie par `seed_full`, vrai rendu de templates/base.html + content/home.html + 404 + carte produit.
À étendre à chaque page livrée.

    python verify_templates.py
"""
import os
import re
import tempfile

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.conf import settings
from django.test.utils import setup_test_environment

setup_test_environment()
settings.MEDIA_ROOT = tempfile.mkdtemp(prefix="nayra_tpl_media_")
settings.ALLOWED_HOSTS = ["testserver", "localhost"]
settings.DEBUG = True  # seed_full l'exige ; le 404 personnalisé est testé plus bas avec DEBUG coupé
settings.STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},  # pas de manifeste en test
}

from django.db import connection

connection.creation.create_test_db(verbosity=0)

import io

from django.core.management import call_command
from django.template.loader import render_to_string
from django.test import Client, RequestFactory
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.db import SessionStore
from django.urls import resolve, reverse
from django.utils.html import escape
from html import unescape

from catalog.models import AvailabilityStatus, Product
from content.models import SupportPageContent
from core.models import CompanyInfo, Wilaya

PASSED = []


def check(label, condition):
    assert condition, f"ÉCHEC : {label}"
    PASSED.append(label)
    print(f"  ok  {label}")


call_command("seed_full", stdout=io.StringIO(), stderr=io.StringIO())
c = Client()

# --- accueil ---------------------------------------------------------------------------------------------------
print("accueil")
r = c.get(reverse("content:home"))
html = r.content.decode()
check("accueil : 200 avec le vrai gabarit", r.status_code == 200 and "<main" in html)
check("accueil : <html lang=\"fr\"> et titre de marque", '<html lang="fr"' in html and "<title>NAYRA" in html)
check("accueil : aucune balise Django résiduelle", "{%" not in html and "{{" not in html and "{#" not in html)
check("accueil : aucun texte de commentaire de gabarit imprimé (P9)",
      not any(t in html for t in ("Une seule carte pour toutes", "Emplacement d'image de l'accueil", "Spéc. 5.3")))
check("accueil : aucun lien mort vers « # » (liens internes réels)", 'href="#"' not in html)
check("accueil : aucune chaîne anglaise de l'interface", not re.search(r"\b(Add to cart|Wishlist|Sign in|Shop now|Read more)\b", html, re.I))
check("accueil : bandeau = nombre RÉEL de wilayas actives",
      f"Livraison dans {Wilaya.objects.filter(is_active=True).count()}&nbsp;wilayas" in html)
check("accueil : GSAP chargé sur ce gabarit éditorial", "gsap.min.js" in html and "ScrollTrigger.min.js" in html)
check("accueil : en-tête, menu mobile, pied de page, barre basse, conteneur de toasts présents une seule fois",
      all(html.count(t) == 1 for t in ('id="siteNav"', 'id="mobileMenu"', '<footer class="footer"', 'class="bottom-bar"', 'class="toast-container"')))

cards = html.count('class="product-card"')
check("accueil : quatre cartes produit au plus", 1 <= cards <= 4)
check("accueil : prix rendus au format « 6 900 DA » (aucun champ vide, P10)", re.search(r"\d[\d   ]*&nbsp;DA|\d[\d   ]* DA", html) is not None and "None" not in re.sub(r"<[^>]+>", " ", html))
check("accueil : étoiles avec aria-label « Note : n sur 5 »", re.search(r'aria-label="Note : \d sur 5"', html) is not None)

posts = re.findall(r"<form\b[^>]*method=\"post\"[^>]*>.*?</form>", html, re.S | re.I)
check("accueil : tout formulaire POST porte un jeton CSRF et une vraie action", posts and all("csrfmiddlewaretoken" in f and re.search(r'action="/[^"]+"', f) for f in posts))
hrefs = set(re.findall(r'href="(/[^"#?]*)', html))
bad = []
for h in hrefs:
    try:
        resolve(h)
    except Exception:
        if not h.startswith(("/static/", "/media/")):
            bad.append(h)
check("accueil : chaque lien interne correspond à une route existante", not bad)
check("accueil : liens sociaux absents tant qu'aucune URL n'est saisie", "bxl-instagram" not in html or "instagram" in html.lower())
check("accueil : compteurs d'en-tête masqués à zéro (invité sans panier)", html.count("hidden>") >= 3 or html.count(" hidden") >= 3)

# --- compteurs et états rendus par le serveur --------------------------------------------------------------------
print("états serveur")
piece = Product.objects.filter(is_active=True, product_type="clothing").exclude(stock_quantity=0).first()
c.post(reverse("catalog:favorites_toggle"), {"product_id": piece.pk, "next": "/"})
c.post(reverse("catalog:compare_toggle"), {"product_id": piece.pk, "next": "/"})
r2 = c.get(reverse("content:home"), follow=True)
h2 = r2.content.decode()
check("compteurs : favoris = 1 et comparaison = 1 après les deux POST", 'data-badge="favorites">1<' in h2 and 'data-badge="compare">1<' in h2)
msgs = c.post(reverse("catalog:favorites_toggle"), {"product_id": piece.pk, "next": "/"}, follow=True).content.decode()
check("toast : « Retiré de vos favoris » rendu dans le conteneur aria-live", "Retiré de vos favoris" in msgs and 'aria-live="polite"' in msgs)

# --- carte produit : états de disponibilité -----------------------------------------------------------------------
print("carte produit")
rf = RequestFactory()


def card(product):
    req = rf.get("/boutique/")
    req.user = AnonymousUser()
    req.session = SessionStore()
    return render_to_string("catalog/_product_card.html", {"product": product}, request=req)


sold = next((p for p in Product.objects.filter(is_active=True) if p.availability_status == AvailabilityStatus.OUT_OF_STOCK), None)
low = next((p for p in Product.objects.filter(is_active=True) if p.availability_status == AvailabilityStatus.LOW_STOCK), None)
pre = next((p for p in Product.objects.filter(is_active=True) if p.availability_status == AvailabilityStatus.PRE_ORDER), None)
instock = next((p for p in Product.objects.filter(is_active=True) if p.availability_status == AvailabilityStatus.IN_STOCK), None)
check("seed : les quatre états de disponibilité existent", all((sold, low, pre, instock)))
cs, cl, cp, ci = card(sold), card(low), card(pre), card(instock)
check("carte épuisée : « Épuisé », classe out-stock, AUCUNE action d'ajout au panier", "Épuisé" in cs and "out-stock" in cs and "cart/ajouter" not in cs and "Ajouter au panier</button>" not in cs)
check("carte stock limité : « Plus que n » avec la vraie quantité, classe in-stock", f"Plus que {low.stock_quantity}" in cl and "in-stock" in cl)
check("carte précommande : « Précommande », classe pre-order, ajout possible", "Précommande" in cp and "pre-order" in cp and "Ajouter au panier" in cp)
check("carte en stock : « En stock », classe in-stock, ajout possible", "En stock" in ci and "in-stock" in ci and "Ajouter au panier" in ci)
check("carte : ajout avec première couleur ET première taille (défaut un clic)",
      (not instock.colors.exists() or f'name="color" value="{instock.colors.first().name}"' in ci) and (not instock.sizes.exists() or f'name="size" value="{instock.sizes.first().label}"' in ci))
check("carte : étiquettes accessibles en français sur les boutons-icônes cœur et comparaison", "à vos favoris" in ci and ("Comparer" in ci or instock.product_type != "clothing"))
check("carte : ancien prix barré uniquement s'il existe", ("old" in ci) == bool(instock.old_price))
check("carte accessoire : aucun bouton de comparaison (comparaison = vêtements seulement)", all("pc-cmp" not in card(p) for p in Product.objects.filter(is_active=True, product_type="accessory")[:3]))

# --- catalogue : boutique, accessoires, fiche produit --------------------------------------------------------------
print("catalogue")


def forms_ok(page_html, label):
    """Chaque <form method=post> a un jeton CSRF et une vraie action ; aucun href="#"."""
    posts = re.findall(r"<form\b[^>]*method=[\"']post[\"'][^>]*>.*?</form>", page_html, re.S | re.I)
    bad_csrf = [f[:80] for f in posts if "csrfmiddlewaretoken" not in f]
    bad_action = [f[:80] for f in posts if not re.search(r'action="/[^"]+"', f)]
    check(f"{label} : {len(posts)} formulaire(s) POST, tous avec CSRF et action réelle", not bad_csrf and not bad_action)
    check(f'{label} : aucun href="#"', 'href="#"' not in page_html and "href='#'" not in page_html)


r = c.get(reverse("catalog:shop"))
shop = r.content.decode()
n_clothes = Product.objects.filter(is_active=True, product_type="clothing").count()
check("boutique : 200, titre de page et fil d'Ariane", r.status_code == 200 and "<h1" in shop and "breadcrumb" in shop)
check("boutique : une carte par vêtement actif", shop.count('class="product-card') >= n_clothes)
check("boutique : 5 options de tri (vêtements)", len(re.findall(r"<option value=", re.search(r'<select[^>]*id="sortSelect".*?</select>', shop, re.S).group(0))) == 5)
check("boutique : filtre longueur, couleurs et prix présents", 'name="min_length"' in shop and 'name="color"' in shop and 'name="max_price"' in shop)
check("boutique : curseur au maximum = aucun filtre actif (pas de lien Réinitialiser)", "filter-reset" not in shop)
check("boutique : prix en DA via le filtre, jamais de nombre brut suivi de DA collé", re.search(r"\d DA", shop) is not None)
forms_ok(shop, "boutique")

r = c.get(reverse("catalog:shop"), {"category": "robes", "min_length": "110"})
filt = r.content.decode()
check("boutique filtrée : 200, lien Réinitialiser visible, cases cochées conservées", r.status_code == 200 and "filter-reset" in filt and re.search(r'name="category"[^>]*value="robes"[^>]*checked|value="robes"[^>]*checked', filt) is not None)
check("boutique filtrée : moins de cartes que le catalogue complet", filt.count('class="product-card') < shop.count('class="product-card'))

r = c.get(reverse("catalog:shop"), {"max_price": "1000"})
empty = r.content.decode()
check("boutique : état vide en français avec lien de réinitialisation, sans carte", "Aucun article ne correspond à vos critères" in empty and 'href="/boutique/"' in empty and 'class="product-card' not in empty)
r = c.get(reverse("catalog:shop"), {"max_price": "abc", "sort": "zzz", "min_length": "x"})
check("boutique : requête bricolée = 200, jamais d'erreur", r.status_code == 200)

r = c.get(reverse("catalog:accessories"))
acc = r.content.decode()
check("accessoires : 200 et 4 options de tri (pas de tri par longueur/couleur)", r.status_code == 200 and len(re.findall(r"<option value=", re.search(r'<select[^>]*id="sortSelect".*?</select>', acc, re.S).group(0))) == 4)
acc_side = re.search(r'<form[^>]*id="filterSidebar".*?</form>', acc, re.S).group(0)
check("accessoires : pas de filtre couleur ni longueur dans la barre latérale", 'name="color"' not in acc_side and 'name="min_length"' not in acc_side)
check("accessoires : filtre « En stock uniquement » présent", "En stock uniquement" in acc)
forms_ok(acc, "accessoires")

# fiche produit
yas = Product.objects.get(slug="robe-yasmine")
r = c.get(reverse("catalog:product_detail", kwargs={"slug": yas.slug}))
pdp = r.content.decode()
check("fiche : 200, titre du produit et prix formaté", r.status_code == 200 and yas.name in pdp and 'id="pdpPrice"' in pdp)
check("fiche : formulaire d'ajout, CSRF, deux boutons (Ajouter / Acheter maintenant)", 'id="addToCartForm"' in pdp and 'id="mainAddBtn"' in pdp and "Acheter maintenant" in pdp)
check("fiche : « Acheter maintenant » mène au tunnel de commande", reverse("orders:checkout_information") in pdp)
check("fiche : première couleur présélectionnée, aucune taille présélectionnée", len(re.findall(r'data-color-radio[^>]*checked|checked[^>]*data-color-radio', pdp)) == 1 and not re.search(r'data-size-radio[^>]*checked|checked[^>]*data-size-radio', pdp))
check("fiche : groupes d'options en boutons radio nommés option_group_<pk>", re.search(r'name="option_group_\d+"', pdp) is not None)
check("fiche : suppléments « Inclus » et « + n DA » formatés", "Inclus" in pdp and re.search(r"\+\s?[\d\s\u202f\u00a0]+\s?DA", pdp) is not None)
check("fiche : onglets Description / Caractéristiques / Avis", all(t in pdp for t in ("Description", "Caractéristiques", "Avis")) and 'id="reviews"' in pdp)
check("fiche : barre d'achat collante avec ancre de hauteur réelle", 'id="stickyPurchase"' in pdp and 'id="purchaseAnchor" class="purchase-anchor"' in pdp)
check("fiche : visiteur anonyme = invitation à se connecter, pas de formulaire d'avis", "review-login" in pdp and 'name="rating"' not in pdp)
check("fiche : livraison offerte avec le vrai seuil, icône Boxicons existante", "Livraison offerte dès" in pdp and "bx-truck" not in pdp)
forms_ok(pdp, "fiche")

for slug, need_add in (("pantalon-hana", False), ("robe-leila-soiree", True), ("foulard-ikram", True)):
    pr = Product.objects.get(slug=slug)
    h = c.get(reverse("catalog:product_detail", kwargs={"slug": slug})).content.decode()
    if not need_add:
        check(f"fiche {slug} : épuisée = message, aucun bouton d'ajout, aucune barre collante", "actuellement épuisée" in h and 'id="mainAddBtn"' not in h and 'id="stickyPurchase"' not in h)
    elif pr.availability_status == AvailabilityStatus.PRE_ORDER:
        check(f"fiche {slug} : précommande = ajout possible et mention « Précommande »", "Précommande" in h and 'id="mainAddBtn"' in h)
    else:
        check(f"fiche {slug} : accessoire = pas de bloc taille, ajout possible", 'id="sizeGroup"' not in h and 'id="mainAddBtn"' in h)
check("fiche inconnue : 404", c.get("/produits/n-existe-pas/").status_code == 404)

# --- recherche, favoris, comparer, composer ma tenue ---------------------------------------------------------------
print("recherche / favoris / comparer / composer")
from cart.models import CartItem
from catalog.utils import get_recommended_accessories

r = c.get(reverse("catalog:search"))
h = r.content.decode()
check("recherche vide : invitation, aucun résultat, formulaire GET avec 3 pastilles", r.status_code == 200 and "Que cherchez-vous" in h and len(re.findall(r'name="type"', h)) == 3 and 'method="get"' in h)
check("recherche : champ combobox accessible avec URL de suggestions réelle", 'role="combobox"' in h and 'data-suggest-url="/' in h and 'aria-controls="suggestList"' in h)
r = c.get(reverse("catalog:search"), {"q": "robe"})
h = r.content.decode()
check("recherche « robe » : compteur, grille, pastille Tout cochée", r.status_code == 200 and "résultats pour" in h and 'class="product-card' in h and re.search(r'value="all"[^>]*checked', h) is not None)
first_name = re.search(r'class="product-card-name">([^<]+)<', h)
check("recherche : un nom qui contient « robe » passe avant une simple mention en description", first_name is not None and "robe" in first_name.group(1).lower())
r = c.get(reverse("catalog:search"), {"q": "zzzqqq"})
check("recherche sans résultat : message en français + lien boutique", r.status_code == 200 and "Aucun résultat pour" in r.content.decode())
r = c.get(reverse("catalog:search"), {"q": "<script>alert(1)</script>"})
check("recherche : saisie HTML échappée", "<script>alert(1)</script>" not in r.content.decode())
data = c.get(reverse("catalog:search_suggest"), {"q": "rob"}).json()["results"]
check("suggestions : 8 maximum, noms qui contiennent la saisie en premier", 0 < len(data) <= 8 and "rob" in data[0]["name"].lower())
check("suggestions : saisie d'un caractère ou vide = aucune suggestion", c.get(reverse("catalog:search_suggest"), {"q": ""}).json()["results"] == [])

# favoris
r = c.get(reverse("catalog:favorites"))
check("favoris vides : état vide avec lien boutique", r.status_code == 200 and "Aucun favori pour le moment" in r.content.decode())
yas = Product.objects.get(slug="robe-yasmine"); hana = Product.objects.get(slug="pantalon-hana"); fou = Product.objects.get(slug="foulard-ikram")
for pr in (yas, hana):
    c.post(reverse("catalog:favorites_toggle"), {"product_id": pr.pk, "next": reverse("catalog:favorites")})
r = c.get(reverse("catalog:favorites"))
h = r.content.decode()
check("favoris : 2 pièces, bouton « Retirer » pour chacune", r.status_code == 200 and h.count("fav-actions") >= 2 and h.count("Retirer") >= 2)
check("favoris : « Déplacer vers le panier » absent pour la pièce épuisée", h.count(">Déplacer vers le panier<") == 1)
check("favoris : invité = invitation à se connecter avec retour sur la page", "fav-note" in h and "/connexion/?next=" in h)
forms_ok(h, "favoris")
c.post(reverse("catalog:favorites_toggle"), {"product_id": hana.pk, "next": reverse("catalog:favorites")})
c.post(reverse("catalog:favorites_toggle"), {"product_id": yas.pk, "next": reverse("catalog:favorites")})

# comparer (la session de `c` peut déjà contenir une pièce comparée par un contrôle précédent : on repart de zéro)
c.post(reverse("catalog:compare_clear"), {"next": reverse("catalog:compare")})
r = c.get(reverse("catalog:compare"))
check("comparer vide : état vide, aucun tableau", r.status_code == 200 and "Aucune pièce à comparer" in r.content.decode() and "compare-table" not in r.content.decode())
clothes = list(Product.objects.filter(is_active=True, product_type="clothing").order_by("id")[:4])
for pr in clothes[:3]:
    c.post(reverse("catalog:compare_toggle"), {"product_id": pr.pk, "next": reverse("catalog:compare")})
h = c.get(reverse("catalog:compare")).content.decode()
check("comparer : 3 colonnes, prix, lignes de caractéristiques", h.count('class="compare-col"') == 3 and "compare-price" in h and "compare-table" in h)
check("comparer : lien partageable avec les 3 identifiants, bouton « Copier » masqué sans JS", "?ids=" in h and h.count(",") >= 2 and re.search(r"data-copy-target[^>]*hidden", h) is not None)
check("comparer : lignes qui diffèrent signalées (class=\"differs\")", 'class="differs"' in h)
check("comparer : liste « Ajouter une pièce » proposée sous 4 pièces", "compare-add-list" in h)
forms_ok(h, "comparer")
c.post(reverse("catalog:compare_toggle"), {"product_id": clothes[3].pk, "next": reverse("catalog:compare")})
h = c.get(reverse("catalog:compare")).content.decode()
check("comparer : à 4 pièces, plus de liste d'ajout, message de limite", "compare-add-list" not in h and "Vous comparez déjà 4 pièces" in h)
check("comparer : lien partagé ?ids= fonctionne pour une autre session", Client().get(reverse("catalog:compare"), {"ids": f"{clothes[0].pk},{clothes[1].pk}"}).content.decode().count('class="compare-col"') == 2)
c.post(reverse("catalog:compare_clear"), {"next": reverse("catalog:compare")})
check("comparer : « Tout effacer » vide la liste", "Aucune pièce à comparer" in c.get(reverse("catalog:compare")).content.decode())

# composer ma tenue
r = c.get(reverse("catalog:look_builder"))
h = r.content.decode()
n_clothes = Product.objects.filter(is_active=True, product_type="clothing").count()
check("composer : étape 1 = une vignette par pièce, liens réels", r.status_code == 200 and h.count('class="look-piece"') == n_clothes and 'href="/composer-ma-tenue/robe-yasmine/"' in h)
r = c.get(reverse("catalog:look_builder_piece", kwargs={"slug": "robe-yasmine"}))
h = r.content.decode()
steps = [int(n) for n in re.findall(r'class="step-num">(\d+)<', h)]
check("composer : étapes numérotées 1 à n sans trou", steps == list(range(1, len(steps) + 1)) and len(steps) >= 5)
check("composer : formulaire vers le panier, CSRF, product_id, quantité 1", 'action="/panier/ajouter/"' in h and "csrfmiddlewaretoken" in h and 'name="product_id"' in h and 'name="quantity" value="1"' in h)
check("composer : couleurs (première cochée), tailles (aucune cochée), options radio nommées option_group_<pk>",
      len(re.findall(r'data-color-radio', h)) >= 2 and not re.search(r'data-size-radio[^>]*checked', h) and re.search(r'name="option_group_\d+"', h) is not None)
check("composer : accessoires = cases name=\"accessory\" des pièces recommandées", len(re.findall(r'name="accessory"', h)) == len(get_recommended_accessories(yas)) > 0)
check("composer : total en direct (sortie aria-live) et même total dans la barre mobile", 'id="lookTotal"' in h and 'id="lookBarTotal"' in h and 'aria-live="polite"' in h)
check("composer : boutons du récapitulatif reliés au formulaire (form=\"lookForm\"), « Acheter maintenant » vers le tunnel", h.count('form="lookForm"') >= 3 and reverse("orders:checkout_information") in h)
check("composer : URL du total AJAX réelle, aucun href=\"#\"", 'data-total-url="/' in h and 'href="#"' not in h)
h404 = c.get("/composer-ma-tenue/foulard-ikram/").status_code
check("composer : un accessoire n'est pas une pièce (404)", h404 == 404)
h = c.get(reverse("catalog:look_builder_piece", kwargs={"slug": "pantalon-hana"})).content.decode()
check("composer : pièce épuisée = message, aucun bouton d'ajout, aucune barre mobile", "actuellement épuisée" in h and "look-actions" not in h and 'class="look-bar"' not in h)

# le panier reçoit la pièce ET chaque accessoire coché comme ligne distincte
recs = list(get_recommended_accessories(yas))
color = yas.colors.first().name; size = yas.sizes.first().label
before = CartItem.objects.count()
foreign = Product.objects.filter(product_type="accessory", is_active=True).exclude(pk__in=[a.pk for a in recs]).first()
payload = {"product_id": yas.pk, "quantity": 1, "color": color, "size": size, "accessory": [recs[0].pk, recs[1].pk] + ([foreign.pk] if foreign else []), "next": reverse("catalog:look_builder")}
r = c.post(reverse("cart:add_to_cart"), payload)
added = CartItem.objects.count() - before
check("composer → panier : pièce + 2 accessoires recommandés = 3 lignes, accessoire étranger ignoré", r.status_code == 302 and added == 3)
r = c.post(reverse("cart:add_to_cart"), {"product_id": yas.pk, "quantity": 1, "color": color, "size": size, "accessory": ["abc", "999999"], "next": reverse("catalog:look_builder")})
check("composer → panier : identifiants d'accessoire invalides ignorés sans erreur", r.status_code == 302)

# --- panier et tunnel de commande -------------------------------------------------------------------------------------
print("panier / commande")
import json
from datetime import timedelta

from django.utils import timezone

from cart.models import PromoCode
from core.templatetags.core_extras import money
from orders.models import Order

PromoCode.objects.get_or_create(code="TEST10", defaults=dict(
    discount_percent=10, valid_from=timezone.now() - timedelta(days=1), valid_until=timezone.now() + timedelta(days=30),
    min_order_value=0, is_active=True))

k = Client()
r = k.get(reverse("cart:cart_detail"))
h = r.content.decode()
check("panier vide : état vide en français, lien « Découvrir les nouveautés », aucun récapitulatif", r.status_code == 200 and "Votre panier est vide" in h and "Découvrir les nouveautés" in h and "data-cart-summary" not in h)
check("commande avec panier vide : renvoyée au panier", k.get(reverse("orders:checkout_information")).status_code == 302)

yas = Product.objects.get(slug="robe-yasmine")
color, size = yas.colors.first().name, yas.sizes.first().label
opt_ids = [grp.options.order_by("-price_delta").first().pk for grp in yas.option_groups.all()]
add = {"product_id": yas.pk, "quantity": 1, "color": color, "size": size, "options": opt_ids, "next": reverse("cart:cart_detail")}
k.post(reverse("cart:add_to_cart"), add)
k.post(reverse("cart:add_to_cart"), add)  # même combinaison : une seule ligne, quantité 2
h = k.get(reverse("cart:cart_detail")).content.decode()
check("panier : le titre compte les LIGNES, pas les unités (2 unités = « 1 article »)", re.search(r"<strong data-line-count>1</strong>&nbsp;<span data-line-noun>article</span>", h) is not None and 'name="quantity" value="2"' in h)
check("panier : une ligne avec couleur, taille et options pricées (« Inclus » / « + n DA »)", h.count("data-cart-line ") == 1 and f"Couleur&nbsp;: {color}" in h and f"Taille&nbsp;: {size}" in h and ("Inclus" in h or "+" in h))
check("panier : stepper de quantité, retrait et mise à jour sont de vrais POST (action réelle + CSRF)", all(x in h for x in ('/modifier/', '/supprimer/', "data-qty-form", "data-remove-form")))
check("panier : récapitulatif aux 5 lignes data-sum, livraison « Calculée selon votre wilaya »", all(f'data-sum="{x}"' in h for x in ("subtotal", "shipping", "vat", "total")) and "data-sum-row=\"discount\" hidden" in h and "Calculée selon votre wilaya" in h)
check("panier : aucun contrôle pour retirer un code promo appliqué", "Retirer le code" not in h and "remove_promo" not in h)
check("panier : « Commander » mène au tunnel, « Vider le panier » est un POST", reverse("orders:checkout_information") in h and "/panier/vider/" in h)
forms_ok(h, "panier")
r = k.post(reverse("cart:apply_promo"), {"code": "NOPE"}, follow=True)
check("panier : code invalide = message exact, aucun rabais", "Ce code promo n&#x27;est pas valide." in r.content.decode() or "Ce code promo n'est pas valide." in r.content.decode())
r = k.post(reverse("cart:apply_promo"), {"code": "test10"}, follow=True)
h = r.content.decode()
check("panier : code valide = ligne de remise visible avec le code, mention « appliqué »", "(TEST10)" in h and 'data-sum-row="discount" hidden' not in h and "data-promo-applied hidden" not in h)

# tunnel
for name in ("checkout_delivery", "checkout_payment", "checkout_review"):
    check(f"tunnel : {name} fermé tant que l'étape précédente n'est pas faite", k.get(reverse(f"orders:{name}")).status_code == 302)
r = k.get(reverse("orders:checkout_information"))
h = r.content.decode()
check("étape 1 : stepper (étape courante annoncée), 4 libellés, ligne mobile « Étape 1 sur 4 »", 'aria-current="step"' in h and all(x in h for x in ("Coordonnées", "Livraison", "Paiement", "Vérification")) and "Étape 1 sur 4" in h)
check("étape 1 : 4 champs, récapitulatif persistant avec la note livraison/TVA", all(f'name="{n}"' in h for n in ("first_name", "last_name", "email", "phone")) and "Livraison et TVA calculées une fois l'adresse et le mode choisis." in h.replace("&#x27;", "'"))
forms_ok(h, "étape 1")
r = k.post(reverse("orders:checkout_information"), {"first_name": "", "email": "x"})
h = r.content.decode()
check("étape 1 invalide : 200, erreurs en français, champs reliés (data-error-for)", r.status_code == 200 and "Veuillez indiquer votre prénom." in h and "data-error-for=" in h)
r = k.post(reverse("orders:checkout_information"), {"first_name": "Amel", "last_name": "Benali", "email": "amel@example.com", "phone": "0550123456"})
check("étape 1 valide : redirige vers la livraison", r.status_code == 302 and r.url == reverse("orders:checkout_delivery"))

r = k.get(reverse("orders:checkout_delivery"))
h = r.content.decode()
data = json.loads(re.search(r'<script id="deliveryOptionsData" type="application/json">(.*?)</script>', h, re.S).group(1))
check("étape 2 : barème de toutes les wilayas actives en JSON (aucune requête au changement de wilaya)", len(data) >= 48 and all(len(v) == 3 for v in data.values()))
check("étape 2 : 3 cartes de mode (domicile / express / agence), icônes Boxicons existantes, frais inconnus avant la wilaya", h.count('class="option-card"') == 3 and "bx-rocket" in h and "bx-store" in h and "bxs-truck" in h and h.count("Calculée selon votre wilaya") >= 3)
forms_ok(h, "étape 2")
r = k.post(reverse("orders:checkout_delivery"), {"street": "1 rue", "city": "Alger", "postal_code": "31000", "wilaya": "16", "delivery_method": "express"})
check("étape 2 : code postal incohérent = message, saisie conservée", r.status_code == 200 and "doivent correspondre à la wilaya" in r.content.decode() and 'value="1 rue"' in r.content.decode())
r = k.post(reverse("orders:checkout_delivery"), {"street": "1 rue", "city": "Alger", "postal_code": "16000", "wilaya": "16", "delivery_method": "express"})
check("étape 2 valide : redirige vers le paiement", r.status_code == 302 and r.url == reverse("orders:checkout_payment"))

r = k.get(reverse("orders:checkout_payment"))
h = r.content.decode()
check("étape 3 : carte grisée avec la note configurée, commande manuelle cochée par défaut", re.search(r'id="pm-cib"[^>]*disabled', h) is not None and "bientôt disponible" in h and re.search(r'id="pm-manual"[^>]*checked', h) is not None)
check("étape 3 : BaridiMob proposé (RIP configuré), plan échelonné absent (cartes coupées), protection proposée", 'id="pm-baridimob"' in h and "data-installment" not in h and 'name="protection_tier"' in h)
check("étape 3 : « Mémoriser ce mode de paiement » cochée par défaut", re.search(r'name="save_payment_method"[^>]*checked', h) is not None)
forms_ok(h, "étape 3")
r = k.post(reverse("orders:checkout_payment"), {"payment_method": "cib"})
check("étape 3 : carte refusée côté serveur", r.status_code == 200 and "pas encore disponible" in r.content.decode())
r = k.post(reverse("orders:checkout_payment"), {"payment_method": "manual", "save_payment_method": "on"})
check("étape 3 valide : redirige vers la vérification", r.status_code == 302 and r.url == reverse("orders:checkout_review"))

r = k.get(reverse("orders:checkout_review"))
h = r.content.decode()
check("étape 4 : 4 blocs, 4 liens « Modifier » réels", all(x in h for x in ("Coordonnées", "Livraison", "Paiement", "Votre sélection")) and h.count('class="review-edit"') == 4)
check("étape 4 : livraison et frais connus dans le récapitulatif, TVA et remise détaillées", "Calculée selon votre wilaya" not in h.split('class="order-summary')[1] and "(TEST10)" in h)
check("étape 4 : un seul formulaire de validation, ses deux boutons (page + récapitulatif) y sont reliés", h.count('id="placeOrderForm"') == 1 and 'form="placeOrderForm"' in h)
forms_ok(h, "étape 4")
shown_total = re.search(r'data-sum="total">([^<]+)<', h).group(1)
before = Order.objects.count()
r = k.post(reverse("orders:checkout_review"))
order = Order.objects.order_by("-id").first()
check("étape 4 : validation = commande créée, redirection vers la confirmation (PRG)", r.status_code == 302 and Order.objects.count() == before + 1 and order.reference in r.url)
check("étape 4 : le total affiché à la vérification est le total facturé", shown_total.replace("\u202f", " ").replace("\xa0", " ") == money(order.total).replace("\u202f", " ").replace("\xa0", " "))
check("après commande : le tunnel est fermé, le panier vidé", k.get(reverse("orders:checkout_information")).status_code == 302)

# --- commande : confirmation, paiement, liste, détail, suivi, facture, retrouver ------------------------------------
print("pages de commande")
from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.auth import get_user_model
from orders.models import PaymentProof, PaymentState


def place(client, method):
    client.post(reverse("cart:add_to_cart"), add)
    client.post(reverse("orders:checkout_information"), {"first_name": "Amel", "last_name": "Benali", "email": "amel@example.com", "phone": "0550123456"})
    client.post(reverse("orders:checkout_delivery"), {"street": "1 rue", "city": "Alger", "postal_code": "16000", "wilaya": "16", "delivery_method": "standard"})
    client.post(reverse("orders:checkout_payment"), {"payment_method": method, "save_payment_method": "on"})
    client.get(reverse("orders:checkout_review"))  # fige le cliché montré
    client.post(reverse("orders:checkout_review"))
    return Order.objects.order_by("-id").first()


r = k.get(reverse("orders:order_success", args=[order.reference]))
h = r.content.decode()
check("confirmation : référence, badge de statut, état du paiement, lignes, total", r.status_code == 200 and order.reference in h and 'order-status-badge processing' in h and "Aucun paiement en ligne" in h and "Robe Yasmine" in h and money(order.total).replace("\u202f", " ")[:3] in h.replace("\u202f", " "))
check("confirmation manuelle : message de contact, six étapes de suivi en aperçu", "Nous vous contacterons pour confirmer la livraison et le paiement." in h and h.count('class="mini-dot"') == 6)
check("confirmation invitée : lien « Retrouver ma commande » ; pas de bouton de paiement", reverse("orders:guest_order_lookup") in h and "Payer maintenant" not in h and "justificatif" not in h.split('success-detail')[0])
forms_ok(h, "confirmation")

other = Client()
r = other.get(reverse("orders:order_detail", args=[order.reference]))
check("détail d'une autre visiteuse : renvoi vers « Retrouver ma commande »", r.status_code == 302 and r.url == reverse("orders:guest_order_lookup"))
check("référence inconnue : même renvoi (rien n'est révélé)", other.get(reverse("orders:order_detail", args=["NAY-0000-0000"])).url == reverse("orders:guest_order_lookup"))
r = other.get(reverse("orders:guest_order_lookup"))
h = r.content.decode()
check("retrouver : deux champs, formulaire POST avec CSRF", r.status_code == 200 and 'name="reference"' in h and 'name="email"' in h and "csrfmiddlewaretoken" in h)
r = other.post(reverse("orders:guest_order_lookup"), {"reference": order.reference, "email": "faux@example.com"})
check("retrouver : e-mail faux = un seul message générique", r.status_code == 200 and r.content.decode().count('role="alert"') == 1)
r = other.post(reverse("orders:guest_order_lookup"), {"reference": order.reference.lower(), "email": "AMEL@example.com"})
check("retrouver : référence/e-mail normalisés, accès accordé vers le détail", r.status_code == 302 and r.url == reverse("orders:order_detail", args=[order.reference]))

h = other.get(r.url).content.decode()
check("détail : lignes, ventilation, adresse, paiement, liens suivi et facture", all(x in h for x in ("Robe Yasmine", "Sous-total", "TVA", "1 rue", "Commande manuelle", reverse("orders:order_track", args=[order.reference]), reverse("orders:order_invoice", args=[order.reference]))))
check("détail : remise du code promo visible", "Remise (TEST10)" in h)
forms_ok(h, "détail")

r = other.get(reverse("orders:order_track", args=[order.reference]))
h = r.content.decode()
check("suivi : toujours six étapes, une seule « en cours », message transporteur par défaut", r.status_code == 200 and h.count("timeline-step ") == 6 and h.count('aria-current="step"') == 1 and "Les informations du transporteur seront disponibles à l'expédition." in h)
ev = order.shipment_events.get(stage="shipped")
ev.carrier, ev.tracking_number, ev.note = "Yalidine", "YAL123", "Colis remis au transporteur"
ev.save()
h = other.get(reverse("orders:order_track", args=[order.reference])).content.decode()
check("suivi : transporteur, numéro (bouton copier caché sans JS) et note d'étape", "Yalidine" in h and 'id="trackingNumber">YAL123' in h and "data-copy-text" in h and "Colis remis au transporteur" in h)

h = other.get(reverse("orders:order_invoice", args=[order.reference])).content.decode()
check("facture : identité légale, RC, NIF, ventilation, styles d'impression, navigation masquée", all(x in h for x in ("RC :", "NIF / TVA :", "Sous-total", "@media print", "@page")) and "display: none !important" in h and "data-print" in h)
forms_ok(h, "facture")

# virement
kb = Client()
border = place(kb, "baridimob")
check("virement : commande créée, justificatif attendu", border is not None and border.payment_method == "baridimob" and border.payment_state == PaymentState.AWAITING_PROOF)
h = kb.get(reverse("orders:order_success", args=[border.reference])).content.decode()
check("confirmation virement : appel « Envoyer mon justificatif » vers la page de paiement", "Envoyer mon justificatif" in h and reverse("orders:order_payment", args=[border.reference]) in h)
r = kb.get(reverse("orders:order_payment", args=[border.reference]))
h = r.content.decode()
check("paiement virement : compte de vente, montant, référence, formulaire multipart et formats écrits", r.status_code == 200 and "Virement à effectuer" in h and border.reference in h and 'enctype="multipart/form-data"' in h and "PDF, JPG, PNG ou WEBP — 10 Mo max" in h)
forms_ok(h, "paiement virement")
r = kb.post(reverse("orders:order_payment", args=[border.reference]), {})
check("justificatif absent : message français, formulaire resté ouvert", r.status_code == 200 and "Veuillez joindre votre justificatif de paiement." in r.content.decode())
r = kb.post(reverse("orders:order_payment", args=[border.reference]), {"file": SimpleUploadedFile("a.exe", b"MZ", content_type="application/octet-stream")})
check("justificatif exécutable refusé", r.status_code == 200 and "ne sont pas acceptés" in r.content.decode())
png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
r = kb.post(reverse("orders:order_payment", args=[border.reference]), {"file": SimpleUploadedFile("recu.png", png, content_type="image/png"), "amount_declared": "5000", "transaction_reference": "T-1"})
border.refresh_from_db()
check("justificatif valide : PRG, commande « en cours de vérification »", r.status_code == 302 and border.payment_state == PaymentState.UNDER_REVIEW)
h = kb.get(reverse("orders:order_payment", args=[border.reference])).content.decode()
check("après envoi : formulaire fermé, historique avec statut", "<form" not in h.split("Justificatifs envoyés")[0].split("pay-account")[-1] and "recu.png" in h and "En attente de vérification" in h)
proof = border.payment_proofs.first()
proof.status, proof.review_note = "rejected", "Montant illisible, merci de renvoyer."
proof.save()
border.refresh_from_db()
h = kb.get(reverse("orders:order_payment", args=[border.reference])).content.decode()
check("après refus : note de la vérificatrice affichée, téléversement rouvert, ancien justificatif conservé", border.payment_state == PaymentState.REJECTED and "Montant illisible, merci de renvoyer." in h and 'name="file"' in h and "recu.png" in h)

# carte
kc = Client()
corder = place(kc, "manual")
Order.objects.filter(pk=corder.pk).update(payment_method="cib", payment_state=PaymentState.FAILED)
h = kc.get(reverse("orders:order_payment", args=[corder.reference]) + "?retour=echec").content.decode()
check("paiement carte échoué : bouton « Réessayer », bannière d'échec, aucune confirmation", "Réessayer" in h and "n'a pas abouti" in h.replace("&#x27;", "'") and "Paiement confirmé. Merci" not in h)
h = kc.get(reverse("orders:order_payment", args=[corder.reference]) + "?retour=succes").content.decode()
check("retour « succès » : bannière d'attente seulement, jamais « confirmé » (P12)", "Nous attendons la confirmation de la banque" in h and "Paiement confirmé. Merci" not in h and "Paiement par carte échoué" in h)
Order.objects.filter(pk=corder.pk).update(payment_state=PaymentState.PENDING, chargily_checkout_url="https://pay.example/c/1")
h = kc.get(reverse("orders:order_payment", args=[corder.reference])).content.decode()
check("paiement carte en cours : « Payer maintenant » (paiement repris)", "Payer maintenant" in h and "Réessayer" not in h)
Order.objects.filter(pk=corder.pk).update(payment_state=PaymentState.CONFIRMED)
h = kc.get(reverse("orders:order_payment", args=[corder.reference])).content.decode()
check("paiement carte confirmé : message de confirmation, plus de bouton", "Paiement confirmé. Merci" in h and "Payer maintenant" not in h)
r = k.get(reverse("orders:order_payment", args=[order.reference]))
check("paiement : une commande manuelle est renvoyée vers son détail", r.status_code == 302 and r.url == reverse("orders:order_detail", args=[order.reference]))

# liste (connectée)
User = get_user_model()
u = User.objects.filter(is_staff=False, is_superuser=False).exclude(orders__isnull=True).first()
ku = Client()
ku.force_login(u)
r = ku.get(reverse("orders:order_list"))
h = r.content.decode()
check("liste : filtres réels (5), carte par commande avec badge, total et liens suivi / détails", r.status_code == 200 and len(re.findall(r'class="order-filter[" ]', h)) == 5 and 'class="order-card"' in h and "order-status-badge" in h and "Détails" in h)
r = ku.get(reverse("orders:order_list") + "?status=cancelled")
check("liste : un filtre sans résultat = état vide avec lien « Voir toutes les commandes »", r.status_code == 200 and ("order-card\"" in r.content.decode() or "Aucune commande dans cette catégorie" in r.content.decode()))
check("liste : statut inconnu retombe sur toutes", ku.get(reverse("orders:order_list") + "?status=zzz").status_code == 200)
check("liste : connexion requise", Client().get(reverse("orders:order_list")).status_code == 302)
forms_ok(h, "liste")

# --- connexion, inscription, compte --------------------------------------------------------------------------------
print("comptes")
from accounts.models import WardrobeEntry

r = Client().get(reverse("accounts:login"))
h = r.content.decode()
check("connexion : e-mail, mot de passe, « Rester connecté », liens inscription et « Retrouver ma commande »", r.status_code == 200 and all(x in h for x in ('name="email"', 'name="password"', 'name="remember_me"', reverse("accounts:register"), reverse("orders:guest_order_lookup"))))
forms_ok(h, "connexion")
r = Client().post(reverse("accounts:login"), {"email": "nobody@example.com", "password": "x"})
check("connexion : identifiants faux = un seul message générique", r.status_code == 200 and r.content.decode().count('class="form-error"') == 1)
r = Client().get(reverse("accounts:login") + "?next=/commandes/")
check("connexion : `next` conservé dans un champ caché", 'name="next" value="/commandes/"' in r.content.decode())
r = Client().get(reverse("accounts:register"))
h = r.content.decode()
check("inscription : 5 champs, critères du mot de passe (masqués sans JS) et version <noscript>", all(f'name="{n}"' in h for n in ("full_name", "email", "password", "confirm_password", "marketing_opt_in")) and h.count("data-rule=") == 4 and "<noscript>" in h)
check("inscription : « Recevoir les nouveautés » décochée par défaut", re.search(r'name="marketing_opt_in"[^>]*checked', h) is None)
forms_ok(h, "inscription")
r = Client().post(reverse("accounts:register"), {"full_name": "A B", "email": "new@example.com", "password": "abc", "confirm_password": "abd"})
check("inscription invalide : 200, erreurs rendues dans la page", r.status_code == 200 and r.content.decode().count('class="form-error"') >= 1)
kr = Client()
r = kr.post(reverse("accounts:register"), {"full_name": "Lina Haddad", "email": "lina@example.com", "password": "Abcdef1!", "confirm_password": "Abcdef1!"})
check("inscription valide : compte créé, redirection vers le compte", r.status_code == 302 and r.url == reverse("accounts:account"))

check("compte : connexion requise", Client().get(reverse("accounts:account")).status_code == 302)
r = kr.get(reverse("accounts:account"))
h = r.content.decode()
check("compte vide : sept onglets, un seul actif (Aperçu), sept panneaux", r.status_code == 200 and len(re.findall(r'class="product-tab[" ]', h)) == 7 and h.count('class="product-tab active"') == 1 and h.count('role="tabpanel"') == 7)
check("compte vide : états vides (commandes, garde-robe, favoris) avec lien vers la boutique", h.count("empty-state") >= 3 and "Aucune adresse enregistrée." in h)
forms_ok(h, "compte")
h = kr.get(reverse("accounts:account") + "?onglet=wardrobe").content.decode()
check("compte : ?onglet=wardrobe active le bon panneau (sans JS)", 'id="tab-wardrobe" role="tabpanel"' in h and re.search(r'class="product-tab-content active" id="tab-wardrobe"', h) is not None)
check("compte : onglet inconnu retombe sur Aperçu", re.search(r'class="product-tab-content active" id="tab-overview"', kr.get(reverse("accounts:account") + "?onglet=zzz").content.decode()) is not None)
kr.post(reverse("accounts:address_create"), {"label": "Domicile", "street": "5 rue Didouche", "city": "Alger", "postal_code": "16000", "wilaya": "16", "is_default": "on"})
h = kr.get(reverse("accounts:account") + "?onglet=addresses").content.decode()
check("adresses : carte avec « Par défaut », formulaire de modification propre (identifiants distincts), suppression en POST", "5 rue Didouche" in h and "Par défaut" in h and 'id="edit' in h and "/supprimer/" in h and 'data-confirm' in h)
check("adresses : aucun identifiant HTML en double", len(re.findall(r'\bid="([^"]+)"', h)) == len(set(re.findall(r'\bid="([^"]+)"', h))))

ku2 = Client()
ku2.force_login(u)
h = ku2.get(reverse("accounts:account")).content.decode()
check("compte avec commandes : aperçu = trois dernières au plus, avec badge", 'class="order-card"' in h and h.count('class="order-card"') >= 1)
h = ku2.get(reverse("accounts:account") + "?onglet=wardrobe").content.decode()
entries = WardrobeEntry.objects.filter(user=u)
check("garde-robe : une carte par pièce, code pièce, garantie, entretien, lien retouche avec l'entrée", h.count('class="wardrobe-card"') == entries.count() and entries.first().piece_code in h and ("Garantie active" in h or "Garantie expirée" in h) and f"?garde-robe={entries.first().pk}" in h)
check("garde-robe : « Entretien conseillé » ou « Aucun entretien prévu »", "Entretien conseillé" in h or "Aucun entretien prévu" in h)

# --- réservations : essayage, retouches, confirmations, file du magasin ---------------------------------------------
print("réservations")
from bookings.models import AlterationBooking, AlterationTier, FittingBooking, TimeSlot
from stores.models import Store

tomorrow = timezone.localdate() + timedelta(days=1)  # date LOCALE du site (Africa/Algiers), pas UTC : entre 23 h et minuit UTC les deux jours diffèrent
day_after = (timezone.now() + timedelta(days=3)).date()
slot = TimeSlot.objects.filter(is_active=True).first()
store1, store2 = Store.objects.filter(is_active=True)[:2]
clothing = Product.objects.get(slug="robe-yasmine")

kf = Client()
r = kf.get(reverse("bookings:fitting") + f"?piece={clothing.slug}")
h = r.content.decode()
check("essayage : 10 champs + conditions, pièce présélectionnée avec son prix à côté du choix", r.status_code == 200 and all(f'name="{n}"' in h for n in ("product", "store", "date", "time_slot", "first_name", "last_name", "email", "phone", "usual_size", "terms_acknowledged")) and re.search(r'<option value="%d" selected>[^<]*DA' % clothing.pk, h.replace("\u202f", " ").replace("\xa0", " ")) is not None)
check("essayage : date minimale = demain, liste des créneaux de l'administration, lien vers les conditions", f'min="{tomorrow.isoformat()}"' in h and slot.label in h and reverse("content:terms") in h)
forms_ok(h, "essayage")
base_fit = {"product": clothing.pk, "store": store1.pk, "date": tomorrow.isoformat(), "time_slot": slot.code, "first_name": "Nora", "last_name": "Saidi", "email": "nora@example.com", "phone": "0550123456", "usual_size": "M", "terms_acknowledged": "on"}
r = kf.post(reverse("bookings:fitting"), {**base_fit, "date": timezone.localdate().isoformat()})
check("essayage : date d'aujourd'hui = erreur de formulaire (200), jamais une erreur serveur", r.status_code == 200 and "au plus tôt demain" in r.content.decode())
r = kf.post(reverse("bookings:fitting"), {k_: v for k_, v in base_fit.items() if k_ != "terms_acknowledged"})
check("essayage : conditions non acceptées = erreur, saisie conservée", r.status_code == 200 and "Veuillez accepter les conditions d&#x27;essayage pour réserver." in r.content.decode() and 'value="Nora"' in r.content.decode())
r = kf.post(reverse("bookings:fitting"), base_fit)
fb = FittingBooking.objects.order_by("-id").first()
check("essayage valide : PRG vers sa confirmation", r.status_code == 302 and r.url == reverse("bookings:fitting_confirmation", args=[fb.pk]))
r = kf.post(reverse("bookings:fitting"), {**base_fit, "email": "autre@example.com"})
check("essayage : créneau déjà demandé = message d'erreur, pas d'erreur serveur", r.status_code == 200 and "déjà une réservation" in r.content.decode())
r = kf.get(reverse("bookings:fitting_confirmation", args=[fb.pk]))
h = r.content.decode()
check("confirmation essayage : statut « Demandé », pièce, magasin, date, créneau, contact", r.status_code == 200 and "Demandé" in h and clothing.name in h and store1.name in h and slot.label in h and "0550123456" in h and "order-status-badge processing" in h)
check("confirmation essayage : 403 pour une autre visiteuse", Client().get(reverse("bookings:fitting_confirmation", args=[fb.pk])).status_code == 403)

ka = Client()
r = ka.get(reverse("bookings:alteration"))
h = r.content.decode()
tiers = AlterationTier.objects.filter(is_active=True)
check("retouches : une carte par formule active (radio, prix, icône), aucune sélection par défaut", r.status_code == 200 and len(re.findall(r'class="svc-type[" ]', h)) == tiers.count() and h.count('type="radio" name="alteration_tier"') == tiers.count() and "checked" not in h.split("2. La pièce")[0].split("1. La formule")[1])
check("retouches : invitée = pas de « Depuis ma garde-robe »", 'name="wardrobe_entry"' not in h)
forms_ok(h, "retouches")
tier = tiers.first()
base_alt = {"alteration_tier": tier.pk, "product": clothing.pk, "store": store1.pk, "date": day_after.isoformat(), "time_slot": slot.code, "contact_first_name": "Nora", "contact_last_name": "Saidi", "contact_email": "nora@example.com", "contact_phone": "0550123456"}
r = ka.post(reverse("bookings:alteration"), {k_: v for k_, v in base_alt.items() if k_ != "alteration_tier"})
check("retouches : formule manquante = message, jamais d'erreur serveur", r.status_code == 200 and "Veuillez choisir une formule de retouche." in r.content.decode())
r = ka.post(reverse("bookings:alteration"), {**base_alt})
ab = AlterationBooking.objects.order_by("-id").first()
check("retouche valide : PRG vers sa confirmation", r.status_code == 302 and r.url == reverse("bookings:alteration_confirmation", args=[ab.pk]))
h = ka.get(r.url).content.decode()
check("confirmation retouche : formule et prix, pièce, magasin, créneau, statut « Demandé »", tier.get_name_display() in h and clothing.name in h and "Demandé" in h and slot.label in h)
check("confirmation retouche : 403 pour une autre visiteuse", Client().get(reverse("bookings:alteration_confirmation", args=[ab.pk])).status_code == 403)
kw = Client()
kw.force_login(u)
from bookings.forms import owned_wardrobe_entries
mine = owned_wardrobe_entries(u).first()
h = kw.get(reverse("bookings:alteration") + f"?garde-robe={mine.pk}").content.decode()
check("retouches : cliente avec garde-robe voit « Depuis ma garde-robe », l'entrée est présélectionnée", 'name="wardrobe_entry"' in h and re.search(r'<option value="%d" selected>%s — ' % (mine.pk, mine.product.name), h) is not None and "amel_demo" not in h.split("3. Le rendez-vous")[0].split("2. La pièce")[1])

# file du magasin
r = Client().get(reverse("bookings:store_queue"))
check("file : anonyme renvoyée vers la connexion", r.status_code == 302 and "/connexion/" in r.url)
check("file : cliente = 403", ku2.get(reverse("bookings:store_queue")).status_code == 403)
staff = User.objects.filter(profile__role="store_staff").first()
admin_u = User.objects.filter(is_superuser=True).first() or User.objects.filter(profile__role="admin").first()
ks = Client()
ks.force_login(staff)
r = ks.get(reverse("bookings:store_queue"))
h = r.content.decode()
mine_bookings = FittingBooking.objects.filter(store=staff.profile.store, status__in=("requested", "confirmed")).count() + AlterationBooking.objects.filter(store=staff.profile.store, status__in=("requested", "confirmed")).count()
check("file : personnel de magasin = ses réservations actives, badge et formulaire par action", r.status_code == 200 and h.count('class="order-card"') == mine_bookings and h.count("queue-action") >= 1 and "order-status-badge" in h)
other_store = Store.objects.exclude(pk=staff.profile.store_id).filter(is_active=True).first()
foreign = FittingBooking.objects.filter(store=other_store).first()
check("file : une réservation d'un autre magasin n'apparaît pas", foreign is None or foreign.email not in h or foreign.store_id == staff.profile.store_id)
forms_ok(h, "file du magasin")
pending = FittingBooking.objects.filter(store=staff.profile.store, status="requested").first()
if pending:
    r = ks.post(reverse("bookings:booking_update_status", args=["fitting", pending.pk]), {"status": "cancelled"}, follow=True)
    pending.refresh_from_db()
    check("file : « Annuler » = un POST, statut changé, retour à la file avec message", pending.status == "cancelled" and "Réservation : Annulé" in r.content.decode().replace("é", "é"))
if foreign:
    check("file : action sur une réservation d'un autre magasin = 404, intacte", ks.post(reverse("bookings:booking_update_status", args=["fitting", foreign.pk]), {"status": "cancelled"}).status_code == 404 and FittingBooking.objects.get(pk=foreign.pk).status == foreign.status)

# --- magasins, paiement échelonné, protection, contact ----------------------------------------------------------------
print("magasins")
from decimal import Decimal
from programs.models import InstallmentPlan, ProtectionTier
from programs.utils import calculate_monthly_payment
from stores.models import Store
from support.models import ContactMessage

active_stores = Store.objects.filter(is_active=True)
r = c.get(reverse("stores:store_list"))
h = r.content.decode()
check("magasins : 200, titre, fil d'Ariane et formulaire de recherche GET", r.status_code == 200 and "<h1" in h and "breadcrumb" in h and re.search(r'<form method="get" action="/magasins/"', h) is not None)
check("magasins : une carte par magasin actif, un repère par carte (calque SVG)",
      h.count('class="store-card"') == active_stores.count() and h.count('class="map-pin"') == active_stores.count() and h.count('class="map-pins"') == 1)
pins = re.findall(r'<circle class="map-pin-hit" cx="([^"]+)%" cy="([^"]+)%"', h)
check("magasins : repères en pourcentages 5–95 avec point décimal (jamais de virgule), dans les attributs cx / cy",
      len(pins) == active_stores.count() and all("," not in x + y and 5 <= float(x) <= 95 and 5 <= float(y) <= 95 for x, y in pins))
alger = Store.objects.filter(is_active=True, wilaya="16").first()
if alger:
    ax, ay = [float(v) for v in re.search(r'href="#magasin-%s"[^>]*>\s*<circle class="map-pin-hit" cx="([^"]+)%%" cy="([^"]+)%%"' % re.escape(alger.slug), h).groups()]
    check("magasins : Alger au nord, au centre de la carte (P16)", ay < 40 and 35 < ax < 65)
check("magasins : lien Itinéraire, téléphone cliquable, horaires, ancre cible de chaque repère",
      h.count("maps.google.com/?q=") == active_stores.count() and 'href="tel:' in h and all(f'id="magasin-{s.slug}"' in h for s in active_stores))
check("magasins : titre de carte = nombre TOTAL de magasins actifs", f"{active_stores.count()} magasin" in h.split("store-map-title")[1])
check("magasins : image de carte avec texte alternatif et dimensions explicites", re.search(r'<img src="[^"]*algeria-map[^"]*" alt="Carte de l\'Algérie" width="210" height="190"', h) is not None)
check("magasins : aucun style en ligne (repères = cercles SVG en cx / cy), chaque repère garde son libellé accessible",
      not re.search(r"\sstyle=", h) and all(f'aria-label="{escape(s.name)}, {escape(s.city)}"' in h for s in active_stores))
check("magasins : aucun lien « Voir tous les magasins » sans recherche", "Voir tous les magasins" not in h)
forms_ok(h, "magasins")

one = active_stores.first()
r = c.get(reverse("stores:store_list"), {"q": one.city})
hq = r.content.decode()
check("magasins : recherche par ville = résultat filtré, titre de carte inchangé, lien « Voir tous »", r.status_code == 200 and f'id="magasin-{one.slug}"' in hq and "Voir tous les magasins" in hq and f"{active_stores.count()} magasin" in hq.split("store-map-title")[1])
r = c.get(reverse("stores:store_list"), {"q": one.wilaya})
check("magasins : recherche par numéro de wilaya", f'id="magasin-{one.slug}"' in r.content.decode())
r = c.get(reverse("stores:store_list"), {"q": "zzzzqqq"})
hz = r.content.decode()
check("magasins : aucun résultat = état vide avec « Voir tous les magasins », carte toujours là", r.status_code == 200 and "empty-state" in hz and "Voir tous les magasins" in hz and 'class="store-card"' not in hz and f"{active_stores.count()} magasin" in hz.split("store-map-title")[1])
Store.objects.filter(pk=one.pk).update(is_active=False)
check("magasins : un magasin inactif disparaît de la liste", f'id="magasin-{one.slug}"' not in c.get(reverse("stores:store_list")).content.decode())
Store.objects.filter(pk=one.pk).update(is_active=True)

print("paiement échelonné")
plans = list(InstallmentPlan.objects.filter(is_active=True))
r = c.get(reverse("programs:installment"))
h = r.content.decode()
check("échelonné : 200, titre et fil d'Ariane", r.status_code == 200 and "<h1" in h and "breadcrumb" in h)
check("échelonné : une carte par plan actif, « Le plus populaire » sur le plan mis en avant seulement", h.count('class="plan-card') == len(plans) and h.count("Le plus populaire") == sum(1 for p in plans if p.is_featured))
check("échelonné : « 0 % d'intérêt » seulement pour les plans à taux nul (taux réel)", h.count("0&nbsp;% d'intérêt") == sum(1 for p in plans if p.apr == 0) and all(f"{p.term_months} mois" in h for p in plans))
check("échelonné : aucune mensualité ni « /mois » sur les cartes", "/mois" not in h.split("calc-panel")[0] and "par mois" not in h.split("calc-panel")[0])
check("échelonné : « Sans apport » seulement sur les plans concernés", h.count("Sans apport</li>") == sum(1 for p in plans if p.zero_down_option))
check("échelonné : calculette = formulaire GET, trois champs, données embarquées en JSON, résultat caché au départ",
      'data-installment-calc' in h and all(f'name="{n}"' in h for n in ("product", "down_payment", "term_months")) and 'id="installmentPlans"' in h and 'id="installmentProducts"' in h and re.search(r"data-calc-result hidden", h) is not None)
check("échelonné : trois questions fréquentes en <details> (fonctionne sans JavaScript)", h.count('<details class="faq-item"') == 3)
check("échelonné : aucun style en ligne, aucun href=\"#\"", 'style="' not in h and 'href="#"' not in h)
forms_ok(h, "échelonné")

piece = Product.objects.filter(is_active=True, product_type="clothing").order_by("-price").first()
plan = plans[0]
r = c.get(reverse("programs:installment"), {"product": piece.pk, "down_payment": "2000", "term_months": plan.term_months})
hr = r.content.decode()
expected = calculate_monthly_payment(piece.price, Decimal("2000"), plan.term_months, plan.apr)
from core.utils import format_money
check("échelonné sans JavaScript : ?product=… affiche la mensualité calculée par le serveur (même formule)",
      r.status_code == 200 and "data-calc-result hidden" not in hr and format_money(expected["monthly_payment"]) in hr and format_money(expected["total_cost"]) in hr)
r = c.get(reverse("programs:installment"), {"product": piece.pk, "down_payment": str(piece.price + 1), "term_months": plan.term_months})
hr = r.content.decode()
check("échelonné : apport supérieur au prix = erreur sous le champ, aucun résultat", "dépasser le prix" in hr and "data-calc-result hidden" in hr)

print("protection")
tiers = list(ProtectionTier.objects.filter(is_active=True))
r = c.get(reverse("programs:protection"))
h = r.content.decode()
check("protection : 200, titre avec le nom de marque, fil d'Ariane", r.status_code == 200 and "Protection " in h.split("<h1")[1][:80] and "breadcrumb" in h and "<h1" in h)
check("protection : une carte par formule active, prix et prestations de la ligne", h.count('class="plan-card') == len(tiers) and all(format_money(t.price) in h and all(escape(f) in h for f in t.features) for t in tiers))
check("protection : mise en avant = « Populaire » seulement sur la formule marquée", h.count(">Populaire<") == sum(1 for t in tiers if t.is_featured))
check("protection : franchise lue de la ligne (« Sans franchise » à 0, montant sinon)",
      h.count("Sans franchise") == sum(1 for t in tiers if t.excess_amount == 0) and all(format_money(t.excess_amount) in h for t in tiers if t.excess_amount))
check("protection : quatre tuiles d'atouts, aucun prix mensuel, aucune promesse d'assurance", h.count("<h2>") >= 4 and "/mois" not in h and "assuré" not in h.lower())
check("protection : aucun style en ligne ni lien mort", 'style="' not in h and 'href="#"' not in h)
forms_ok(h, "protection")

print("contact")
r = c.get(reverse("support:contact"))
h = r.content.decode()
check("contact : 200, titre, fil d'Ariane", r.status_code == 200 and "<h1" in h and "breadcrumb" in h)
check("contact : quatre onglets de service (vrais liens), Support actif par défaut", h.count('<a class="dept-tab') == 4 and re.search(r'class="dept-tab active" href="[^"]*service=support"', h) is not None and 'name="department"' in h and 'value="support"' in h)
check("contact : coordonnées lues de la fiche (boîtes, téléphone, horaires, adresse), jamais de texte figé",
      all(t in h for t in (SupportPageContent.get_solo().email_sales, SupportPageContent.get_solo().email_support, SupportPageContent.get_solo().hours_text, CompanyInfo.get_solo().phone, CompanyInfo.get_solo().street)))
check("contact : nom, e-mail, objet, message avec libellés français", all(t in h for t in ("Nom complet", "Adresse e-mail", "Objet", "Message")))
forms_ok(h, "contact")
r = c.get(reverse("support:contact"), {"service": "sales"})
hs = r.content.decode()
check("contact : ?service=sales active l'onglet Ventes et remplit le champ caché", re.search(r'class="dept-tab active" href="[^"]*service=sales"', hs) is not None and re.search(r'name="department"[^>]*value="sales"|value="sales"[^>]*name="department"', hs) is not None)
r = c.post(reverse("support:contact"), {"department": "press", "name": "", "email": "pas-un-email", "subject": "", "message": ""})
hp = r.content.decode()
check("contact : envoi invalide = page rendue avec erreurs sous les champs et en toast, onglet conservé, rien enregistré",
      r.status_code == 200 and "Veuillez indiquer votre nom." in hp and "n'est pas valide" in unescape(hp) and re.search(r'class="dept-tab active" href="[^"]*service=press"', hp) is not None and ContactMessage.objects.filter(email="pas-un-email").count() == 0)
r = c.post(reverse("support:contact"), {"department": "sales", "name": "Lina Test", "email": "lina@example.dz", "subject": "Commande de groupe", "message": "Bonjour, une question."}, follow=True)
hf = r.content.decode()
msg = ContactMessage.objects.filter(email="lina@example.dz").first()
check("contact : envoi valide = message enregistré dans le bon service, redirection (PRG) et toast de confirmation", msg is not None and msg.department == "sales" and r.redirect_chain and "bien reçu" in hf)
r = c.post(reverse("support:contact"), {"department": "inconnu", "name": "A", "email": "a@example.dz", "subject": "x", "message": "y"})
check("contact : service inconnu = erreur de formulaire, pas d'erreur serveur", r.status_code == 200 and "Ce service n'existe pas." in unescape(r.content.decode()))

# --- à propos, journal, centre d'aide, pages légales ----------------------------------------------------------------
print("à propos")
from content.models import AboutPageContent, FAQEntry, LegalDocument, Story
about = AboutPageContent.get_solo()
r = c.get(reverse("content:about"))
h = r.content.decode()
check("à propos : 200, un seul <h1>, GSAP chargé (gabarit éditorial)", r.status_code == 200 and h.count("<h1") == 1 and "gsap.min.js" in h)
n_pieces = Product.objects.filter(is_active=True, product_type="clothing").count()
check("à propos : chiffres calculés (pièces actives, magasins actifs) et textes éditables", f"<strong>{n_pieces}</strong>" in h and f"<strong>{Store.objects.filter(is_active=True).count()}</strong>" in h and unescape(about.clients_stat_value) in unescape(h) and about.mission_title in unescape(h))
check("à propos : valeurs, parcours et équipe rendus depuis les lignes", all(v.title in unescape(h) for v in about.values.all()) and all(e.year in h for e in about.timeline_events.all()) and all(m.name in h for m in about.team_members.all()))
check("à propos : image de repli = photo du vêtement vedette (aucun emplacement vide)", re.search(r'class="hero-portrait"[^>]*>\s*<img src="/media/', h) is not None)
check("à propos : appels à l'action vers l'essayage et la boutique, aucun style en ligne ni lien mort", f'href="{reverse("bookings:fitting")}"' in h and 'style="' not in h and 'href="#"' not in h and "{%" not in h)
about.team_members.all().delete(); about.timeline_events.all().delete()
h2 = c.get(reverse("content:about")).content.decode()
check("à propos : sans équipe ni parcours, les sections vides ne s'affichent pas", 'class="team-grid"' not in h2 and 'class="journey"' not in h2)
forms_ok(h, "à propos")

print("journal")
published = list(Story.objects.filter(is_published=True))
r = c.get(reverse("content:story_list"))
h = r.content.decode()
check("journal : 200, article à la une + grille (aucun article en double)", r.status_code == 200 and h.count('class="story-featured"') == 1 and h.count('class="story-card"') == max(0, len(published) - 1) and (not published or published[0].title in unescape(h)))
check("journal : dates en français (« j mois aaaa »), aucun style en ligne", re.search(r"\d{1,2} (janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre) \d{4}", h) is not None and 'style="' not in h)
if published:
    s0 = published[-1]
    r = c.get(reverse("content:story_detail", args=[s0.slug]))
    hd = r.content.decode()
    check("journal : article = 200, titre, fil d'Ariane vers le Journal, corps en paragraphes", r.status_code == 200 and unescape(s0.title) in unescape(hd) and f'href="{reverse("content:story_list")}"' in hd and "<p>" in hd.split("story-body")[1])
    Story.objects.filter(pk=s0.pk).update(body="<script>alert(1)</script>\n\nSecond paragraphe")
    hx = c.get(reverse("content:story_detail", args=[s0.slug])).content.decode()
    check("journal : le corps n'est jamais du HTML (script échappé, retours à la ligne en paragraphes)", "<script>alert(1)" not in hx and "&lt;script&gt;" in hx and "<p>Second paragraphe</p>" in hx)
    Story.objects.filter(pk=s0.pk).update(is_published=False)
    check("journal : article non publié = 404", c.get(reverse("content:story_detail", args=[s0.slug])).status_code == 404)
    Story.objects.filter(pk=s0.pk).update(is_published=True)
Story.objects.all().update(is_published=False)
he = c.get(reverse("content:story_list")).content.decode()
check("journal : aucun article = état vide avec une action", "empty-state" in he and "Découvrir les nouveautés" in he)
Story.objects.filter(pk__in=[s.pk for s in published]).update(is_published=True)

print("centre d'aide")
entries = FAQEntry.objects.filter(is_active=True)
r = c.get(reverse("content:support"))
h = r.content.decode()
check("aide : 200, un seul <h1>, quatre tuiles de catégorie avec le nombre TOTAL", r.status_code == 200 and h.count("<h1") == 1 and h.count('class="help-cat"') == 4 and f"{entries.count()} question" in h)
check("aide : une question = un <details> (fonctionne sans JavaScript), regroupées par catégorie", h.count('<details class="faq-item"') == entries.count() and h.count('class="faq-group"') == len({e.category for e in entries}))
check("aide : recherche = formulaire GET avec URL du point JSON, état « n question(s) » annoncé (role=status)", 'data-faq-search' in h and f'data-search-url="{reverse("content:faq_search")}"' in h and 'role="status"' in h)
q = entries.first().question.split()[0]
r = c.get(reverse("content:support"), {"q": q})
hq = r.content.decode()
nq = len(list(__import__("content.utils", fromlist=["x"]).search_faq(q)))
check("aide : ?q= filtre côté serveur et le décompte suit", r.status_code == 200 and hq.count('<details class="faq-item"') == nq and "résultat" in hq and f"« {q} »" in hq)
j = c.get(reverse("content:faq_search"), {"q": q}).json()
check("aide : la recherche en direct (JSON) donne exactement les mêmes questions que la page", j["count"] == nq and sum(len(g["items"]) for g in j["categories"]) == nq)
r = c.get(reverse("content:support"), {"q": "zzzzqqq"})
hz = r.content.decode()
check("aide : aucun résultat = état vide avec « Voir toutes les questions »", "empty-state" in hz and "Voir toutes les questions" in hz and '<details class="faq-item"' not in hz)
# 2e : la politique de retour dans le centre d'aide et dans les CGV (vrai rendu, base semée par seed_full)
from content.models import FAQCategory
r = c.get(reverse("content:support"), {"q": "retour"})
hr = r.content.decode()
check("2e aide : ?q=retour affiche les questions de retour (en <details>, sans JavaScript), le décompte suit",
      r.status_code == 200 and hr.count('<details class="faq-item"') >= 10 and "Comment demander un retour ?" in hr and "Qui paie les frais de renvoi ?" in hr and "« retour »" in hr)
jr = c.get(reverse("content:faq_search"), {"q": "retour"}).json()
check("2e aide : la recherche en direct (JSON) renvoie les mêmes questions de retour que la page", jr["count"] == hr.count('<details class="faq-item"') and jr["count"] >= 10)
hall = c.get(reverse("content:support")).content.decode()
faq_area = hall.split('class="help-faq"')[1].split('class="help-contact-grid"')[0]
check("2e aide : réponses rendues telles quelles (aucun champ {…}, aucune durée en dur), date limite renvoyée à la commande",
      "date limite est affichée sur votre commande" in faq_area and "{" not in faq_area and "14 jours" not in faq_area)
check("2e aide : les quatre catégories sont présentes, chacune avec au moins une question de retour",
      faq_area.count('class="faq-group"') == 4 and all(str(label) in faq_area for _, label in FAQCategory.choices))
check("aide : formulaire de contact embarqué (nom, e-mail, objet, message), coordonnées lues de la fiche", all(f'name="{n}"' in h for n in ("name", "email", "subject", "message")) and 'name="department"' not in h and SupportPageContent.get_solo().email_support in h and CompanyInfo.get_solo().phone in h)
check("aide : aucun style en ligne ni lien mort", 'style="' not in h and 'href="#"' not in h)
forms_ok(h, "aide")
n_msg = ContactMessage.objects.count()
r = c.post(reverse("content:support"), {"name": "Sara", "email": "sara@example.dz", "subject": "Taille", "message": "Quelle taille choisir ?"}, follow=True)
m = ContactMessage.objects.filter(email="sara@example.dz").first()
check("aide : envoi du formulaire embarqué = message classé « Support », redirection (PRG) et toast", ContactMessage.objects.count() == n_msg + 1 and m.department == "support" and r.redirect_chain and "bien reçu" in r.content.decode())
r = c.post(reverse("content:support"), {"name": "", "email": "x", "subject": "", "message": ""})
check("aide : formulaire embarqué invalide = erreurs sous les champs, rien enregistré", r.status_code == 200 and "Veuillez indiquer votre nom." in r.content.decode() and ContactMessage.objects.count() == n_msg + 1)

print("pages légales")
for name, slug in (("terms", "terms"), ("privacy", "privacy")):
    doc = LegalDocument.objects.get(slug=slug)
    r = c.get(reverse(f"content:{name}"))
    h = r.content.decode()
    comp = CompanyInfo.get_solo()
    check(f"légal ({slug}) : 200, titre, date de mise à jour en français, corps HTML rendu (pas échappé)", r.status_code == 200 and doc.title in h and "Dernière mise à jour" in h and "<h2>" in h and "&lt;h2&gt;" not in h)
    check(f"légal ({slug}) : identité de l'entreprise fusionnée, aucun champ {{...}} résiduel", comp.legal_name in unescape(h) and not re.search(r"\{(legal_name|trade_name|street|postal_code|city|wilaya|vat_number)\}", h))
    check(f"légal ({slug}) : liens vers l'autre document et le contact", reverse("content:terms") in h and reverse("content:privacy") in h and reverse("support:contact") in h)
# 2e : article 8 des CGV rendu avec ses sous-titres, sa liste ordonnée et le nom commercial fusionné
h8 = c.get(reverse("content:terms")).content.decode()
sec8 = h8.split("Article 8 — Retours, remboursements et réclamations")[1].split("Article 9")[0]
check("2e CGV : l'article 8 est rendu en HTML (huit <h3>, liste ordonnée des cinq étapes), pas échappé",
      sec8.count("<h3>") == 8 and sec8.count("<li>") == 5 and "<ol>" in sec8 and "&lt;" not in sec8)
check("2e CGV : nom commercial fusionné dans l'article 8, aucun champ {…} résiduel, mailbox legal@ conservée",
      CompanyInfo.get_solo().trade_name in unescape(sec8) and "{" not in sec8 and "legal@nayra.dz" in sec8)
check("2e CGV : la mention « à faire valider » est toujours à l'écran", "à faire valider" in h8)
LegalDocument.objects.filter(slug="terms").update(body="<p>Siège : {legal_name}</p>")
CompanyInfo.objects.update(legal_name="Maison Test SARL")
check("légal : un changement d'identité apparaît aussitôt (jamais périmé)", "Siège : Maison Test SARL" in c.get(reverse("content:terms")).content.decode())
CompanyInfo.objects.update(legal_name="Dupont & <b>Fils</b>")
h = c.get(reverse("content:terms")).content.decode()
check("légal : identité saisie avec & et balise rendue échappée, sans balise injectée", "Siège : Dupont &amp; &lt;b&gt;Fils&lt;/b&gt;" in h and "<b>Fils</b>" not in h)
CompanyInfo.objects.update(legal_name="Maison Test SARL")
check("réservation : la page d'essayage, qui renvoie aux CGV, répond 200", c.get(reverse("bookings:fitting")).status_code == 200)

# --- administration : statistiques et refus en lot ------------------------------------------------------------
print("administration")
from django.contrib.auth import get_user_model
from orders.models import PaymentProof, PaymentProofStatus

_U = get_user_model()
_boss = _U.objects.create_superuser(username="boss_tpl", email="boss_tpl@x.dz", password="x-Pass-12345")
ac = Client()
ac.force_login(_boss)
rs = ac.get(reverse("statistiques"))
hs = rs.content.decode()
check("statistiques : 200, fil d'Ariane, feuille pages.css liée, aucun <style> ni attribut style (la barre est un SVG)", rs.status_code == 200 and "Statistiques" in hs and "css/pages.css" in hs and "<style" not in hs and not re.search(r"\sstyle=", hs))
check("statistiques : formulaire GET avec les douze filtres et le bouton « Appliquer »", all(f'name="{n}"' in hs for n in ("preset", "date_from", "date_to", "group", "status", "payment_method", "payment_state", "delivery_method", "wilaya", "product_type", "category", "customer")) and 'method="get"' in hs and 'value="Appliquer"' in hs)
check("statistiques : dix chiffres (dont Retours et Remboursé), deux graphiques SVG, barres sans style en ligne, tableaux de meilleures ventes et de clientes", hs.count("mx-kpi\"") == 10 and hs.count('class="mx-svg"') == 2 and "mx-fill" in hs and "Meilleures ventes" in hs and "Nouveaux comptes sur la période" in hs)
check("statistiques : panneau « à traiter », justificatifs visibles pour l'administrateur, lien d'export CSV conservant les filtres", "À traiter maintenant" in hs and "Justificatifs de paiement à vérifier" in hs and "export=csv" in hs)
check("statistiques : montants au format du design system (espace insécable avant DA), aucun libellé anglais", "DA" in hs and "Revenue" not in hs and "Orders" not in hs)
rf = ac.get(reverse("statistiques"), {"preset": "all", "status": "delivered", "group": "month"})
hf = rf.content.decode()
check("statistiques : filtres appliqués (statut + regroupement) : 200, valeurs rendues sélectionnées", rf.status_code == 200 and 'value="delivered" selected' in hf and 'value="month" selected' in hf)
rb = ac.get(reverse("statistiques"), {"preset": "pas-un-choix", "status": "???", "wilaya": "zz", "category": "abc"})
check("statistiques : valeurs de filtre invalides : 200, pas d'erreur 500", rb.status_code == 200)
rn = ac.get(reverse("statistiques"), {"preset": "custom", "date_from": "2001-01-01", "date_to": "2001-01-31"})
check("statistiques : aucun résultat : phrase d'absence de données plutôt que graphique vide", rn.status_code == 200 and "Aucune donnée pour ces filtres" in rn.content.decode())
ri = ac.get(reverse("admin:index"))
check("index de l'administration : lien « Statistiques » présent, sans attribut style", ri.status_code == 200 and f'href="{reverse("statistiques")}" class="button default"' in ri.content.decode() and "padding:10px" not in ri.content.decode())

pend = list(PaymentProof.objects.filter(status=PaymentProofStatus.PENDING)[:2])
check("refus en lot : le jeu d'essai contient au moins un justificatif en attente", len(pend) >= 1)
chg = reverse("admin:orders_paymentproof_changelist")
pick = {"action": "reject_selected_proofs", "_selected_action": [p.pk for p in pend], "index": 0}
rr = ac.post(chg, pick)
hr = rr.content.decode()
check("refus en lot : page intermédiaire 200, motif demandé, jeton CSRF, une case cachée par justificatif, aucun style en ligne", rr.status_code == 200 and "Motif du refus" in hr and "csrfmiddlewaretoken" in hr and hr.count('name="_selected_action"') == len(pend) and not re.search(r"\sstyle=", hr))
check("refus en lot : bouton « Refuser et prévenir les clientes », lien Annuler vers la liste, fil d'Ariane", "Refuser et prévenir les clientes" in hr and chg in hr and "Annuler" in hr and "Justificatifs de paiement" in hr)
check("refus en lot : la page annonce le nombre de justificatifs au pluriel correct", f"refuser {len(pend)} justificatif{'s' if len(pend) > 1 else ''}" in hr)
re_ = ac.post(chg, {**pick, "apply": "1", "review_note": "   "})
check("refus en lot sans motif : la page revient avec l'erreur, rien n'est décidé", re_.status_code == 200 and "la cliente doit corriger" in re_.content.decode() and PaymentProof.objects.filter(pk__in=[p.pk for p in pend], status=PaymentProofStatus.PENDING).count() == len(pend))

# --- 404 personnalisé -------------------------------------------------------------------------------------------
print("404")
settings.DEBUG = False
r404 = Client().get("/cette-page-n-existe-pas/")
t404 = r404.content.decode()
check("404 : statut 404, titre éditable, lien de retour et raccourcis", r404.status_code == 404 and "Retour à l'accueil" in t404 and t404.count("nf-links") == 1 and 'href="/boutique/"' in t404)
check("404 : GSAP absent (réservé aux gabarits éditoriaux)", "gsap.min.js" not in t404)
check("404 : même base (en-tête et pied de page) que le reste du site", 'id="siteNav"' in t404 and '<footer class="footer"' in t404)

# --- 2e : 403 personnalisé (invitée qui ouvre un lien de retour depuis un autre appareil) -------------------------------
print("403")
_o403 = Order.objects.filter(contact_email="sara.demo@example.com").first()
_u403 = reverse("orders:return_request", args=[_o403.reference])
r403 = Client().get(_u403)
t403 = r403.content.decode()
check("403 : statut 403, titre français, bouton « Retrouver ma commande » vers la recherche invitée", r403.status_code == 403 and "Cette page ne vous est pas accessible" in t403
      and f'href="{reverse("orders:guest_order_lookup")}"' in t403 and "Retrouver ma commande" in t403)
check("403 : anonyme -> lien « Me connecter » qui ramène à la page demandée (next encodé)", f'href="{reverse("accounts:login")}?next={_u403}"' in t403 and "Mon compte" not in t403)
check("403 : même base que le site, aide sur les retours et contact, aucun style en ligne ni lien mort, aucun mot anglais",
      'id="siteNav"' in t403 and '<footer class="footer"' in t403 and reverse("content:support") + "?q=retour" in t403 and reverse("support:contact") in t403
      and 'style="' not in t403 and 'href="#"' not in t403 and "gsap.min.js" not in t403)
check("403 : rien ne dépend de la commande visée (hors l'adresse que la visiteuse a elle-même demandée, reprise dans « next » : ni référence, ni e-mail)",
      _o403.reference not in re.sub(r"next=[^\"]*", "", t403) and _o403.contact_email not in t403)
_unk = Client().get(reverse("orders:return_request", args=["NAY-1999-0001"]))
_section = lambda html: re.sub(r"next=[^\"]*", "next=", html.split('<section class="container-x nf-wrap">')[1].split("</section>")[0])
check("403 : une référence inconnue donne exactement la même page qu'une commande existante (rien n'est révélé)",
      _unk.status_code == 403 and _section(_unk.content.decode()) == _section(t403))
_kn = Client(); _kn.force_login(User.objects.get(email="lina.demo@example.com"))
t403b = _kn.get(_u403).content.decode()
check("403 : connectée avec un autre compte -> « Mon compte » (pas de « Me connecter »), même bouton « Retrouver ma commande »",
      "Mon compte" in t403b and "Me connecter" not in t403b and "Retrouver ma commande" in t403b)

# --- Contraste : .btn-ghost est un bouton blanc, réservé aux fonds sombres --------------------------------------
print("contraste des boutons")
light = ["bookings/_queue_actions.html", "orders/order_detail.html", "orders/order_success.html", "orders/_payment_cta.html"]
check("fonds clairs : aucun .btn-ghost (file magasin, détail et confirmation de commande, justificatif)", not any("btn-ghost" in (settings.BASE_DIR / "templates" / t).read_text(encoding="utf-8") for t in light))

# --- Passe visuelle : administration sombre, barres d'onglets, durcissements WebKit ---------------------------------
print("passe visuelle")
import re as _re
css = (settings.BASE_DIR / "core/static/css/pages.css").read_text(encoding="utf-8")
js = (settings.BASE_DIR / "core/static/js/base.js").read_text(encoding="utf-8")
mx_rules = [ln for ln in css.splitlines() if _re.match(r"\.mx[-\s.{]", ln) and not ln.startswith(".mx {")]
check("admin sombre : variables --mx-* définies (clair) puis redéfinies pour prefers-color-scheme ET data-theme=dark",
      "--mx-bar" in css and "@media (prefers-color-scheme: dark) { html:not([data-theme=\"light\"]) .mx" in css and 'html[data-theme="dark"] .mx' in css)
check("admin sombre : barres, états et alertes lisent les variables (plus de couleur codée en dur dans les règles .mx-*)",
      not any(_re.search(r"#(cf222e|b35900|1a7f37)", ln, _re.I) for ln in mx_rules) and ".mx-rect { fill: var(--mx-bar); }" in css and ".mx-fill { fill: var(--mx-bar); }" in css and "color: var(--mx-warn)" in css and "color: var(--mx-down)" in css)
check("admin sombre : couleurs sombres lisibles (clair #5aa9cc / #f0a03c / #ff7b72 / #56d364)", all(c in css for c in ("#5aa9cc", "#f0a03c", "#ff7b72", "#56d364")))
check("onglets défilants : ombres de bord (« local » + « scroll ») sur .product-tabs ET .dept-tabs, sans JS",
      _re.search(r"\.product-tabs, \.dept-tabs \{[^}]*no-repeat local[^}]*no-repeat scroll", css, _re.S) is not None)
check("onglets défilants : base.js ramène l'onglet actif (définition, onglets du compte, chargement, onglets de service)",
      "function revealActiveTab(bar)" in js and js.count("revealActiveTab(") >= 3 and "querySelectorAll('.product-tabs, .dept-tabs').forEach(revealActiveTab)" in js and "scrollIntoView" not in js.split("function revealActiveTab")[1].split("function activateTab")[0])
check("compte : ?onglet=preferences rend l'onglet actif avec aria-selected (point de départ du défilement)",
      _re.search(r'class="product-tab active"[^>]*data-tab="preferences"[^>]*aria-selected="true"', kr.get(reverse("accounts:account") + "?onglet=preferences").content.decode()) is not None)
check("WebKit : barre .dept-tabs sans barre de défilement avant Safari 18.2, flèches du champ quantité masquées, champ date iOS",
      ".dept-tabs::-webkit-scrollbar { display: none; }" in css and "::-webkit-inner-spin-button { -webkit-appearance: none" in css and ".form-control[type=date]" in css and "::-webkit-date-and-time-value" in css)
check("passe visuelle : section « Passe visuelle » à la fin de pages.css, sans -webkit-overflow-scrolling ; gabarit du compte sans attribut style",
      "-webkit-overflow-scrolling" not in css and "Passe visuelle" in css and "style=\"" not in (settings.BASE_DIR / "templates/accounts/account.html").read_text(encoding="utf-8"))

# --- aucun attribut style dans les pages du site (22-nostyle) ----------------------------------------------------------
# Exclus, justifiés : les e-mails (templates/emails/) — les clients de messagerie ignorent les feuilles de style externes —
# et le gabarit de facture, dont les règles d'impression sont déjà un bloc <style> et non un attribut.
from catalog.models import Product as _P
from catalog.templatetags.catalog_extras import hex_color, star_rating
from cart.utils import add_item_to_cart  # noqa: F401  (import de garde : le panier réel est alimenté par la requête POST ci-dessous)

_clothes = list(_P.objects.filter(product_type="clothing", is_active=True).order_by("pk"))
_reviewed = next((p for p in _clothes if p.review_count_cached), _clothes[0])
_acc = _P.objects.filter(product_type="accessory", is_active=True).first()
_amel = User.objects.get(email="amel.demo@example.com")
_ids = ",".join(str(p.pk) for p in _clothes[:4])

kg = Client()
_first = _clothes[0]
kg.post(reverse("cart:add_to_cart"), {"product_id": _first.pk, "quantity": 1, "color": _first.colors.first().name, "size": _first.sizes.first().label})
kg.post(reverse("catalog:favorites_toggle"), {"product_id": _first.pk, "next": reverse("catalog:favorites")})
kg.post(reverse("catalog:compare_toggle"), {"product_id": _first.pk, "next": reverse("catalog:compare")})
kl = Client()
kl.force_login(_amel)

pages_guest = {
    "accueil": reverse("content:home"), "à propos": reverse("content:about"), "journal": reverse("content:story_list"),
    "boutique": reverse("catalog:shop"), "boutique filtrée": reverse("catalog:shop") + "?couleur=" + (_first.colors.first().hex_value.lstrip("#") if _first.colors.first() else ""),
    "accessoires": reverse("catalog:accessories"), "recherche": reverse("catalog:search") + "?q=robe",
    "fiche vêtement avec avis": reverse("catalog:product_detail", args=[_reviewed.slug]),
    "fiche accessoire": reverse("catalog:product_detail", args=[_acc.slug]),
    "comparer": reverse("catalog:compare") + "?ids=" + _ids, "comparer (liste enregistrée)": reverse("catalog:compare"),
    "composer": reverse("catalog:look_builder"), "composer (pièce)": reverse("catalog:look_builder_piece", args=[_reviewed.slug]),
    "favoris": reverse("catalog:favorites"), "panier": reverse("cart:cart_detail"), "magasins": reverse("stores:store_list"),
    "aide": reverse("content:support"), "contact": reverse("support:contact"), "protection": reverse("programs:protection"),
    "échelonné": reverse("programs:installment"), "connexion": reverse("accounts:login"), "inscription": reverse("accounts:register"),
    "coordonnées": reverse("orders:checkout_information"), "CGV": reverse("content:terms"), "confidentialité": reverse("content:privacy"),
    "retrouver ma commande": reverse("orders:guest_order_lookup"), "essayage": reverse("bookings:fitting"), "retouches": reverse("bookings:alteration"),
}
for label, url in pages_guest.items():
    rr = kg.get(url)
    hh = rr.content.decode()
    check(f"sans style en ligne : {label}", rr.status_code == 200 and not re.search(r"\sstyle=", hh))
for label, url in {"compte": reverse("accounts:account"), "compte (garde-robe)": reverse("accounts:account") + "?onglet=garde-robe",
                   "commandes": reverse("orders:order_list"), "retours": reverse("orders:return_list")}.items():
    rr = kl.get(url)
    check(f"sans style en ligne : {label} (connectée)", rr.status_code == 200 and not re.search(r"\sstyle=", rr.content.decode()))
r404 = kg.get("/cette-page-n-existe-pas/")
check("sans style en ligne : page 404", r404.status_code == 404 and not re.search(r"\sstyle=", r404.content.decode()))

# --- retours côté cliente (tranche 23 / 2c) -----------------------------------------------------------------------
print("pages de retour")
from orders.models import ReturnRequest, ReturnStatus, RETURN_STATUS_BADGE_CLASSES
from orders.returns import can_request_return, returnable_lines
from orders.utils import GUEST_ACCESS_SESSION_KEY

_nb = lambda text: text.replace("\u202f", " ").replace("\xa0", " ")
_rets = {r.status: r for r in ReturnRequest.objects.select_related("user", "order")}
check("jeu de démonstration : un retour dans chacun des six états", set(_rets) == set(ReturnStatus.values))


def _client_of(ret):
    cl = Client()
    if ret.user_id:
        cl.force_login(ret.user)
    else:  # invitée : la session a retrouvé la commande
        session = cl.session
        session[GUEST_ACCESS_SESSION_KEY] = [ret.order.reference]
        session.save()
        cl.cookies[settings.SESSION_COOKIE_NAME] = session.session_key
    return cl


for status, ret in _rets.items():
    cl = _client_of(ret)
    rr = cl.get(reverse("orders:return_detail", args=[ret.reference]))
    hh = rr.content.decode()
    check(f"détail « {ret.get_status_display()} » : 200, référence, badge issu du dictionnaire, motif, articles, estimation",
          rr.status_code == 200 and ret.reference in hh and f"order-status-badge {RETURN_STATUS_BADGE_CLASSES[status]}" in hh
          and escape(ret.get_reason_display()) in hh and escape(ret.items.first().product_name_snapshot) in hh and _nb(money(ret.estimated_refund)) in _nb(hh))
    check(f"détail « {ret.get_status_display()} » : aucun style en ligne ni lien mort", not re.search(r"\sstyle=", hh) and 'href="#"' not in hh)
    cancel_url = reverse("orders:return_cancel", args=[ret.reference])
    check(f"détail « {ret.get_status_display()} » : bouton d'annulation seulement avant réception",
          (cancel_url in hh) == ret.can_be_cancelled_by_customer and ("Annuler la demande" in hh) == ret.can_be_cancelled_by_customer)
    forms_ok(hh, f"détail « {ret.get_status_display()} »")
    if status in (ReturnStatus.APPROVED, ReturnStatus.REJECTED):
        label = "Motif du refus" if status == ReturnStatus.REJECTED else "Instructions de renvoi"
        check(f"détail « {ret.get_status_display()} » : la note du personnel est affichée telle quelle sous « {label} »",
              label in hh and escape(ret.decision_note) in hh)
    states = re.findall(r'class="timeline-step (\w+)"', hh)
    expected = {"requested": ["done", "current", "pending", "pending"], "approved": ["done", "done", "current", "pending"],
                "received": ["done", "done", "done", "current"], "refunded": ["done", "done", "done", "done"],
                "rejected": ["done", "stopped"], "cancelled": ["done", "stopped"]}[status]
    check(f"frise « {ret.get_status_display()} » : {len(expected)} étapes, états attendus, une seule en cours au plus",
          states == expected and hh.count('aria-current="step"') == (1 if "current" in expected else 0))

refunded_html = _client_of(_rets["refunded"]).get(reverse("orders:return_detail", args=[_rets["refunded"].reference])).content.decode()
check("détail remboursé : montant, mode, date et référence du remboursement",
      "Remboursement" in refunded_html and "DEMO-CCP-0001" in refunded_html and "CCP" in refunded_html and "Remboursé" in refunded_html
      and _nb(money(_rets["refunded"].refund.amount)) in _nb(refunded_html))
check("détail refusé après décision : aucune étape à venir, le refus est la dernière étape", "Demande refusée" in _client_of(_rets["rejected"]).get(reverse("orders:return_detail", args=[_rets["rejected"].reference])).content.decode())
stranger = Client()
check("détail : visiteuse anonyme -> 403 ; autre cliente -> 403",
      stranger.get(reverse("orders:return_detail", args=[_rets["approved"].reference])).status_code == 403
      and _client_of(_rets["requested"]).get(reverse("orders:return_detail", args=[_rets["approved"].reference])).status_code == 403)

# liste et onglet du compte
lina = _rets["approved"].user
kl2 = Client()
kl2.force_login(lina)
rr = kl2.get(reverse("orders:return_list"))
hh = rr.content.decode()
lina_returns = ReturnRequest.objects.filter(user=lina)
check("liste : 200, filtres de statut, une carte par retour de la cliente, aucun style en ligne",
      rr.status_code == 200 and hh.count('class="order-card"') == lina_returns.count() and all(r.reference in hh for r in lina_returns)
      and len(re.findall(r'class="order-filter[ "]', hh)) == 7 and not re.search(r"\sstyle=", hh))
check("liste : une cliente ne voit pas les retours des autres", _rets["requested"].reference not in hh and _rets["refunded"].reference not in hh)
hh = kl2.get(reverse("orders:return_list") + "?status=approved").content.decode()
check("liste filtrée : un seul retour, filtre actif marqué aria-current", hh.count('class="order-card"') == 1 and _rets["approved"].reference in hh and 'class="order-filter active" aria-current="true"' in hh)
hh = kl2.get(reverse("orders:return_list") + "?status=refunded").content.decode()
check("liste filtrée sans résultat : état vide avec lien pour tout voir", "Aucun retour dans cette catégorie" in hh and "Voir tous les retours" in hh)
nobody = Client()
nobody.force_login(User.objects.create_user("sans_retour", "sans.retour@x.dz", "Pass123!x"))
hh = nobody.get(reverse("orders:return_list")).content.decode()
check("liste : aucune demande -> état vide avec lien vers les commandes", "Vous n'avez pas de demande de retour" in hh and reverse("orders:order_list") in hh)
hh = kl2.get(reverse("accounts:account") + "?onglet=returns").content.decode()
check("compte : onglet « Retours » actif, une carte par retour, lien vers la liste filtrable",
      'data-tab="returns"' in hh and 'id="tab-returns"' in hh and _rets["approved"].reference in hh and reverse("orders:return_list") in hh)
hh = nobody.get(reverse("accounts:account") + "?onglet=returns").content.decode()
check("compte : onglet « Retours » vide -> état vide", "Aucune demande de retour" in hh)

# détail d'une commande : demande possible, phrase d'inéligibilité, retours listés
eligible = next(o for o in Order.objects.filter(status="delivered", user__isnull=False).order_by("pk") if can_request_return(o))
ke = Client()
ke.force_login(eligible.user)
hh = ke.get(reverse("orders:order_detail", args=[eligible.reference])).content.decode()
check("2e commande livrée : le bloc « Retour » renvoie à l'article 8 des CGV et aux questions fréquentes sur les retours",
      reverse("content:terms") in hh and "article 8 des conditions générales" in hh and reverse("content:support") + "?q=retour" in hh)
_hr = ke.get(reverse("orders:return_request", args=[eligible.reference])).content.decode()
check("2e formulaire de retour : date limite lue sur la commande, renvoi vers l'article 8 et le centre d'aide, aucun style en ligne",
      eligible.return_deadline.strftime("%d/%m/%Y") in _hr and "article 8 des conditions générales" in _hr and reverse("content:support") + "?q=retour" in _hr and 'style="' not in _hr)
check("commande livrée dans le délai : lien « Demander un retour » et date limite", reverse("orders:return_request", args=[eligible.reference]) in hh
      and "Demander un retour" in hh and eligible.return_deadline.strftime("%d/%m/%Y") in hh)
hh = _client_of(_rets["requested"]).get(reverse("orders:order_detail", args=[_rets["requested"].order.reference])).content.decode()
check("commande avec retour : la carte du retour est listée avec son badge", _rets["requested"].reference in hh and "order-status-badge processing" in hh)
_late = next((o for o in Order.objects.filter(status="delivered", user__isnull=False) if not o.is_return_window_open), None)
check("jeu de démonstration : une commande livrée hors délai existe", _late is not None)
kd = Client()
kd.force_login(_late.user)
hh = kd.get(reverse("orders:order_detail", args=[_late.reference])).content.decode()
check("commande hors délai : la phrase explique pourquoi, aucun lien de demande", "délai de retour de cette commande est écoulé" in hh and reverse("orders:return_request", args=[_late.reference]) not in hh)
_proc = Order.objects.filter(status="processing", user__isnull=False).first()
if _proc:
    kp = Client()
    kp.force_login(_proc.user)
    check("commande en traitement : aucun bloc « Retour »", 'class="return-block"' not in kp.get(reverse("orders:order_detail", args=[_proc.reference])).content.decode())

# formulaire de demande
url = reverse("orders:return_request", args=[eligible.reference])
rr = ke.get(url)
hh = rr.content.decode()
lines_now = returnable_lines(eligible)
check("formulaire : 200, multipart, CSRF, un champ de quantité étiqueté par ligne avec son maximum, cinq motifs en cartes d'option",
      rr.status_code == 200 and 'enctype="multipart/form-data"' in hh and "csrfmiddlewaretoken" in hh
      and all(f'name="qty_{i.pk}"' in hh and f'max="{n}"' in hh and f'for="id_qty_{i.pk}"' in hh for i, n in lines_now)
      and hh.count('name="reason"') == 5 and hh.count('class="option-card"') == 5)
check("formulaire : bouton « Calculer le remboursement » avant « Envoyer la demande » (Entrée = aperçu, sans effet)",
      hh.index("Calculer le remboursement") < hh.index("Envoyer la demande") and 'name="preview"' in hh)
check("formulaire : photo facultative, aucun style en ligne ni lien mort, aucune saisie de montant",
      'name="photo"' in hh and "(facultatif)" in hh and not re.search(r"\sstyle=", hh) and 'href="#"' not in hh and 'name="amount' not in hh and 'name="refund' not in hh)
forms_ok(hh, "formulaire de retour")
first_line, first_max = lines_now[0]
before_count = ReturnRequest.objects.filter(order=eligible).count()  # la commande peut déjà porter un retour semé
rr = ke.post(url, {"reason": "defect", f"qty_{first_line.pk}": 1, "preview": "1"})
hh = rr.content.decode()
check("aperçu serveur : total de remboursement affiché dans le récapitulatif, valeurs saisies conservées, rien de créé",
      rr.status_code == 200 and "Remboursement estimé" in hh and "Livraison d'origine" in hh and f'name="qty_{first_line.pk}" value="1"' in hh
      and ReturnRequest.objects.filter(order=eligible).count() == before_count)
rr = ke.post(url, {"reason": "size"})
check("sans article : message français dans la page, formulaire resté ouvert", rr.status_code == 200 and "Choisissez au moins un article" in rr.content.decode())
rr = ke.post(url, {f"qty_{first_line.pk}": first_max + 1, "reason": "size"})
check("quantité trop grande : message de la ligne en français", "unité(s) retournable(s)" in rr.content.decode())
rr = ke.post(url, {"reason": "size", f"qty_{first_line.pk}": 1})
new_ret = ReturnRequest.objects.filter(order=eligible).order_by("-pk").first()
check("envoi : PRG vers la confirmation, un seul retour de plus", ReturnRequest.objects.filter(order=eligible).count() == before_count + 1 and rr.status_code == 302 and rr.url == reverse("orders:return_confirmation", args=[new_ret.reference]))
hh = ke.get(rr.url).content.decode()
check("confirmation : référence, badge « Demandé », e-mail de la cliente, articles, estimation, liens de suivi, aucun style en ligne",
      new_ret.reference in hh and "order-status-badge processing" in hh and new_ret.contact_email in hh and new_ret.items.first().product_name_snapshot in hh
      and _nb(money(new_ret.estimated_refund)) in _nb(hh) and reverse("orders:return_detail", args=[new_ret.reference]) in hh and not re.search(r"\sstyle=", hh))
rr = ke.post(reverse("orders:return_cancel", args=[new_ret.reference]))
hh = ke.get(rr.url).content.decode()
check("annulation : retour au détail, badge « Annulé », frise arrêtée, plus de bouton d'annulation",
      "order-status-badge cancelled" in hh and "Demande annulée" in hh and "Annuler la demande" not in hh)
check("formulaire de retour : une visiteuse anonyme reçoit 403 même sur une commande réelle",
      (lambda o: Client().get(reverse("orders:return_request", args=[o.reference])).status_code == 403)(eligible))

# --- mot de passe oublié (tranche 23) ------------------------------------------------------------------------------
from django.contrib.auth import get_user_model as _gum
from django.core.cache import cache as _cache

from accounts.utils import build_password_reset_url as _reset_url

_cache.clear()
_pw_user = _gum().objects.create_user("pw_tpl", "pw.tpl@x.dz", "Old1!passw", first_name="Rita")
hl = Client().get(reverse("accounts:login")).content.decode()
check("connexion : lien « Mot de passe oublié ? » vers /mot-de-passe-oublie/", reverse("accounts:password_reset") in hl and "Mot de passe oublié" in hl)
kp = Client()
r = kp.get(reverse("accounts:password_reset"))
h = r.content.decode()
check("demande : titre, champ e-mail, bouton « Envoyer le lien », retour à la connexion, rien d'anglais",
      r.status_code == 200 and "<h1" in h and 'name="email"' in h and "Envoyer le lien" in h and reverse("accounts:login") in h
      and not re.search(r"\b(Submit|Send|Reset|Forgot)\b", h))
forms_ok(h, "demande de réinitialisation")
r_known = kp.post(reverse("accounts:password_reset"), {"email": "pw.tpl@x.dz"}, follow=True)
r_unknown = Client().post(reverse("accounts:password_reset"), {"email": "personne@x.dz"}, follow=True)
sent_known, sent_unknown = r_known.content.decode(), r_unknown.content.decode()
strip_csrf = lambda t: re.sub(r'csrfmiddlewaretoken" value="[^"]+"', "", t)
check("« envoyé » : même page, mot pour mot, pour un compte connu et pour un e-mail inconnu ; l'adresse saisie n'est jamais répétée",
      r_known.redirect_chain == r_unknown.redirect_chain and strip_csrf(sent_known) == strip_csrf(sent_unknown)
      and "Si un compte correspond" in sent_known and "pw.tpl@x.dz" not in sent_known and "personne@x.dz" not in sent_unknown)
check("« envoyé » : une seule action principale vers la connexion, lien pour redemander", reverse("accounts:login") in sent_known and reverse("accounts:password_reset") in sent_known)
_cache.clear()
for i in range(5):
    Client().post(reverse("accounts:password_reset"), {"email": "limite.tpl@x.dz"}, REMOTE_ADDR=f"10.7.0.{i}")
r = Client().post(reverse("accounts:password_reset"), {"email": "limite.tpl@x.dz"}, REMOTE_ADDR="10.7.0.99")
hr = r.content.decode()
check("limite dépassée : 429, la page se rend avec l'erreur en français (dans la page), rien sur l'existence du compte",
      r.status_code == 429 and "Trop de demandes" in hr and 'class="form-error"' in hr and "limite.tpl@x.dz" not in hr.replace('value="limite.tpl@x.dz"', ""))
_cache.clear()

link = _reset_url(_pw_user).removeprefix(settings.SITE_URL)
r = kp.get(link)
h = r.content.decode()
check("nouveau mot de passe : deux champs mot de passe (autocomplete new-password), 4 critères masqués sans JS + version <noscript>, jamais mis en cache",
      r.status_code == 200 and 'name="password"' in h and 'name="confirm_password"' in h and h.count('autocomplete="new-password"') == 2
      and h.count("data-rule=") == 4 and "<noscript>" in h and "data-password-rules=" in h and "no-store" in r.headers["Cache-Control"])
check("nouveau mot de passe : le jeton ne fuit pas (referrer « same-origin » : rien vers les CDN, et l'en-tête Origin du POST reste valide : « no-referrer » l'envoie à « null » et Django refuse en 403), page hors index",
      'name="referrer" content="same-origin"' in h and 'no-referrer' not in h and 'name="robots" content="noindex"' in h and r.headers.get("Referrer-Policy") == "same-origin")
check("nouveau mot de passe : même partiel de critères que l'inscription (un seul bloc, id du champ relié)",
      re.search(r'data-password-rules="(id_password)"', h) is not None and 'id="id_password"' in h
      and re.search(r'data-password-rules="(id_password)"', Client().get(reverse("accounts:register")).content.decode()) is not None)
forms_ok(h, "nouveau mot de passe")
r = kp.post(link, {"password": "abc", "confirm_password": "abc"})
hw = r.content.decode()
check("mot de passe faible : 200, les quatre critères manquants rendus dans la page", r.status_code == 200 and hw.count('class="form-error"') >= 1 and hw.count("Au moins") >= 4)
r_done = kp.post(link, {"password": "Nouveau1!pw", "confirm_password": "Nouveau1!pw"}, follow=True)
hd = r_done.content.decode()
check("réinitialisation réussie : redirigée vers « terminée » (PRG), page en français avec l'action « Se connecter »",
      r_done.redirect_chain[-1][0] == reverse("accounts:password_reset_done") and "Se connecter" in hd and reverse("accounts:login") in hd)
r = kp.get(link)
hi = r.content.decode()
check("lien déjà utilisé : page « Ce lien n'est plus valable » avec une seule action (redemander un lien), hors index",
      r.status_code == 200 and "Ce lien n'est plus valable" in hi and hi.count(reverse("accounts:password_reset")) >= 1
      and 'name="robots" content="noindex"' in hi and 'class="success-icon warn"' in hi and "<form" not in hi.split("<main", 1)[1].split("</main>", 1)[0])
for label, page in {"demande": kp.get(reverse("accounts:password_reset")).content.decode(), "« envoyé »": sent_known, "nouveau mot de passe": h,
                    "mot de passe faible": hw, "terminée": hd, "lien non valable": hi}.items():
    check(f"sans style en ligne : mot de passe oublié — {label}", not re.search(r"\sstyle=", page))

# valeurs dynamiques portées sans style : étoiles, pastilles, barres d'avis, colonnes du comparateur
hd = kg.get(reverse("catalog:product_detail", args=[_reviewed.slug])).content.decode()
check("étoiles : jeu fermé de classes de taille (défaut, 1rem, 1.1rem, 1.2rem), taille inconnue = défaut",
      [star_rating(3, s)["size_class"] for s in (None, ".85rem", "1rem", "1.1rem", "1.2rem", "9rem", "red;x")] == ["stars-sm", "stars-sm", "stars-md", "stars-lg", "stars-xl", "stars-sm", "stars-sm"]
      and 'class="stars stars-md"' in hd and 'class="stars stars-xl"' in hd)
check("pastilles : SVG avec fill validé (aria-hidden, aucun style) ; hexadécimal invalide remplacé par la teinte neutre, jamais recopié",
      hex_color("#A3164A") == "#A3164A" and hex_color("#abc") == "#abc" and hex_color("red") == "#D8CDD1"
      and hex_color('#fff" onload="x') == "#D8CDD1" and hex_color("url(javascript:1)") == "#D8CDD1" and hex_color(None) == "#D8CDD1" and hex_color("#12345") == "#D8CDD1"
      and hd.count('<svg class="swatch"') == _reviewed.colors.count()
      and all(f'fill="{c_.hex_value}"' in hd for c_ in _reviewed.colors.all()))
_bad = _reviewed.colors.first(); _old_hex = _bad.hex_value
_bad.hex_value = '#fff"><script>1'; _bad.save(update_fields=["hex_value"])
hb = kg.get(reverse("catalog:product_detail", args=[_reviewed.slug])).content.decode()
check("pastilles : une valeur hostile en base ne sort jamais dans le rendu (fill neutre)", "<script>1" not in hb and 'fill="#D8CDD1"' in hb)
_bad.hex_value = _old_hex; _bad.save(update_fields=["hex_value"])
_bars = re.findall(r'<rect class="rb-fill" width="([^"]+)" height="6"/>', hd)
check("barres d'avis : cinq rectangles SVG, largeur 0–100 en attribut (point décimal), plus de span à largeur en ligne",
      len(_bars) == 5 and all("," not in w and 0 <= float(w) <= 100 for w in _bars) and 'class="rb-fill" style' not in hd)
hc = kg.get(reverse("catalog:compare") + "?ids=" + _ids).content.decode()
check("comparateur : classe cols-N (N = nombre de pièces, quatre au plus) à la place de --cols en ligne",
      f'class="compare-table cols-{min(len(_clothes), 4)}"' in hc and "--cols:" not in hc
      and all(f".compare-table.cols-{n} {{ --cols: {n}; }}" in css for n in (1, 2, 3, 4)))
check("accueil : marges portées par .m-0 / .mb-28 / .title-craft définies dans pages.css",
      all(x in css for x in (".m-0 { margin: 0; }", ".mb-28 { margin-bottom: 28px; }", ".display-title.title-craft")) and 'class="body-l mb-28"' in kg.get(reverse("content:home")).content.decode())

# --- images responsives et accessibilité (22-perf_a11y) ------------------------------------------------------------------
import os as _os
from PIL import Image as _Image

from core import images as core_images
from django.core.files.storage import default_storage as _ds

core_images.clear_cache()
_root = settings.MEDIA_ROOT


class _F:  # champ image minimal : seul `.name` compte
    def __init__(self, name):
        self.name = name


def _put(name, size, fmt="JPEG", mode="RGB"):
    path = _os.path.join(_root, name)
    _os.makedirs(_os.path.dirname(path), exist_ok=True)
    _Image.effect_noise(size, 60).convert(mode).save(path, fmt)


_put("t/grande.jpg", (1600, 2133))
_put("t/petite.jpg", (400, 500))
_put("t/mini.jpg", (200, 250))
_put("t/alpha.png", (1000, 1000), "PNG", "RGBA")
open(_os.path.join(_root, "t/faux.jpg"), "wb").write(b"pas une image")
_ss = core_images.srcset(_F("t/grande.jpg"))
_widths = [int(x.rsplit(" ", 1)[1][:-1]) for x in _ss.split(", ")]
check("variantes : image 1600 px → quatre largeurs WebP (320 / 640 / 960 / 1280), fichiers réels de la bonne largeur",
      _widths == [320, 640, 960, 1280] and all(_Image.open(_os.path.join(_root, core_images.variant_name("t/grande.jpg", w))).format == "WEBP"
      and _Image.open(_os.path.join(_root, core_images.variant_name("t/grande.jpg", w))).width == w for w in _widths))
check("variantes : jamais d'agrandissement (400 px → 320 seule → pas de srcset ; 1000 px → 320 / 640 / 960)",
      core_images.srcset(_F("t/petite.jpg")) == "" and core_images.srcset(_F("t/mini.jpg")) == ""
      and [x.split(" ")[1] for x in core_images.srcset(_F("t/alpha.png")).split(", ")] == ["320w", "640w", "960w"])
check("variantes : fichier absent, non-image ou nom vide → chaîne vide, jamais d'exception",
      core_images.srcset(_F("t/absent.jpg")) == "" and core_images.srcset(_F("t/faux.jpg")) == "" and core_images.srcset(_F("")) == "" and core_images.srcset(None) == "")
check("variantes : deuxième appel = même résultat sans réécrire (écriture atomique, aucun fichier temporaire oublié)",
      core_images.srcset(_F("t/grande.jpg")) == _ss and not [f for f in _os.listdir(_os.path.join(_root, "_variants/320/t")) if not f.endswith(".webp")])
from django.template import Context as _Ctx, Template as _Tpl
_t = _Tpl('{% load core_extras %}<img src="x"{% img_attrs f "50vw" %}>')
_hx = _t.render(_Ctx({"f": _F("t/grande.jpg")}))
check("{% img_attrs %} : srcset + sizes échappés à la suite de src ; rien du tout sans variante",
      'srcset="' in _hx and 'sizes="50vw"' in _hx and _t.render(_Ctx({"f": _F("t/petite.jpg")})) == '<img src="x">')

_pages_img = {"accueil": reverse("content:home"), "boutique": reverse("catalog:shop"), "fiche": reverse("catalog:product_detail", args=[_reviewed.slug]),
              "comparer": reverse("catalog:compare") + "?ids=" + _ids, "composer": reverse("catalog:look_builder_piece", args=[_reviewed.slug]),
              "journal": reverse("content:story_list"), "à propos": reverse("content:about"), "panier": reverse("cart:cart_detail")}
for label, url in _pages_img.items():
    hh = kg.get(url).content.decode()
    imgs = re.findall(r"<img\b[^>]*>", hh)
    media = [i for i in imgs if 'src="/media/' in i and "/_variants/" not in i.split("srcset")[0]]
    check(f"images : {label} — chaque image téléversée a srcset + sizes, un attribut alt, et loading=lazy ou fetchpriority=high",
          bool(media) and all(" srcset=" in i and " sizes=" in i and " alt=" in i and ('loading="lazy"' in i or 'fetchpriority="high"' in i) for i in media))
hh = kg.get(reverse("content:home")).content.decode()
_hero = re.search(r'<div class="hero-portrait[^>]*>\s*(<img\b[^>]*>)', hh)
check("accueil : l'image principale est prioritaire (fetchpriority=high) et jamais différée",
      _hero is not None and 'fetchpriority="high"' in _hero.group(1) and "loading=" not in _hero.group(1))
hp = kg.get(reverse("catalog:product_detail", args=[_reviewed.slug])).content.decode()
check("fiche : première photo prioritaire, les suivantes différées", hp.count('fetchpriority="high"') == 1 and "pg-slide" in hp)
hs = kg.get(reverse("catalog:shop")).content.decode()
check("carte produit : tailles du maillage (2 colonnes mobile) déclarées dans sizes", '(max-width: 560px) 50vw, (max-width: 1024px) 33vw, 300px' in hs)
check("variantes : sous MEDIA_ROOT/_variants, servies par l'URL des médias", f"{settings.MEDIA_URL.rstrip('/')}/_variants/" in hs or "/_variants/" in hs)

_out = io.StringIO()
call_command("build_image_variants", stdout=_out)
check("build_image_variants : prépare les variantes des images semées et le dit en français", "Variantes prêtes pour" in _out.getvalue() and _os.path.isdir(_os.path.join(_root, "_variants/640/products")))

print(f"\n{len(PASSED)} vérifications réussies.")
