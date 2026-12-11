"""stores.urls — annuaire des magasins (spéc. 6.14)."""
from django.urls import path

from . import views

app_name = "stores"

urlpatterns = [
    path("magasins/", views.store_list_view, name="store_list"),
]
