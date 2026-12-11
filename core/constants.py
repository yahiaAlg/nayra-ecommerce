"""
core.constants

Couche d'accès aux listes de choix pilotées par la base. Les valeurs vivantes
sont des modèles éditables dans l'admin --

    core.Wilaya           les wilayas desservies
    core.Language         les langues d'interface proposées dans Préférences
    core.CheckoutSettings seuils et frais de livraison (singleton)
    bookings.TimeSlot     les créneaux proposés pour Essayage / Retouches

-- et ce module en est l'accesseur, plus les données de départ (seed).

Les listes FALLBACK_* servent de seed (« ce qu'une installation neuve
contient ») et de plancher : les champs de modèle reçoivent ces listes sous
forme de *callables*, donc Django peut les interroger quand la base ne peut
pas répondre (migrate sur base vide, manage.py check). Chaque accesseur
retombe sur son fallback au lieu de lever une exception.

Conséquence : modifier une Wilaya dans l'admin ne produit aucun changement de
modèle et ne nécessite aucune migration.
"""

from decimal import Decimal

# --------------------------------------------------------------------------
# Seed / fallback data
# --------------------------------------------------------------------------

# The 58 wilayas (provinces) of Algeria, official numeric codes as used by
# every national courier/delivery network (Yalidine, ZR Express, Maystro,
# Noest, ...).
#
# NOTE : la réforme administrative portant à 69 wilayas ne devient pleinement
# opérationnelle qu'au 1er janvier 2027 et les API des transporteurs restent
# indexées sur ces 58 codes. Ce seed suit donc la réalité des transporteurs.
# Ajouter les 11 autres est une action d'admin (Core > Wilayas > Ajouter),
# pas un changement de code. À vérifier au Journal officiel avant le seed.
FALLBACK_WILAYAS = [
    ("01", "Adrar"), ("02", "Chlef"), ("03", "Laghouat"), ("04", "Oum El Bouaghi"),
    ("05", "Batna"), ("06", "Béjaïa"), ("07", "Biskra"), ("08", "Béchar"),
    ("09", "Blida"), ("10", "Bouïra"), ("11", "Tamanrasset"), ("12", "Tébessa"),
    ("13", "Tlemcen"), ("14", "Tiaret"), ("15", "Tizi Ouzou"), ("16", "Alger"),
    ("17", "Djelfa"), ("18", "Jijel"), ("19", "Sétif"), ("20", "Saïda"),
    ("21", "Skikda"), ("22", "Sidi Bel Abbès"), ("23", "Annaba"), ("24", "Guelma"),
    ("25", "Constantine"), ("26", "Médéa"), ("27", "Mostaganem"), ("28", "M'Sila"),
    ("29", "Mascara"), ("30", "Ouargla"), ("31", "Oran"), ("32", "El Bayadh"),
    ("33", "Illizi"), ("34", "Bordj Bou Arréridj"), ("35", "Boumerdès"), ("36", "El Tarf"),
    ("37", "Tindouf"), ("38", "Tissemsilt"), ("39", "El Oued"), ("40", "Khenchela"),
    ("41", "Souk Ahras"), ("42", "Tipaza"), ("43", "Mila"), ("44", "Aïn Defla"),
    ("45", "Naâma"), ("46", "Aïn Témouchent"), ("47", "Ghardaïa"), ("48", "Relizane"),
    ("49", "Timimoun"), ("50", "Bordj Badji Mokhtar"), ("51", "Ouled Djellal"), ("52", "Béni Abbès"),
    ("53", "In Salah"), ("54", "In Guezzam"), ("55", "Touggourt"), ("56", "Djanet"),
    ("57", "El M'Ghair"), ("58", "El Meniaa"),
]

# Sélecteur de langue d'interface (onglet Préférences). Seul le français est
# livré ; les autres sont stockées comme préférence (traductions ultérieures).
FALLBACK_LANGUAGES = [
    ("ar", "العربية"),
    ("fr", "Français"),
    ("en", "English"),
    ("kab", "Tamaziɣt"),
]

