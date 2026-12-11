"""
orders.admin — traiter les commandes et vérifier les justificatifs (spéc. 6.22).

Une commande ne naît que du tunnel de commande : ni ajout, ni modification de ses montants (BR-ORD-02). Seuls le
STATUT et le SUIVI d'expédition s'éditent ici. Les décisions de paiement passent par les justificatifs (virement) ou
par le webhook Chargily (carte) : `payment_state` n'est jamais un champ éditable.

Rôles (spéc. 4.4, 4.6)
  * Administrateur : tout, y compris la suppression et la vérification des justificatifs.
  * Commercial (groupe, non super-utilisateur) : voit les commandes SANS les champs de passerelle ni les justificatifs,
    change le statut, édite le suivi, annule ; ne supprime jamais. L'administration est alertée de ce qu'il change
    (un seul e-mail par enregistrement, qui dit quoi).

Écarts corrigés par rapport au bike
  * le statut d'une commande ANNULÉE n'est plus modifiable (la remettre « en traitement » n'en redécrémente pas le stock) ;
  * l'alerte au Commercial est un seul e-mail par enregistrement (statut + suivi), pas un par morceau ;
  * le refus d'un justificatif exige une note (en lot : page intermédiaire qui la demande), car la cliente la lit telle quelle ;
  * les étapes de suivi sont les six étapes semées : ni ajout ni suppression, l'étape n'est pas modifiable ;
  * tout est en français, y compris les lignes de changement envoyées aux clientes.

Les règles du suivi (statut qui suit l'étape, datation, lignes de changement) sont dans `orders.utils` ; cette classe
ne fait que les appeler au bon moment, et les actions enregistrent ligne par ligne (jamais `.update()`) : ce sont les
signaux qui font avancer le paiement, restituer le stock et envoyer les e-mails.
"""
from django import forms
from django.contrib import admin, messages
from django.db import transaction
from django.core.exceptions import ValidationError
from django.db.models import Case, IntegerField, When
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html

from core.emails import is_commercial
from core.notifications import notify_commercial_order_action, notify_commercial_return_action

from .models import (
    Order, OrderItem, OrderStatus, PaymentProof, PaymentProofStatus, RefundRecord, ReturnItem, ReturnRequest, ShipmentEvent,
)
from . import returns as return_flow
from .forms import ReturnApproveForm, ReturnReceiveForm, ReturnRefundForm, ReturnRejectForm
from .models import ReturnStatus
from .utils import snapshot_tracking, stamp_ticked_stages, sync_status_with_tracking, tracking_change_lines

ORDER_READONLY_FIELDS = (
    "reference", "user", "guest_email", "guest_name", "guest_phone",
    "contact_first_name", "contact_last_name", "contact_email", "contact_phone",
    "delivery_street", "delivery_city", "delivery_postal_code", "delivery_wilaya", "delivery_method",
    "payment_method", "save_payment_method", "payment_state",
    "chargily_checkout_id", "chargily_checkout_url",
    "subtotal", "shipping_cost", "vat_amount", "discount_amount", "total",
    "promo_code", "installment_plan", "protection_tier",
    "placed_at", "updated_at", "cancelled_at",
)
# Ce qu'un Commercial ne voit jamais : l'intérieur de la passerelle de paiement.
COMMERCIAL_HIDDEN_FIELDS = {"chargily_checkout_id", "chargily_checkout_url"}


def proof_file_link(obj):
    """Ouvre le justificatif dans un nouvel onglet : la première chose dont une vérificatrice a besoin."""
    if not obj.file:
        return "—"
    return format_html('<a href="{}" target="_blank" rel="noopener">{}</a>', obj.file.url, obj.original_filename or "Ouvrir le fichier")


class OrderItemInline(admin.TabularInline):
    """Lecture seule : les lignes sont figées au passage de commande (BR-ORD-01), jamais éditées ensuite."""

    model = OrderItem
    extra = 0
    can_delete = False
    fields = ("product", "product_name_snapshot", "unit_price_snapshot", "quantity", "line_total", "selected_options_snapshot")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


