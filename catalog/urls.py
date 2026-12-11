"""catalog.urls — boutique, accessoires, fiche produit, avis, Composer ma tenue, comparer, favoris, recherche
(spéc. 2.3, 6.1-6.7, 6.19). Monté à la racine.

Règle P3 : une route littérale précède toujours la route dynamique qui pourrait l'avaler
(`composer-ma-tenue/total/` avant `composer-ma-tenue/<slug>/`, `recherche/suggestions/` ici aussi).
Les bascules favoris / comparer sont de vrais POST (PRG), pas de l'AJAX."""
from django.urls import path

from . import views

app_name = "catalog"

urlpatterns = [
    path("boutique/", views.shop_view, name="shop"),
    path("accessoires/", views.accessories_view, name="accessories"),
    path("recherche/", views.search_view, name="search"),
    path("recherche/suggestions/", views.search_suggest_json, name="search_suggest"),  # AJAX n° 3
    # Composer ma tenue : littéral AVANT le slug (P3)
    path("composer-ma-tenue/", views.look_builder_view, name="look_builder"),
    path("composer-ma-tenue/total/", views.look_total_json, name="look_total"),  # AJAX n° 2
    path("composer-ma-tenue/<slug:slug>/", views.look_builder_view, name="look_builder_piece"),
    path("comparer/", views.compare_view, name="compare"),
    path("comparer/basculer/", views.compare_toggle_view, name="compare_toggle"),
    path("comparer/vider/", views.compare_clear_view, name="compare_clear"),
    path("favoris/", views.favorites_view, name="favorites"),
    path("favoris/basculer/", views.favorites_toggle_view, name="favorites_toggle"),
    path("favoris/deplacer/", views.favorites_move_to_cart_view, name="favorites_move_to_cart"),
    path("favoris/tout-deplacer/", views.favorites_move_all_to_cart_view, name="favorites_move_all_to_cart"),
    path("produits/<slug:slug>/avis/", views.review_submit_view, name="review_submit"),
    path("produits/<slug:slug>/avis/supprimer/", views.review_delete_view, name="review_delete"),
    path("produits/<slug:slug>/", views.product_detail_view, name="product_detail"),
]
