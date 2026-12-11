"""
programs.utils

Paiement échelonné (spéc. 6.15) : la calculette est calculée dans le
navigateur à partir de données intégrées à la page. Ces fonctions font le même
calcul côté serveur (tests, repli sans JS) et fabriquent les données à intégrer,
pour qu'il n'y ait qu'une seule règle.
"""

from decimal import Decimal, ROUND_HALF_UP

TWO_PLACES = Decimal("0.01")


def calculate_monthly_payment(piece_price, down_payment, term_months, apr=0):
    """
    Un apport supérieur au prix de la pièce est plafonné à ce prix ; montant
    financé = prix − apport ; mensualité = montant financé ÷ durée, arrondie
    (demi supérieur). À taux 0 % (cas normal, voir la liste légale 15.3) c'est
    une simple division. Si le plan porte un taux annuel > 0, la mensualité
    est amortie à taux mensuel constant, afin que la calculette ne montre
    jamais « 0 % d'intérêt » sur un plan qui en a.
    """
    piece_price = Decimal(piece_price)
    down_payment = max(Decimal(0), min(Decimal(down_payment), piece_price))
    term_months = int(term_months)
    apr = Decimal(str(apr or 0))
    amount_financed = piece_price - down_payment

    if term_months < 1:
        raise ValueError("La durée doit être d'au moins 1 mois.")

    if apr > 0 and amount_financed > 0:
        monthly_rate = apr / Decimal(1200)
        factor = (1 + monthly_rate) ** term_months
        monthly = amount_financed * monthly_rate * factor / (factor - 1)
    else:
        monthly = amount_financed / Decimal(term_months)

    monthly_payment = monthly.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    total_paid = down_payment + monthly_payment * term_months
    return {
        "piece_price": piece_price,
        "down_payment": down_payment,
        "amount_financed": amount_financed,
        "monthly_payment": monthly_payment,
        "total_cost": total_paid.quantize(TWO_PLACES, rounding=ROUND_HALF_UP),
        "term_months": term_months,
        "apr": apr,
    }


def is_zero_rate(plan):
    """La mention « 0 % » vient du vrai taux du plan, jamais d'un texte figé."""
    return Decimal(str(plan.apr or 0)) == 0


def format_apr(plan):
    """« 0 % », « 4,5 % » : virgule décimale française, sans zéros inutiles."""
    apr = Decimal(str(plan.apr or 0)).normalize()
    text = format(apr, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", ",") + " %"


def installment_calculator_data(plans):
    """
    Données à intégrer à la page (via `json_script`) pour la calculette :
    une entrée par plan actif. Les montants sont des chaînes — un
    Decimal n'est pas sérialisable en JSON et le navigateur refait le calcul.
    """
    return [
        {
            "id": plan.pk,
            "term_months": plan.term_months,
            "apr": str(plan.apr),
            "zero_down": plan.zero_down_option,
        }
        for plan in plans
    ]
