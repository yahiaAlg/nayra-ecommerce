"""cart.urls — panier et code promo (spéc. 6.8, 7.4). Monté à la racine (`/panier/`).
Chaque route qui modifie répond par une redirection (PRG) ou, pour l'AJAX n° 1, par du JSON.
Il n'existe volontairement aucune route pour retirer un code promo (6.8, point 4)."""
from django.urls import path

from . import views

app_name = "cart"

urlpatterns = [
    path("panier/", views.cart_detail_view, name="cart_detail"),
    path("panier/ajouter/", views.add_to_cart_view, name="add_to_cart"),
    path("panier/totaux/", views.cart_totals_json, name="totals"),  # AJAX n° 1
    path("panier/promo/", views.apply_promo_view, name="apply_promo"),
    path("panier/vider/", views.clear_cart_view, name="clear_cart"),
    path("panier/articles/<int:item_id>/modifier/", views.update_cart_item_view, name="update_item"),
    path("panier/articles/<int:item_id>/supprimer/", views.remove_cart_item_view, name="remove_item"),
]
