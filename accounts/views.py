"""
accounts.views — connexion, inscription (spéc. 6.18) et compte à onglets (6.17).

Aucune règle ici : validation dans `accounts.forms`, identifiants dans `accounts.utils`. Les vues posent les crochets
que les signaux n'appellent volontairement pas (notifications) et capturent la clé de session d'avant la connexion
(P2 : `login()` fait tourner la clé, la fusion invité → compte la perdrait sinon).

Écarts corrigés par rapport au bike :
  * `next` n'est suivi que s'il reste sur le site (redirection ouverte) ;
  * toute erreur de formulaire devient un toast, y compris sur les actions du compte (P4) ;
  * « Rester connecté » : sans la case, la session expire à la fermeture du navigateur ; avec, elle suit la durée
    configurée ;
  * un POST de profil/préférences invalide ne laisse jamais l'instance modifiée en mémoire à l'affichage : on
    redirige, la page suivante relit la base.
"""
from django.contrib import messages
from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from catalog.models import Product
from core.forms import GENERIC_FORM_ERROR, flatten_errors
from core.http import client_ip, safe_next_url
from core.notifications import notify_customer_registered, notify_customer_updated

from .forms import (
    AddressForm, LoginForm, PasswordResetRequestForm, PreferencesForm, ProfileForm, RegisterForm, SetNewPasswordForm,
)
from .models import Address
from .notifications import notify_password_changed, notify_password_reset_requested
from .utils import get_user_for_password_reset, password_reset_throttled

PASSWORD_RESET_THROTTLE_ERROR = "Trop de demandes pour le moment. Veuillez réessayer dans une heure."  # ne révèle rien sur le compte
ACCOUNT_TABS = ("overview", "wardrobe", "orders", "returns", "favorites", "addresses", "preferences")
TAB_LABELS = {"overview": "Aperçu", "wardrobe": "Ma garde-robe", "orders": "Commandes", "returns": "Retours", "favorites": "Favoris", "addresses": "Adresses", "preferences": "Préférences"}
OVERVIEW_ORDER_COUNT = 3  # spéc. 6.17 : « Aperçu » montre les trois dernières commandes


def _login(request, user):
    """Toujours passer par ici (P2) : la clé d'avant la rotation sert aux fusions panier / favoris / comparaison."""
    request._pre_login_session_key = request.session.session_key
    auth_login(request, user)


def _form_changes(form):
    """[(libellé, ancienne, nouvelle)] des champs réellement modifiés — à lire AVANT save()."""
    changes = []
    for name in form.changed_data:
        label = form.fields[name].label or name.replace("_", " ").capitalize()
        changes.append((label, form[name].initial, form.cleaned_data.get(name)))
    return changes


def _address_summary(address):
    return f"{address.street}, {address.city} {address.postal_code} (wilaya {address.wilaya})"


def _fail(request, form):
    """Erreur sur une action du compte : un toast par message (P4), puis retour à la page."""
    for message in flatten_errors(form) or [GENERIC_FORM_ERROR]:
        messages.error(request, message)
    return redirect("accounts:account")


# -- Connexion / inscription --------------------------------------------------

def register_view(request):
    if request.user.is_authenticated:
        return redirect("accounts:account")

    if request.method == "POST":
        form = RegisterForm(request.POST)
        if form.is_valid():
            user = form.save()
            _login(request, user)
            notify_customer_registered(user)
            messages.success(request, f"Bienvenue chez NAYRA, {user.first_name}.")
            return redirect(safe_next_url(request, "accounts:account"))
        for message in flatten_errors(form):
            messages.error(request, message)
    else:
        form = RegisterForm()
    return render(request, "accounts/register.html", {"form": form})


def login_view(request):
    if request.user.is_authenticated:
        return redirect(safe_next_url(request, "accounts:account"))

    if request.method == "POST":
        form = LoginForm(request.POST, request=request)
        if form.is_valid():
            _login(request, form.get_user())
            if not form.cleaned_data.get("remember_me"):
                request.session.set_expiry(0)
            return redirect(safe_next_url(request, "accounts:account"))
        for message in flatten_errors(form):
            messages.error(request, message)
    else:
        form = LoginForm(request=request)
    return render(request, "accounts/login.html", {"form": form, "next": request.GET.get("next", "")})


# -- Mot de passe oublié (extension, tranche 23) ------------------------------

@never_cache
def password_reset_request_view(request):
    """
    L'e-mail, rien d'autre. Que le compte existe ou non, la réponse est la même redirection : l'e-mail éventuel part après
    la décision (notifications). La limite (par e-mail et par IP) compte chaque demande, connue ou non.
    """
    if request.method == "POST":
        form = PasswordResetRequestForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data["email"]
            if password_reset_throttled(email, client_ip(request)):
                form.add_error(None, PASSWORD_RESET_THROTTLE_ERROR)
                messages.error(request, PASSWORD_RESET_THROTTLE_ERROR)
                return render(request, "accounts/password_reset_request.html", {"form": form}, status=429)
            notify_password_reset_requested(email)
            return redirect("accounts:password_reset_sent")
        for message in flatten_errors(form):
            messages.error(request, message)
    else:
        form = PasswordResetRequestForm()
    return render(request, "accounts/password_reset_request.html", {"form": form})


