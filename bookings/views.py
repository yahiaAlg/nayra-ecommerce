"""
bookings.views — essayage (spéc. 6.12), retouches (6.13) et file du magasin (6.21).

Aucune règle ici : validation et conflit de créneau dans `bookings.forms`, accès et transitions dans `bookings.utils`,
e-mails dans les signaux (un seul par événement, P13 : la vue n'en envoie aucun).

Écarts corrigés par rapport au bike :
  * la confirmation n'est lisible que par la propriétaire, la session qui l'a créée ou le personnel concerné (P7) ;
    tout autre visiteur — invité compris — reçoit 403, jamais une redirection vers la connexion ;
  * toute erreur de formulaire devient un toast (P4) ;
  * une retouche « depuis ma garde-robe » : l'entrée est celle de la cliente connectée, jamais celle qu'on forge ;
    une invitée qui l'envoie reçoit la phrase du formulaire ;
  * les actions de la file dépendent de l'état (un terminé ne se ré-ouvre pas) et un créneau déjà confirmé ailleurs est
    une erreur annoncée, pas un 500 ;
  * la file de l'administrateur couvre tous les magasins (matrice des droits), celle du personnel son seul magasin.

Pré-sélection par la chaîne de requête : `?piece=<slug>` (essayage et retouches) et `?garde-robe=<id>` (retouches).
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from catalog.models import Product, ProductType
from core.forms import GENERIC_FORM_ERROR, flatten_errors

from .forms import AlterationBookingForm, FittingBookingForm, owned_wardrobe_entries
from .models import AlterationBooking, AlterationTier, AlterationTierName, BookingStatus, FittingBooking
from .utils import (
    ACTIVE_BOOKING_STATUSES,
    ALTERATION,
    FITTING,
    QUEUE_ALL_STORES,
    available_booking_actions,
    booking_queue_scope,
    booking_status_badge_class,
    can_access_booking,
    can_transition,
    grant_booking_access,
)

# Icône de chaque formule (clé = valeur de l'énumération, jamais dérivée d'un libellé).
ALTERATION_TIER_ICONS = {
    AlterationTierName.HEM: "bx-ruler",
    AlterationTierName.FIT: "bx-cut",
    AlterationTierName.FULL: "bx-diamond",
}
DEFAULT_TIER_ICON = "bx-cut"

BOOKING_MODELS = {FITTING: FittingBooking, ALTERATION: AlterationBooking}
FITTING_SENT = "Votre demande d'essayage est envoyée. Le magasin vous confirmera le rendez-vous."
ALTERATION_SENT = "Votre demande de retouche est envoyée. Le magasin vous confirmera le rendez-vous."
STATUS_CHANGED = "Réservation : {label}."
INVALID_TRANSITION = "Cette action n'est pas possible pour cette réservation."
SLOT_ALREADY_CONFIRMED = "Un autre rendez-vous est déjà confirmé sur ce créneau : cette réservation ne peut pas être confirmée."


def _toast_errors(request, form):
    for message in flatten_errors(form) or [GENERIC_FORM_ERROR]:
        messages.error(request, message)


def _preselected_product(request):
    """La pièce de `?piece=<slug>` si c'est un vêtement actif ; sinon rien (aucune erreur sur une valeur bricolée)."""
    slug = request.GET.get("piece")
    if not slug:
        return None
    return Product.objects.filter(slug=slug, product_type=ProductType.CLOTHING, is_active=True).first()


def _tiers_for_display():
    """Cartes de formule : le prix affiché est celui de la ligne qui sera réservée (P15), l'icône vient du dictionnaire."""
    tiers = list(AlterationTier.objects.filter(is_active=True))
    for tier in tiers:
        tier.icon = ALTERATION_TIER_ICONS.get(tier.name, DEFAULT_TIER_ICON)
    return tiers


def _decorate(booking):
    booking.badge_class = booking_status_badge_class(booking.status)
    return booking


# -- Essayage ----------------------------------------------------------------------------------------------------------

def fitting_view(request):
    """6.12 : formulaire, puis redirection vers la confirmation propre à cette réservation (PRG)."""
    if request.method == "POST":
        form = FittingBookingForm(request.POST, user=request.user)
        if form.is_valid():
            booking = form.save(commit=False)
            if request.user.is_authenticated:
                booking.user = request.user
            booking.save()
            grant_booking_access(request, booking)
            messages.success(request, FITTING_SENT)
            return redirect("bookings:fitting_confirmation", pk=booking.pk)
        _toast_errors(request, form)
    else:
        product = _preselected_product(request)
        form = FittingBookingForm(user=request.user, initial={"product": product} if product else None)

    return render(request, "bookings/fitting.html", {
        "form": form,
        # Prix de chaque pièce proposée, pour l'afficher à côté du choix (6.12.1) : lu sur le même queryset que le champ.
        "piece_prices": {str(product.pk): product.price for product in form.fields["product"].queryset},
    })


