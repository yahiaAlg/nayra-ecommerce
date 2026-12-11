from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from core.constants import (
    DEFAULT_EXPRESS_SHIPPING_SURCHARGE,
    DEFAULT_FREE_SHIPPING_THRESHOLD,
    DEFAULT_RETURN_WINDOW_DAYS,
    DEFAULT_STANDARD_SHIPPING_FEE,
    wilaya_choices,
)


class Wilaya(models.Model):
    """
    Une wilaya algérienne et source unique de vérité de tous les menus
    « quelle wilaya ? » : Address, Order.delivery_wilaya, Store, CompanyInfo,
    ShippingZone et VATRate puisent leurs choix dans cette table via
    core.constants.wilaya_choices.

    `is_active` retire une wilaya des menus sans la supprimer : les commandes
    existantes continuent de résoudre son nom, mais personne ne peut la
    choisir au paiement.
    """

    code = models.CharField(
        "code", max_length=2, unique=True,
        help_text="Code officiel à 2 chiffres (01-58) utilisé par les transporteurs.",
    )
    name = models.CharField("nom", max_length=100, help_text="Nom affiché dans les menus.")
    is_active = models.BooleanField(
        "active", default=True,
        help_text="Décochez pour retirer cette wilaya de tous les menus sans la supprimer "
                  "(les commandes existantes gardent son nom).",
    )

    class Meta:
        verbose_name = "wilaya"
        verbose_name_plural = "wilayas"
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} - {self.name}"


class Language(models.Model):
    """Une langue d'interface proposée dans Compte > Préférences. Une table
    plutôt qu'une constante : on l'ajoute ou la retire dès que ses
    traductions sont prêtes, sans attendre une mise en production."""

    code = models.CharField("code", max_length=5, unique=True, help_text="Ex. : « fr », « ar », « kab ».")
    name = models.CharField("nom", max_length=100, help_text="Nom affiché dans le sélecteur, dans cette langue.")
    is_active = models.BooleanField("active", default=True)
    sort_order = models.PositiveSmallIntegerField(
        "ordre", default=0, help_text="Les plus petits nombres apparaissent en premier."
    )

    class Meta:
        verbose_name = "langue"
        verbose_name_plural = "langues"
        ordering = ["sort_order", "code"]

    def __str__(self):
        return f"{self.name} ({self.code})"


class CheckoutSettings(models.Model):
    """
    Singleton : règles de paiement (seuils et frais de livraison) et routes de
    paiement en ligne ouvertes.

    Le seuil de livraison gratuite est calibré sur le catalogue : s'il est
    trop bas, toutes les commandes sont livrées gratuitement et les tarifs
    deviennent décoratifs. Il se corrige dans l'admin, pas dans le code.

    `card_payments_enabled` est l'interrupteur de la route CIB / Edahabia.
    L'intégration Chargily reste câblée derrière (orders/chargily.py) : la
    réactiver, une fois le compte approuvé et les clés dans `.env`, est une
    simple case à cocher.
    """

    free_shipping_threshold = models.DecimalField(
        "seuil de livraison gratuite (DA)", max_digits=12, decimal_places=2,
        default=DEFAULT_FREE_SHIPPING_THRESHOLD,
        help_text="Les commandes dont le sous-total atteint ce seuil sont livrées gratuitement, "
                  "quel que soit le mode de livraison.",
    )
    standard_shipping_fee = models.DecimalField(
        "frais de livraison standard (DA)", max_digits=10, decimal_places=2,
        default=DEFAULT_STANDARD_SHIPPING_FEE,
        help_text="Frais de livraison à domicile pour les wilayas sans zone de livraison propre.",
    )
    express_shipping_surcharge = models.DecimalField(
        "supplément express (DA)", max_digits=10, decimal_places=2,
        default=DEFAULT_EXPRESS_SHIPPING_SURCHARGE,
        help_text="Ajouté aux frais à domicile pour la livraison express. Jamais facturé sur une commande à livraison gratuite.",
    )

    card_payments_enabled = models.BooleanField(
        "paiement par carte CIB / Edahabia activé", default=False,
        help_text="Désactivé tant que Chargily n'a pas vérifié le compte et que CHARGILY_KEY / CHARGILY_SECRET "
                  "ne sont pas renseignées. Tant que c'est désactivé, l'option est grisée au paiement et "
                  "refusée côté serveur.",
    )
    card_payments_unavailable_note = models.CharField(
        "message carte indisponible", max_length=255, blank=True,
        default="Le paiement par carte sera bientôt disponible — choisissez l'une des options ci-dessous.",
        help_text="Affiché sous l'option carte grisée.",
    )

    return_window_days = models.PositiveSmallIntegerField(
        "délai de retour (jours)", default=DEFAULT_RETURN_WINDOW_DAYS,
        validators=[MinValueValidator(1), MaxValueValidator(90)],
        help_text="Nombre de jours après l'étape « Livrée » pendant lesquels une cliente peut demander un retour (BR-RET-01). "
                  "Modifier ce délai ne change pas les demandes déjà déposées.",
    )

    updated_at = models.DateTimeField("mis à jour le", auto_now=True)

    class Meta:
        verbose_name = "paramètres de paiement"
        verbose_name_plural = "paramètres de paiement"

    def __str__(self):
        return "Paramètres de paiement"

    def save(self, *args, **kwargs):
        self.pk = 1  # singleton
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        # Singleton : configuration, pas une donnée supprimable.
        pass

    @classmethod
    def get_solo(cls):
        obj, created = cls.objects.get_or_create(pk=1)
        if created:
            obj.refresh_from_db()  # les défauts flottants (19.00) redeviennent des Decimal : jamais float × Decimal
        return obj

    @classmethod
    def get_safe(cls):
        """get_solo(), mais utilisable avant que la table n'existe (migrate
        sur base vide, check). Renvoie une instance non enregistrée avec les
        valeurs par défaut plutôt que de lever une exception."""
        try:
            return cls.get_solo()
        except Exception:
            return cls()


