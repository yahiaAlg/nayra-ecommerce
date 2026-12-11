"""orders.urls — commande en quatre étapes, confirmation, suivi, facture, paiement, retrouver ma commande
(spéc. 2.3, 6.9-6.11) et retours (extension 2c : `commandes/<réf>/retour/`, `retours/`). Monté à la racine : l'app possède `/commande/` et `/commandes/`.

Les routes littérales (`suivi/`) précèdent `<reference>/` : « suivi » ne peut jamais être pris pour une
référence (P3). Le webhook Chargily (POST signé, machine à machine) est une route littérale propre : `paiements/chargily/webhook/`."""
from django.urls import path

from . import views

app_name = "orders"

urlpatterns = [
    path("commande/coordonnees/", views.checkout_information_view, name="checkout_information"),
    path("commande/livraison/", views.checkout_delivery_view, name="checkout_delivery"),
    path("commande/paiement/", views.checkout_payment_view, name="checkout_payment"),
    path("commande/verification/", views.checkout_review_view, name="checkout_review"),
    path("paiements/chargily/webhook/", views.chargily_webhook_view, name="chargily_webhook"),
    path("commandes/", views.order_list_view, name="order_list"),
    path("commandes/suivi/", views.guest_order_lookup_view, name="guest_order_lookup"),
    path("commandes/<str:reference>/confirmation/", views.order_success_view, name="order_success"),
    path("commandes/<str:reference>/suivi/", views.order_track_view, name="order_track"),
    path("commandes/<str:reference>/facture/", views.order_invoice_view, name="order_invoice"),
    path("commandes/<str:reference>/paiement/", views.order_payment_view, name="order_payment"),
    path("commandes/<str:reference>/retour/", views.return_request_view, name="return_request"),
    path("commandes/<str:reference>/", views.order_detail_view, name="order_detail"),
    path("retours/", views.return_list_view, name="return_list"),
    path("retours/<str:reference>/confirmation/", views.return_confirmation_view, name="return_confirmation"),
    path("retours/<str:reference>/annuler/", views.return_cancel_view, name="return_cancel"),
    path("retours/<str:reference>/", views.return_detail_view, name="return_detail"),
]
