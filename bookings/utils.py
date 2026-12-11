"""
bookings.utils

Intervalle d'entretien conseillé après retouche (BR-BK-05), contrôle de
conflit de créneau (BR-BK-01/02), date minimale de réservation et accès aux
confirmations (piège P7 : une page de confirmation ne se lit pas en
incrémentant l'identifiant).
"""

import calendar
from datetime import date, timedelta

from django.conf import settings
from django.utils import timezone

from accounts.models import UserRole

from .models import AlterationBooking, AlterationTierName, BookingStatus, FittingBooking

# Clé de session : réservations que cette session a le droit de consulter.
BOOKING_ACCESS_SESSION_KEY = "booking_access"
FITTING = "fitting"
ALTERATION = "alteration"

# BR-BK-05 : intervalle d'entretien conseillé après une retouche terminée, par
# formule (spéc. 6.13 : 12 mois pour l'ourlet et l'ajustement, 24 pour la
# retouche complète). Valeurs par défaut configurables ici, pas un champ du
# modèle AlterationTier.
CARE_INTERVAL_MONTHS = {
    AlterationTierName.HEM: 12,
    AlterationTierName.FIT: 12,
    AlterationTierName.FULL: 24,
}
DEFAULT_CARE_INTERVAL_MONTHS = 12


def add_months(source_date, months):
    """Addition de mois correcte au calendrier (changement d'année, mois courts)."""
    month_index = source_date.month - 1 + months
    year = source_date.year + month_index // 12
    month = month_index % 12 + 1
    day = min(source_date.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def calculate_next_care_due(base_date, tier_name):
    """BR-BK-05 : prochaine date d'entretien conseillé = `base_date` + intervalle de la formule."""
    return add_months(base_date, CARE_INTERVAL_MONTHS.get(tier_name, DEFAULT_CARE_INTERVAL_MONTHS))


def earliest_booking_date():
    """Spéc. 15.2 : une réservation se prend au plus tôt demain."""
    return timezone.localdate() + timedelta(days=1)


def check_slot_conflict(model_cls, store, date_, time_slot, exclude_pk=None):
    """
    BR-BK-01/02 : le magasin a-t-il déjà une réservation DEMANDÉE ou CONFIRMÉE à
    (date_, time_slot) ? Une contrainte en base interdit déjà deux CONFIRMÉES sur
    le même créneau ; ceci couvre l'état DEMANDÉ, que les docstrings des modèles
    laissent aux formulaires — un créneau pris devient une erreur de
    formulaire, pas une erreur serveur (spéc. 15.1). `model_cls` est
    FittingBooking ou AlterationBooking.
    """
    qs = model_cls.objects.filter(
        store=store,
        date=date_,
        time_slot=time_slot,
        status__in=[BookingStatus.REQUESTED, BookingStatus.CONFIRMED],
    )
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    return qs.exists()


def booking_type_of(booking):
    return FITTING if isinstance(booking, FittingBooking) else ALTERATION


def grant_booking_access(request, booking):
    """Mémorise en session que cette visiteuse vient de créer cette réservation (invitée comprise)."""
    key = f"{booking_type_of(booking)}:{booking.pk}"
    granted = request.session.setdefault(BOOKING_ACCESS_SESSION_KEY, [])
    if key not in granted:
        granted.append(key)
        request.session.modified = True


def can_access_booking(request, booking):
    """
    P7 : propriétaire connectée, ou session qui a créé la réservation. Sinon
    faux — la vue répond 403 (spéc. 15.1). Le personnel de magasin passe par
    can_staff_manage_booking, jamais par ici.
    """
    if request.user.is_authenticated and booking.user_id == request.user.pk:
        return True
    return f"{booking_type_of(booking)}:{booking.pk}" in request.session.get(BOOKING_ACCESS_SESSION_KEY, [])


def can_staff_manage_booking(user, booking):
    """
    Le personnel de magasin ne touche que les réservations de SON magasin ;
    superutilisateur, rôle administrateur et groupe Commercial voient tout.
    """
    if not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    profile = getattr(user, "profile", None)
    if profile is not None:
        if profile.role == UserRole.STORE_STAFF:
            return profile.store_id is not None and profile.store_id == booking.store_id
        if profile.role == UserRole.ADMIN:
            return True
    return user.groups.filter(name=settings.COMMERCIAL_GROUP_NAME).exists()


# -- Pastilles de statut (P8) ---------------------------------------------------------------------------------------
# Les états de réservation n'ont pas de classes à eux : ils réutilisent les quatre modificateurs de commande, par un
# dictionnaire explicite (design system, « Booking Status → Badge »). Jamais déduit de la valeur par transformation de
# chaîne : un état sans entrée ici se verrait comme un défaut, donc `booking_status_badge_class` lève au lieu de deviner.
BOOKING_STATUS_BADGE_CLASSES = {
    BookingStatus.REQUESTED: "processing",
    BookingStatus.CONFIRMED: "shipped",
    BookingStatus.COMPLETED: "delivered",
    BookingStatus.CANCELLED: "cancelled",
}


def booking_status_badge_class(status):
    return BOOKING_STATUS_BADGE_CLASSES[status]


# -- File du magasin (spéc. 6.21) -----------------------------------------------------------------------------------
# Actions offertes selon l'état courant : demandé -> confirmer / annuler ; confirmé -> terminer / annuler ;
# terminé et annulé sont définitifs. Étiquettes et classe du bouton sont fixes : chaque action est son petit formulaire.
BOOKING_TRANSITIONS = {
    BookingStatus.REQUESTED: (BookingStatus.CONFIRMED, BookingStatus.CANCELLED),
    BookingStatus.CONFIRMED: (BookingStatus.COMPLETED, BookingStatus.CANCELLED),
    BookingStatus.COMPLETED: (),
    BookingStatus.CANCELLED: (),
}
BOOKING_ACTION_LABELS = {
    BookingStatus.CONFIRMED: "Confirmer",
    BookingStatus.COMPLETED: "Terminer",
    BookingStatus.CANCELLED: "Annuler",
}
ACTIVE_BOOKING_STATUSES = (BookingStatus.REQUESTED, BookingStatus.CONFIRMED)
QUEUE_ALL_STORES = "all"


def available_booking_actions(booking):
    """[(valeur du nouveau statut, libellé)] offerts pour cette réservation, dans l'ordre d'affichage."""
    return [(status, BOOKING_ACTION_LABELS[status]) for status in BOOKING_TRANSITIONS.get(booking.status, ())]


def can_transition(booking, new_status):
    return new_status in BOOKING_TRANSITIONS.get(booking.status, ())


def booking_queue_scope(user):
    """
    Spéc. 6.21 et matrice des droits : le personnel de magasin voit la file de SON magasin (retourne le `Store`) ;
    l'administrateur (superutilisateur ou rôle administrateur) voit tous les magasins (`QUEUE_ALL_STORES`) ;
    tout le reste — clientes, groupe Commercial, personnel sans magasin — n'y a pas accès (None -> 403).
    """
    if not user.is_authenticated:
        return None
    if user.is_superuser:
        return QUEUE_ALL_STORES
    profile = getattr(user, "profile", None)
    if profile is None:
        return None
    if profile.role == UserRole.ADMIN:
        return QUEUE_ALL_STORES
    if profile.role == UserRole.STORE_STAFF and profile.store_id is not None:
        return profile.store
    return None