# Créneaux demi-journée proposés par les formulaires Essayage / Retouches.
FALLBACK_TIME_SLOTS = [
    ("morning", "Matin (9h00 - 13h00)"),
    ("afternoon", "Après-midi (13h00 - 17h00)"),
]

# Tarifs de livraison (BR-CHK-02) : valeurs par défaut du singleton
# CheckoutSettings et repli si la ligne est illisible. Montants en DZD.
DEFAULT_FREE_SHIPPING_THRESHOLD = Decimal("15000.00")
DEFAULT_STANDARD_SHIPPING_FEE = Decimal("800.00")
DEFAULT_EXPRESS_SHIPPING_SURCHARGE = Decimal("700.00")

# Retours (BR-RET-01) : délai en jours après l'étape « Livrée », modifiable dans CheckoutSettings.
DEFAULT_RETURN_WINDOW_DAYS = 14


# --------------------------------------------------------------------------
# Accessors
# --------------------------------------------------------------------------
#
# A choice list is read once per process and then held until something
# changes it. Without this, every `get_wilaya_display()`, every rendered
# <select>, and every model-field validation would be its own query --
# these lists are read constantly and written about once a year.
#
# Invalidated by post_save/post_delete receivers registered in
# core.apps.CoreConfig.ready (see core/signals.py), so an admin edit takes
# effect on the next request without a restart.

_CHOICE_CACHE = {}


def clear_choice_cache(key=None):
    """Drop one cached choice list, or all of them."""
    if key is None:
        _CHOICE_CACHE.clear()
    else:
        _CHOICE_CACHE.pop(key, None)


def _cached_choices(key, loader, fallback):
    if key in _CHOICE_CACHE:
        return _CHOICE_CACHE[key]
    try:
        choices = list(loader())
    except Exception:
        # Table not created yet (fresh `migrate`), database unavailable,
        # apps not loaded: fall back rather than break. Deliberately not
        # cached, so the first successful read still wins.
        return list(fallback)
    if not choices:
        # An empty table means nobody has seeded it. An empty <select> is
        # worse than a stale one.
        return list(fallback)
    _CHOICE_CACHE[key] = choices
    return choices


def wilaya_choices():
    """Active wilayas as (code, name), ordered by code. Callable on purpose — see module docstring."""

    def _load():
        from core.models import Wilaya

        return Wilaya.objects.filter(is_active=True).values_list("code", "name")

    return _cached_choices("wilaya", _load, FALLBACK_WILAYAS)


def language_choices():
    """Active interface languages as (code, name)."""

    def _load():
        from core.models import Language

        return Language.objects.filter(is_active=True).values_list("code", "name")

    return _cached_choices("language", _load, FALLBACK_LANGUAGES)


def time_slot_choices():
    """Active booking slots as (code, label)."""

    def _load():
        from bookings.models import TimeSlot

        return TimeSlot.objects.filter(is_active=True).values_list("code", "label")

    return _cached_choices("time_slot", _load, FALLBACK_TIME_SLOTS)


def get_wilaya_name(code):
    """
    Nom d'une wilaya, ou son code si elle est inconnue. Une wilaya DÉSACTIVÉE n'est plus proposée dans les listes mais garde son
    nom pour les commandes déjà passées (factures, suivi, statistiques) : on la cherche donc aussi parmi les inactives.
    """
    name = dict(wilaya_choices()).get(code)
    if name:
        return name
    from django.db import DatabaseError

    from core.models import Wilaya

    try:
        found = Wilaya.objects.filter(code=code).values_list("name", flat=True).first()
    except DatabaseError:  # base absente (démarrage, outils) : le tableau de secours suffit
        found = None
    return found or dict(FALLBACK_WILAYAS).get(code, code)