class ShipmentEventInline(admin.TabularInline):
    """Les six étapes semées à la création : on les coche, date, annote — on n'en ajoute ni n'en retire."""

    model = ShipmentEvent
    extra = 0
    can_delete = False
    fields = ("stage", "is_complete", "occurred_at", "carrier", "tracking_number", "note")
    readonly_fields = ("stage",)

    def has_add_permission(self, request, obj=None):
        return False


class PaymentProofInline(admin.TabularInline):
    """
    Tous les justificatifs de la commande, du plus récent au plus ancien, refusés compris : l'historique est la piste
    d'audit d'un virement discuté. Seuls `status` et `review_note` s'éditent : c'est la décision elle-même, et
    l'enregistrer déclenche le signal qui fait avancer la commande et prévient la cliente. Aucun ajout à la main : un
    justificatif fabriqué enverrait une confirmation pour un paiement jamais fait.
    """

    model = PaymentProof
    extra = 0
    can_delete = False
    fields = ("file_link", "amount_declared", "transaction_reference", "sender_note", "status", "review_note", "reviewed_by", "uploaded_at")
    readonly_fields = ("file_link", "amount_declared", "transaction_reference", "sender_note", "reviewed_by", "uploaded_at")

    @admin.display(description="Justificatif")
    def file_link(self, obj):
        return proof_file_link(obj)

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("reference", "contact_name", "status", "payment_state", "total", "delivery_wilaya", "placed_at")
    list_filter = ("status", "payment_state", "delivery_method", "payment_method", "delivery_wilaya")
    search_fields = ("reference", "contact_email", "contact_first_name", "contact_last_name", "guest_email", "guest_name")
    readonly_fields = ORDER_READONLY_FIELDS
    date_hierarchy = "placed_at"
    inlines = [OrderItemInline, ShipmentEventInline, PaymentProofInline]
    actions = ["cancel_selected_orders"]
    fieldsets = (
        ("Commande", {"fields": ("reference", "status", "placed_at", "updated_at", "cancelled_at")}),
        ("Cliente", {"fields": (
            "user", "guest_email", "guest_name", "guest_phone",
            "contact_first_name", "contact_last_name", "contact_email", "contact_phone",
        )}),
        ("Livraison", {"fields": ("delivery_street", "delivery_city", "delivery_postal_code", "delivery_wilaya", "delivery_method")}),
        ("Paiement", {
            "fields": (
                "payment_method", "payment_state", "save_payment_method",
                "chargily_checkout_id", "chargily_checkout_url", "installment_plan", "protection_tier",
            ),
            "description": "L'état du paiement ne se modifie jamais ici : pour un virement, il avance en confirmant ou en refusant "
                           "un justificatif ci-dessous ; pour une carte CIB / Edahabia, il est réglé par le webhook de Chargily. "
                           "La cliente est prévenue automatiquement dans les deux cas.",
        }),
        ("Montants (figés à la commande)", {"fields": ("subtotal", "discount_amount", "shipping_cost", "vat_amount", "total", "promo_code")}),
    )

    @admin.display(description="Cliente")
    def contact_name(self, obj):
        return f"{obj.contact_first_name} {obj.contact_last_name}"

    # -- droits ------------------------------------------------------------------------------------------------------
    def has_add_permission(self, request):
        return False  # une commande ne naît que du tunnel de commande

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser  # le Commercial annule, il ne supprime jamais

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if obj is not None and obj.status == OrderStatus.CANCELLED:
            return (*fields, "status")  # une annulation a restitué le stock : on ne la défait pas ici
        return fields

    def get_inlines(self, request, obj):
        inlines = super().get_inlines(request, obj)
        if is_commercial(request.user):
            return [inline for inline in inlines if inline is not PaymentProofInline]  # décision financière : administrateur seul
        return inlines

    def get_fieldsets(self, request, obj=None):
        fieldsets = super().get_fieldsets(request, obj)
        if not is_commercial(request.user):
            return fieldsets
        limited = []
        for name, options in fieldsets:
            fields = tuple(f for f in options["fields"] if f not in COMMERCIAL_HIDDEN_FIELDS)
            if fields:
                limited.append((name, {**options, "fields": fields}))
        return limited

    # -- enregistrement : statut, suivi, un seul e-mail à la cliente, une seule alerte à l'administration ---------------
    def save_model(self, request, obj, form, change):
        request._order_alert_lines = []
        super().save_model(request, obj, form, change)
        if change and "status" in form.changed_data:
            previous = form.initial.get("status")
            old = OrderStatus(previous).label if previous else "—"
            request._order_alert_lines.append(f"Statut : {old} → {obj.get_status_display()}.")
            request._order_alert_previous = previous

    def save_formset(self, request, form, formset, change):
        if formset.model is PaymentProof:
            for sub in formset.forms:  # la décision est attribuable à une personne (un hook d'inline n'est jamais appelé par l'admin)
                if "status" in sub.changed_data and sub.instance.status != PaymentProofStatus.PENDING:
                    sub.instance.reviewed_by = request.user
        if formset.model is not ShipmentEvent:
            super().save_formset(request, form, formset, change)
            return
        order = form.instance
        before = snapshot_tracking(order)
        for sub in formset.forms:
            data = getattr(sub, "cleaned_data", None)
            # Décocher une étape = elle n'a pas eu lieu : sa date part aussi (sauf date modifiée dans le même envoi).
            if (data and sub.instance.pk and "is_complete" in sub.changed_data and not data.get("is_complete")
                    and "occurred_at" not in sub.changed_data):
                sub.instance.occurred_at = None
        super().save_formset(request, form, formset, change)
        if not formset.has_changed():
            return
        stamp_ticked_stages(order)  # cochée sans date = « maintenant »
        status_change = None if "status" in form.changed_data else sync_status_with_tracking(order)
        lines = tracking_change_lines(before, snapshot_tracking(order))
        status_line = ""
        if status_change:
            status_line = f"Statut aligné sur le suivi : {OrderStatus(status_change[0]).label} → {OrderStatus(status_change[1]).label}."
            request._order_alert_previous = status_change[0]
        if not lines and not status_line:
            return
        # Un seul e-mail pour la cliente : si le statut a changé dans cet envoi (à la main ou par le suivi), l'e-mail de
        # statut, parti du signal après validation, porte aussi ces lignes ; sinon, une mise à jour d'expédition.
        if getattr(order, "_status_mail_queued", False):
            order._tracking_change_lines = lines
        else:
            from .notifications import send_shipment_update

            transaction.on_commit(lambda: send_shipment_update(order, lines))
        if lines:
            request._order_alert_lines.append("Suivi mis à jour — " + " ; ".join(lines))
        if status_line:
            request._order_alert_lines.append(status_line)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        lines = getattr(request, "_order_alert_lines", [])
        if change and lines and is_commercial(request.user):
            notify_commercial_order_action(
                form.instance, request.user, " ".join(lines), previous_status=getattr(request, "_order_alert_previous", None),
            )

    # -- annulation en lot ---------------------------------------------------------------------------------------------
    @admin.action(description="Annuler les commandes sélectionnées (le stock est restitué)", permissions=["change"])
    def cancel_selected_orders(self, request, queryset):
        cancelled = 0
        for order in queryset.exclude(status=OrderStatus.CANCELLED):
            previous = order.status
            order.status = OrderStatus.CANCELLED
            order.save(update_fields=["status", "cancelled_at", "updated_at"])  # le signal restitue le stock et prévient la cliente
            cancelled += 1
            if is_commercial(request.user):
                notify_commercial_order_action(order, request.user, "Commande annulée (stock restitué).", previous_status=previous)
        self.message_user(
            request,
            f"{cancelled} commande{'s' if cancelled > 1 else ''} annulée{'s' if cancelled > 1 else ''} ; le stock a été restitué." if cancelled
            else "Aucune commande à annuler : toutes l'étaient déjà.",
            level=messages.SUCCESS if cancelled else messages.WARNING,
        )


