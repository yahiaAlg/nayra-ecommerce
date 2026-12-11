from django.db import models


class InstallmentPlan(models.Model):
    """Option de paiement échelonné, informative, sélectionnable au paiement
    (carte uniquement ; BR-CHK-08)."""

    term_months = models.PositiveSmallIntegerField(
        "durée (mois)", unique=True, help_text="Ex. : 3, 6, 12."
    )
    apr = models.DecimalField(
        "taux annuel (%)", max_digits=5, decimal_places=2, default=0,
        help_text="Taux annuel en pourcentage, ex. 0,00 pour 0 %.",
    )
    description = models.TextField("description", blank=True)
    zero_down_option = models.BooleanField(
        "sans apport", default=False, help_text="Affiche la mention « sans apport »."
    )
    is_featured = models.BooleanField(
        "mis en avant", default=False, help_text="Marqué visuellement « Le plus populaire »."
    )
    is_active = models.BooleanField("actif", default=True)

    class Meta:
        verbose_name = "plan de paiement échelonné"
        verbose_name_plural = "plans de paiement échelonné"
        ordering = ["term_months"]

    def __str__(self):
        return f"Paiement en {self.term_months} mois ({self.apr} %)"


class ProtectionTierName(models.TextChoices):
    ESSENTIAL = "essential", "Essentielle"
    COMFORT = "comfort", "Confort"
    PRESTIGE = "prestige", "Prestige"


class ProtectionTier(models.Model):
    """Formule « Protection NAYRA », informative, sélectionnable au paiement
    (BR-CHK-08). Service du commerçant, pas un contrat d'assurance."""

    name = models.CharField("formule", max_length=20, choices=ProtectionTierName.choices, unique=True)
    price = models.DecimalField("prix (DA)", max_digits=8, decimal_places=2, help_text="Prix unique, indicatif.")
    features = models.JSONField(
        "prestations", default=list, blank=True, help_text="Liste ordonnée des prestations incluses."
    )
    excess_amount = models.DecimalField(
        "franchise (DA)", max_digits=8, decimal_places=2, null=True, blank=True,
        help_text="Ex. : 2 000 DA sur Confort, 0 sur Prestige.",
    )
    is_featured = models.BooleanField("mise en avant", default=False, help_text="Marquée « populaire ».")
    is_active = models.BooleanField("actif", default=True)

    class Meta:
        verbose_name = "formule de protection"
        verbose_name_plural = "formules de protection"
        ordering = ["price"]

    def __str__(self):
        return self.get_name_display()