def fitting_confirmation_view(request, pk):
    booking = get_object_or_404(FittingBooking.objects.select_related("product", "store"), pk=pk)
    _require_booking_access(request, booking)
    return render(request, "bookings/fitting_confirmation.html", {
        "booking": _decorate(booking),
        "booking_type": FITTING,
    })


# -- Retouches ---------------------------------------------------------------------------------------------------------

def alteration_view(request):
    """6.13 : cartes de formule, pièce (catalogue ou garde-robe), magasin, créneau, coordonnées."""
    if request.method == "POST":
        form = AlterationBookingForm(request.POST, user=request.user)
        if form.is_valid():
            booking = form.save(commit=False)
            if request.user.is_authenticated:
                booking.user = request.user
            booking.save()
            grant_booking_access(request, booking)
            messages.success(request, ALTERATION_SENT)
            return redirect("bookings:alteration_confirmation", pk=booking.pk)
        _toast_errors(request, form)
    else:
        initial = {}
        entry_id = request.GET.get("garde-robe")
        if entry_id and entry_id.isdigit():
            entry = owned_wardrobe_entries(request.user).filter(pk=entry_id).first()  # une invitée n'en a aucune
            if entry is not None:
                initial["wardrobe_entry"] = entry
        if "wardrobe_entry" not in initial:
            product = _preselected_product(request)
            if product is not None:
                initial["product"] = product
        form = AlterationBookingForm(user=request.user, initial=initial or None)

    return render(request, "bookings/alteration.html", {
        "form": form,
        "tiers": _tiers_for_display(),
        "wardrobe_entries": owned_wardrobe_entries(request.user),
    })


def alteration_confirmation_view(request, pk):
    booking = get_object_or_404(
        AlterationBooking.objects.select_related("product", "store", "alteration_tier", "wardrobe_entry"), pk=pk,
    )
    _require_booking_access(request, booking)
    return render(request, "bookings/alteration_confirmation.html", {
        "booking": _decorate(booking),
        "booking_type": ALTERATION,
        "tier_price": booking.alteration_tier.price,
    })


def _require_booking_access(request, booking):
    """P7 : propriétaire, session créatrice ou personnel de ce magasin ; sinon 403 (même pour une visiteuse anonyme)."""
    if can_access_booking(request, booking) or _is_store_staff_of(request.user, booking):
        return
    raise PermissionDenied


def _is_store_staff_of(user, booking):
    """Le personnel de CE magasin (ou l'administrateur) ; le groupe Commercial n'a pas la file, donc pas la page."""
    scope = booking_queue_scope(user)
    return scope is not None and (scope == QUEUE_ALL_STORES or scope.pk == booking.store_id)


# -- File du magasin ---------------------------------------------------------------------------------------------------

def _queue_scope_or_403(user):
    scope = booking_queue_scope(user)
    if scope is None:
        raise PermissionDenied
    return scope


@login_required
def store_queue_view(request):
    """6.21 : essayages et retouches à traiter, du plus récent au plus ancien, chacun avec ses actions disponibles."""
    scope = _queue_scope_or_403(request.user)
    store = None if scope == QUEUE_ALL_STORES else scope

    def active(model_cls, *related):
        queryset = model_cls.objects.filter(status__in=ACTIVE_BOOKING_STATUSES).select_related("product", "store", *related)
        if store is not None:
            queryset = queryset.filter(store=store)
        bookings = list(queryset.order_by("-created_at", "-pk"))
        for booking in bookings:
            _decorate(booking)
            booking.actions = available_booking_actions(booking)
        return bookings

    return render(request, "bookings/store_queue.html", {
        "store": store,
        "all_stores": store is None,
        "fittings": active(FittingBooking),
        "alterations": active(AlterationBooking, "alteration_tier"),
    })


@login_required
@require_POST
def booking_update_status_view(request, booking_type, pk):
    """
    Une action = un petit formulaire (« Confirmer », « Terminer », « Annuler »). La réservation d'un autre magasin est
    un 404 et reste intacte ; un type inconnu aussi. L'e-mail de statut part du signal, une seule fois (P13).
    """
    scope = _queue_scope_or_403(request.user)
    model_cls = BOOKING_MODELS.get(booking_type)
    if model_cls is None:
        raise Http404
    queryset = model_cls.objects.all() if scope == QUEUE_ALL_STORES else model_cls.objects.filter(store=scope)
    booking = get_object_or_404(queryset, pk=pk)

    new_status = request.POST.get("status")
    if new_status in BookingStatus.values and can_transition(booking, new_status):
        booking.status = new_status
        try:
            with transaction.atomic():
                booking.save(update_fields=["status", "updated_at"])
        except IntegrityError:  # contrainte « une seule réservation confirmée par magasin, date et créneau »
            messages.error(request, SLOT_ALREADY_CONFIRMED)
        else:
            messages.success(request, STATUS_CHANGED.format(label=booking.get_status_display()))
    else:
        messages.error(request, INVALID_TRANSITION)
    return redirect("bookings:store_queue")

