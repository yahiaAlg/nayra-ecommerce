"""
orders.forms

Spec 6.9 (paiement en quatre étapes) et 6.11 (suivi, recherche invitée).
Une classe par étape — Coordonnées, Livraison, Paiement — comme le stepper ;
l'étape Vérification n'a pas de formulaire : elle affiche ce que les trois
autres ont recueilli. Aucune donnée de carte n'est jamais saisie sur ce site :
CIB / Edahabia passe par la page hébergée Chargily, BaridiMob par un virement
suivi du téléversement du reçu, la commande manuelle par e-mail.

Les règles (code postal, frais) sont dans core.utils : ces formulaires les
appellent, ils ne les réécrivent pas.
"""

from django import forms
from django.core.exceptions import ValidationError as DjangoValidationError

from core.forms import SkipDuplicateModelErrorsMixin, StyledFormMixin, wilaya_field
from core.utils import format_money, validate_postal_code
from programs.models import InstallmentPlan, ProtectionTier

from .models import (
    PAYMENT_PROOF_CONTENT_TYPES,
    ItemCondition,
    RefundMethod,
    ReturnReason,
    ReturnStatus,
    DeliveryMethod,
    Order,
    OrderStatus,
    PaymentMethod,
    PaymentProof,
    validate_payment_proof,
)

CARD_UNAVAILABLE_MESSAGE = "Le paiement par carte n'est pas encore disponible. Choisissez un autre mode de paiement."
BARIDIMOB_UNAVAILABLE_MESSAGE = "Le paiement par BaridiMob / virement n'est pas disponible pour le moment. Choisissez un autre mode de paiement."
LOOKUP_ERROR = "Aucune commande ne correspond à cette référence et à cette adresse e-mail."  # un seul message (BR-ORD-04)
_REQUIRED = "Ce champ est obligatoire."


class CheckoutInformationForm(StyledFormMixin, forms.Form):
    """Étape 1 « Coordonnées » : prénom, nom, e-mail, téléphone — tous obligatoires. Pré-rempli pour une cliente connectée (vue, via user_contact_initial)."""

    first_name = forms.CharField(label="Prénom", max_length=100, error_messages={"required": "Veuillez indiquer votre prénom."})
    last_name = forms.CharField(label="Nom", max_length=100, error_messages={"required": "Veuillez indiquer votre nom."})
    email = forms.EmailField(
        label="Adresse e-mail",
        error_messages={"required": "Veuillez indiquer votre adresse e-mail.", "invalid": "Cette adresse e-mail n'est pas valide."},
    )
    phone = forms.CharField(label="Téléphone", max_length=30, error_messages={"required": "Veuillez indiquer votre numéro de téléphone."})

    def clean(self):
        cleaned_data = super().clean()
        for name in ("first_name", "last_name", "phone"):
            if name in cleaned_data:
                cleaned_data[name] = cleaned_data[name].strip()
        if "email" in cleaned_data:
            cleaned_data["email"] = cleaned_data["email"].strip().lower()
        return cleaned_data


class CheckoutDeliveryForm(StyledFormMixin, forms.Form):
    """
    Étape 2 « Livraison » : adresse + exactement un mode. La livraison est
    proposée dans toutes les wilayas actives ; la wilaya pilote aussi les frais
    (core.utils.get_shipping_cost) et la TVA. Une wilaya retirée depuis
    l'ouverture de la page n'est plus un choix valide : erreur de formulaire.
    """

    street = forms.CharField(label="Adresse", max_length=255, error_messages={"required": "Veuillez indiquer votre adresse."})
    city = forms.CharField(label="Commune / ville", max_length=100, error_messages={"required": "Veuillez indiquer votre commune."})
    postal_code = forms.CharField(label="Code postal", max_length=20, error_messages={"required": "Veuillez indiquer votre code postal."})
    wilaya = wilaya_field()
    delivery_method = forms.ChoiceField(
        label="Mode de livraison", choices=DeliveryMethod.choices, widget=forms.RadioSelect, initial=DeliveryMethod.STANDARD,
        error_messages={"required": "Veuillez choisir un mode de livraison.", "invalid_choice": "Ce mode de livraison n'existe pas."},
    )

    def clean(self):
        cleaned_data = super().clean()
        postal_code = cleaned_data.get("postal_code")
        if postal_code:
            try:
                cleaned_data["postal_code"] = validate_postal_code(postal_code, cleaned_data.get("wilaya"))
            except DjangoValidationError as exc:
                self.add_error("postal_code", exc)
        return cleaned_data


