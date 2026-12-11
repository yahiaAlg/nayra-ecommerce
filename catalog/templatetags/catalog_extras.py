"""catalog_extras — assistants d'affichage partagés (design system, section 8 : `star_rating`, `get_spec`, `dict_get`).

L'argent reste dans `core_extras` (`{{ montant|price }}`). Un seul calcul d'étoiles : `{% star_rating note taille %}`."""
import re

from django import template

register = template.Library()

# Jeu fermé de tailles d'étoiles (aucun style en ligne) : l'argument historique de `star_rating` reste inchangé.
STAR_SIZE_CLASSES = {".85rem": "stars-sm", "1rem": "stars-md", "1.1rem": "stars-lg", "1.2rem": "stars-xl"}
HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
NEUTRAL_HEX = "#D8CDD1"  # teinte neutre (« désactivé ») si la valeur saisie n'est pas un hexadécimal valide


@register.filter
def hex_color(value):
    """Renvoie la couleur seulement si c'est `#rgb` ou `#rrggbb` ; sinon une teinte neutre (jamais de texte libre dans un attribut de dessin)."""
    value = (value or "").strip() if isinstance(value, str) else ""
    return value if HEX_COLOR_RE.match(value) else NEUTRAL_HEX


@register.inclusion_tag("catalog/_star_rating.html")
def star_rating(rating, size=None):
    """5 icônes ; pleines = round(note) ; `aria-label` « Note : 4 sur 5 » (design system 5.6)."""
    try:
        rating = float(rating or 0)
    except (TypeError, ValueError):
        rating = 0.0
    full = max(0, min(5, int(rating + 0.5)))  # arrondi « au plus proche », demi vers le haut (round() de Python est bancaire)
    return {
        "stars": [{"filled": i <= full} for i in range(1, 6)],
        "full": full,
        "size_class": STAR_SIZE_CLASSES.get(size or ".85rem", "stars-sm"),
    }


@register.filter
def get_spec(product, key):
    """Valeur d'une caractéristique par sa clé exacte, ou chaîne vide (lit les lignes déjà chargées si préchargées)."""
    for spec in product.specs.all():
        if spec.key == key:
            return spec.value
    return ""


@register.filter
def dict_get(mapping, key):
    try:
        return mapping.get(key, "")
    except AttributeError:
        return ""
