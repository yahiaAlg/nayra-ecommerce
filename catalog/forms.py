"""
catalog.forms

Spec 6.1 (filtres Vêtements), 6.2 (filtres Accessoires), 6.19 (recherche) et
6.4 (avis). Les filtres sont des formulaires liés à la chaîne de requête (GET) :
un filtrage est une lecture, et l'URL doit pouvoir se partager (6.1 étape 4).
Ils ne contiennent aucune logique de filtrage : `filter_kwargs()` traduit la
saisie pour catalog.utils.filter_and_sort_products, qui est le moteur unique.

Une chaîne de requête bricolée (`?max_price=abc`, `?sort=zzz`) ne doit jamais
produire une erreur : `filter_kwargs()` ne retient que les champs valides, les
autres retombent sur leur valeur par défaut.
"""

from django import forms

from core.forms import StyledFormMixin, SkipDuplicateModelErrorsMixin

from .models import AvailabilityStatus, Category, ProductType, Review
from .utils import (
    ACCESSORY_SORT_CHOICES,
    DEFAULT_SORT,
    LENGTH_FILTER_CHOICES,
    SHOP_SORT_CHOICES,
    get_available_colors,
)

SEARCH_TYPE_CHOICES = [
    ("all", "Tout"),
    (ProductType.CLOTHING, "Vêtements"),
    (ProductType.ACCESSORY, "Accessoires"),
]

AVAILABILITY_CHOICES = [
    (AvailabilityStatus.IN_STOCK, "En stock"),
    (AvailabilityStatus.PRE_ORDER, "Précommande"),
]
LENGTH_CHOICES = [(str(cm), f"{cm}+ cm") for cm in LENGTH_FILTER_CHOICES]


class _FilterFormBase(forms.Form):
    """Socle des formulaires de filtres : tolérant, et traducteur vers le moteur de filtrage."""

    price_ceiling = None  # posé par la vue : le curseur laissé au maximum n'est pas un filtre

    @classmethod
    def from_query(cls, query):
        """
        Formulaire lié à la chaîne de requête. Sans aucun paramètre, il est lié aux valeurs par défaut du design
        (disponibilité cochée, tri « Nouveautés ») : un formulaire non lié n'aurait pas de `cleaned_data` et
        l'affichage différerait de ce qui est appliqué. Avec des paramètres, rien n'est ajouté : une case décochée
        reste décochée.
        """
        if not query:
            query = {
                name: field.initial for name, field in cls.base_fields.items()
                if field.initial not in (None, "", [])
            }
        return cls(query)

    def valid_data(self):
        """Valeurs nettoyées des seuls champs valides (un champ en erreur est ignoré, pas fatal)."""
        self.is_valid()
        data = {name: value for name, value in self.cleaned_data.items() if name not in self.errors}
        if self.price_ceiling and data.get("max_price") is not None and data["max_price"] >= self.price_ceiling:
            data["max_price"] = None
        return data

    def slider_value(self):
        """Position du curseur de prix : filtre valide, sinon plafond (jamais la saisie brute, qui peut être bricolée)."""
        value = self.valid_data().get("max_price")
        return int(value) if value is not None else int(self.price_ceiling or 0)

    def is_filtered(self):
        """Vrai dès qu'un filtre non neutre est actif — pilote « Réinitialiser les filtres »."""
        defaults = {c[0] for c in AVAILABILITY_CHOICES}
        for name, value in self.valid_data().items():
            if name == "sort":
                active = (value or DEFAULT_SORT) != DEFAULT_SORT
            elif name == "availability":
                active = bool(value) and set(value) != defaults
            elif name == "max_price":
                active = value is not None
            else:
                active = bool(value)
            if active:
                return True
        return False