class RejectProofsForm(forms.Form):
    review_note = forms.CharField(
        label="Motif du refus", widget=forms.Textarea(attrs={"rows": 4}),
        help_text="Envoyé tel quel à chaque cliente : dites ce qu'il faut corriger.",
        error_messages={"required": "Indiquez ce que la cliente doit corriger : la note lui est envoyée telle quelle."},
    )

    def clean_review_note(self):
        note = self.cleaned_data["review_note"].strip()
        if not note:
            raise forms.ValidationError(self.fields["review_note"].error_messages["required"])
        return note


@admin.register(PaymentProof)
class PaymentProofAdmin(admin.ModelAdmin):
    """
    La file de vérification : les justificatifs en attente d'abord, puisque c'est le travail. Réservée à
    l'administrateur (les droits du groupe Commercial n'incluent pas ce modèle ; `has_module_permission` le redit).
    """

    list_display = ("order_reference", "status", "amount_declared", "declared_matches_total", "transaction_reference", "file_link", "uploaded_at", "reviewed_by")
    list_filter = ("status", "uploaded_at")
    search_fields = ("order__reference", "order__contact_email", "transaction_reference", "original_filename")
    readonly_fields = ("order", "file_link", "file", "original_filename", "amount_declared", "transaction_reference", "sender_note", "uploaded_at", "reviewed_by", "reviewed_at")
    date_hierarchy = "uploaded_at"
    actions = ["confirm_selected_proofs", "reject_selected_proofs"]
    fieldsets = (
        ("Commande", {"fields": ("order", "uploaded_at")}),
        ("Ce que la cliente a envoyé", {"fields": ("file_link", "file", "original_filename", "amount_declared", "transaction_reference", "sender_note")}),
        ("Décision", {
            "fields": ("status", "review_note", "reviewed_by", "reviewed_at"),
            "description": "Enregistrer une décision prévient la cliente aussitôt. Un refus lui envoie la note telle quelle et "
                           "ré-ouvre le téléversement : écrivez ce qu'elle doit corriger.",
        }),
    )

    def get_queryset(self, request):
        # En attente d'abord (c'est le travail), puis les plus récents : l'ordre alphabétique des statuts les mettrait au milieu.
        # Pas `super()` : il applique `get_ordering` AVANT l'annotation dont cet ordre dépend. La liste ajoute elle-même l'ordre.
        return self.model._default_manager.get_queryset().select_related("order", "reviewed_by").annotate(
            _pending_first=Case(When(status=PaymentProofStatus.PENDING, then=0), default=1, output_field=IntegerField()),
        )

    def get_ordering(self, request):
        return ("_pending_first", "-uploaded_at")

    def _blocked(self, request):
        return is_commercial(request.user)

    def has_module_permission(self, request):
        return not self._blocked(request) and super().has_module_permission(request)

    def has_view_permission(self, request, obj=None):
        return not self._blocked(request) and super().has_view_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        return not self._blocked(request) and super().has_change_permission(request, obj)

    def has_add_permission(self, request):
        return False  # les justificatifs viennent des clientes

    def has_delete_permission(self, request, obj=None):
        return False  # piste d'audit financière : un justificatif refusé ou remplacé est conservé

    @admin.display(description="Commande", ordering="order__reference")
    def order_reference(self, obj):
        return obj.order.reference

    @admin.display(description="Justificatif")
    def file_link(self, obj):
        return proof_file_link(obj)

    @admin.display(description="Montant = total", boolean=True)
    def declared_matches_total(self, obj):
        """Premier contrôle d'une vérificatrice, visible dans la liste. Un indice seulement : le relevé bancaire fait foi."""
        if obj.amount_declared is None:
            return None
        return obj.amount_declared == obj.order.total

    def save_model(self, request, obj, form, change):
        if "status" in getattr(form, "changed_data", []) and obj.status != PaymentProofStatus.PENDING:
            obj.reviewed_by = request.user  # la décision est attribuable à une personne
        super().save_model(request, obj, form, change)

    def _decide(self, request, proofs, status, note=""):
        done = 0
        for proof in proofs:
            proof.status = status
            proof.reviewed_by = request.user
            if note:
                proof.review_note = note
            proof.save()  # le signal fait avancer la commande et prévient la cliente
            done += 1
        return done

    def _pending(self, request, queryset, verb):
        pending = queryset.filter(status=PaymentProofStatus.PENDING)
        skipped = queryset.count() - pending.count()
        if skipped:
            self.message_user(request, f"{skipped} justificatif{'s' if skipped > 1 else ''} déjà traité{'s' if skipped > 1 else ''} : "
                                       f"ignoré{'s' if skipped > 1 else ''} (modifiez-le depuis sa fiche pour revenir sur {verb}).", level=messages.WARNING)
        return pending

    @admin.action(description="Confirmer le paiement (prévient la cliente)", permissions=["change"])
    def confirm_selected_proofs(self, request, queryset):
        done = self._decide(request, self._pending(request, queryset, "une décision"), PaymentProofStatus.CONFIRMED)
        self.message_user(
            request,
            f"{done} paiement{'s' if done > 1 else ''} confirmé{'s' if done > 1 else ''} ; la cliente a été prévenue." if done else "Rien à confirmer.",
            level=messages.SUCCESS if done else messages.WARNING,
        )

    @admin.action(description="Refuser le justificatif (prévient la cliente, ré-ouvre le téléversement)", permissions=["change"])
    def reject_selected_proofs(self, request, queryset):
        """Un refus porte une note que la cliente lit telle quelle : en lot, une page intermédiaire la demande."""
        pending = self._pending(request, queryset, "une décision")
        if "apply" in request.POST:
            form = RejectProofsForm(request.POST)
            if form.is_valid():
                done = self._decide(request, pending, PaymentProofStatus.REJECTED, note=form.cleaned_data["review_note"])
                self.message_user(
                    request,
                    f"{done} justificatif{'s' if done > 1 else ''} refusé{'s' if done > 1 else ''} ; la cliente a été prévenue." if done else "Rien à refuser.",
                    level=messages.SUCCESS if done else messages.WARNING,
                )
                return None
        else:
            form = RejectProofsForm()
        if not pending.exists():
            self.message_user(request, "Rien à refuser.", level=messages.WARNING)
            return None
        return TemplateResponse(request, "admin/orders/paymentproof/reject_proofs.html", {
            **self.admin_site.each_context(request),
            "title": "Refuser des justificatifs",
            "opts": self.model._meta,
            "queryset": pending,
            "form": form,
        })


