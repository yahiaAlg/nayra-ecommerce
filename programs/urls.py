"""programs.urls — paiement échelonné et protection NAYRA (spéc. 6.15, 6.16)."""
from django.urls import path

from . import views

app_name = "programs"

urlpatterns = [
    path("paiement-echelonne/", views.installment_view, name="installment"),
    path("paiement-echelonne/calcul/", views.installment_calculate_json, name="installment_calculate"),
    path("protection/", views.protection_view, name="protection"),
]
