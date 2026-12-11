"""content.urls — accueil, à propos, journal, centre d'aide, pages légales (spéc. 2.3, 6.20, 9).
Monté à la racine : l'accueil possède « ». `page_not_found_view` et `permission_denied_view` sont les `handler404` et `handler403` de config/urls.py."""
from django.urls import path

from . import views

app_name = "content"

urlpatterns = [
    path("", views.home_view, name="home"),
    path("a-propos/", views.about_view, name="about"),
    path("journal/", views.story_list_view, name="story_list"),
    path("journal/<slug:slug>/", views.story_detail_view, name="story_detail"),
    path("aide/", views.support_view, name="support"),
    path("aide/recherche/", views.faq_search_json, name="faq_search"),  # AJAX n° 4
    path("conditions-generales/", views.terms_view, name="terms"),
    path("confidentialite/", views.privacy_view, name="privacy"),
]