class CompanyInfo(models.Model):
    """
    Singleton : identité légale de l'entreprise (RC, NIF / TVA, banque) pour
    les factures, confirmations et pieds de page légaux. `trade_name` est la
    source unique du nom de marque affiché partout (context processor
    site_identity) : renommer l'entreprise ne demande aucun changement de code.
    """

    legal_name = models.CharField("raison sociale", max_length=255, help_text="Dénomination légale enregistrée.")
    trade_name = models.CharField(
        "nom commercial", max_length=255, blank=True,
        help_text="Nom de marque public affiché partout (en-tête, pied de page, titres, factures).",
    )
    tagline = models.CharField(
        "accroche", max_length=255, blank=True,
        help_text="Courte ligne de marque utilisée dans les méta-descriptions et le pied de page.",
    )
    registration_number = models.CharField("numéro RC", max_length=100, help_text="Registre de Commerce.")
    vat_number = models.CharField("NIF / TVA", max_length=50)

    street = models.CharField("rue", max_length=255)
    city = models.CharField("commune", max_length=100, help_text="Commune / ville.")
    postal_code = models.CharField("code postal", max_length=20, help_text="Code postal algérien à 5 chiffres.")
    wilaya = models.CharField("wilaya", max_length=2, choices=wilaya_choices, default="16")

    email = models.EmailField("e-mail")
    phone = models.CharField("téléphone", max_length=30)
    website = models.URLField("site web", blank=True)

    bank_name = models.CharField("banque", max_length=150, blank=True)
    iban = models.CharField("IBAN", max_length=34, blank=True)
    bic_swift = models.CharField("BIC / SWIFT", max_length=11, blank=True)

    # -- Compte de réception des ventes (montré à la cliente) ---------------
    # Distinct du bloc bancaire ci-dessus (identité imprimée sur les factures).
    # Ce sont les coordonnées de *destination* qu'une cliente BaridiMob / CCP
    # saisit dans son application ; elles s'affichent sur la page de paiement
    # et dans l'e-mail d'instructions. Vide par défaut : l'option BaridiMob
    # reste masquée tant qu'un RIP ou un CCP n'est pas renseigné.
    sales_account_holder = models.CharField(
        "titulaire du compte de ventes", max_length=255, blank=True,
        help_text="Nom du titulaire, exactement tel que l'expéditrice le verra.",
    )
    sales_bank_name = models.CharField(
        "banque du compte de ventes", max_length=150, blank=True,
        help_text="Banque ou institution (ex. : Algérie Poste, BNA).",
    )
    sales_rip = models.CharField(
        "RIP de ventes (BaridiMob)", max_length=25, blank=True,
        help_text="RIP à 20 chiffres pour les virements BaridiMob. Affiché au paiement.",
    )
    sales_ccp_number = models.CharField(
        "numéro CCP de ventes", max_length=25, blank=True,
        help_text="Numéro de compte CCP avec sa clé à 2 chiffres (ex. : 1234567 89).",
    )
    sales_payment_email = models.EmailField(
        "e-mail des justificatifs", blank=True,
        help_text="Où envoyer le justificatif si le téléversement échoue. "
                  "Par défaut settings.ADMIN_NOTIFICATION_EMAIL.",
    )
    sales_payment_note = models.TextField(
        "note de paiement", blank=True,
        help_text="Instructions supplémentaires sous les coordonnées (ex. : référence à indiquer sur le virement).",
    )
    logo = models.ImageField("logo", upload_to="company/", blank=True, null=True)
    instagram_url = models.URLField("Instagram", blank=True)
    youtube_url = models.URLField("YouTube", blank=True)
    facebook_url = models.URLField("Facebook", blank=True)
    twitter_url = models.URLField("X (Twitter)", blank=True)
    invoice_footer_note = models.TextField(
        "note de bas de facture", blank=True,
        help_text="Texte libre imprimé en bas des factures et reçus (mentions légales).",
    )
    default_currency = models.CharField("devise", max_length=3, default="DZD")
    default_vat_rate = models.DecimalField(
        "taux de TVA par défaut (%)", max_digits=5, decimal_places=2, default=19.00,
        help_text="Taux de repli (taux normal algérien : 19 %) quand la wilaya de destination n'a pas de ligne TVA.",
    )
    updated_at = models.DateTimeField("mis à jour le", auto_now=True)

    class Meta:
        verbose_name = "informations de l'entreprise"
        verbose_name_plural = "informations de l'entreprise"

    def __str__(self):
        return self.trade_name or self.legal_name

    def save(self, *args, **kwargs):
        self.pk = 1  # singleton
        super().save(*args, **kwargs)

    @property
    def has_sales_account(self):
        """Vrai dès qu'il existe un endroit où envoyer l'argent. Le paiement
        BaridiMob en dépend : proposer un virement sans RIP ni CCP bloquerait
        la commande à l'étape de paiement."""
        return bool(self.sales_rip or self.sales_ccp_number)

    @property
    def payment_proof_email(self):
        """Boîte affichée en secours (« si le téléversement échoue, envoyez-le
        ici »). Préfère l'adresse des ventes, retombe sur la boîte interne."""
        from django.conf import settings

        return self.sales_payment_email or settings.ADMIN_NOTIFICATION_EMAIL

    def delete(self, *args, **kwargs):
        # Singleton : configuration, pas une donnée supprimable.
        pass

    @classmethod
    def get_solo(cls):
        obj, created = cls.objects.get_or_create(
            pk=1,
            defaults={
                "legal_name": "NAYRA SARL",
                "trade_name": "NAYRA",
                "tagline": "La mode féminine pensée pour l'Algérie.",
                "registration_number": "À RENSEIGNER",
                "vat_number": "À RENSEIGNER",
                "street": "",
                "city": "",
                "postal_code": "",
                "email": "contact@nayra.dz",
                "phone": "",
            },
        )
        if created:
            obj.refresh_from_db()  # défaut flottant 19.00 -> Decimal
        return obj