# ---------------------------------------------------------------------------------------------------------------------
# Retours (extension, sous-étape 2d).
#
# La fiche d'un retour est en lecture seule : on ne « modifie » jamais un retour, on le FAIT AVANCER par une décision.
# Chaque décision est une page à elle (formulaire, puis Post-Redirect-Get) qui appelle la fonction de transition de
# `orders.returns` — la seule voie d'écriture du statut, la même que pour le shell et le jeu de démonstration ; les effets
# (stock, garde-robe, e-mails) viennent des signaux. L'administration ne touche jamais la commande (BR-RET-12).
#
# Rôles : l'Administrateur approuve, refuse et rembourse ; le Commercial voit la liste et ne peut que marquer un retour
# « reçu » (avec l'état de chaque article) — l'administration est alertée de ce qu'il fait. Seul un super-utilisateur
# supprime ; un retour remboursé ne se supprime pas (le remboursement est protégé : preuve de la dépense).
# ---------------------------------------------------------------------------------------------------------------------

class ReturnItemInline(admin.TabularInline):
    model = ReturnItem
    extra = 0
    can_delete = False
    fields = ("product_name_snapshot", "quantity", "unit_price_snapshot", "refund_amount", "condition", "restocked_at")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


class RefundRecordInline(admin.StackedInline):
    model = RefundRecord
    extra = 0
    can_delete = False
    fields = ("amount", "method", "reference", "paid_at", "recorded_by", "note")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


