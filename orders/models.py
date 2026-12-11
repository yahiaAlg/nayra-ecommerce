import os
from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from core.constants import wilaya_choices

# Les justificatifs de paiement sont le seul endroit où une visiteuse anonyme
# peut déposer un fichier sur notre disque : l'ensemble accepté est donc
# volontairement minuscule — ce qu'une application bancaire produit (capture
# d'écran) ou exporte (reçu PDF). Le plafond est large pour une capture de
# téléphone mais trop bas pour servir de stockage gratuit.
PAYMENT_PROOF_EXTENSIONS = (".pdf", ".jpg", ".jpeg", ".png", ".webp")
PAYMENT_PROOF_CONTENT_TYPES = (
    "application/pdf", "image/jpeg", "image/png", "image/webp",
)
PAYMENT_PROOF_MAX_BYTES = 10 * 1024 * 1024  # 10 Mo


def validate_payment_proof(upload):
    """
    Refuse tout ce qui n'est pas un petit PDF ou une image (BR-PAY-05).
    L'extension ET le type de contenu déclaré sont contrôlés : aucun n'est
    fiable seul, mais exiger les deux bloque l'exécutable ou l'archive
    renommé en .png, le risque réaliste ici.
    """
    extension = os.path.splitext(upload.name)[1].lower()
    if extension not in PAYMENT_PROOF_EXTENSIONS:
        raise ValidationError(
            "Téléversez un PDF ou une image (%(allowed)s). Les fichiers « %(ext)s » ne sont pas acceptés.",
            params={"allowed": ", ".join(PAYMENT_PROOF_EXTENSIONS), "ext": extension or "inconnu"},
        )
    content_type = getattr(upload, "content_type", None)
    if content_type and content_type not in PAYMENT_PROOF_CONTENT_TYPES:
        raise ValidationError("Ce fichier ne ressemble pas à un PDF ou à une image.")
    if upload.size and upload.size > PAYMENT_PROOF_MAX_BYTES:
        raise ValidationError(
            "Ce fichier fait %(size).1f Mo. Les justificatifs doivent faire moins de %(limit)s Mo.",
            params={"size": upload.size / (1024 * 1024), "limit": PAYMENT_PROOF_MAX_BYTES // (1024 * 1024)},
        )


class OrderStatus(models.TextChoices):
    PROCESSING = "processing", "En traitement"
    SHIPPED = "shipped", "Expédiée"
    DELIVERED = "delivered", "Livrée"
    CANCELLED = "cancelled", "Annulée"


class DeliveryMethod(models.TextChoices):
    STANDARD = "standard", "À domicile"
    EXPRESS = "express", "Livraison express"
    DESK = "desk", "Retrait en agence (stop desk)"


class PaymentMethod(models.TextChoices):
    CIB = "cib", "Carte CIB / Edahabia"
    BARIDIMOB = "baridimob", "BaridiMob / CCP / Virement"
    MANUAL = "manual", "Commande manuelle (paiement à la livraison / virement)"


class PaymentState(models.TextChoices):
    """
    Où en est une commande dans son cycle de règlement, suivi séparément de
    OrderStatus car les deux répondent à des questions différentes :
    OrderStatus concerne l'exécution (est-elle expédiée ?), celui-ci l'argent
    (a-t-on été payés ?). Une commande peut être « En traitement » alors que
    son paiement attend encore un justificatif.

    Deux routes de règlement partagent ce champ :
    - BaridiMob (virement prouvé par un téléversement, vérifié par une
      personne) : AWAITING_PROOF -> UNDER_REVIEW -> CONFIRMED / REJECTED
      (REJECTED ré-ouvre le téléversement — voir Order.can_upload_payment_proof).
    - CIB / Edahabia (paiement carte en temps réel via la page hébergée
      Chargily, réglé par webhook) : PENDING -> CONFIRMED / FAILED / CANCELED /
      EXPIRED (les trois derniers ré-ouvrent le paiement — voir
      Order.can_retry_card_payment).
    NOT_REQUIRED couvre la commande manuelle, qui ne se règle jamais via le site.
    """

    NOT_REQUIRED = "not_required", "Aucun paiement en ligne"
    AWAITING_PROOF = "awaiting_proof", "Justificatif attendu"
    UNDER_REVIEW = "under_review", "Justificatif en cours de vérification"
    PENDING = "pending", "Paiement par carte en attente"
    CONFIRMED = "confirmed", "Paiement confirmé"
    REJECTED = "rejected", "Justificatif refusé"
    FAILED = "failed", "Paiement par carte échoué"
    CANCELED = "canceled", "Paiement par carte annulé"
    EXPIRED = "expired", "Paiement expiré"


class PaymentProofStatus(models.TextChoices):
    PENDING = "pending", "En attente de vérification"
    CONFIRMED = "confirmed", "Confirmé"
    REJECTED = "rejected", "Refusé"


class ShipmentStage(models.TextChoices):
    ORDER_PLACED = "order_placed", "Commande passée"
    PREPARATION = "preparation", "En préparation"
    QUALITY_CHECK = "quality_check", "Contrôle qualité"
    SHIPPED = "shipped", "Expédiée"
    OUT_FOR_DELIVERY = "out_for_delivery", "En cours de livraison"
    DELIVERED = "delivered", "Livrée"


class Order(models.Model):
    """
    Un achat confirmé — immuable une fois passé, sauf `status`, `payment_state`
    et les lignes ShipmentEvent (BR-ORD-02). Chaque champ de contact, d'adresse
    et de prix est un instantané en écriture unique pris au paiement
    (BR-ORD-01), indépendant des modifications ultérieures de l'adresse
    enregistrée, du profil ou du catalogue vivant. L'adresse de livraison est
    intégrée (pas une FK vers accounts.Address) : modifier ou supprimer une
    adresse enregistrée ne peut jamais altérer une commande passée.
    """

    reference = models.CharField("référence", max_length=20, unique=True, editable=False, help_text="Ex. : NAY-2026-0847")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="orders", verbose_name="cliente",
    )
    guest_email = models.EmailField("e-mail invitée", blank=True)
    guest_name = models.CharField("nom invitée", max_length=150, blank=True)
    guest_phone = models.CharField("téléphone invitée", max_length=30, blank=True)
    status = models.CharField("statut", max_length=20, choices=OrderStatus.choices, default=OrderStatus.PROCESSING)

    # -- Paiement, étape 1 : Coordonnées --
    contact_first_name = models.CharField("prénom", max_length=100)
    contact_last_name = models.CharField("nom", max_length=100)
    contact_email = models.EmailField("e-mail")
    contact_phone = models.CharField("téléphone", max_length=30)

    # -- Paiement, étape 2 : Livraison (instantané intégré — BR-CHK-07) --
    delivery_street = models.CharField("adresse de livraison", max_length=255)
    delivery_city = models.CharField("commune", max_length=100)
    delivery_postal_code = models.CharField("code postal", max_length=20)
    delivery_wilaya = models.CharField("wilaya", max_length=2, choices=wilaya_choices)
    delivery_method = models.CharField(
        "mode de livraison", max_length=20, choices=DeliveryMethod.choices, default=DeliveryMethod.STANDARD
    )

    # -- Paiement, étape 3 : Paiement --
    payment_method = models.CharField("mode de paiement", max_length=20, choices=PaymentMethod.choices)
    save_payment_method = models.BooleanField("mémoriser ce mode de paiement", default=True)
    # État de règlement, fixé d'après payment_method au placement par
    # orders.signals.initialise_payment_state et ne progresse que par le dépôt
    # ou la revue d'un justificatif, ou par le webhook. Volontairement *hors*
    # de l'instantané BR-ORD-01 : c'est le cycle de vie du paiement.
    payment_state = models.CharField(
        "état du paiement", max_length=20, choices=PaymentState.choices, default=PaymentState.NOT_REQUIRED
    )

    # -- Chargily Pay (CIB / Edahabia) --
    # Renseignés dès que orders.chargily.create_checkout_for_order réussit,
    # depuis la vue de placement ou un nouvel essai sur la page de paiement.
    # `chargily_checkout_id` est ce que le `data.id` d'un webhook retrouve
    # (clé primaire de la transaction chez Chargily). `chargily_checkout_url`
    # est conservée pour reprendre le même paiement au lieu d'en créer un autre.
    chargily_checkout_id = models.CharField("identifiant de paiement Chargily", max_length=64, blank=True, db_index=True)
    chargily_checkout_url = models.URLField("lien de paiement Chargily", blank=True)

    # -- Instantané des prix (BR-CHK-06) --
    subtotal = models.DecimalField("sous-total (DA)", max_digits=10, decimal_places=2)
    shipping_cost = models.DecimalField("livraison (DA)", max_digits=10, decimal_places=2, default=0)
    vat_amount = models.DecimalField("TVA (DA)", max_digits=10, decimal_places=2, default=0)
    discount_amount = models.DecimalField("remise (DA)", max_digits=10, decimal_places=2, default=0)
    total = models.DecimalField("total (DA)", max_digits=10, decimal_places=2)
    promo_code = models.ForeignKey(
        "cart.PromoCode", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="orders", verbose_name="code promo",
    )
    installment_plan = models.ForeignKey(
        "programs.InstallmentPlan", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="orders", verbose_name="paiement échelonné",
    )
    protection_tier = models.ForeignKey(
        "programs.ProtectionTier", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="orders", verbose_name="protection NAYRA",
    )

    placed_at = models.DateTimeField("passée le", auto_now_add=True)
    updated_at = models.DateTimeField("mise à jour le", auto_now=True)
    cancelled_at = models.DateTimeField("annulée le", null=True, blank=True)

    class Meta:
        verbose_name = "commande"
        verbose_name_plural = "commandes"
        ordering = ["-placed_at"]

    def __str__(self):
        return self.reference

    def clean(self):
        if not self.user_id and not self.guest_email:
            raise ValidationError("Une commande invitée doit enregistrer un e-mail de contact (BR-ORD-04).")

    def recompute_total(self, save=False):
        """BR-CHK-06 : Total = Sous-total − Remise + Livraison + TVA."""
        self.total = self.subtotal - self.discount_amount + self.shipping_cost + self.vat_amount
        if save:
            self.save(update_fields=["total"])
        return self.total

    @staticmethod
    def next_reference():
        """NAY-{AAAA}-{NNNN}, séquentielle par année (BR-ORD-06)."""
        year = date.today().year
        prefix = f"NAY-{year}-"
        last = Order.objects.filter(reference__startswith=prefix).order_by("-reference").first()
        seq = int(last.reference.rsplit("-", 1)[-1]) + 1 if last else 1
        return f"{prefix}{seq:04d}"

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = self.next_reference()
        super().save(*args, **kwargs)

    @property
    def requires_payment_proof(self):
        """Seule la méthode par virement se règle par justificatif téléversé."""
        return self.payment_method == PaymentMethod.BARIDIMOB

    @property
    def can_upload_payment_proof(self):
        """
        Le formulaire de téléversement accepte-t-il un (nouveau) justificatif ?
        Ouvert tant qu'un premier justificatif est attendu et ré-ouvert après un
        refus (montant erroné, capture illisible : la cliente peut corriger et
        renvoyer). Fermé dès qu'un justificatif est en cours de vérification
        (pas de doublons dans la file) ou confirmé, et sur une commande annulée.
        """
        return (
            self.requires_payment_proof
            and self.status != OrderStatus.CANCELLED
            and self.payment_state in (PaymentState.AWAITING_PROOF, PaymentState.REJECTED)
        )

    @property
    def latest_payment_proof(self):
        return self.payment_proofs.first()  # PaymentProof.Meta classe du plus récent au plus ancien

    @property
    def uses_card_gateway(self):
        """Seule CIB / Edahabia se règle via la page hébergée Chargily."""
        return self.payment_method == PaymentMethod.CIB

    @property
    def can_resume_card_checkout(self):
        """Miroir de can_retry_card_payment : un paiement vivant existe, il suffit d'y renvoyer."""
        return (
            self.uses_card_gateway
            and self.payment_state == PaymentState.PENDING
            and bool(self.chargily_checkout_url)
        )

    @property
    def can_retry_card_payment(self):
        """
        order_payment doit-elle (re)créer un paiement Chargily plutôt que
        reprendre celui qui existe ? Vrai après FAILED / CANCELED / EXPIRED
        (carte refusée, onglet fermé, délai écoulé : cas ordinaires) et vrai
        en PENDING sans URL stockée (la création au placement a elle-même
        échoué). Faux en PENDING *avec* URL (paiement vivant : on le reprend,
        on ne dépense pas un appel d'API pour en créer un second), faux une fois
        CONFIRMED, et faux sur une commande annulée (BR-PAY-07).
        """
        if not self.uses_card_gateway or self.status == OrderStatus.CANCELLED:
            return False
        if self.payment_state == PaymentState.PENDING:
            return not self.chargily_checkout_url
        return self.payment_state in (
            PaymentState.FAILED, PaymentState.CANCELED, PaymentState.EXPIRED,
        )

    # -- Retours (BR-RET-01) -------------------------------------------------------------------------------------
    @property
    def delivered_at(self):
        """
        Moment de l'étape « Livrée » (début du délai de retour). Une commande « Livrée » dont l'étape n'a pas de date
        (statut posé à la main) retombe sur `updated_at` plutôt que de bloquer la cliente sans issue.
        """
        if self.status != OrderStatus.DELIVERED:
            return None
        event = next((e for e in self.shipment_events.all() if e.stage == ShipmentStage.DELIVERED), None)
        if event is not None and event.occurred_at is not None and event.is_reached:
            return event.occurred_at
        return self.updated_at

    @property
    def return_deadline(self):
        """Dernier jour (date locale) où un retour peut être demandé, ou None tant que la commande n'est pas livrée."""
        from core.utils import get_return_window_days

        delivered = self.delivered_at
        if delivered is None:
            return None
        return timezone.localtime(delivered).date() + timedelta(days=get_return_window_days())

    @property
    def is_return_window_open(self):
        deadline = self.return_deadline
        return deadline is not None and timezone.localdate() <= deadline


