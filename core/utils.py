"""
core.utils

Aides construites sur les modèles de l'app core (CompanyInfo, CheckoutSettings,
VATRate, ShippingZone) : TVA, frais et délais de livraison, règle du code
postal (BR-CHK-07 / BR-ACC-05).
"""

import re
from decimal import Decimal

from django.core.exceptions import ValidationError

from .models import CheckoutSettings, CompanyInfo, ShippingZone, VATRate

# Valeurs stockées dans Order.delivery_method (orders.models.DeliveryMethod).
# Littéraux ici pour que core n'importe jamais orders (dépendance circulaire).
DELIVERY_STANDARD = "standard"
DELIVERY_EXPRESS = "express"
DELIVERY_DESK = "desk"

NO_ZONE_ESTIMATE = "Estimée à la confirmation"
_POSTAL_CODE_RE = re.compile(r"^\d{5}$")
TWO_PLACES = Decimal("0.01")


def get_vat_rate(wilaya_code):
    """
    BR-CHK-04 : la TVA suit la destination. Cherche une ligne VATRate active
    pour `wilaya_code` ; à défaut, CompanyInfo.default_vat_rate — le cas
    normal, l'Algérie appliquant un taux national unique (voir VATRate).
    """
    rate = (
        VATRate.objects.filter(wilaya=wilaya_code, is_active=True)
        .values_list("rate_percent", flat=True)
        .first()
    )
    if rate is not None:
        return rate
    return CompanyInfo.get_solo().default_vat_rate


def get_return_window_days():
    """BR-RET-01 : délai de retour en jours après l'étape « Livrée » (CheckoutSettings, modifiable en admin)."""
    return CheckoutSettings.get_safe().return_window_days


def get_shipping_zone(wilaya_code):
    """La zone de livraison active d'une wilaya, ou None si elle n'a pas de ligne."""
    return ShippingZone.objects.filter(wilaya=wilaya_code, is_active=True).first()


_LOOKUP = object()  # « à chercher en base » : distingue « pas de zone » (None) de « zone non fournie »


def get_shipping_cost(*, subtotal, delivery_method, wilaya_code, zone=_LOOKUP, settings_row=None):
    """
    BR-CHK-02 (spéc. 10.3). Gratuit à partir de CheckoutSettings.free_shipping_threshold ;
    sinon le tarif de la zone de la wilaya de destination :
      - « Retrait en agence » : `desk_fee` quand il est renseigné, sinon `home_fee` ;
      - « À domicile » et « Express » : `home_fee`.
    Sans zone pour la wilaya : `standard_shipping_fee`. L'express AJOUTE son
    supplément à cette base, sans jamais la remplacer et jamais sur une commande
    déjà gratuite.

    Le tarif facturé est celui affiché à l'étape Livraison (écart n° 1 de la
    section 17 : le bike affichait le tarif agence mais facturait le tarif domicile).
    Les trois montants viennent du singleton CheckoutSettings, pas de constantes.
    """
    # `zone` et `settings_row` ne servent qu'à éviter des requêtes quand on chiffre toutes les wilayas d'un coup
    # (get_delivery_options_by_wilaya) : la formule reste ici, une seule fois.
    settings_row = settings_row or CheckoutSettings.get_safe()

    if subtotal >= settings_row.free_shipping_threshold:
        return Decimal("0.00")

    if zone is _LOOKUP:
        zone = get_shipping_zone(wilaya_code)
    if zone is None:
        base = settings_row.standard_shipping_fee
    elif delivery_method == DELIVERY_DESK and zone.desk_fee is not None:
        base = zone.desk_fee
    else:
        base = zone.home_fee

    if delivery_method == DELIVERY_EXPRESS:
        base += settings_row.express_shipping_surcharge
    return Decimal(base).quantize(TWO_PLACES)


def get_delivery_estimate(wilaya_code):
    """Délai affiché pour une wilaya, ou « Estimée à la confirmation » sans zone (spéc. 15.1)."""
    zone = get_shipping_zone(wilaya_code)
    return zone.delivery_estimate if zone else NO_ZONE_ESTIMATE


def get_delivery_options(*, subtotal, wilaya_code):
    """
    Les trois modes de l'étape Livraison avec leur frais et le délai de la
    wilaya (spéc. 6.9). Un seul calcul sert l'affichage ET la facturation :
    chaque `fee` vient de get_shipping_cost, donc le tarif montré est le tarif
    facturé. Retourne [{"method", "label", "fee", "estimate"}, ...].
    """
    from orders.models import DeliveryMethod

    estimate = get_delivery_estimate(wilaya_code)
    return [
        {
            "method": method.value,
            "label": method.label,
            "fee": get_shipping_cost(subtotal=subtotal, delivery_method=method.value, wilaya_code=wilaya_code),
            "estimate": estimate,
        }
        for method in (DeliveryMethod.STANDARD, DeliveryMethod.EXPRESS, DeliveryMethod.DESK)
    ]


def get_delivery_options_by_wilaya(*, subtotal):
    """
    {code de wilaya: options de livraison} pour toutes les wilayas actives, en deux requêtes (zones + réglages).
    Sert à l'étape Livraison : le tarif change quand la cliente change de wilaya, sans aller-retour serveur
    (l'AJAX est réservé à quatre usages, spéc. 10.1). Chaque `fee` vient de get_shipping_cost : tarif affiché = tarif facturé.
    """
    from core.constants import wilaya_choices
    from orders.models import DeliveryMethod

    settings_row = CheckoutSettings.get_safe()
    zones = {zone.wilaya: zone for zone in ShippingZone.objects.filter(is_active=True)}
    options = {}
    for code, _name in wilaya_choices():
        zone = zones.get(code)
        estimate = zone.delivery_estimate if zone else NO_ZONE_ESTIMATE
        options[code] = [
            {
                "method": method.value,
                "label": method.label,
                "fee": get_shipping_cost(
                    subtotal=subtotal, delivery_method=method.value, wilaya_code=code, zone=zone, settings_row=settings_row,
                ),
                "estimate": estimate,
            }
            for method in (DeliveryMethod.STANDARD, DeliveryMethod.EXPRESS, DeliveryMethod.DESK)
        ]
    return options


def validate_postal_code(postal_code, wilaya_code=None):
    """
    BR-CHK-07 / BR-ACC-05 : 5 chiffres dont les deux premiers sont le code de la
    wilaya. Règle unique partagée par le formulaire de livraison et celui des
    adresses. Lève ValidationError (message français) ; renvoie le code nettoyé.
    """
    postal_code = (postal_code or "").strip()
    if not _POSTAL_CODE_RE.match(postal_code):
        raise ValidationError("Un code postal algérien comporte 5 chiffres.")
    if wilaya_code and postal_code[:2] != str(wilaya_code):
        raise ValidationError(
            f"Les deux premiers chiffres du code postal doivent correspondre à la wilaya ({wilaya_code})."
        )
    return postal_code


def format_money(value):
    """
    « 6 900 DA » : espace fine insécable (U+202F) pour les milliers, unité après, virgule décimale, aucune décimale sur un
    montant entier, deux sinon (« 1 692,90 DA »). Design system, section Money : le seul format d'argent affiché.
    """
    from decimal import Decimal

    amount = Decimal(str(value if value not in (None, "") else 0))
    whole = amount == amount.to_integral_value()
    text = f"{amount:,.0f}" if whole else f"{amount:,.2f}"
    return text.replace(",", "\u202f").replace(".", ",") + " DA"