class Decision:
    """
    Une décision du personnel : son libellé, qui peut la prendre, depuis quels statuts, son formulaire, son gabarit et la
    fonction de transition. Le tableau DECISIONS ci-dessous est la seule description de ces règles : la liste, la fiche et
    la page de décision le lisent, aucune ne les redit.
    """

    def __init__(self, label, statuses, permission, form_class, button, success):
        self.label, self.statuses, self.permission = label, statuses, permission
        self.form_class, self.button, self.success = form_class, button, success


# permission : méthode `has_<permission>_permission` de ReturnRequestAdmin.
DECISIONS = {
    "approve": Decision("Approuver le retour", (ReturnStatus.REQUESTED,), "approve", ReturnApproveForm,
                        "Approuver et prévenir la cliente", "Retour approuvé ; la cliente a reçu les instructions de renvoi."),
    "reject": Decision("Refuser le retour", (ReturnStatus.REQUESTED, ReturnStatus.RECEIVED), "reject", ReturnRejectForm,
                       "Refuser et prévenir la cliente", "Retour refusé ; la cliente a reçu la note telle quelle."),
    "receive": Decision("Marquer comme reçu", (ReturnStatus.APPROVED,), "receive", ReturnReceiveForm,
                        "Enregistrer la réception", "Réception enregistrée ; les articles en bon état sont remis en stock."),
    "refund": Decision("Enregistrer le remboursement", (ReturnStatus.RECEIVED,), "refund", ReturnRefundForm,
                       "Enregistrer le remboursement et prévenir la cliente", "Remboursement enregistré ; la cliente a été prévenue."),
}


