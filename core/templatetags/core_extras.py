"""core_extras — filtres d'affichage partagés (l'argent s'écrit d'une seule façon : `core.utils.format_money`)."""
from django import template
from django.utils.html import format_html

from core.images import srcset as image_srcset
from core.utils import format_money

register = template.Library()


@register.filter(name="money")
def money(value):
    return format_money(value)


# Le design system écrit `{{ amount|price }}` : même fonction, deux noms (jamais deux implémentations).
register.filter("price", money)


@register.filter
def price_delta(value):
    """Supplément d'une option : « +1 200 DA », « −300 DA » ou « Inclus » (design system 5.15) — un seul endroit."""
    from decimal import Decimal

    amount = Decimal(str(value if value not in (None, "") else 0))
    if amount == 0:
        return "Inclus"
    sign = "+" if amount > 0 else "\u2212"
    return f"{sign}{money(abs(amount))}"


@register.filter
def find_option(options, method):
    """Dans la liste d'options de livraison ({"method", "label", "fee", "estimate"}), celle du mode demandé, ou None."""
    for option in options or []:
        if option.get("method") == method:
            return option
    return None


@register.simple_tag
def img_attrs(field_file, sizes):
    """` srcset="…" sizes="…"` à la suite de `src` (variantes WebP) ; rien si aucune variante n'existe. `sizes` est toujours écrit dans le gabarit."""
    value = image_srcset(field_file)
    return format_html(' srcset="{}" sizes="{}"', value, sizes) if value else ""
