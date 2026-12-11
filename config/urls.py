"""Racine des URL de NAYRA. Chaque app possède son espace de noms et ses chemins français (spéc. 2.3).

Toutes les apps sont montées à la racine : leurs motifs portent déjà leur premier segment
(`boutique/`, `panier/`, `commande/`, `compte/`…), il n'y a donc aucun recouvrement.
`/admin/statistiques/` est branché AVANT `admin.site.urls` (sinon l'admin l'avalerait comme un modèle inconnu).
Les médias sont servis par WhiteNoise (voir settings) ; en DEBUG on ajoute en plus le service Django."""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from core.admin_views import statistics_view

urlpatterns = [
    path("admin/statistiques/", admin.site.admin_view(statistics_view), name="statistiques"),
    path("admin/", admin.site.urls),
    path("", include("content.urls")),
    path("", include("catalog.urls")),
    path("", include("cart.urls")),
    path("", include("orders.urls")),
    path("", include("accounts.urls")),
    path("", include("bookings.urls")),
    path("", include("stores.urls")),
    path("", include("programs.urls")),
    path("", include("support.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

handler403 = "content.views.permission_denied_view"
handler404 = "content.views.page_not_found_view"