@admin.register(ReturnRequest)
class ReturnRequestAdmin(admin.ModelAdmin):
    list_display = ("reference", "order", "contact_name", "status", "reason", "estimated_refund", "created_at")
    list_filter = ("status", "reason")
    search_fields = ("reference", "order__reference", "contact_email", "contact_last_name")
    ordering = ("-created_at",)
    date_hierarchy = "created_at"
    inlines = [ReturnItemInline, RefundRecordInline]
    readonly_fields = [f.name for f in ReturnRequest._meta.concrete_fields]
    actions = ["approve_selected", "reject_selected", "receive_selected", "refund_selected"]
    change_form_template = "admin/orders/returnrequest/change_form.html"

    # -- droits ------------------------------------------------------------------------------------------------------
    def has_add_permission(self, request):
        return False  # un retour naît de la demande de la cliente, jamais de l'administration

    def has_change_permission(self, request, obj=None):
        # La fiche d'un retour est en consultation seule (pas de bouton « Enregistrer ») : on décide par les pages de
        # décision. Sans objet (liste, actions), le droit de modifier du groupe reste lu tel quel.
        return super().has_change_permission(request, obj) and obj is None

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser  # le Commercial ne supprime jamais ; la protection du remboursement fait le reste

    def has_approve_permission(self, request):
        return request.user.is_superuser

    def has_reject_permission(self, request):
        return request.user.is_superuser

    def has_refund_permission(self, request):
        return request.user.is_superuser

    def has_receive_permission(self, request):
        # Administrateur, ou Commercial (groupe) autorisé à modifier les retours : il ne fait que recevoir.
        return request.user.is_superuser or (is_commercial(request.user) and self.has_change_permission(request))

    def _may(self, request, kind):
        return getattr(self, f"has_{DECISIONS[kind].permission}_permission")(request)

    def available_decisions(self, request, obj):
        """[(clé, Decision)] que cette personne peut prendre sur ce retour, dans l'ordre du parcours."""
        return [(kind, d) for kind, d in DECISIONS.items() if obj.status in d.statuses and self._may(request, kind)]

    def get_inlines(self, request, obj):
        inlines = super().get_inlines(request, obj)
        if is_commercial(request.user):
            return [i for i in inlines if i is not RefundRecordInline]  # le remboursement est une décision financière
        return inlines

    @admin.display(description="Remboursement estimé (DA)")
    def estimated_refund(self, obj):
        return obj.estimated_refund

    # -- pages de décision -------------------------------------------------------------------------------------------
    def get_urls(self):
        custom = [
            path("<path:object_id>/decision/<str:kind>/", self.admin_site.admin_view(self.decision_view),
                 name="orders_returnrequest_decision"),
        ]
        return custom + super().get_urls()

    def change_view(self, request, object_id, form_url="", extra_context=None):
        obj = self.get_object(request, object_id)
        extra = dict(extra_context or {})
        if obj is not None:
            extra["decisions"] = [
                {"label": d.label, "url": reverse("admin:orders_returnrequest_decision", args=[obj.pk, kind])}
                for kind, d in self.available_decisions(request, obj)
            ]
        return super().change_view(request, object_id, form_url, extra)

    def decision_view(self, request, object_id, kind):
        decision = DECISIONS.get(kind)
        obj = self.get_object(request, object_id)
        if decision is None or obj is None:
            raise Http404
        back = reverse("admin:orders_returnrequest_change", args=[obj.pk])
        if not self._may(request, kind):
            self.message_user(request, "Vous n'avez pas le droit de prendre cette décision.", level=messages.ERROR)
            return redirect(back)
        if obj.status not in decision.statuses:
            self.message_user(request, f"Ce retour est « {obj.get_status_display()} » : cette action n'est plus possible.", level=messages.WARNING)
            return redirect(back)

        kwargs = {"items": list(obj.items.all())} if kind == "receive" else {"return_request": obj} if kind == "refund" else {}
        form = decision.form_class(request.POST or None, **kwargs)
        if request.method == "POST" and form.is_valid():
            try:
                self._apply(request, obj, kind, form)
            except ValidationError as error:
                self.message_user(request, " ".join(error.messages), level=messages.ERROR)  # onglet périmé, double clic
                return redirect(back)
            self.message_user(request, decision.success, level=messages.SUCCESS)
            return redirect(back)
        return TemplateResponse(request, "admin/orders/returnrequest/decision.html", {
            **self.admin_site.each_context(request),
            "title": decision.label,
            "opts": self.model._meta,
            "original": obj,
            "decision": decision,
            "kind": kind,
            "form": form,
            "back_url": back,
            "items": list(obj.items.all()),
        })

    def _apply(self, request, obj, kind, form):
        user = request.user
        data = form.cleaned_data
        if kind == "approve":
            row = return_flow.approve_return(obj, user, data["note"])
            summary = "Retour approuvé."
        elif kind == "reject":
            row = return_flow.reject_return(obj, user, data["note"])
            summary = "Retour refusé."
        elif kind == "receive":
            row = return_flow.mark_received(obj, user, form.conditions())
            summary = "Colis marqué « reçu » ; état des articles : " + ", ".join(
                f"{i.product_name_snapshot} — {i.get_condition_display()}" for i in row.items.all()
            ) + "."
        else:
            row = return_flow.record_refund(
                obj, user, method=data["method"], reference=data["reference"], amount=data["amount"],
                paid_at=data["paid_at"], note=data["note"],
            )
            summary = "Remboursement enregistré."
        if is_commercial(user):
            notify_commercial_return_action(row, user, summary)  # une seule alerte par décision, à l'administration
        return row

    # -- actions de la liste : la décision se prend sur la page du retour, une à la fois -----------------------------
    def _go(self, request, queryset, kind):
        decision = DECISIONS[kind]
        rows = list(queryset[:2])
        if len(rows) != 1:
            self.message_user(request, "Choisissez un seul retour à la fois : chaque décision a sa page (note, état des articles, référence).", level=messages.WARNING)
            return None
        if rows[0].status not in decision.statuses:
            self.message_user(request, f"{rows[0].reference} est « {rows[0].get_status_display()} » : « {decision.label} » n'est plus possible.", level=messages.WARNING)
            return None
        return HttpResponseRedirect(reverse("admin:orders_returnrequest_decision", args=[rows[0].pk, kind]))

    @admin.action(description="Approuver le retour (instructions de renvoi)", permissions=["approve"])
    def approve_selected(self, request, queryset):
        return self._go(request, queryset, "approve")

    @admin.action(description="Refuser le retour (note obligatoire)", permissions=["reject"])
    def reject_selected(self, request, queryset):
        return self._go(request, queryset, "reject")

    @admin.action(description="Marquer comme reçu (état de chaque article)", permissions=["receive"])
    def receive_selected(self, request, queryset):
        return self._go(request, queryset, "receive")

    @admin.action(description="Enregistrer le remboursement (mode et référence)", permissions=["refund"])
    def refund_selected(self, request, queryset):
        return self._go(request, queryset, "refund")