class VATRate(models.Model):
    """
    Taux de TVA par destination (BR-CHK-04 : la TVA se calcule sur
    sous-total − remise avec le taux de la wilaya de livraison). En pratique
    un seul taux national s'applique (CompanyInfo.default_vat_rate) et cette
    table reste vide ; une ligne n'existe que pour une wilaya à régime
    particulier (ex. allègements dans le sud).
    """

    wilaya = models.CharField("wilaya", max_length=2, choices=wilaya_choices, unique=True)
    rate_percent = models.DecimalField("taux (%)", max_digits=5, decimal_places=2, help_text="Ex. : 19,00 pour 19 %")
    is_active = models.BooleanField("actif", default=True)

    class Meta:
        verbose_name = "taux de TVA"
        verbose_name_plural = "taux de TVA"
        ordering = ["wilaya"]

    def __str__(self):
        return f"{self.get_wilaya_display()} - {self.rate_percent} %"


class ShippingZone(models.Model):
    """
    Tarif et délai de livraison par wilaya : les transporteurs facturent par
    wilaya (plus cher pour le sud) et annoncent un délai différent. Repli sur
    CheckoutSettings.standard_shipping_fee quand une wilaya n'a pas de ligne.

    `desk_fee` prend en charge le retrait en agence (stop desk), toujours
    moins cher que la livraison à domicile (`home_fee`).
    """

    wilaya = models.CharField("wilaya", max_length=2, choices=wilaya_choices, unique=True)
    home_fee = models.DecimalField(
        "frais à domicile (DA)", max_digits=10, decimal_places=2,
        help_text="Coût de la livraison à l'adresse de la cliente.",
    )
    desk_fee = models.DecimalField(
        "frais stop desk (DA)", max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Coût du retrait en agence du transporteur. Laisser vide si le stop desk n'est pas proposé.",
    )
    delivery_days_min = models.PositiveSmallIntegerField("délai min. (jours)", default=2)
    delivery_days_max = models.PositiveSmallIntegerField("délai max. (jours)", default=5)
    is_active = models.BooleanField(
        "active", default=True,
        help_text="Décochez pour ne plus livrer cette wilaya sans supprimer son tarif.",
    )

    class Meta:
        verbose_name = "zone de livraison"
        verbose_name_plural = "zones de livraison"
        ordering = ["wilaya"]

    def __str__(self):
        return f"{self.get_wilaya_display()} - {self.home_fee} DA"

    @property
    def delivery_estimate(self):
        if self.delivery_days_min == self.delivery_days_max:
            return f"{self.delivery_days_min} jours"
        return f"{self.delivery_days_min}-{self.delivery_days_max} jours"
