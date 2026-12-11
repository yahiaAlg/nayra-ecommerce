"""
content.utils

Champs de fusion pour les textes modifiables en admin qui doivent recevoir une
valeur vivante (nombre de magasins sur l'accueil, identité de l'entreprise sur
les pages légales). `str.format` lèverait une erreur (500) sur une « { »
égarée dans un TextField qui n'a jamais été un gabarit : `safe_format` revient
au texte brut à la place, comme le ferait un vrai CMS.
"""


from django.utils.html import escape


def safe_format(text, **kwargs):
    try:
        return text.format(**kwargs)
    except (KeyError, IndexError, ValueError):
        return text


def merge_store_count(text, store_count=None):
    """Champ `{store_count}` de l'accueil : nombre de magasins actifs (spéc. 9.1)."""
    if store_count is None:
        from stores.models import Store

        store_count = Store.objects.filter(is_active=True).count()
    return safe_format(text, store_count=store_count)


def merge_company_fields(text, company):
    """
    Identité de l'entreprise fusionnée dans le HTML d'une page légale. Les valeurs sont ÉCHAPPÉES : le corps est rendu
    avec `|safe`, donc un nom « Dupont & Fils » ou une saisie contenant « < » ne doit ni casser le HTML ni y injecter
    de balise. Le HTML du corps lui-même (écrit par l'équipe) n'est pas touché.
    """
    return safe_format(
        text,
        legal_name=escape(company.legal_name),
        trade_name=escape(company.trade_name or company.legal_name),
        street=escape(company.street),
        postal_code=escape(company.postal_code),
        city=escape(company.city),
        wilaya=escape(company.get_wilaya_display()),
        vat_number=escape(company.vat_number),
    )


# -- Centre d'aide (spéc. 6.20) --------------------------------------------------------------------------------------
# Une seule correspondance pour la page (`?q=`) et pour la recherche en direct (JSON) : elles ne peuvent pas diverger.

# Icône de chaque catégorie (clé = valeur de l'énumération, jamais déduite d'un libellé : un libellé réécrit en admin
# ou en code casserait une correspondance par le texte).
FAQ_CATEGORY_ICONS = {
    "orders_delivery": "bx-package",
    "sizes_care": "bx-ruler",
    "alterations_service": "bx-cut",
    "fittings_purchasing": "bx-calendar-check",
}
DEFAULT_FAQ_ICON = "bx-help-circle"


def search_faq(query=""):
    """
    Questions actives dont la question, la réponse ou la CATÉGORIE (son libellé français — « Retouches » —, pas son code
    technique) contient le texte cherché, sans casse. Requête vide : toutes les questions actives.
    """
    from django.db.models import Q

    from .models import FAQCategory, FAQEntry

    entries = FAQEntry.objects.filter(is_active=True)
    query = (query or "").strip()
    if query:
        codes = [value for value, label in FAQCategory.choices if query.casefold() in str(label).casefold()]
        entries = entries.filter(Q(question__icontains=query) | Q(answer__icontains=query) | Q(category__in=codes))
    return entries


def group_faq(entries):
    """Sections dans l'ordre des catégories ; une catégorie sans résultat n'apparaît pas."""
    from .models import FAQCategory

    by_category = {}
    for entry in entries:
        by_category.setdefault(entry.category, []).append({"question": entry.question, "answer": entry.answer})
    return [
        {"value": value, "label": str(label), "icon": FAQ_CATEGORY_ICONS.get(value, DEFAULT_FAQ_ICON), "items": by_category[value]}
        for value, label in FAQCategory.choices
        if value in by_category
    ]


def faq_category_tiles():
    """Les quatre tuiles de catégorie : libellé, icône et nombre TOTAL de questions actives (indépendant de la recherche)."""
    from django.db.models import Count

    from .models import FAQCategory, FAQEntry

    counts = dict(FAQEntry.objects.filter(is_active=True).values_list("category").annotate(n=Count("pk")))
    return [
        {"value": value, "label": str(label), "icon": FAQ_CATEGORY_ICONS.get(value, DEFAULT_FAQ_ICON), "count": counts.get(value, 0)}
        for value, label in FAQCategory.choices
    ]
