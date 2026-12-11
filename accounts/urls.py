"""accounts.urls — connexion, inscription, compte à onglets (spéc. 2.3, 6.17, 6.18). Monté à la racine.
Mot de passe oublié : quatre routes (la route littérale « terminee » avant la route à paramètres, P3).
Les actions du compte (profil, préférences, adresses) sont des POST qui redirigent vers `/compte/` (PRG)."""
from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("inscription/", views.register_view, name="register"),
    path("connexion/", views.login_view, name="login"),
    path("mot-de-passe-oublie/", views.password_reset_request_view, name="password_reset"),
    path("mot-de-passe-oublie/envoye/", views.password_reset_sent_view, name="password_reset_sent"),
    path("reinitialisation/terminee/", views.password_reset_done_view, name="password_reset_done"),
    path("reinitialisation/<str:uidb64>/<str:token>/", views.password_reset_confirm_view, name="password_reset_confirm"),
    path("deconnexion/", views.logout_view, name="logout"),
    path("compte/", views.account_view, name="account"),
    path("compte/profil/", views.profile_update_view, name="profile_update"),
    path("compte/preferences/", views.preferences_update_view, name="preferences_update"),
    path("compte/adresses/ajouter/", views.address_create_view, name="address_create"),
    path("compte/adresses/<int:pk>/modifier/", views.address_update_view, name="address_update"),
    path("compte/adresses/<int:pk>/supprimer/", views.address_delete_view, name="address_delete"),
]