class ClothingFilterForm(_FilterFormBase):
    """
    Spec 6.1 : catégories (cases), prix maximum (curseur), longueur minimale
    (90+ / 110+ / 130+ cm), disponibilité (En stock + Précommande, cochées par
    défaut), couleurs (pastilles construites depuis les couleurs réellement
    utilisées), tri. Tous les champs sont facultatifs : formulaire vide = aucun
    filtre. ET entre groupes, OU au sein d'un groupe.
    """

    category = forms.ModelMultipleChoiceField(
        queryset=Category.objects.none(), required=False, to_field_name="slug", label="Catégorie",
    )
    max_price = forms.DecimalField(required=False, min_value=0, max_digits=10, decimal_places=2, label="Prix maximum")
    min_length = forms.ChoiceField(choices=[("", "Toutes")] + LENGTH_CHOICES, required=False, label="Longueur minimale")
    availability = forms.MultipleChoiceField(
        choices=AVAILABILITY_CHOICES, required=False, label="Disponibilité", widget=forms.CheckboxSelectMultiple,
        initial=[c[0] for c in AVAILABILITY_CHOICES],
    )
    color = forms.MultipleChoiceField(required=False, label="Couleur")
    sort = forms.ChoiceField(choices=SHOP_SORT_CHOICES, required=False, initial=DEFAULT_SORT, label="Trier par")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.filter(product_type=ProductType.CLOTHING, is_active=True)
        names = [color.name for color in get_available_colors(ProductType.CLOTHING)]
        self.fields["color"].choices = [(name, name) for name in names]

    def filter_kwargs(self):
        data = self.valid_data()
        availability = set(data.get("availability") or [])
        # Les deux cases cochées (défaut) ou aucune = pas de filtre de disponibilité : la pièce épuisée reste visible
        # avec « Épuisé » (5.5), et `is_filtered()` dit déjà que « les deux cochées » n'est pas un filtre.
        everything = {choice[0] for choice in AVAILABILITY_CHOICES}
        return {
            "category_slugs": [c.slug for c in data.get("category") or []] or None,
            "max_price": data.get("max_price"),
            "min_length_cm": int(data["min_length"]) if data.get("min_length") else None,
            "availability": sorted(availability) if availability and availability != everything else None,
            "colors": data.get("color") or None,
            "sort": data.get("sort") or DEFAULT_SORT,
        }


class AccessoryFilterForm(_FilterFormBase):
    """Spec 6.2 : le miroir réduit — catégorie, prix maximum, « En stock uniquement », quatre tris (ni longueur, ni couleur)."""

    category = forms.ModelMultipleChoiceField(
        queryset=Category.objects.none(), required=False, to_field_name="slug", label="Catégorie",
    )
    max_price = forms.DecimalField(required=False, min_value=0, max_digits=10, decimal_places=2, label="Prix maximum")
    in_stock_only = forms.BooleanField(required=False, label="En stock uniquement")
    sort = forms.ChoiceField(choices=ACCESSORY_SORT_CHOICES, required=False, initial=DEFAULT_SORT, label="Trier par")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.filter(product_type=ProductType.ACCESSORY, is_active=True)

    def filter_kwargs(self):
        data = self.valid_data()
        return {
            "category_slugs": [c.slug for c in data.get("category") or []] or None,
            "max_price": data.get("max_price"),
            "in_stock_only": bool(data.get("in_stock_only")),
            "sort": data.get("sort") or DEFAULT_SORT,
        }


class SearchForm(StyledFormMixin, forms.Form):
    """
    Spec 6.19 : texte libre + pastilles « Tout / Vêtements / Accessoires ».
    Une requête vide ne donne aucun résultat (c'est la vue qui s'en charge :
    `query` est alors une chaîne vide). Un type inconnu retombe sur « Tout ».
    """

    q = forms.CharField(required=False, max_length=200, label="Rechercher")
    type = forms.ChoiceField(choices=SEARCH_TYPE_CHOICES, required=False, initial="all", label="Type")

    def search_kwargs(self):
        """(query, product_type) pour catalog.utils.search_products ; product_type=None pour « Tout »."""
        self.is_valid()
        query = (self.cleaned_data.get("q") or "").strip() if "q" not in self.errors else ""
        product_type = self.cleaned_data.get("type") if "type" not in self.errors else ""
        return query, (product_type if product_type and product_type != "all" else None)


class ReviewForm(StyledFormMixin, SkipDuplicateModelErrorsMixin, forms.ModelForm):
    """
    Spec 6.4 : note (1 à 5), titre et texte facultatifs — une simple note est un
    avis valide. `product`, `user`, `author_name` et `is_verified_purchase` ne
    sont jamais saisis : la vue pose les trois premiers, et « Achat vérifié »
    est calculé côté serveur (catalog.signals) — une valeur postée est ignorée.

    Un avis par cliente et par produit : renvoyer le formulaire MODIFIE l'avis
    existant. `for_customer` retrouve cet avis et le passe comme instance.
    """

    rating = forms.TypedChoiceField(
        label="Note", coerce=int, choices=[(i, f"{i} étoile{'s' if i > 1 else ''}") for i in range(5, 0, -1)],
        widget=forms.RadioSelect,
        error_messages={"required": "Veuillez choisir une note.", "invalid_choice": "Veuillez choisir une note entre 1 et 5."},
    )

    class Meta:
        model = Review
        fields = ["rating", "title", "body"]
        labels = {"title": "Titre", "body": "Votre avis"}
        widgets = {"body": forms.Textarea(attrs={"rows": 4})}

    @classmethod
    def for_customer(cls, user, product, data=None):
        """Le formulaire de `user` pour `product` : lié à son avis existant (édition) ou vierge (création)."""
        existing = Review.objects.filter(product=product, user=user).order_by("-created_at").first()
        return cls(data, instance=existing)
