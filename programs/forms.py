"""
programs.forms

Spec 6.15 : la calculette de paiement échelonné (pièce, apport, durée). Le
calcul se fait dans le navigateur à partir des données embarquées dans la page
(programs.utils.installment_calculator_data) ; ce formulaire sert le chemin
serveur — la même formule (programs.utils.calculate_monthly_payment) pour une
réponse JSON ou un rendu sans JavaScript. Les plans servent à titre
informatif : ni plan ni calcul ne modifie jamais un total de commande.
"""

from decimal import Decimal

from django import forms

from catalog.models import Product, ProductType
from core.forms import StyledFormMixin

from .models import InstallmentPlan
from .utils import calculate_monthly_payment


class InstallmentCalculatorForm(StyledFormMixin, forms.Form):
    product = forms.ModelChoiceField(
        label="Pièce", queryset=Product.objects.none(), empty_label="Choisissez une pièce",
        error_messages={"required": "Veuillez choisir une pièce.", "invalid_choice": "Cette pièce n'est pas disponible."},
    )
    down_payment = forms.DecimalField(
        label="Apport (DA)", min_value=Decimal("0"), max_digits=10, decimal_places=2, initial=Decimal("0"),
        error_messages={
            "required": "Indiquez un apport (0 si vous n'en versez pas).",
            "invalid": "Indiquez l'apport sous forme de nombre.",
            "min_value": "L'apport ne peut pas être négatif.",
        },
    )
    term_months = forms.ModelChoiceField(
        label="Durée", queryset=InstallmentPlan.objects.none(), to_field_name="term_months", empty_label="Choisissez une durée",
        error_messages={"required": "Veuillez choisir une durée.", "invalid_choice": "Cette durée n'est pas proposée."},
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.filter(product_type=ProductType.CLOTHING, is_active=True)
        self.fields["term_months"].queryset = InstallmentPlan.objects.filter(is_active=True)

    def clean(self):
        cleaned_data = super().clean()
        product, down = cleaned_data.get("product"), cleaned_data.get("down_payment")
        if product is not None and down is not None and down > product.price:
            self.add_error("down_payment", "L'apport ne peut pas dépasser le prix de la pièce.")
        return cleaned_data

    def calculate(self):
        """Le résultat de calculate_monthly_payment pour la saisie validée (le taux est celui du plan choisi)."""
        plan = self.cleaned_data["term_months"]
        return calculate_monthly_payment(
            self.cleaned_data["product"].price, self.cleaned_data["down_payment"], plan.term_months, plan.apr,
        )
