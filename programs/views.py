"""
programs.views — paiement échelonné (spéc. 6.15) et Protection NAYRA (6.16).

Pages informatives : aucun plan ni aucune formule ne change un total de commande (la sélection se fait au paiement,
orders.forms). Le calcul n'est écrit qu'une fois (`programs.utils.calculate_monthly_payment`), appelé par le formulaire :
la calculette du navigateur, le repli sans JavaScript (`?product=…`) et le point JSON donnent donc le même chiffre.
"""
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from core.forms import flatten_errors

from .forms import InstallmentCalculatorForm
from .models import InstallmentPlan, ProtectionTier, ProtectionTierName
from .utils import format_apr, installment_calculator_data, is_zero_rate

# Phrase sous le prix de chaque formule (6.16). Clé = valeur de l'énumération. « Protection » est un service du
# commerçant, pas un contrat d'assurance (9.5) : aucune de ces phrases ne promet une couverture que `features` ne liste pas.
PROTECTION_TIER_SUMMARIES = {
    ProtectionTierName.ESSENTIAL: "La formule d'entrée pour protéger votre pièce.",
    ProtectionTierName.COMFORT: "Une protection élargie, à un prix mesuré.",
    ProtectionTierName.PRESTIGE: "Notre formule la plus complète.",
}


def _json_safe(result):
    return {key: str(value) for key, value in result.items()}


def installment_view(request):
    """
    6.15 : cartes des plans actifs et calculette. Au chargement, `?product=&down_payment=&term_months=` donne le résultat
    côté serveur (repli sans JavaScript) ; sans paramètre, la page s'affiche sans calcul ni erreur.
    """
    plans = list(InstallmentPlan.objects.filter(is_active=True))
    for plan in plans:
        plan.apr_label = format_apr(plan)  # « 0 % », « 4,5 % » : le vrai taux du plan, jamais un texte figé
        plan.is_zero_rate = is_zero_rate(plan)

    form = InstallmentCalculatorForm(request.GET) if request.GET else InstallmentCalculatorForm()
    result = None
    if request.GET:
        if form.is_valid():
            result = form.calculate()
        else:
            for message in flatten_errors(form):
                messages.error(request, message)

    return render(request, "programs/installment.html", {
        "plans": plans,
        "featured_plan": next((plan for plan in plans if plan.is_featured), None),
        "form": form,
        "result": result,
        # Données embarquées pour le calcul dans le navigateur (json_script) : plans + prix des pièces proposées.
        "calculator_plans": installment_calculator_data(plans),
        "calculator_products": [
            {"id": product.pk, "name": product.name, "price": str(product.price)}
            for product in form.fields["product"].queryset
        ],
    })


@require_GET
def installment_calculate_json(request):
    """Recalcul en direct (recalcul d'un champ à l'autre) ; les erreurs reviennent par champ et à plat."""
    form = InstallmentCalculatorForm(request.GET)
    if not form.is_valid():
        return JsonResponse({
            "errors": {name: [str(message) for message in errors] for name, errors in form.errors.items()},
            "messages": flatten_errors(form),
        }, status=400)
    return JsonResponse(_json_safe(form.calculate()))


def protection_view(request):
    """6.16 : une carte par formule active ; l'excédent (franchise) et la mise en avant viennent de la ligne."""
    tiers = list(ProtectionTier.objects.filter(is_active=True))
    for tier in tiers:
        tier.summary = PROTECTION_TIER_SUMMARIES.get(tier.name, "")
    return render(request, "programs/protection.html", {"tiers": tiers})