def password_reset_sent_view(request):
    return render(request, "accounts/password_reset_sent.html")


@never_cache
def password_reset_confirm_view(request, uidb64, token):
    """
    Lien périmé, déjà utilisé ou mal formé : une page unique avec une seule action (redemander un lien). Sinon, nouveau mot de
    passe selon BR-ACC-03. Le jeton ne sert qu'une fois (le hachage du mot de passe change) ; changer le mot de passe invalide
    aussi les autres sessions (Django compare le hachage de la session). Pas de connexion automatique.
    """
    user = get_user_for_password_reset(uidb64, token)
    if user is None:
        return render(request, "accounts/password_reset_invalid.html")

    if request.method == "POST":
        form = SetNewPasswordForm(request.POST)
        if form.is_valid():
            user.set_password(form.cleaned_data["password"])
            user.save(update_fields=["password"])
            notify_password_changed(user)
            messages.success(request, "Votre mot de passe a été modifié.")
            return redirect("accounts:password_reset_done")
        for message in flatten_errors(form):
            messages.error(request, message)
    else:
        form = SetNewPasswordForm()
    return render(request, "accounts/password_reset_confirm.html", {"form": form})


def password_reset_done_view(request):
    return render(request, "accounts/password_reset_done.html")


@require_POST
def logout_view(request):
    auth_logout(request)
    messages.success(request, "Vous êtes déconnectée.")
    return redirect("content:home")


# -- Compte à onglets ---------------------------------------------------------

@login_required
def account_view(request):
    """Sept onglets sur une page (6.17, + « Retours » [v2.1]). Tout est rassemblé ici : la page ne se recharge pas entre onglets."""
    user = request.user
    profile = user.profile
    tab = request.GET.get("onglet")
    orders = user.orders.prefetch_related("items")
    addresses = list(user.addresses.all())
    for address in addresses:  # un formulaire de modification par adresse ; auto_id distinct (pas d'identifiants en double)
        address.edit_form = AddressForm(instance=address, auto_id=f"edit{address.pk}_%s")
    return render(request, "accounts/account.html", {
        "tabs": [(key, TAB_LABELS[key]) for key in ACCOUNT_TABS],
        "active_tab": tab if tab in ACCOUNT_TABS else "overview",
        "profile": profile,
        "profile_form": ProfileForm(instance=profile),
        "preferences_form": PreferencesForm(instance=profile),
        "address_form": AddressForm(),
        "addresses": addresses,
        "wardrobe_entries": user.wardrobe_entries.select_related("product"),
        "recent_orders": orders[:OVERVIEW_ORDER_COUNT],
        "orders": orders,
        "return_requests": user.return_requests.select_related("order").prefetch_related("items"),
        "order_count": orders.count(),
        "favorite_products": Product.objects.filter(is_active=True, favorited_by__favorites__user=user),
        "fitting_bookings": user.fitting_bookings.select_related("product", "store")[:5],
        "alteration_bookings": user.alteration_bookings.select_related("product", "store", "alteration_tier")[:5],
    })


@login_required
@require_POST
def profile_update_view(request):
    profile = request.user.profile
    form = ProfileForm(request.POST, instance=profile)
    if not form.is_valid():
        return _fail(request, form)
    changes = _form_changes(form)  # avant save() : les anciennes valeurs sont encore lisibles
    form.save()
    notify_customer_updated(request.user, "Profil", changes)
    messages.success(request, "Votre profil a été mis à jour.")
    return redirect("accounts:account")


@login_required
@require_POST
def preferences_update_view(request):
    form = PreferencesForm(request.POST, instance=request.user.profile)
    if not form.is_valid():
        return _fail(request, form)
    changes = _form_changes(form)
    form.save()
    notify_customer_updated(request.user, "Préférences", changes)
    messages.success(request, "Vos préférences ont été enregistrées.")
    return redirect("accounts:account")


@login_required
@require_POST
def address_create_view(request):
    form = AddressForm(request.POST)
    if not form.is_valid():
        return _fail(request, form)
    address = form.save(commit=False)
    address.user = request.user
    address.save()
    notify_customer_updated(request.user, "Adresses", [("Adresse ajoutée", "—", _address_summary(address))])
    messages.success(request, "Adresse ajoutée.")
    return redirect("accounts:account")


@login_required
@require_POST
def address_update_view(request, pk):
    address = get_object_or_404(Address, pk=pk, user=request.user)
    before = _address_summary(address)  # is_valid() modifie l'instance : photographier d'abord
    form = AddressForm(request.POST, instance=address)
    if not form.is_valid():
        return _fail(request, form)
    form.save()
    notify_customer_updated(request.user, "Adresses", [("Adresse", before, _address_summary(address))])
    messages.success(request, "Adresse mise à jour.")
    return redirect("accounts:account")


@login_required
@require_POST
def address_delete_view(request, pk):
    address = get_object_or_404(Address, pk=pk, user=request.user)
    removed = _address_summary(address)
    address.delete()
    notify_customer_updated(request.user, "Adresses", [("Adresse supprimée", removed, "—")])
    messages.success(request, "Adresse supprimée.")
    return redirect("accounts:account")
