"""support.urls — page de contact (spéc. 6.20). Le formulaire du centre d'aide est servi par `content:support`."""
from django.urls import path

from . import views

app_name = "support"

urlpatterns = [
    path("contact/", views.contact_view, name="contact"),
]
