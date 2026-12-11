"""bookings.urls — essayage, retouches, file du personnel de magasin (spéc. 2.3, 6.12, 6.13, 6.21).
Monté à la racine (`/reservations/…`)."""
from django.urls import path

from . import views

app_name = "bookings"

urlpatterns = [
    path("reservations/essayage/", views.fitting_view, name="fitting"),
    path("reservations/essayage/<int:pk>/confirmation/", views.fitting_confirmation_view, name="fitting_confirmation"),
    path("reservations/retouches/", views.alteration_view, name="alteration"),
    path("reservations/retouches/<int:pk>/confirmation/", views.alteration_confirmation_view, name="alteration_confirmation"),
    path("reservations/file-magasin/", views.store_queue_view, name="store_queue"),
    path("reservations/file-magasin/<str:booking_type>/<int:pk>/statut/", views.booking_update_status_view, name="booking_update_status"),
]