class CheckoutPaymentForm(StyledFormMixin, forms.Form):
    """
    Étape 3 « Paiement » : exactement un mode, plus — facultatifs — un plan
    de paiement échelonné (carte uniquement), une formule Protection NAYRA, et
    « Mémoriser ce mode de paiement » (cochée par défaut ; aucune donnée de
    carte n'est jamais capturée). Ni le plan ni la formule ne changent le total.

    Disponibilité des modes, côté serveur — une option grisée dans le gabarit
    n'est qu'une suggestion, un choix retiré est une règle :
      - CIB / Edahabia : refusée tant que CheckoutSettings.card_payments_enabled
        est faux ;
      - BaridiMob : retirée tant qu'aucun RIP / CCP n'est renseigné ;
      - plan échelonné : masqué (et ignoré) quand les cartes sont coupées.

    `payment_options` est ce que le gabarit parcourt : tous les modes, chacun
    avec `enabled` et, s'il est indisponible, la note à afficher.
    """

    payment_method = forms.ChoiceField(
        label="Mode de paiement", choices=PaymentMethod.choices, widget=forms.RadioSelect, initial=PaymentMethod.MANUAL,
        error_messages={"required": "Veuillez choisir un mode de paiement.", "invalid_choice": "Ce mode de paiement n'existe pas."},
    )
    save_payment_method = forms.BooleanField(label="Mémoriser ce mode de paiement", required=False, initial=True)
    installment_plan = forms.ModelChoiceField(
        label="Paiement échelonné", queryset=InstallmentPlan.objects.none(), required=False, empty_label="Aucun",
        error_messages={"invalid_choice": "Ce plan de paiement échelonné n'est pas proposé."},
    )
    protection_tier = forms.ModelChoiceField(
        label="Protection NAYRA", queryset=ProtectionTier.objects.none(), required=False, empty_label="Aucune",
        error_messages={"invalid_choice": "Cette formule de protection n'est pas proposée."},
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.models import CheckoutSettings, CompanyInfo

        settings_ = CheckoutSettings.get_safe()
        self.card_payments_enabled = settings_.card_payments_enabled
        self.card_unavailable_note = settings_.card_payments_unavailable_note
        self.baridimob_available = CompanyInfo.get_solo().has_sales_account

        unavailable = set()
        if not self.card_payments_enabled:
            unavailable.add(PaymentMethod.CIB)
        if not self.baridimob_available:
            unavailable.add(PaymentMethod.BARIDIMOB)
        self._unavailable = unavailable

        # Un mode indisponible n'est pas un choix valide : une requête forgée ne peut pas le sélectionner.
        self.fields["payment_method"].choices = [c for c in PaymentMethod.choices if c[0] not in unavailable]
        self.payment_options = [
            {
                "value": value, "label": label, "enabled": value not in unavailable,
                "note": self.card_unavailable_note if value == PaymentMethod.CIB and value in unavailable else "",
                # BaridiMob sans compte est masqué (spéc. 6.9), la carte coupée est grisée.
                "hidden": value == PaymentMethod.BARIDIMOB and value in unavailable,
            }
            for value, label in PaymentMethod.choices
        ]

        self.fields["protection_tier"].queryset = ProtectionTier.objects.filter(is_active=True)
        if self.card_payments_enabled:
            self.fields["installment_plan"].queryset = InstallmentPlan.objects.filter(is_active=True)
        else:
            # Une offre qu'on ne peut pas accepter est pire qu'une offre absente.
            self.fields["installment_plan"].disabled = True
            self.fields["installment_plan"].widget = forms.HiddenInput()

    def clean(self):
        cleaned_data = super().clean()

        # Onglet périmé ouvert avant la coupure : le choix retiré donnerait « Sélectionnez un choix valide… »,
        # qui se lit comme un bogue. On remplace ce message par la raison (spéc. 15.1).
        raw_method = str(self.data.get("payment_method") or "").strip() if self.is_bound else ""
        if raw_method in self._unavailable:
            self.errors.pop("payment_method", None)
            message = CARD_UNAVAILABLE_MESSAGE if raw_method == PaymentMethod.CIB else BARIDIMOB_UNAVAILABLE_MESSAGE
            self.add_error("payment_method", message)
            return cleaned_data

        if cleaned_data.get("installment_plan") and cleaned_data.get("payment_method") != PaymentMethod.CIB:
            self.add_error("installment_plan", "Le paiement échelonné n'est possible qu'avec une carte CIB / Edahabia.")
        return cleaned_data


class GuestOrderLookupForm(StyledFormMixin, forms.Form):
    """
    BR-ORD-04 : une invitée ne retrouve une commande que par sa référence ET
    l'adresse e-mail utilisée à l'achat. Un seul message d'échec, qu'il
    manque l'une ou l'autre : rien ne révèle l'existence d'une référence.
    La référence est normalisée (espaces, casse) avant la recherche.
    """

    reference = forms.CharField(label="Référence de commande", max_length=20, error_messages={"required": "Veuillez indiquer votre référence de commande."})
    email = forms.EmailField(
        label="Adresse e-mail",
        error_messages={"required": "Veuillez indiquer votre adresse e-mail.", "invalid": "Cette adresse e-mail n'est pas valide."},
    )

    def clean_reference(self):
        return "".join(self.cleaned_data["reference"].split()).upper()

    def clean(self):
        cleaned_data = super().clean()
        reference, email = cleaned_data.get("reference"), cleaned_data.get("email")
        if reference and email:
            order = Order.objects.filter(reference=reference, guest_email__iexact=email.strip()).first()
            if order is None:
                raise forms.ValidationError(LOOKUP_ERROR)
            cleaned_data["order"] = order
        return cleaned_data

    def get_order(self):
        return self.cleaned_data.get("order")


class OrderStatusFilterForm(forms.Form):
    """Spec 6.11 : réduire la liste à un statut, ou « Toutes les commandes » (défaut). Statut inconnu : retombe sur « tous »."""

    status = forms.ChoiceField(
        label="Statut", choices=[("all", "Toutes les commandes")] + list(OrderStatus.choices), required=False, initial="all",
    )

    def selected_status(self):
        """Le statut à filtrer, ou None pour « tous » (valeur absente, « all » ou invalide)."""
        self.is_valid()
        status = self.cleaned_data.get("status") if "status" not in self.errors else ""
        return status if status and status != "all" else None


class PaymentProofForm(StyledFormMixin, SkipDuplicateModelErrorsMixin, forms.ModelForm):
    """
    Poignée de main BaridiMob : la cliente qui a viré téléverse son reçu et la
    commande entre dans la file de vérification. Le fichier est obligatoire sans
    exception (un « j'ai payé, croyez-moi » mettrait une ligne invérifiable
    devant l'équipe) ; son type, son extension et sa taille sont contrôlés par
    le validateur du modèle (BR-PAY-05). Montant, référence et message sont
    facultatifs : ils accélèrent le rapprochement mais ne le conditionnent pas.
    La vue pose `proof.order`.
    """

    class Meta:
        model = PaymentProof
        fields = ("file", "amount_declared", "transaction_reference", "sender_note")
        widgets = {"sender_note": forms.Textarea(attrs={"rows": 3})}
        labels = {
            "file": "Justificatif de paiement (PDF ou image)",
            "amount_declared": "Montant viré (DA)",
            "transaction_reference": "Référence de la transaction",
            "sender_note": "Message pour notre équipe (facultatif)",
        }
        error_messages = {
            "file": {"required": "Veuillez joindre votre justificatif de paiement.", "invalid": "Ce fichier n'a pas pu être lu."},
            "amount_declared": {"invalid": "Indiquez le montant sous forme de nombre."},
        }

    def __init__(self, *args, order=None, **kwargs):
        self.order = order
        super().__init__(*args, **kwargs)
        self.fields["file"].required = True
        self.fields["file"].widget.attrs["accept"] = ",".join(PAYMENT_PROOF_CONTENT_TYPES)

    def clean_file(self):
        # Le validateur du modèle ne voit pas le type de contenu déclaré : Django enveloppe
        # le fichier téléversé dans un FieldFile avant la validation du modèle, qui perd
        # `content_type`. Contrôlé ici sur le fichier réellement reçu (spéc. 15.2 :
        # extension ET type de contenu) ; la même fonction, une seule règle.
        upload = self.cleaned_data.get("file")
        if upload is not None:
            validate_payment_proof(upload)
        return upload

    def clean_amount_declared(self):
        amount = self.cleaned_data.get("amount_declared")
        if amount is not None and amount <= 0:
            raise forms.ValidationError("Indiquez le montant que vous avez réellement viré.")
        return amount

    def clean(self):
        cleaned_data = super().clean()
        # Déjà contrôlé par la vue ; refait ici contre l'onglet resté ouvert et soumis
        # après que le justificatif a été confirmé ou qu'un autre est en cours de vérification.
        if self.order is not None and not self.order.can_upload_payment_proof:
            raise forms.ValidationError("Cette commande n'attend pas de justificatif de paiement pour le moment.")
        return cleaned_data


RETURN_NO_LINE_ERROR = "Choisissez au moins un article à retourner."
RETURN_PHOTO_REASON_ERROR = "Une photo ne se joint que pour un article défectueux : choisissez ce motif ou retirez la photo."


class ReturnRequestForm(StyledFormMixin, forms.Form):
    """
    Demande de retour (BR-RET-01 … 05). Un champ de quantité par ligne retournable (0 à `returnable_quantity`), un
    motif, un commentaire, une photo facultative réservée au motif « défectueux » (mêmes règles de fichier que le
    justificatif de paiement : une seule fonction, validate_payment_proof).

    Le montant n'est jamais saisi ni recalculé ici : `pricing()` appelle build_return_pricing, la même fonction que
    la création de la demande. L'aperçu et le montant figé sont donc identiques.
    """

    reason = forms.ChoiceField(
        label="Motif du retour", choices=ReturnReason.choices, widget=forms.RadioSelect,
        error_messages={"required": "Choisissez un motif de retour.", "invalid_choice": "Ce motif n'existe pas."},
    )
    comment = forms.CharField(label="Précisions", required=False, max_length=1000, widget=forms.Textarea(attrs={"rows": 3}))
    photo = forms.FileField(
        label="Photo du défaut", required=False,
        help_text="Facultative, pour un article défectueux ou abîmé (PDF, JPG, PNG ou WEBP — 10 Mo max).",
    )

    def __init__(self, *args, order, lines, **kwargs):
        """`lines` : [(OrderItem, unités retournables)] — returns.returnable_lines(order)."""
        super().__init__(*args, **kwargs)
        self.order = order
        self.lines = lines
        self.quantity_fields = []
        for item, available in lines:
            name = f"qty_{item.pk}"
            self.fields[name] = forms.IntegerField(
                label=f"Quantité de « {item.product_name_snapshot} »", required=False, min_value=0, max_value=available, initial=0,
                widget=forms.NumberInput(attrs={"min": 0, "max": available, "inputmode": "numeric"}),
                error_messages={
                    "invalid": "Indiquez une quantité sous forme de nombre entier.",
                    "min_value": "La quantité ne peut pas être négative.",
                    "max_value": f"Il reste {available} unité(s) retournable(s) pour « {item.product_name_snapshot} ».",
                },
            )
            self.fields[name].widget.attrs["class"] = "form-control qty-field"
            self.quantity_fields.append((item, available, self[name]))
        self.fields["photo"].widget.attrs["accept"] = ",".join(PAYMENT_PROOF_CONTENT_TYPES)

    def clean_photo(self):
        upload = self.cleaned_data.get("photo")
        if upload:
            validate_payment_proof(upload)
        return upload

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("photo") and cleaned_data.get("reason") and cleaned_data["reason"] != ReturnReason.DEFECT:
            self.add_error("photo", RETURN_PHOTO_REASON_ERROR)
        if not self.chosen_quantities(cleaned_data) and not any(f"qty_{item.pk}" in self.errors for item, _ in self.lines):
            self.add_error(None, RETURN_NO_LINE_ERROR)
        return cleaned_data

    def chosen_quantities(self, cleaned_data=None):
        """{id de ligne: quantité} pour les quantités > 0."""
        data = cleaned_data if cleaned_data is not None else self.cleaned_data
        return {item.pk: data.get(f"qty_{item.pk}") for item, _ in self.lines if data.get(f"qty_{item.pk}")}

    def pricing(self):
        """Aperçu du remboursement pour la sélection valide, ou None (sélection vide ou motif absent)."""
        from .returns import build_return_pricing

        quantities = self.chosen_quantities()
        reason = self.cleaned_data.get("reason")
        if not quantities or not reason:
            return None
        lines = [(item, quantities[item.pk]) for item, _ in self.lines if item.pk in quantities]
        return build_return_pricing(self.order, lines, reason)


class ReturnStatusFilterForm(forms.Form):
    """Liste des retours : réduire à un statut, ou « Tous les retours » (défaut). Statut inconnu : retombe sur « tous »."""

    status = forms.ChoiceField(
        label="Statut", choices=[("all", "Tous les retours")] + list(ReturnStatus.choices), required=False, initial="all",
    )

    def selected_status(self):
        self.is_valid()
        status = self.cleaned_data.get("status") if "status" not in self.errors else ""
        return status if status and status != "all" else None


# -- Décisions du personnel sur un retour (administration, sous-étape 2d) ---------------------------------------------
# Formulaires simples (l'administration a son propre style) : les règles vivent dans orders.returns, ces formulaires ne
# font que recueillir et valider la saisie. Chacun correspond à une fonction de transition.

_NOTE_REQUIRED = "Indiquez ce que la cliente doit savoir : la note lui est envoyée telle quelle."


class ReturnApproveForm(forms.Form):
    """Approuver : la note est facultative ; elle sert de consigne de renvoi et la cliente la lit telle quelle."""

    note = forms.CharField(
        label="Instructions de renvoi", required=False, widget=forms.Textarea(attrs={"rows": 4}),
        help_text="Où et comment renvoyer le colis. Envoyé tel quel à la cliente dans l'e-mail d'approbation.",
    )

    def clean_note(self):
        return self.cleaned_data["note"].strip()


class ReturnRejectForm(forms.Form):
    """Refuser : la note est obligatoire (BR-RET-08) ; la cliente la lit telle quelle."""

    note = forms.CharField(
        label="Motif du refus", widget=forms.Textarea(attrs={"rows": 4}),
        help_text="Envoyé tel quel à la cliente : dites-lui pourquoi, avec des mots simples.",
        error_messages={"required": _NOTE_REQUIRED},
    )

    def clean_note(self):
        note = self.cleaned_data["note"].strip()
        if not note:
            raise forms.ValidationError(_NOTE_REQUIRED)
        return note


class ReturnReceiveForm(forms.Form):
    """Réception : un état pour CHAQUE article retourné (BR-RET-09). Champs `condition_<id de l'article>`."""

    def __init__(self, *args, items=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.items = list(items)
        for item in self.items:
            self.fields[self.field_name(item)] = forms.ChoiceField(
                label=f"{item.quantity} × {item.product_name_snapshot}",
                choices=[("", "— Choisir —")] + list(ItemCondition.choices),
                error_messages={
                    "required": f"Indiquez l'état de « {item.product_name_snapshot} » à la réception.",
                    "invalid_choice": "Choisissez un état dans la liste.",
                },
            )

    @staticmethod
    def field_name(item):
        return f"condition_{item.pk}"

    def conditions(self):
        """{id de l'article: état} à passer à `returns.mark_received`."""
        return {item.pk: self.cleaned_data[self.field_name(item)] for item in self.items}


class ReturnRefundForm(forms.Form):
    """
    Remboursement fait hors site : mode, référence (obligatoire), montant (par défaut l'estimation figée, jamais au-dessus),
    date et note interne.
    """

    method = forms.ChoiceField(
        label="Mode de remboursement", choices=[("", "— Choisir —")] + list(RefundMethod.choices),
        error_messages={"required": "Choisissez le mode de remboursement."},
    )
    reference = forms.CharField(
        label="Référence du remboursement", max_length=100,
        help_text="Référence du virement / du versement CCP, ou numéro du reçu pour les espèces.",
        error_messages={"required": "Indiquez la référence du remboursement : elle sert de preuve."},
    )
    amount = forms.DecimalField(
        label="Montant remboursé (DA)", max_digits=10, decimal_places=2, min_value=0,
        error_messages={"required": "Indiquez le montant remboursé.", "invalid": "Saisissez un montant valide.", "min_value": "Le montant ne peut pas être négatif."},
    )
    paid_at = forms.DateField(
        label="Date du remboursement", widget=forms.DateInput(attrs={"type": "date"}),
        error_messages={"required": "Indiquez la date du remboursement.", "invalid": "Saisissez une date valide."},
    )
    note = forms.CharField(label="Note interne", required=False, max_length=255)

    def __init__(self, *args, return_request, **kwargs):
        super().__init__(*args, **kwargs)
        from datetime import date

        self.return_request = return_request
        self.fields["amount"].initial = return_request.estimated_refund
        self.fields["amount"].help_text = f"Plafond : l'estimation figée à la demande, {format_money(return_request.estimated_refund)}."
        self.fields["paid_at"].initial = date.today()

    def clean_reference(self):
        reference = self.cleaned_data["reference"].strip()
        if not reference:
            raise forms.ValidationError(self.fields["reference"].error_messages["required"])
        return reference

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount <= 0:
            raise forms.ValidationError("Le montant doit être supérieur à zéro.")
        if amount > self.return_request.estimated_refund:
            raise forms.ValidationError(
                f"Le montant dépasse l'estimation figée à la demande ({format_money(self.return_request.estimated_refund)})."
            )
        return amount