def payment_proof_upload_to(instance, filename):
    """
    media/payment_proofs/<référence de commande>/<fichier>. Un dossier par
    référence (et non par date) rend l'admin praticable : rapprocher un
    virement, c'est ouvrir les justificatifs d'une commande, y compris les
    tentatives refusées.
    """
    return f"payment_proofs/{instance.order.reference}/{filename}"


class PaymentProof(models.Model):
    """
    Preuve qu'une cliente a envoyé un virement BaridiMob / CCP / bancaire,
    retenue pour confirmation manuelle par l'administration.

    Poignée de main nécessaire car aucune passerelle n'est dans le périmètre
    de cette route : la cliente paie hors site sur le compte de
    core.CompanyInfo, téléverse le reçu ici, et payment_state passe de
    AWAITING_PROOF à UNDER_REVIEW. Un administrateur confirme ou refuse
    (CONFIRMED, ou REJECTED ré-ouvrant le téléversement), avec un e-mail à
    chaque étape. Rien ne se confirme automatiquement : une capture d'écran
    n'est pas un règlement. Les lignes sont conservées même refusées (audit).
    """

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="payment_proofs", verbose_name="commande")
    file = models.FileField(
        "fichier", upload_to=payment_proof_upload_to, validators=[validate_payment_proof],
        help_text="Capture d'écran ou reçu PDF du virement (PDF, JPG, PNG ou WEBP).",
    )
    original_filename = models.CharField("nom du fichier d'origine", max_length=255, blank=True, editable=False)
    # Déclarés par l'expéditrice, jamais tenus pour vrais : ils servent à
    # rapprocher la déclaration du relevé bancaire, partie lente du rapprochement.
    amount_declared = models.DecimalField(
        "montant déclaré (DA)", max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Montant que la cliente dit avoir viré, en DA.",
    )
    transaction_reference = models.CharField(
        "référence de transaction", max_length=100, blank=True,
        help_text="Référence du virement affichée dans l'application bancaire de la cliente.",
    )
    sender_note = models.TextField("message de la cliente", blank=True, help_text="Message facultatif de la cliente.")
    status = models.CharField(
        "statut", max_length=20, choices=PaymentProofStatus.choices, default=PaymentProofStatus.PENDING
    )
    review_note = models.TextField(
        "note de vérification", blank=True,
        help_text="Affichée telle quelle à la cliente en cas de refus — dites ce qu'il faut corriger.",
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="reviewed_payment_proofs", verbose_name="vérifié par",
    )
    reviewed_at = models.DateTimeField("vérifié le", null=True, blank=True)
    uploaded_at = models.DateTimeField("téléversé le", auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at"]
        verbose_name = "justificatif de paiement"
        verbose_name_plural = "justificatifs de paiement"

    def __str__(self):
        return f"{self.order.reference} — {self.get_status_display()}"

    def clean(self):
        # BR-PAY-06 : un refus porte une note, montrée telle quelle à la cliente (« dites ce qu'il faut corriger »).
        if self.status == PaymentProofStatus.REJECTED and not (self.review_note or "").strip():
            raise ValidationError({"review_note": "Indiquez ce que la cliente doit corriger : la note lui est envoyée telle quelle."})

    def save(self, *args, **kwargs):
        if self.file and not self.original_filename:
            # upload_to peut renommer en cas de collision ; on garde ce que la
            # cliente a envoyé pour que l'admin voie le même nom de fichier.
            self.original_filename = os.path.basename(self.file.name)[:255]
        super().save(*args, **kwargs)

    @property
    def is_pdf(self):
        return self.file.name.lower().endswith(".pdf")


class OrderItem(models.Model):
    """
    Instantané en écriture unique d'une ligne achetée (BR-ORD-01) — id produit,
    nom, prix unitaire et options choisies sont stockés ici, jamais recalculés
    plus tard depuis le catalogue courant ni en analysant un nom d'affichage.
    """

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items", verbose_name="commande")
    product = models.ForeignKey(
        "catalog.Product", on_delete=models.SET_NULL, null=True, related_name="order_items", verbose_name="produit"
    )
    product_name_snapshot = models.CharField("nom du produit (instantané)", max_length=200)
    unit_price_snapshot = models.DecimalField("prix unitaire (instantané, DA)", max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField("quantité", default=1)
    selected_options_snapshot = models.JSONField(
        "options choisies (instantané)", default=dict, blank=True,
        help_text="{'color': ..., 'size': ..., 'options': [...]}",
    )

    class Meta:
        verbose_name = "ligne de commande"
        verbose_name_plural = "lignes de commande"
        ordering = ["id"]

    def __str__(self):
        return f"{self.quantity} x {self.product_name_snapshot} ({self.order.reference})"

    @property
    def line_total(self):
        return self.unit_price_snapshot * self.quantity

    # -- Retours (BR-RET-02 / 03) --------------------------------------------------------------------------------
    @property
    def is_customised(self):
        """Pièce personnalisée : au moins une option payante dans l'instantané (le delta y est un texte — P1)."""
        options = (self.selected_options_snapshot or {}).get("options") or []
        return any(Decimal(str(o.get("price_delta") or "0")) != 0 for o in options)

    @property
    def is_returnable_line(self):
        """Vêtement ou accessoire non personnalisé, dont le produit (s'il existe encore) n'est pas marqué non retournable."""
        if self.is_customised:
            return False
        return self.product is None or self.product.is_returnable

    @property
    def returned_quantity(self):
        """Unités déjà engagées dans un retour vivant ou terminé (refusé et annulé libèrent leurs unités)."""
        used = self.return_items.filter(return_request__status__in=ReturnStatus.CONSUMING).aggregate(n=models.Sum("quantity"))["n"]
        return used or 0

    @property
    def returnable_quantity(self):
        return max(self.quantity - self.returned_quantity, 0) if self.is_returnable_line else 0


class ShipmentEvent(models.Model):
    """Une étape de la chronologie d'expédition d'une commande (six par commande)."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="shipment_events", verbose_name="commande")
    stage = models.CharField("étape", max_length=30, choices=ShipmentStage.choices)
    carrier = models.CharField("transporteur", max_length=100, blank=True)
    tracking_number = models.CharField("numéro de suivi", max_length=100, blank=True)
    note = models.CharField(
        "note", max_length=255, blank=True,
        help_text="Message facultatif affiché à la cliente sur cette étape du suivi et dans l'e-mail de mise à jour.",
    )
    occurred_at = models.DateTimeField(
        "date et heure", null=True, blank=True, help_text="Vide tant que l'étape est en attente."
    )
    is_complete = models.BooleanField("terminée", default=False)
    sort_order = models.PositiveIntegerField("ordre", default=0)

    class Meta:
        verbose_name = "étape d'expédition"
        verbose_name_plural = "étapes d'expédition"
        ordering = ["sort_order", "id"]
        constraints = [
            models.UniqueConstraint(fields=["order", "stage"], name="unique_stage_per_order"),
        ]

    def __str__(self):
        state = "terminée" if self.is_complete else "en attente"
        return f"{self.order.reference} - {self.get_stage_display()} ({state})"

    @property
    def is_reached(self):
        """
        Une étape a eu lieu dès qu'elle est cochée OU qu'elle porte une
        date/heure qui n'est pas dans le futur (une date future est un
        calendrier, pas un événement).
        """
        return self.is_complete or (self.occurred_at is not None and self.occurred_at <= timezone.now())


def latest_reached_event(events):
    """L'étape atteinte (après « Commande passée ») de date/heure la plus récente
    (égalité : la plus avancée), ou None."""
    epoch = datetime(1970, 1, 1, tzinfo=dt_timezone.utc)
    reached = [e for e in events if e.is_reached]
    # « Commande passée » est le point de départ, pas une progression : elle ne
    # compte que si rien de plus avancé n'a été atteint.
    later = [e for e in reached if e.stage != ShipmentStage.ORDER_PLACED]
    reached = later or reached
    return max(reached, key=lambda e: (e.occurred_at or epoch, e.sort_order, e.pk), default=None)


# ---------------------------------------------------------------------------------------------------------------------
# Retours et remboursements (extension — voir SPEC_DELTA.md). Un retour ne modifie jamais la commande : il ajoute ses
# propres enregistrements (BR-RET-12).
# ---------------------------------------------------------------------------------------------------------------------

class ReturnStatus(models.TextChoices):
    REQUESTED = "requested", "Demandé"
    APPROVED = "approved", "Approuvé"
    RECEIVED = "received", "Reçu"
    REFUNDED = "refunded", "Remboursé"
    REJECTED = "rejected", "Refusé"
    CANCELLED = "cancelled", "Annulé"


# Un seul dictionnaire explicite enum -> classe de badge, qui réutilise les quatre modificateurs de commande
# (design system, « Return Status → Badge »). Jamais un {% if %} ni une transformation de chaîne.
RETURN_STATUS_BADGE_CLASSES = {
    ReturnStatus.REQUESTED: "processing",
    ReturnStatus.APPROVED: "shipped",
    ReturnStatus.RECEIVED: "shipped",
    ReturnStatus.REFUNDED: "delivered",
    ReturnStatus.REJECTED: "cancelled",
    ReturnStatus.CANCELLED: "cancelled",
}

# BR-RET-06 : les statuts n'avancent que vers l'avant ; refusé, annulé et remboursé sont définitifs.
RETURN_TRANSITIONS = {
    ReturnStatus.REQUESTED: (ReturnStatus.APPROVED, ReturnStatus.REJECTED, ReturnStatus.CANCELLED),
    ReturnStatus.APPROVED: (ReturnStatus.RECEIVED, ReturnStatus.CANCELLED),
    ReturnStatus.RECEIVED: (ReturnStatus.REFUNDED, ReturnStatus.REJECTED),
    ReturnStatus.REFUNDED: (),
    ReturnStatus.REJECTED: (),
    ReturnStatus.CANCELLED: (),
}
# Statuts « vivants » (à traiter) et statuts qui consomment les unités d'une ligne (BR-RET-02 : refusé / annulé les libèrent).
ReturnStatus.OPEN = (ReturnStatus.REQUESTED, ReturnStatus.APPROVED, ReturnStatus.RECEIVED)
ReturnStatus.CONSUMING = (ReturnStatus.REQUESTED, ReturnStatus.APPROVED, ReturnStatus.RECEIVED, ReturnStatus.REFUNDED)
ReturnStatus.FINAL = (ReturnStatus.REFUNDED, ReturnStatus.REJECTED, ReturnStatus.CANCELLED)


class ReturnReason(models.TextChoices):
    SIZE = "size", "La taille ne convient pas"
    DEFECT = "defect", "Article défectueux ou abîmé"
    NOT_AS_DESCRIBED = "not_as_described", "Ne correspond pas à la description"
    CHANGED_MIND = "changed_mind", "J'ai changé d'avis"
    OTHER = "other", "Autre motif"


# BR-RET-08 : motifs imputables au vendeur (défaut, erreur) — livraison d'origine remboursée, retour à notre charge.
SELLER_SIDE_REASONS = (ReturnReason.DEFECT, ReturnReason.NOT_AS_DESCRIBED)


class ItemCondition(models.TextChoices):
    GOOD = "good", "Reçu en bon état"
    DAMAGED = "damaged", "Abîmé ou non conforme"


class RefundMethod(models.TextChoices):
    BANK_TRANSFER = "bank_transfer", "Virement bancaire"
    CCP = "ccp", "CCP / BaridiMob"
    CASH_STORE = "cash_store", "Espèces en magasin"


def return_photo_upload_to(instance, filename):
    """media/return_photos/<référence du retour>/<fichier> — même rangement que les justificatifs de paiement."""
    return f"return_photos/{instance.reference}/{filename}"


class ReturnRequest(models.Model):
    """
    Demande de retour d'une commande livrée (BR-RET-*). Le contact est un instantané en écriture unique pris à la
    demande (copié de la commande) : l'e-mail de la cliente ou son profil peuvent changer, le retour garde celui
    auquel il a été promis. La commande n'est jamais modifiée par un retour.
    """

    reference = models.CharField("référence", max_length=20, unique=True, editable=False, help_text="Ex. : RET-2026-0007")
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="returns", verbose_name="commande")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="return_requests", verbose_name="cliente",
    )
    contact_first_name = models.CharField("prénom", max_length=100)
    contact_last_name = models.CharField("nom", max_length=100)
    contact_email = models.EmailField("e-mail")
    contact_phone = models.CharField("téléphone", max_length=30)

    status = models.CharField("statut", max_length=20, choices=ReturnStatus.choices, default=ReturnStatus.REQUESTED)
    reason = models.CharField("motif", max_length=20, choices=ReturnReason.choices)
    comment = models.TextField("commentaire de la cliente", blank=True)
    photo = models.FileField(
        "photo du défaut", upload_to=return_photo_upload_to, blank=True, validators=[validate_payment_proof],
        help_text="Facultative, proposée pour un article défectueux (PDF, JPG, PNG ou WEBP — 10 Mo max).",
    )

    # Estimation du remboursement, figée à la demande par build_return_pricing (BR-RET-05) : l'aperçu montré à la cliente
    # et le plafond de l'enregistrement du remboursement sont le même calcul.
    items_amount = models.DecimalField("montant des articles (DA)", max_digits=10, decimal_places=2, default=0)
    shipping_amount = models.DecimalField("livraison remboursable (DA)", max_digits=10, decimal_places=2, default=0)

    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="reviewed_returns", verbose_name="décision prise par",
    )
    reviewed_at = models.DateTimeField("décision le", null=True, blank=True)
    decision_note = models.TextField(
        "note de décision", blank=True,
        help_text="Affichée telle quelle à la cliente. Obligatoire pour un refus ; pour une approbation, "
                  "indiquez comment renvoyer l'article.",
    )
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="received_returns", verbose_name="réception enregistrée par",
    )
    received_at = models.DateTimeField("reçu le", null=True, blank=True)
    refunded_at = models.DateTimeField("remboursé le", null=True, blank=True)
    cancelled_at = models.DateTimeField("annulé le", null=True, blank=True)
    created_at = models.DateTimeField("demandé le", auto_now_add=True)
    updated_at = models.DateTimeField("mis à jour le", auto_now=True)

    # Champs en écriture unique (BR-RET-07).
    WRITE_ONCE = (
        "reference", "order_id", "user_id", "contact_first_name", "contact_last_name", "contact_email",
        "contact_phone", "reason", "comment", "items_amount", "shipping_amount",
    )

    class Meta:
        verbose_name = "retour"
        verbose_name_plural = "retours"
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.reference

    @staticmethod
    def next_reference():
        """RET-{AAAA}-{NNNN}, séquentielle par année."""
        prefix = f"RET-{date.today().year}-"
        last = ReturnRequest.objects.filter(reference__startswith=prefix).order_by("-reference").first()
        seq = int(last.reference.rsplit("-", 1)[-1]) + 1 if last else 1
        return f"{prefix}{seq:04d}"

    # -- Présentation ----------------------------------------------------------------------------------------------
    @property
    def badge_class(self):
        return RETURN_STATUS_BADGE_CLASSES[self.status]

    @property
    def contact_name(self):
        return f"{self.contact_first_name} {self.contact_last_name}".strip()

    @property
    def is_open(self):
        return self.status in ReturnStatus.OPEN

    @property
    def is_final(self):
        return self.status in ReturnStatus.FINAL

    @property
    def is_seller_side(self):
        return self.reason in SELLER_SIDE_REASONS

    @property
    def estimated_refund(self):
        return self.items_amount + self.shipping_amount

    @property
    def allowed_next_statuses(self):
        return RETURN_TRANSITIONS[self.status]

    def can_move_to(self, new_status):
        return new_status in RETURN_TRANSITIONS.get(self.status, ())

    @property
    def can_be_cancelled_by_customer(self):
        """Avant réception, la cliente peut renoncer ; ensuite le colis est chez nous."""
        return self.status in (ReturnStatus.REQUESTED, ReturnStatus.APPROVED)

    # -- Règles ----------------------------------------------------------------------------------------------------
    def clean(self):
        errors = {}
        # BR-RET-08 : un refus porte une note, montrée telle quelle à la cliente.
        if self.status == ReturnStatus.REJECTED and not (self.decision_note or "").strip():
            errors["decision_note"] = "Indiquez pourquoi le retour est refusé : la note est envoyée telle quelle à la cliente."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = self.next_reference()
        if not self._state.adding:
            row = ReturnRequest.objects.filter(pk=self.pk).first()
            if row is not None:
                # BR-RET-06 : jamais en arrière, jamais hors du graphe, jamais depuis un état définitif.
                if row.status != self.status and self.status not in RETURN_TRANSITIONS.get(row.status, ()):
                    raise ValidationError(
                        f"Un retour « {row.get_status_display()} » ne peut pas passer à « {self.get_status_display()} » (BR-RET-06)."
                    )
                # BR-RET-07 : instantanés en écriture unique.
                for field in self.WRITE_ONCE:
                    if getattr(row, field) != getattr(self, field):
                        raise ValidationError(f"« {field} » est en écriture unique (BR-RET-07).")
        super().save(*args, **kwargs)


class ReturnItem(models.Model):
    """Une ligne de commande (et une quantité) comprise dans un retour. Nom, prix et options sont des instantanés."""

    return_request = models.ForeignKey(ReturnRequest, on_delete=models.CASCADE, related_name="items", verbose_name="retour")
    order_item = models.ForeignKey(OrderItem, on_delete=models.PROTECT, related_name="return_items", verbose_name="ligne de commande")
    quantity = models.PositiveIntegerField("quantité")
    product_name_snapshot = models.CharField("nom du produit (instantané)", max_length=200)
    unit_price_snapshot = models.DecimalField("prix unitaire (instantané, DA)", max_digits=10, decimal_places=2)
    selected_options_snapshot = models.JSONField("options choisies (instantané)", default=dict, blank=True)
    refund_amount = models.DecimalField(
        "montant remboursable (DA)", max_digits=10, decimal_places=2,
        help_text="Prix payé pour ces unités, part de remise et TVA comprises (BR-RET-05).",
    )
    condition = models.CharField(
        "état à la réception", max_length=20, choices=ItemCondition.choices, blank=True,
        help_text="Renseigné à la réception. Seul « Reçu en bon état » remet l'article en stock (BR-RET-09).",
    )
    restocked_at = models.DateTimeField("remis en stock le", null=True, blank=True, editable=False)

    WRITE_ONCE = (
        "return_request_id", "order_item_id", "quantity", "product_name_snapshot", "unit_price_snapshot",
        "selected_options_snapshot", "refund_amount",
    )

    class Meta:
        verbose_name = "article retourné"
        verbose_name_plural = "articles retournés"
        ordering = ["id"]

    def __str__(self):
        return f"{self.quantity} x {self.product_name_snapshot} ({self.return_request.reference})"

    @property
    def should_restock(self):
        """BR-RET-09 : seulement « reçu en bon état », jamais pour un défaut, jamais deux fois, jamais sans produit."""
        return (
            self.condition == ItemCondition.GOOD
            and self.restocked_at is None
            and self.return_request.reason != ReturnReason.DEFECT
            and self.order_item.product_id is not None
        )

    def clean(self):
        errors = {}
        if self.order_item_id and self.return_request_id:
            if self.order_item.order_id != self.return_request.order_id:
                errors["order_item"] = "Cette ligne n'appartient pas à la commande du retour."
            elif self._state.adding:
                available = self.order_item.returnable_quantity
                if not self.order_item.is_returnable_line:
                    errors["order_item"] = "Cette pièce ne peut pas être retournée (personnalisée ou non retournable)."
                elif self.quantity > available:
                    errors["quantity"] = f"Il reste {available} unité(s) retournable(s) sur cette ligne."
        if self.quantity is not None and self.quantity < 1:
            errors["quantity"] = "La quantité doit être d'au moins 1."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if self._state.adding:
            self.full_clean(exclude=["condition"])
        else:
            row = ReturnItem.objects.filter(pk=self.pk).first()
            if row is not None:
                for field in self.WRITE_ONCE:
                    if getattr(row, field) != getattr(self, field):
                        raise ValidationError(f"« {field} » est en écriture unique (BR-RET-07).")
        super().save(*args, **kwargs)


class RefundRecord(models.Model):
    """
    Le remboursement d'un retour, enregistré par le personnel après l'avoir effectué hors site (virement, CCP, espèces
    en magasin) avec sa référence (BR-RET-10). Un seul par retour. Aucun remboursement automatique par carte.
    """

    return_request = models.OneToOneField(ReturnRequest, on_delete=models.PROTECT, related_name="refund", verbose_name="retour")
    amount = models.DecimalField("montant remboursé (DA)", max_digits=10, decimal_places=2)
    method = models.CharField("mode de remboursement", max_length=20, choices=RefundMethod.choices)
    reference = models.CharField(
        "référence du remboursement", max_length=100,
        help_text="Référence du virement / du versement CCP, ou numéro du reçu pour les espèces.",
    )
    paid_at = models.DateField("date du remboursement", default=date.today)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="recorded_refunds", verbose_name="enregistré par",
    )
    note = models.CharField("note interne", max_length=255, blank=True)
    created_at = models.DateTimeField("enregistré le", auto_now_add=True)

    class Meta:
        verbose_name = "remboursement"
        verbose_name_plural = "remboursements"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.return_request.reference} — {self.amount} DA"

    def clean(self):
        errors = {}
        if not (self.reference or "").strip():
            errors["reference"] = "Saisissez la référence du remboursement."
        if self.return_request_id:
            rr = self.return_request
            if self.amount is not None and self.amount <= 0:
                errors["amount"] = "Le montant doit être supérieur à zéro."
            elif self.amount is not None and self.amount > rr.estimated_refund:
                errors["amount"] = "Le montant dépasse ce qui a été payé pour ces articles (BR-RET-05)."
            if self._state.adding and rr.status != ReturnStatus.RECEIVED:
                errors["return_request"] = "Un remboursement ne s'enregistre que pour un retour « Reçu » (BR-RET-10)."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if self._state.adding:
            self.full_clean()
        elif RefundRecord.objects.filter(pk=self.pk).exclude(amount=self.amount).exists():
            raise ValidationError("Le montant d'un remboursement enregistré ne se modifie plus (BR-RET-07).")
        super().save(*args, **kwargs)
