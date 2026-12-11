"""
Vérification de l'étape « admin » : vrai site d'administration (vrais gabarits Django), vrai formulaire de modification
posté par un client de test connecté, base éphémère à vrais commits. On contrôle ce que fait l'administration — droits par
rôle, statut qui suit le suivi, un e-mail par événement, décisions sur les justificatifs, garde-fous — pas son HTML.

    python verify_admin.py            # toutes les sections
    python verify_admin.py orders     # une section
"""
import os
import re
import sys
import tempfile
from datetime import timedelta
from decimal import Decimal

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.conf import settings
from django.test.utils import setup_test_environment

setup_test_environment()
settings.MEDIA_ROOT = tempfile.mkdtemp(prefix="nayra_media_")
settings.ALLOWED_HOSTS = ["testserver", "localhost"]

from django.db import connection

connection.creation.create_test_db(verbosity=0)

import core.emails as core_emails

core_emails.render_to_string = lambda name, ctx: f"<p>{name}</p>"  # gabarits d'e-mail : étape ultérieure

from django import forms
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone

import orders.notifications as order_notifications
from bookings.models import AlterationTier, FittingBooking, TimeSlot
from catalog.models import Category, Product, ProductImage, ProductType, Review
from core.models import CheckoutSettings, CompanyInfo
from orders.models import (
    Order, OrderItem, OrderStatus, PaymentMethod, PaymentProof, PaymentProofStatus, PaymentState, ShipmentStage,
)
from stores.models import Store

User = get_user_model()
PASSED = []
SECTIONS = {}


def check(label, condition):
    assert condition, f"ÉCHEC : {label}"
    PASSED.append(label)
    print(f"  ok  {label}")


def section(fn):
    SECTIONS[fn.__name__] = fn
    return fn


# -- Aides ---------------------------------------------------------------------------------------------------------
def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def field_data(bf):
    """Valeur postable d'un champ lié, comme le navigateur la renverrait."""
    widget, name, value = bf.field.widget, bf.html_name, bf.value()
    widget = getattr(widget, "widget", widget)  # l'admin enveloppe les champs relationnels (RelatedFieldWidgetWrapper)
    if isinstance(widget, (forms.FileInput, forms.ClearableFileInput)):
        return {}
    if isinstance(widget, forms.MultiWidget):
        parts = widget.decompress(value) if value not in (None, "") else [None] * len(widget.widgets)
        return {f"{name}_{i}": ("" if p is None else str(p)) for i, p in enumerate(parts)}
    if isinstance(widget, forms.CheckboxInput):
        return {name: "on"} if value else {}
    if isinstance(widget, forms.SelectMultiple) or isinstance(value, (list, tuple)):
        return {name: [str(v) for v in (value or [])]}
    return {name: "" if value is None else str(value)}


def collect(response):
    """Tout ce que le navigateur renverrait en enregistrant la fiche telle qu'affichée (formulaire + inlines + gestion)."""
    data = {}
    for bf in response.context["adminform"].form:
        data.update(field_data(bf))
    for inline in response.context["inline_admin_formsets"]:
        formset = inline.formset
        for bf in formset.management_form:
            data.update(field_data(bf))
        for form in formset.forms:
            for bf in form:
                data.update(field_data(bf))
    data["_save"] = "Enregistrer"
    return data


def stage_prefix(response, stage):
    for inline in response.context["inline_admin_formsets"]:
        if inline.formset.model.__name__ == "ShipmentEvent":
            for i, form in enumerate(inline.formset.forms):
                if form.instance.stage == stage:
                    return f"{inline.formset.prefix}-{i}"
    raise AssertionError(f"étape {stage} introuvable")


def submit_order(client, order, **overrides):
    url = reverse("admin:orders_order_change", args=[order.pk])
    page = client.get(url)
    assert page.status_code == 200, page.status_code
    data = collect(page)
    data.update(overrides)
    return client.post(url, data), page


def make_order(lines=(), email="cliente@x.dz", method=PaymentMethod.MANUAL, total="1000"):
    from django.db import transaction

    with transaction.atomic():
        order = Order.objects.create(
            guest_email=email, contact_first_name="Amel", contact_last_name="B", contact_email=email, contact_phone="0550123456",
            delivery_street="1 rue X", delivery_city="Alger", delivery_postal_code="16000", delivery_wilaya="16",
            payment_method=method, subtotal=Decimal(total), total=Decimal(total),
        )
        for product, qty in lines:
            OrderItem.objects.create(order=order, product=product, product_name_snapshot=product.name,
                                     unit_price_snapshot=product.price, quantity=qty)
    mail.outbox.clear()
    return order


def mails_to(address, fragment=""):
    return [m for m in mail.outbox if address in m.to and fragment in m.subject]


def alerts(order):
    return [m for m in mail.outbox if f"Commande {order.reference} modifiée par" in m.subject]


def stock(product):
    return Product.objects.get(pk=product.pk).stock_quantity


class World:
    pass


def build_world():
    w = World()
    w.admin = User.objects.create_superuser("admin_root", "root@nayra.dz", "Pass123!x")
    w.vendeuse = User.objects.create_user("vendeuse", "vendeuse@nayra.dz", "Pass123!x", first_name="Salima", is_staff=True)
    w.vendeuse.groups.add(Group.objects.get(name=settings.COMMERCIAL_GROUP_NAME))
    w.cat = Category.objects.create(name="Robes", product_type=ProductType.CLOTHING)
    w.cat_a = Category.objects.create(name="Foulards", product_type=ProductType.ACCESSORY)
    w.dress = Product.objects.create(slug="robe", name="Robe", product_type=ProductType.CLOTHING, category=w.cat, price=Decimal("6900"), stock_quantity=20)
    w.dress2 = Product.objects.create(slug="robe-2", name="Robe 2", product_type=ProductType.CLOTHING, category=w.cat, price=Decimal("8000"), stock_quantity=20)
    w.scarf = Product.objects.create(slug="foulard", name="Foulard", product_type=ProductType.ACCESSORY, category=w.cat_a, price=Decimal("1500"), stock_quantity=10)
    w.superclient = client_for(w.admin)
    w.comclient = client_for(w.vendeuse)
    return w


def run(only=None):
    w = build_world()
    for name, fn in SECTIONS.items():
        if only and name != only:
            continue
        print(name)
        fn(w)
    print(f"\n{len(PASSED)} vérifications réussies.")


# ================================================================================================================
INLINE_ONLY = {
    "CartItem", "CompareItem", "FavoriteItem", "HomeCarouselSlide", "HomeHeroStat", "HomeMarqueeItem", "HomeShowcasePanel", "Option",
    "OrderItem", "RefundRecord", "ReturnItem", "ProductColor", "ProductImage", "ProductSize", "ProductSpec", "RecommendedAccessory", "RelatedProduct", "ShipmentEvent",
    "TeamMember", "TimelineEvent", "UserProfile", "ValueProp",
}
APPS = ["core", "accounts", "stores", "programs", "support", "cart", "bookings", "catalog", "orders", "content"]
ENGLISH = re.compile(r"\b(the|and|of|for|Order|Customer|Delivery|Payment|Cancel|Selected|Status|Confirm|Reject|Save|Add|Delete|Items?|Name|Active)\b")


@section
def registry(w):
    from django.apps import apps

    models = [m for app in APPS for m in apps.get_app_config(app).get_models()]
    missing = {m.__name__ for m in models if not admin.site.is_registered(m)}
    check("chaque modèle a son administration, sauf les lignes qui n'existent qu'en inline", missing == INLINE_ONLY)

    broken = []
    for model in models:
        if not admin.site.is_registered(model):
            continue
        opts = model._meta
        r = w.superclient.get(reverse(f"admin:{opts.app_label}_{opts.model_name}_changelist"), follow=True)
        if r.status_code != 200:
            broken.append((model.__name__, "liste", r.status_code))
        r = w.superclient.get(reverse(f"admin:{opts.app_label}_{opts.model_name}_add"))
        if r.status_code not in (200, 403):  # 403 : ajout interdit (commandes, justificatifs, messages, paniers…)
            broken.append((model.__name__, "ajout", r.status_code))
    check("toutes les listes et formulaires d'ajout s'affichent (aucune erreur de configuration)", not broken)

    r = w.superclient.get(reverse("admin:index"))
    check("administration en français : en-tête, titre et sous-titre de l'index",
          r.status_code == 200 and "NAYRA — Administration" in r.content.decode() and "Gestion de la boutique" in r.content.decode())

    # P17 : aucune chaîne anglaise dans les libellés écrits à la main (fieldsets, descriptions, actions, colonnes calculées)
    texts = []
    for model, model_admin in admin.site._registry.items():
        if model._meta.app_label not in APPS:
            continue
        for _, options in (model_admin.fieldsets or ()):
            texts += [str(_ or ""), str(options.get("description", ""))]
        for action in model_admin.actions or ():
            fn = getattr(model_admin, action, None)
            texts.append(str(getattr(fn, "short_description", "")))
        for column in model_admin.list_display:
            fn = getattr(model_admin, column, None)
            texts.append(str(getattr(fn, "short_description", "")))
    english = sorted({m.group(0) for t in texts for m in ENGLISH.finditer(t)})
    check(f"P17 : aucun mot anglais dans les titres, descriptions, actions et colonnes ({english or 'rien'})", not english)

    r = w.comclient.get(reverse("admin:index"))
    body = r.content.decode()
    check("menu du Commercial : commandes et réservations, sans justificatifs, produits ni réglages",
          r.status_code == 200 and "Commandes" in body and "Justificatifs de paiement" not in body
          and "Produits" not in body and "Réglages" not in body and "Wilayas" not in body)
    check("un compte sans droit staff est renvoyé vers la connexion", Client().get(reverse("admin:index")).status_code == 302)


# ================================================================================================================
@section
def orders(w):
    spy = []
    original = order_notifications.send_order_status_update
    order_notifications.send_order_status_update = lambda order: (spy.append(list(getattr(order, "_tracking_change_lines", []))), original(order))[1]
    import orders.admin as orders_admin

    original_alert = orders_admin.notify_commercial_order_action
    summaries = []
    orders_admin.notify_commercial_order_action = lambda order, user, summary, previous_status=None: (
        summaries.append(summary), original_alert(order, user, summary, previous_status=previous_status))[1]
    w.summaries = summaries
    try:
        _orders_section(w, spy)
    finally:
        order_notifications.send_order_status_update = original
        orders_admin.notify_commercial_order_action = original_alert


def _orders_section(w, spy):
    cl = w.superclient
    order = make_order(lines=[(w.dress, 2)])
    url = reverse("admin:orders_order_change", args=[order.pk])
    page = cl.get(url)
    html = page.content.decode()
    check("commande : fiche affichée avec lignes, suivi et justificatifs (six étapes semées)",
          page.status_code == 200 and len(order.shipment_events.all()) == 6 and "Justificatifs" in html)
    check("commande : ni ajout ni formulaire d'ajout", cl.get(reverse("admin:orders_order_add")).status_code == 403)

    # -- seul le statut s'édite : un montant posté est ignoré
    data = collect(page)
    forged = {**data, "total": "1", "payment_state": "confirmed", "reference": "NAY-0000-0000"}
    cl.post(url, forged)
    order.refresh_from_db()
    check("montants, référence et état du paiement : jamais modifiables (champ posté ignoré)",
          order.total == Decimal("1000") and order.payment_state != PaymentState.CONFIRMED and order.reference.startswith("NAY-20"))

    # -- cocher « Expédiée » sans date : datée maintenant, statut suit, UN seul e-mail qui porte les changements
    mail.outbox.clear()
    spy.clear()
    prefix = stage_prefix(page, ShipmentStage.SHIPPED)
    r, _ = submit_order(cl, order, **{f"{prefix}-is_complete": "on", f"{prefix}-carrier": "Yalidine", f"{prefix}-tracking_number": "YAL123"})
    order.refresh_from_db()
    shipped = order.shipment_events.get(stage=ShipmentStage.SHIPPED)
    check("suivi : étape cochée sans date -> datée maintenant", r.status_code == 302 and shipped.is_complete and shipped.occurred_at is not None
          and abs((timezone.now() - shipped.occurred_at).total_seconds()) < 60)
    check("suivi : le statut SUIT l'étape (« Expédiée »)", order.status == OrderStatus.SHIPPED)
    check("un seul e-mail à la cliente pour statut + suivi (pas deux)", len(mails_to("cliente@x.dz")) == 1 and "Expédiée" in mails_to("cliente@x.dz")[0].subject)
    check("l'e-mail de statut porte les lignes de suivi, ancien → nouveau",
          len(spy) == 1 and any("Transporteur : — → Yalidine" in line for line in spy[0]) and any("Numéro de suivi : — → YAL123" in line for line in spy[0])
          and any("État : En attente → Terminée" in line for line in spy[0]))
    check("administrateur : aucune alerte (elle ne vise que le Commercial)", not alerts(order))

    # -- enregistrer sans rien changer : rien n'est envoyé
    mail.outbox.clear()
    submit_order(cl, order)
    check("enregistrer sans changement : aucun e-mail, statut inchangé", not mail.outbox and Order.objects.get(pk=order.pk).status == OrderStatus.SHIPPED)

    # -- transporteur seul modifié : mise à jour d'expédition, statut intact, UN e-mail
    mail.outbox.clear()
    page = cl.get(url)
    prefix = stage_prefix(page, ShipmentStage.SHIPPED)
    submit_order(cl, order, **{f"{prefix}-carrier": "Zr Express"})
    sent = mails_to("cliente@x.dz")
    check("transporteur modifié seul : un e-mail « Mise à jour de l'expédition », statut intact",
          len(sent) == 1 and "Mise à jour de l'expédition" in sent[0].subject and Order.objects.get(pk=order.pk).status == OrderStatus.SHIPPED)

    # -- décocher : la date part et le statut redescend
    mail.outbox.clear()
    page = cl.get(url)
    prefix = stage_prefix(page, ShipmentStage.SHIPPED)
    data = collect(page)
    data.pop(f"{prefix}-is_complete", None)
    cl.post(url, data)
    order.refresh_from_db()
    shipped = order.shipment_events.get(stage=ShipmentStage.SHIPPED)
    check("décocher : l'étape perd sa date, le statut redescend « En traitement »", not shipped.is_complete and shipped.occurred_at is None
          and order.status == OrderStatus.PROCESSING)
    check("décocher : un seul e-mail à la cliente", len(mails_to("cliente@x.dz")) == 1)

    # -- statut choisi à la main dans le même envoi : il gagne sur le suivi
    mail.outbox.clear()
    page = cl.get(url)
    prefix = stage_prefix(page, ShipmentStage.OUT_FOR_DELIVERY)
    submit_order(cl, order, status=OrderStatus.DELIVERED, **{f"{prefix}-is_complete": "on"})
    order.refresh_from_db()
    check("statut choisi à la main + étape cochée : le statut manuel gagne, un seul e-mail",
          order.status == OrderStatus.DELIVERED and len(mails_to("cliente@x.dz")) == 1)

    # -- Commercial : vue limitée
    com = w.comclient
    o2 = make_order(lines=[(w.dress, 1)], email="autre@x.dz")
    Order.objects.filter(pk=o2.pk).update(chargily_checkout_id="chk_secret_42", chargily_checkout_url="https://pay.test/chk_secret_42")
    cpage = com.get(reverse("admin:orders_order_change", args=[o2.pk]))
    chtml = cpage.content.decode()
    check("Commercial : fiche affichée sans les champs de passerelle ni le bloc des justificatifs",
          cpage.status_code == 200 and "chk_secret_42" not in chtml and "pay.test" not in chtml and "Justificatifs" not in chtml
          and str(Order._meta.get_field("chargily_checkout_id").verbose_name) not in chtml
          and str(Order._meta.get_field("chargily_checkout_url").verbose_name) not in chtml)
    check("Commercial : l'administrateur, lui, voit les champs de passerelle", "chk_secret_42" in w.superclient.get(reverse("admin:orders_order_change", args=[o2.pk])).content.decode())
    check("Commercial : ne supprime jamais une commande", com.get(reverse("admin:orders_order_delete", args=[o2.pk])).status_code == 403
          and com.post(reverse("admin:orders_order_delete", args=[o2.pk]), {"post": "yes"}).status_code == 403 and Order.objects.filter(pk=o2.pk).exists())
    check("Commercial : n'a pas la file des justificatifs", com.get(reverse("admin:orders_paymentproof_changelist")).status_code == 403)

    # -- Commercial change statut + suivi dans un seul envoi : un e-mail cliente, UNE alerte à l'administration
    mail.outbox.clear()
    spy.clear()
    w.summaries.clear()
    prefix = stage_prefix(cpage, ShipmentStage.SHIPPED)
    r, _ = submit_order(com, o2, **{f"{prefix}-is_complete": "on", f"{prefix}-tracking_number": "ZR77"})
    o2.refresh_from_db()
    check("Commercial : statut qui suit le suivi, comme pour l'administrateur", r.status_code == 302 and o2.status == OrderStatus.SHIPPED)
    check("Commercial : un seul e-mail à la cliente", len(mails_to("autre@x.dz")) == 1)
    a = alerts(o2)
    check("Commercial : UNE seule alerte, adressée à l'administration seule", len(a) == 1 and a[0].to == [settings.ADMIN_NOTIFICATION_EMAIL])
    check("l'alerte dit quoi : suivi (numéro ancien → nouveau) ET statut aligné, dans un seul texte",
          len(w.summaries) == 1 and "Numéro de suivi : — → ZR77" in w.summaries[0] and "Statut aligné sur le suivi : En traitement → Expédiée" in w.summaries[0])

    mail.outbox.clear()
    w.summaries.clear()
    cpage = com.get(reverse("admin:orders_order_change", args=[o2.pk]))
    r, _ = submit_order(com, o2, status=OrderStatus.DELIVERED)
    check("Commercial : changement de statut seul -> une alerte, un e-mail cliente",
          Order.objects.get(pk=o2.pk).status == OrderStatus.DELIVERED and len(alerts(o2)) == 1 and len(mails_to("autre@x.dz")) == 1
          and w.summaries == ["Statut : Expédiée → Livrée."])

    # -- annulation : action en lot, stock restitué UNE fois, un e-mail, alerte Commercial
    o3 = make_order(lines=[(w.dress, 3)], email="annul@x.dz")
    before = stock(w.dress)
    mail.outbox.clear()
    post = {"action": "cancel_selected_orders", "_selected_action": [o3.pk], "index": 0}
    r = com.post(reverse("admin:orders_order_changelist"), post, follow=True)
    o3.refresh_from_db()
    check("annulation en lot : statut « Annulée », date posée, stock restitué",
          o3.status == OrderStatus.CANCELLED and o3.cancelled_at is not None and stock(w.dress) == before + 3)
    check("annulation : un e-mail à la cliente et une alerte à l'administration", len(mails_to("annul@x.dz")) == 1 and len(alerts(o3)) == 1)
    mail.outbox.clear()
    r = com.post(reverse("admin:orders_order_changelist"), post, follow=True)
    check("annuler deux fois : aucun second rendement de stock, aucun e-mail, message clair",
          stock(w.dress) == before + 3 and not mail.outbox and "déjà" in r.content.decode())

    # -- une commande annulée n'est jamais ressuscitée
    cpage = w.superclient.get(reverse("admin:orders_order_change", args=[o3.pk]))
    check("commande annulée : le champ statut n'est plus modifiable", "status" not in cpage.context["adminform"].form.fields)
    prefix = stage_prefix(cpage, ShipmentStage.DELIVERED)
    mail.outbox.clear()
    submit_order(w.superclient, o3, status=OrderStatus.PROCESSING, **{f"{prefix}-is_complete": "on"})
    o3.refresh_from_db()
    check("commande annulée : ni statut forcé ni suivi ne la ressuscitent, stock inchangé", o3.status == OrderStatus.CANCELLED and stock(w.dress) == before + 3)

    # -- suppression : l'administrateur seul
    o4 = make_order(email="supp@x.dz")
    r = w.superclient.post(reverse("admin:orders_order_delete", args=[o4.pk]), {"post": "yes"})
    check("l'administrateur peut supprimer une commande", r.status_code == 302 and not Order.objects.filter(pk=o4.pk).exists())

    # -- l'action « annuler » est-elle offerte à qui n'a pas le droit de modifier ? non
    plain = User.objects.create_user("lecteur", "lecteur@x.dz", "Pass123!x", is_staff=True)
    from django.contrib.auth.models import Permission
    plain.user_permissions.add(Permission.objects.get(codename="view_order"))
    o5 = make_order(email="lecteur@x.dz")
    r = client_for(plain).post(reverse("admin:orders_order_changelist"), {"action": "cancel_selected_orders", "_selected_action": [o5.pk], "index": 0})
    check("sans droit de modification, l'action d'annulation est refusée", Order.objects.get(pk=o5.pk).status != OrderStatus.CANCELLED)


# ================================================================================================================
def make_transfer_order(email, amount="1000", declared="1000"):
    order = make_order(email=email, method=PaymentMethod.BARIDIMOB, total=amount)
    proof = PaymentProof.objects.create(
        order=order, file=SimpleUploadedFile(f"{email}.pdf", b"%PDF-1.4 test", content_type="application/pdf"),
        amount_declared=None if declared is None else Decimal(declared), transaction_reference="TX" + email[:3],
    )
    mail.outbox.clear()
    return order, proof


@section
def proofs(w):
    from orders.admin import PaymentProofAdmin

    cl, com = w.superclient, w.comclient
    o_ok, p_ok = make_transfer_order("ok@x.dz")
    o_bad, p_bad = make_transfer_order("bad@x.dz", declared="900")
    o_none, p_none = make_transfer_order("none@x.dz", declared=None)
    o_old, p_old = make_transfer_order("old@x.dz")
    PaymentProof.objects.filter(pk=p_old.pk).update(status=PaymentProofStatus.CONFIRMED)
    check("justificatif déposé : la commande passe « en cours de vérification »", Order.objects.get(pk=o_ok.pk).payment_state == PaymentState.UNDER_REVIEW)

    admin_obj = PaymentProofAdmin(PaymentProof, admin.site)
    check("liste : « montant = total » vrai, faux, ou indéterminé quand rien n'est déclaré",
          [admin_obj.declared_matches_total(p) for p in (PaymentProof.objects.get(pk=p_ok.pk), PaymentProof.objects.get(pk=p_bad.pk), PaymentProof.objects.get(pk=p_none.pk))] == [True, False, None])
    r = cl.get(reverse("admin:orders_paymentproof_changelist"))
    statuses = [p.status for p in r.context["cl"].result_list]
    check("liste : les justificatifs EN ATTENTE d'abord, les traités ensuite", r.status_code == 200 and statuses[:3] == ["pending"] * 3 and statuses[-1] == "confirmed")
    check("justificatifs : ni ajout ni suppression (piste d'audit)", cl.get(reverse("admin:orders_paymentproof_add")).status_code == 403
          and cl.get(reverse("admin:orders_paymentproof_delete", args=[p_ok.pk])).status_code == 403)

    changelist = reverse("admin:orders_paymentproof_changelist")
    # -- refus d'une fiche sans note : refusé, rien ne change
    url = reverse("admin:orders_paymentproof_change", args=[p_bad.pk])
    page = cl.get(url)
    data = collect(page)
    data.update(status="rejected", review_note="   ")
    r = cl.post(url, data)
    check("refus sans note : erreur de formulaire, rien n'est décidé, aucun e-mail",
          r.status_code == 200 and "review_note" in r.context["adminform"].form.errors
          and PaymentProof.objects.get(pk=p_bad.pk).status == "pending" and not mail.outbox)
    data.update(review_note="Le montant viré (900 DA) ne correspond pas au total.")
    r = cl.post(url, data)
    o_bad.refresh_from_db()
    p_bad.refresh_from_db()
    check("refus avec note : décidé par l'administrateur, daté, commande « refusée » et téléversement ré-ouvert",
          r.status_code == 302 and p_bad.status == "rejected" and p_bad.reviewed_by == w.admin and p_bad.reviewed_at is not None
          and o_bad.payment_state == PaymentState.REJECTED and o_bad.can_upload_payment_proof)
    check("refus : un seul e-mail à la cliente", len(mails_to("bad@x.dz", "Justificatif à corriger")) == 1)

    # -- confirmation en lot, deux justificatifs : un e-mail chacun, une seule fois
    mail.outbox.clear()
    post = {"action": "confirm_selected_proofs", "_selected_action": [p_ok.pk, p_none.pk, p_old.pk], "index": 0}
    r = cl.post(changelist, post, follow=True)
    check("confirmation en lot : en attente confirmés, le déjà traité ignoré avec un message",
          PaymentProof.objects.get(pk=p_ok.pk).status == "confirmed" and PaymentProof.objects.get(pk=p_none.pk).status == "confirmed"
          and "déjà traité" in r.content.decode())
    o_ok.refresh_from_db()
    check("confirmation : paiement de la commande « confirmé », vérificatrice et date enregistrées",
          o_ok.payment_state == PaymentState.CONFIRMED and PaymentProof.objects.get(pk=p_ok.pk).reviewed_by == w.admin
          and PaymentProof.objects.get(pk=p_ok.pk).reviewed_at is not None)
    check("confirmation : un seul e-mail « Paiement confirmé » par commande", len(mails_to("ok@x.dz", "Paiement confirmé")) == 1 and len(mails_to("none@x.dz", "Paiement confirmé")) == 1
          and not mails_to("old@x.dz"))
    mail.outbox.clear()
    cl.post(changelist, post, follow=True)
    check("confirmer deux fois : aucun second e-mail", not mail.outbox)

    # -- refus en lot : page intermédiaire qui exige la note
    o_a, p_a = make_transfer_order("a@x.dz")
    o_b, p_b = make_transfer_order("b@x.dz")
    pick = {"action": "reject_selected_proofs", "_selected_action": [p_a.pk, p_b.pk], "index": 0}
    r = cl.post(changelist, pick)
    check("refus en lot : une page demande d'abord le motif, rien n'est encore décidé",
          r.status_code == 200 and "Motif du refus" in r.content.decode() and PaymentProof.objects.get(pk=p_a.pk).status == "pending" and not mail.outbox)
    r = cl.post(changelist, {**pick, "apply": "1", "review_note": "   "})
    check("refus en lot sans motif : la page revient avec l'erreur, rien n'est décidé",
          r.status_code == 200 and "la cliente doit corriger" in r.content.decode() and PaymentProof.objects.get(pk=p_a.pk).status == "pending" and not mail.outbox)
    r = cl.post(changelist, {**pick, "apply": "1", "review_note": "Capture illisible : renvoyez le reçu complet."}, follow=True)
    pa, pb = PaymentProof.objects.get(pk=p_a.pk), PaymentProof.objects.get(pk=p_b.pk)
    check("refus en lot avec motif : les deux refusés avec LE MÊME motif mot pour mot, vérificatrice enregistrée",
          pa.status == pb.status == "rejected" and pa.review_note == pb.review_note == "Capture illisible : renvoyez le reçu complet." and pa.reviewed_by == w.admin)
    check("refus en lot : un e-mail par cliente, ré-ouverture du téléversement",
          len(mails_to("a@x.dz", "Justificatif à corriger")) == 1 and len(mails_to("b@x.dz", "Justificatif à corriger")) == 1
          and Order.objects.get(pk=o_a.pk).can_upload_payment_proof)
    mail.outbox.clear()
    r = cl.post(changelist, {**pick, "apply": "1", "review_note": "autre"}, follow=True)
    check("refus en lot d'un justificatif déjà refusé : ignoré, aucun e-mail", not mail.outbox and PaymentProof.objects.get(pk=p_a.pk).review_note != "autre")

    # -- décision depuis la fiche de la commande (inline)
    o_c, p_c = make_transfer_order("c@x.dz")
    url = reverse("admin:orders_order_change", args=[o_c.pk])
    page = cl.get(url)
    prefix = next(i.formset.prefix for i in page.context["inline_admin_formsets"] if i.formset.model is PaymentProof)
    data = collect(page)
    data[f"{prefix}-0-status"] = "confirmed"
    r = cl.post(url, data)
    p_c.refresh_from_db()
    check("décision depuis la commande : confirmée, vérificatrice enregistrée, paiement confirmé, un e-mail",
          r.status_code == 302 and p_c.status == "confirmed" and p_c.reviewed_by == w.admin
          and Order.objects.get(pk=o_c.pk).payment_state == PaymentState.CONFIRMED and len(mails_to("c@x.dz", "Paiement confirmé")) == 1)

    # -- le Commercial n'a aucune prise sur les justificatifs
    o_d, p_d = make_transfer_order("d@x.dz")
    check("Commercial : ni liste, ni fiche, ni action de justificatif",
          com.get(changelist).status_code == 403 and com.get(reverse("admin:orders_paymentproof_change", args=[p_d.pk])).status_code == 403
          and com.post(changelist, {"action": "confirm_selected_proofs", "_selected_action": [p_d.pk], "index": 0}).status_code == 403
          and PaymentProof.objects.get(pk=p_d.pk).status == "pending")
    commercial_page = com.get(reverse("admin:orders_order_change", args=[o_d.pk]))
    check("Commercial : la commande ne montre aucun justificatif, même en pièce jointe", "d@x.dz.pdf" not in commercial_page.content.decode()
          and not any(i.formset.model is PaymentProof for i in commercial_page.context["inline_admin_formsets"]))


# ================================================================================================================
def inline_prefix(page, model_name):
    return next(i.formset.prefix for i in page.context["inline_admin_formsets"] if i.formset.model.__name__ == model_name)


def make_store(name, wilaya="16", city="Alger"):
    return Store.objects.create(name=name, city=city, wilaya=wilaya, address=f"1 rue {name}, {city}", phone="021 00 00 00",
                                latitude=Decimal("36.75"), longitude=Decimal("3.05"), hours="9h-19h")


def make_fitting(store, product, date, slot="morning", email="f@x.dz", status="requested"):
    return FittingBooking.objects.create(product=product, store=store, date=date, time_slot=slot, first_name="F", last_name="F",
                                         email=email, phone="0550", usual_size="M", terms_acknowledged=True, status=status)


@section
def people(w):
    from accounts.models import UserProfile, WardrobeEntry
    from bookings.admin import FittingBookingAdmin
    from bookings.models import AlterationBooking
    from django.contrib.messages.storage.fallback import FallbackStorage
    from django.test import RequestFactory

    cl = w.superclient
    for code, label in (("morning", "Matin (9h00 - 13h00)"), ("afternoon", "Après-midi (13h00 - 17h00)")):
        TimeSlot.objects.get_or_create(code=code, defaults={"label": label})
    s1, s2 = make_store("Alger Centre"), make_store("Oran", wilaya="31", city="Oran")
    day = timezone.localdate() + timedelta(days=3)

    # -- utilisateurs : le profil s'édite en ligne ; « personnel de magasin » exige un magasin
    user = User.objects.create_user("agent", "agent@x.dz", "Pass123!x")
    url = reverse("admin:auth_user_change", args=[user.pk])
    page = cl.get(url)
    prefix = inline_prefix(page, "UserProfile")
    check("utilisateur : le profil (rôle, magasin, préférences) s'édite sur la fiche", page.status_code == 200 and "role" in page.context["inline_admin_formsets"][0].formset.forms[0].fields)
    data = collect(page)
    data[f"{prefix}-0-role"] = "store_staff"
    r = cl.post(url, data)
    check("rôle « personnel de magasin » sans magasin : refusé, rien n'est enregistré", r.status_code == 200 and UserProfile.objects.get(user=user).role == "customer")
    data[f"{prefix}-0-store"] = str(s1.pk)
    r = cl.post(url, data)
    profile = UserProfile.objects.get(user=user)
    check("rôle « personnel de magasin » avec magasin : enregistré", r.status_code == 302 and profile.role == "store_staff" and profile.store == s1)
    check("liste des utilisateurs : colonne du rôle en français", "Personnel de magasin" in cl.get(reverse("admin:auth_user_changelist")).content.decode())

    # -- magasins : pas de désactivation avec des réservations en cours
    fit = make_fitting(s1, w.dress, day)
    url = reverse("admin:stores_store_change", args=[s1.pk])
    data = collect(cl.get(url))
    data.pop("is_active", None)
    r = cl.post(url, data, follow=True)
    s1.refresh_from_db()
    check("magasin avec réservation en cours : reste actif, avertissement en français", s1.is_active and "est resté actif" in r.content.decode())
    FittingBooking.objects.filter(pk=fit.pk).update(status="completed")
    cl.post(url, data, follow=True)
    s1.refresh_from_db()
    check("magasin sans réservation en cours : désactivation permise", not s1.is_active)
    data["is_active"] = "on"
    cl.post(url, data)
    check("réactivation toujours permise", Store.objects.get(pk=s1.pk).is_active)

    # -- réservations : un créneau confirmé ailleurs est une erreur de formulaire, jamais un 500
    a = make_fitting(s1, w.dress, day, slot="afternoon", email="a@x.dz")
    b = make_fitting(s1, w.dress2, day, slot="afternoon", email="b@x.dz")
    mail.outbox.clear()
    url_a = reverse("admin:bookings_fittingbooking_change", args=[a.pk])
    data = collect(cl.get(url_a))
    data["status"] = "confirmed"
    r = cl.post(url_a, data)
    check("réservation confirmée depuis l'administration : un seul e-mail à la cliente", r.status_code == 302 and len(mails_to("a@x.dz")) == 1)
    url_b = reverse("admin:bookings_fittingbooking_change", args=[b.pk])
    data = collect(cl.get(url_b))
    data["status"] = "confirmed"
    r = cl.post(url_b, data)
    errors = str(r.context["adminform"].form.errors) if r.status_code == 200 else ""
    check("même créneau déjà confirmé : le formulaire refuse (200) pour CE motif, jamais d'erreur serveur, rien d'écrit",
          r.status_code == 200 and "Un autre rendez-vous est déjà confirmé" in errors and "contrainte" not in errors.lower() and "product" not in errors
          and FittingBooking.objects.get(pk=b.pk).status == "requested" and len(mails_to("b@x.dz")) == 0)
    request = RequestFactory().post("/")
    request.user = w.admin
    request.session = {}
    request._messages = FallbackStorage(request)
    twin = FittingBooking.objects.get(pk=b.pk)
    twin.status = "confirmed"
    FittingBookingAdmin(FittingBooking, admin.site).save_model(request, twin, None, True)
    check("même créneau par un chemin qui saute la validation (liste modifiable) : message d'erreur, jamais un 500",
          FittingBooking.objects.get(pk=b.pk).status == "requested" and any("déjà confirmé" in str(m) for m in request._messages))
    cdata = collect(w.comclient.get(url_b))
    cdata["status"] = "cancelled"
    r = w.comclient.post(url_b, cdata)
    check("Commercial : traite une réservation depuis l'administration (annulée, un e-mail)",
          r.status_code == 302 and FittingBooking.objects.get(pk=b.pk).status == "cancelled" and len(mails_to("b@x.dz")) == 1)

    # -- retouche terminée depuis l'administration : l'entretien conseillé avance (même signal que la file)
    entry = WardrobeEntry.objects.create(user=user, product=w.dress, piece_code="NAYADMTEST000001")
    tier, _ = AlterationTier.objects.get_or_create(name="hem", defaults={"price": Decimal("800")})
    alt = AlterationBooking.objects.create(
        wardrobe_entry=entry, product=w.dress, store=s2, alteration_tier=tier, date=day, time_slot="morning", user=user,
        contact_first_name="A", contact_last_name="B", contact_email="alt@x.dz", contact_phone="0550", status="confirmed",
    )
    url = reverse("admin:bookings_alterationbooking_change", args=[alt.pk])
    data = collect(cl.get(url))
    data["status"] = "completed"
    cl.post(url, data)
    entry.refresh_from_db()
    check("retouche terminée depuis l'administration : « entretien conseillé » avancé, comme depuis la file",
          AlterationBooking.objects.get(pk=alt.pk).status == "completed" and entry.care_due_at is not None)
    check("créneau : le code n'est modifiable qu'à la création", "code" not in cl.get(reverse("admin:bookings_timeslot_change", args=[TimeSlot.objects.get(code="morning").pk])).context["adminform"].form.fields)


# ================================================================================================================
@section
def catalog(w):
    import io

    import tablib
    from catalog.admin import ProductAdmin
    from catalog.resources import CategoryResource, ProductResource
    from django.test import RequestFactory
    from PIL import Image

    cl = w.superclient
    # -- inlines selon le type (BR-CAT-05)
    request = RequestFactory().get("/")
    request.user = w.admin
    model_admin = ProductAdmin(Product, admin.site)
    names = lambda obj: {type(i).__name__ for i in model_admin.get_inline_instances(request, obj)}
    check("fiche vêtement : personnalisations et accessoires recommandés proposés", {"OptionGroupInline", "RecommendedAccessoryInline"} <= names(w.dress))
    check("fiche accessoire : ni personnalisations ni accessoires recommandés", not ({"OptionGroupInline", "RecommendedAccessoryInline"} & names(w.scarf)))
    check("fiche accessoire : tailles, couleurs, images proposées", {"ProductSizeInline", "ProductColorInline", "ProductImageInline"} <= names(w.scarf))
    check("ajout de produit : tous les blocs (le type n'est pas encore choisi)", {"OptionGroupInline", "RecommendedAccessoryInline", "ProductSizeInline"} <= names(None))

    # -- activation conditionnée (BR-CAT-06), contrôlée APRÈS l'enregistrement des images
    def png(name="p.png"):
        buf = io.BytesIO()
        Image.new("RGB", (4, 4), "white").save(buf, "PNG")
        return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")

    def add_product(slug, with_image):
        add_url = reverse("admin:catalog_product_add")
        page = cl.get(add_url)
        data = collect(page)
        data.update(slug=slug, name=slug.title(), product_type="clothing", category=str(w.cat.pk), price="5000", stock_quantity="3", is_active="on")
        if with_image:
            data[f"{inline_prefix(page, 'ProductImage')}-0-image"] = png(f"{slug}.png")
        return cl.post(add_url, data, follow=True)

    r = add_product("sans-image", with_image=False)
    check("produit actif sans image : enregistré mais gardé inactif, avertissement en français",
          not Product.objects.get(slug="sans-image").is_active and "Resté inactif" in r.content.decode() and "au moins une image" in r.content.decode())
    r = add_product("avec-image", with_image=True)
    check("produit actif avec image : publié", Product.objects.get(slug="avec-image").is_active and Product.objects.get(slug="avec-image").images.count() == 1)
    ProductImage.objects.filter(product=w.dress).exists() or ProductImage.objects.create(product=w.dress, image="products/x.jpg")

    # -- import / export : `full_clean` appliqué (un accessoire ne reçoit pas de film produit)
    headers = ["slug", "name", "product_type", "category", "price", "old_price", "description", "stock_quantity", "low_stock_threshold",
               "is_pre_order", "badge", "video_trailer_url", "is_active"]
    good = ["jupe-import", "Jupe import", "clothing", w.cat.slug, "4200", "", "", "5", "2", "0", "", "", "0"]
    bad = ["foulard-film", "Foulard film", "accessory", w.cat_a.slug, "900", "", "", "5", "2", "0", "", "https://www.youtube.com/watch?v=abc", "0"]
    dataset = tablib.Dataset(good, bad, headers=headers)
    result = ProductResource().import_data(dataset, raise_errors=False, dry_run=False)
    check("import : la ligne valide est créée, l'accessoire avec film est refusé par la validation du modèle",
          Product.objects.filter(slug="jupe-import").exists() and not Product.objects.filter(slug="foulard-film").exists() and result.has_validation_errors())
    again = ProductResource().import_data(tablib.Dataset(good, headers=headers), raise_errors=False, dry_run=False)
    check("import : relancer le même fichier ne change rien (clé = slug)", not again.has_errors() and Product.objects.filter(slug="jupe-import").count() == 1)
    exported = ProductResource().export().dict
    check("export : une ligne par produit, catégorie par son slug", any(row["slug"] == "jupe-import" and row["category"] == w.cat.slug for row in exported))
    cat_result = CategoryResource().import_data(tablib.Dataset(["jupes-import", "Jupes import", "clothing", "1"], headers=["slug", "name", "product_type", "is_active"]), raise_errors=False, dry_run=False)
    check("import des catégories : créée par son slug", not cat_result.has_errors() and Category.objects.filter(slug="jupes-import").exists())

    # -- avis : masquer un avis rafraîchit la note en cache ; « Achat vérifié » n'est pas saisissable
    Review.objects.filter(product=w.dress).delete()
    review = Review.objects.create(product=w.dress, author_name="Cliente", rating=5, is_approved=True)
    check("avis approuvé : compté sur le produit", Product.objects.get(pk=w.dress.pk).review_count_cached == 1)
    url = reverse("admin:catalog_review_change", args=[review.pk])
    data = collect(cl.get(url))
    data.pop("is_approved", None)
    data["is_verified_purchase"] = "on"
    cl.post(url, data)
    review.refresh_from_db()
    check("avis masqué par l'administration : la note en cache du produit est rafraîchie", Product.objects.get(pk=w.dress.pk).review_count_cached == 0 and not review.is_approved)
    check("« Achat vérifié » : posé par le serveur, un envoi forgé est ignoré", not review.is_verified_purchase)

    # -- groupes de personnalisation : options depuis la fiche du groupe
    from catalog.models import OptionGroup

    group = OptionGroup.objects.create(product=w.dress, name="Doublure")
    page = cl.get(reverse("admin:catalog_optiongroup_change", args=[group.pk]))
    check("groupe de personnalisation : ses options se gèrent sur sa fiche", page.status_code == 200 and len(page.context["inline_admin_formsets"]) == 1)


# ================================================================================================================
@section
def content(w):
    from cart.models import Cart
    from catalog.models import Favorites
    from content.models import HomeHeroStat, HomePageContent, LegalDocument
    from support.models import ContactMessage

    cl, com = w.superclient, w.comclient
    # -- singletons : une seule fiche, ni ajout ni suppression, la liste y renvoie
    for model_name, label in (("core_companyinfo", "identité"), ("core_checkoutsettings", "réglages de commande"), ("content_homepagecontent", "accueil"),
                              ("content_aboutpagecontent", "à propos"), ("content_supportpagecontent", "contact"), ("content_notfoundpagecontent", "404")):
        r = cl.get(reverse(f"admin:{model_name}_changelist"))
        target = r.url if r.status_code == 302 else ""
        pk = target.rstrip("/").split("/")[-2] if target else None
        ok = (r.status_code == 302 and "/change/" in target
              and cl.get(reverse(f"admin:{model_name}_add")).status_code == 403
              and cl.get(reverse(f"admin:{model_name}_delete", args=[pk])).status_code == 403)
        check(f"singleton « {label} » : la liste mène à la fiche, plus d'ajout, pas de suppression", ok)

    # -- accueil : lignes répétées ajoutables sans déploiement
    home = HomePageContent.get_solo()
    url = reverse("admin:content_homepagecontent_change", args=[home.pk])
    page = cl.get(url)
    check("accueil : quatre blocs de lignes répétées (chiffres, défilement, diapositives, panneaux)", len(page.context["inline_admin_formsets"]) == 4)
    prefix = inline_prefix(page, "HomeHeroStat")
    data = collect(page)
    data.update({f"{prefix}-0-value": "12", f"{prefix}-0-label": "Magasins", f"{prefix}-0-sort_order": "0"})
    cl.post(url, data)
    check("accueil : une ligne de chiffre ajoutée depuis l'administration", HomeHeroStat.objects.filter(home=home, value="12", label="Magasins").exists())

    # -- textes légaux : le slug est l'un des deux connus, puis figé
    r = cl.post(reverse("admin:content_legaldocument_add"), {"slug": "cgu", "title": "X", "last_updated": "2026-01-01", "body": "<p>x</p>"})
    check("document légal : un slug inconnu est refusé (la page serait introuvable)", r.status_code == 200 and not LegalDocument.objects.filter(slug="cgu").exists())
    r = cl.post(reverse("admin:content_legaldocument_add"), {"slug": "terms", "title": "Conditions", "last_updated": "2026-01-01", "body": "<p>{legal_name}</p>"})
    doc = LegalDocument.objects.get(slug="terms")
    check("document légal : « terms » créé", r.status_code == 302)
    check("document légal : le slug n'est plus modifiable une fois créé", "slug" not in cl.get(reverse("admin:content_legaldocument_change", args=[doc.pk])).context["adminform"].form.fields)

    # -- lecture seule : paniers, favoris ; messages de contact
    cart = Cart.objects.create(session_key="abc123")
    fav = Favorites.objects.create(session_key="abc123")
    check("paniers et favoris : consultables par le Commercial, jamais modifiables",
          com.get(reverse("admin:cart_cart_change", args=[cart.pk])).status_code == 200
          and com.post(reverse("admin:cart_cart_change", args=[cart.pk]), {"session_key": "zzz"}).status_code == 403
          and com.get(reverse("admin:catalog_favorites_change", args=[fav.pk])).status_code == 200
          and cl.post(reverse("admin:cart_cart_change", args=[cart.pk]), {"session_key": "zzz"}).status_code == 403
          and Cart.objects.get(pk=cart.pk).session_key == "abc123")
    check("paniers : pas d'ajout à la main", cl.get(reverse("admin:cart_cart_add")).status_code == 403)
    msg = ContactMessage.objects.create(department="sales", name="Nadia", email="nadia@x.dz", subject="Taille", message="Bonjour")
    check("message de contact : pas d'ajout, seul « traité » se modifie", cl.get(reverse("admin:support_contactmessage_add")).status_code == 403
          and "message" not in cl.get(reverse("admin:support_contactmessage_change", args=[msg.pk])).context["adminform"].form.fields)
    check("compte de vente : fiche d'identité affichée avec le bloc virement", "Compte de vente" in cl.get(reverse("admin:core_companyinfo_change", args=[CompanyInfo.get_solo().pk])).content.decode())
    check("réglages de commande : l'avertissement sur la carte est en français",
          "validé le compte" in cl.get(reverse("admin:core_checkoutsettings_change", args=[CheckoutSettings.get_solo().pk])).content.decode())


# ================================================================================================================
@section
def statistics(w):
    import csv
    import io

    from cart.models import Cart, CartItem
    from core import metrics
    from core.constants import get_wilaya_name
    from core.models import Wilaya
    from core.utils import format_money
    from django.urls import resolve

    NB = "\u202f"
    Order.objects.all().delete()  # les sections précédentes ont laissé des commandes : les chiffres attendus partent de zéro
    Cart.objects.all().delete()
    Wilaya.objects.get_or_create(code="16", defaults={"name": "Alger"})
    Wilaya.objects.get_or_create(code="31", defaults={"name": "Oran"})
    Wilaya.objects.update_or_create(code="99", defaults={"name": "Ancienne", "is_active": False})
    cust = User.objects.create_user("cliente_stat", "stat@x.dz", "Pass123!x")
    now = timezone.now()

    def order(days_ago, total, status, method=PaymentMethod.MANUAL, user=None, wilaya="16", lines=(), shipping="0", vat="0", discount="0", email=None, first="Amel"):
        o = make_order(lines=lines, email=email or f"s{days_ago}{status}@x.dz", method=method, total=total)
        Order.objects.filter(pk=o.pk).update(
            placed_at=now - timedelta(days=days_ago), status=status, user=user, delivery_wilaya=wilaya, contact_first_name=first,
            shipping_cost=Decimal(shipping), vat_amount=Decimal(vat), discount_amount=Decimal(discount), subtotal=Decimal(total),
        )
        return Order.objects.get(pk=o.pk)

    A = order(2, "15300", OrderStatus.DELIVERED, method=PaymentMethod.CIB, user=cust, lines=[(w.dress, 2), (w.scarf, 1)], shipping="600", vat="100", discount="300")
    B = order(5, "7500", OrderStatus.PROCESSING, wilaya="31", lines=[(w.dress, 1)], shipping="800", first='=HYPERLINK("http://evil.test")')
    C = order(3, "34500", OrderStatus.CANCELLED, lines=[(w.dress, 5)])
    D = order(40, "3000", OrderStatus.DELIVERED, lines=[(w.scarf, 2)])
    E = order(70, "6900", OrderStatus.DELIVERED, lines=[(w.dress, 1)])
    F = order(80, "100", OrderStatus.DELIVERED, wilaya="99")

    # -- argent : un seul format
    check("argent : « 6 900 DA » (espace fine insécable), virgule décimale, pas de décimale sur un montant entier",
          format_money(6900) == f"6{NB}900 DA" and format_money(Decimal("1692.90")) == f"1{NB}692,90 DA" and format_money(0) == "0 DA"
          and format_money(None) == "0 DA" and format_money(1234567) == f"1{NB}234{NB}567 DA" and format_money("500.00") == "500 DA")
    check("wilaya désactivée : les commandes passées gardent son nom", get_wilaya_name("99") == "Ancienne" and get_wilaya_name("16") == "Alger" and get_wilaya_name("77") == "77")

    # -- filtres : une valeur invalide ne casse rien
    f = metrics.parse_filters({"preset": "bogus", "status": "hacked", "wilaya": "zz", "category": "999999", "customer": "x", "group": "year"})
    check("filtres invalides : retombent sur « pas de filtre », période 30 jours",
          f["preset"] == "30d" and f["status"] == "" and f["wilaya"] == "" and f["category"] == "" and f["customer"] == "" and f["group"] == "auto")
    f = metrics.parse_filters({"date_from": "2026-03-10", "date_to": "2026-01-05"})
    check("dates personnalisées inversées : remises dans l'ordre", f["preset"] == "custom" and f["date_from"] < f["date_to"])
    check("wilaya désactivée : acceptée comme filtre (ses commandes existent)", metrics.parse_filters({"wilaya": "99"})["wilaya"] == "99")

    # -- chiffres de la période (30 jours) : les annulées sont exclues du chiffre d'affaires
    m = metrics.build_metrics(metrics.parse_filters({}))
    k = m["kpi"]
    check("chiffre d'affaires, commandes, panier moyen, pièces : commandes NON annulées de la période",
          k["revenue"] == Decimal("22800") and k["orders"] == 2 and k["aov"] == Decimal("11400.00") and k["units"] == 4)
    check("livré, livraison, remises, TVA : sommes sur les mêmes commandes",
          k["delivered_revenue"] == Decimal("15300") and k["shipping"] == Decimal("1400") and k["discounts"] == Decimal("300") and k["vat"] == Decimal("100"))
    check("annulées : nombre et taux = annulées ÷ toutes les commandes de la période", m["cancelled"] == 1 and m["total_orders"] == 3 and round(m["cancel_rate"], 2) == 33.33)
    check("période précédente de même durée : variation du chiffre d'affaires et des commandes",
          round(m["previous"]["revenue"], 1) == 660.0 and round(m["previous"]["orders"], 1) == 100.0)
    check("« toute la période » : pas de période précédente à comparer", metrics.build_metrics(metrics.parse_filters({"preset": "all"}))["previous"] is None)

    # -- séries et regroupement
    check("30 jours : regroupé par jour, 30 barres ; la somme de la série = le chiffre d'affaires",
          m["group"] == "day" and len(m["series"]) == 30 and sum(p["revenue"] for p in m["series"]) == k["revenue"] and sum(p["orders"] for p in m["series"]) == 2)
    check("graphique : barres en SVG calculées côté serveur, étiquettes en français", len(m["revenue_chart"]["bars"]) == 30
          and any(b["label"].split(" ")[-1] in metrics.MONTHS for b in m["revenue_chart"]["bars"] if b["label"]))
    check("regroupement automatique : 90 jours = semaines, plus d'un an = mois, choix explicite respecté",
          metrics.build_metrics(metrics.parse_filters({"preset": "90d"}))["group"] == "week"
          and metrics.build_metrics(metrics.parse_filters({"date_from": (timezone.localdate() - timedelta(days=400)).isoformat()}))["group"] == "month"
          and metrics.build_metrics(metrics.parse_filters({"group": "month"}))["group"] == "month")
    check("infobulle : montant formaté et pluriel français", any(f"1{NB}400" not in b["tip"] and "commande" in b["tip"] for b in m["revenue_chart"]["bars"]) and
          any("DA (1 commande)" in b["tip"] for b in m["revenue_chart"]["bars"]) and not any("1 commandes" in b["tip"] for b in m["revenue_chart"]["bars"]))

    # -- chaque filtre
    def kp(**params):
        return metrics.build_metrics(metrics.parse_filters({"preset": "all", **params}))

    check("filtre statut « Livrée » (depuis toujours) : A, D, E, F", kp(status="delivered")["kpi"]["orders"] == 4)
    check("filtre mode de paiement : manuel = B, D, E, F ; carte = A seule", kp(payment_method="manual")["kpi"]["orders"] == 4 and kp(payment_method="cib")["kpi"]["orders"] == 1
          and len(kp(payment_method="cib")["by_payment"]) == 1)
    check("filtre wilaya Oran : une seule commande", kp(wilaya="31")["kpi"]["orders"] == 1 and kp(wilaya="31")["kpi"]["revenue"] == Decimal("7500"))
    check("filtre wilaya désactivée : sa commande, avec le NOM de la wilaya", kp(wilaya="99")["by_wilaya"][0]["label"] == "Ancienne")
    check("filtre cliente : avec compte = A seule ; invitée = les autres", kp(customer="registered")["kpi"]["orders"] == 1 and kp(customer="guest")["kpi"]["orders"] == 4)
    acc = kp(product_type="accessory")
    check("filtre type « accessoire » : les commandes qui en contiennent (total complet), tableaux = lignes correspondantes seulement",
          acc["kpi"]["orders"] == 2 and acc["kpi"]["revenue"] == Decimal("18300") and [(p["name"], p["units"]) for p in acc["top_products"]] == [("Foulard", 3)])
    check("filtre accessoire : le tableau par type ne montre que les accessoires", len(acc["by_type"]) == 1 and acc["lines_total"] == Decimal("4500"))
    cat = kp(category=str(w.cat.pk))
    check("filtre catégorie : commandes contenant la catégorie, lignes de cette catégorie seulement",
          cat["kpi"]["orders"] == 3 and {p["name"] for p in cat["top_products"]} == {"Robe"} and cat["lines_total"] == Decimal("27600"))
    top = kp()["top_products"]
    check("meilleures ventes : triées par chiffre d'affaires, avec la part", top[0]["name"] == "Robe" and top[0]["share"] > top[-1]["share"] and round(sum(p["share"] for p in top), 1) == 100.0)
    check("répartition par état de paiement présente", len(kp()["by_payment_state"]) >= 1)

    # -- panneau « à traiter » : ignore les filtres
    Product.objects.exclude(pk__in=[w.dress.pk, w.dress2.pk, w.scarf.pk]).update(is_active=False)  # produits laissés par les autres sections
    low = Product.objects.create(slug="stock-bas", name="Bas", product_type=ProductType.CLOTHING, category=w.cat, price=Decimal("5000"), stock_quantity=2, low_stock_threshold=5)
    Product.objects.create(slug="epuise", name="Épuisée", product_type=ProductType.CLOTHING, category=w.cat, price=Decimal("5000"), stock_quantity=0, low_stock_threshold=5)
    Product.objects.create(slug="precommande", name="Précommande", product_type=ProductType.CLOTHING, category=w.cat, price=Decimal("5000"), stock_quantity=0, low_stock_threshold=5, is_pre_order=True)
    Product.objects.create(slug="inactif", name="Inactive", product_type=ProductType.CLOTHING, category=w.cat, price=Decimal("5000"), stock_quantity=1, low_stock_threshold=5, is_active=False)
    Product.objects.create(slug="plein", name="Plein", product_type=ProductType.CLOTHING, category=w.cat, price=Decimal("5000"), stock_quantity=50, low_stock_threshold=5)
    Product.objects.filter(pk__in=[w.dress.pk, w.dress2.pk, w.scarf.pk]).update(stock_quantity=99)
    o_proof, _ = make_transfer_order("stat-proof@x.dz")
    cart = Cart.objects.create(session_key="stat-cart")
    CartItem.objects.create(cart=cart, product=w.dress2, quantity=2)
    live = metrics.live_numbers(w.admin)
    check("stock bas : seuil PROPRE à chaque pièce, épuisées d'abord, ni précommande ni inactive ni pleine",
          [p.name for p in live["low_stock"]] == ["Épuisée", "Bas"] and live["low_stock_count"] == 2)
    check("à préparer : commandes « En traitement » (B + la commande par virement)", live["awaiting_fulfilment"] == 2)
    check("justificatifs à vérifier : comptés (en attente) pour l'administrateur, masqués pour le Commercial",
          live["proofs_to_review"] == 1 and metrics.live_numbers(w.vendeuse)["proofs_to_review"] is None)
    check("paniers ouverts : nombre et valeur", live["open_carts"] == 1 and live["open_cart_value"] == Decimal("16000"))
    check("le panneau ignore les filtres", metrics.build_metrics(metrics.parse_filters({"status": "cancelled"}))["live"]["awaiting_fulfilment"] == 2)

    # -- export CSV : exactement les commandes filtrées
    response = w.superclient.get(reverse("statistiques"), {"export": "csv"})
    raw = response.content.decode("utf-8")
    rows = list(csv.reader(io.StringIO(raw.lstrip("\ufeff")), delimiter=";"))
    filtered = list(metrics.filtered_orders(metrics.parse_filters({})).values_list("reference", flat=True))
    check("export CSV : type, nom de fichier daté, BOM pour Excel",
          response.status_code == 200 and response["Content-Type"].startswith("text/csv") and raw.startswith("\ufeff")
          and f"nayra-commandes-{timezone.localdate():%Y%m%d}.csv" in response["Content-Disposition"])
    check("export CSV : l'en-tête est en français, séparé par des points-virgules", rows[0][:3] == ["Référence", "Date", "Statut"] and len(rows[0]) == 17 and rows[0][-2:] == ["Retours", "Remboursé (DA)"])
    check("export CSV : EXACTEMENT les commandes filtrées (annulées comprises), pas une de plus", sorted(r[0] for r in rows[1:]) == sorted(filtered) and len(rows) - 1 == 4)
    row_a = next(r for r in rows if r[0] == A.reference)
    check("export CSV : libellés lisibles et montants à virgule décimale (Excel en français)", row_a[2] == "Livrée" and row_a[14] == "15300,00" and row_a[6] == "Alger" and "." not in row_a[14] and row_a[-2:] == ["0", "0,00"])
    row_b = next(r for r in rows if r[0] == B.reference)
    check("export CSV : une formule saisie par une cliente est neutralisée (apostrophe)", row_b[7].startswith("'=HYPERLINK"))
    narrow = w.superclient.get(reverse("statistiques"), {"export": "csv", "status": "delivered", "preset": "all"}).content.decode()
    check("export CSV : suit les mêmes filtres que la page", narrow.count("NAY-") == 4)

    # -- accès
    url = reverse("statistiques")
    plain = User.objects.create_user("personnel_simple", "ps@x.dz", "Pass123!x", is_staff=True)
    check("l'adresse /admin/statistiques/ n'est pas avalée par l'administration", url == "/admin/statistiques/" and resolve(url).url_name == "statistiques")
    check("visiteuse et cliente : renvoyées vers la connexion de l'administration",
          Client().get(url).status_code == 302 and "login" in Client().get(url).url and client_for(cust).get(url).status_code == 302)
    check("personnel sans droit (ni administrateur ni Commercial) : 403, export compris", client_for(plain).get(url).status_code == 403
          and client_for(plain).get(url, {"export": "csv"}).status_code == 403)
    r = w.comclient.get(url)
    html = r.content.decode()
    check("Commercial : page affichée, sans le compteur des justificatifs", r.status_code == 200 and "Justificatifs de paiement à vérifier" not in html and r.context["m"]["live"]["proofs_to_review"] is None)
    check("Commercial : export CSV permis", w.comclient.get(url, {"export": "csv"}).status_code == 200)
    r = w.superclient.get(url)
    html = r.content.decode()
    check("administrateur : page avec le compteur des justificatifs", r.status_code == 200 and "Justificatifs de paiement à vérifier" in html)
    check("page en français : titres, filtres, montants « 22 800 DA »", all(t in html for t in ("Chiffre d'affaires", "Commandes à préparer", "Réinitialiser", "Exporter les commandes")) and format_money(r.context["m"]["kpi"]["revenue"]) in html and f"23{NB}800 DA" in html)  # 22 800 + la commande par virement de 1 000
    check("SVG : coordonnées avec point décimal (jamais la virgule française)", re.search(r'<rect x="[0-9]+\.[0-9]+"', html) is not None and not re.search(r'<rect x="[0-9]+,[0-9]', html))
    check("barres : largeur en attribut SVG (aucun style en ligne), point décimal jamais virgule", re.search(r'<rect class="mx-fill" width="[0-9]+(\.[0-9]+)?" height="7"', html) is not None and not re.search(r'class="mx-fill" width="[0-9]+,', html) and "width:" not in html.split("<body")[1])
    for params, label in (({"preset": "all"}, "tout"), ({"status": "cancelled"}, "annulées seules"), ({"date_from": "2026-01-01", "date_to": "2026-01-02"}, "période vide"), ({"category": str(w.cat.pk), "customer": "guest"}, "catégorie + invitée")):
        check(f"page : aucun plantage avec les filtres « {label} »", w.superclient.get(url, params).status_code == 200)
    check("page vide : message « Aucune donnée » plutôt qu'un graphique cassé", "Aucune donnée pour ces filtres." in w.superclient.get(url, {"date_from": "2026-01-01", "date_to": "2026-01-02"}).content.decode())
    index_super = w.superclient.get(reverse("admin:index")).content.decode()
    check("index de l'administration : lien « Statistiques » pour l'administrateur et le Commercial, pas pour le personnel simple",
          url in index_super and url in w.comclient.get(reverse("admin:index")).content.decode() and url not in client_for(plain).get(reverse("admin:index")).content.decode())
    english = [t for t in [l for _, l in metrics.PRESETS] + [l for _, l in metrics.GROUPS] + [l for _, l in metrics.CUSTOMER_CHOICES] + metrics.CSV_HEADER if ENGLISH.search(t)]
    check("P17 : aucun mot anglais dans les libellés de période, de regroupement, de filtre et d'export", not english)

    # -- [v2.1] retours : chiffre d'affaires net des remboursements, cartes « Retours », même ensemble filtré pour la page et le CSV
    from orders.models import ItemCondition, RefundMethod
    from orders.returns import approve_return, create_return_request, mark_received, record_refund

    dress_line = A.items.get(product=w.dress)
    scarf_line = A.items.get(product=w.scarf)
    done = create_return_request(A, {dress_line.pk: 1}, reason="size")
    approve_return(done, w.admin, "")
    mark_received(done, w.vendeuse, {i.pk: ItemCondition.GOOD for i in done.items.all()})
    record_refund(done, w.admin, method=RefundMethod.CCP, reference="STAT-1")
    refunded = done.refund.amount
    live_return = create_return_request(A, {scarf_line.pk: 1}, reason="changed_mind")
    m2 = metrics.build_metrics(metrics.parse_filters({}))
    k2, r2 = m2["kpi"], m2["returns"]
    from django.db.models import Sum
    valid_now = metrics.filtered_orders(metrics.parse_filters({})).exclude(status=OrderStatus.CANCELLED)
    gross = valid_now.aggregate(t=Sum("total"))["t"]  # la section a ajouté une commande par virement depuis le premier calcul
    check("chiffre d'affaires : NET du remboursement enregistré (brut − remboursé), brut conservé à côté",
          k2["revenue"] == gross - refunded and k2["gross_revenue"] == gross and k2["refunded"] == refunded and refunded > 0)
    check("panier moyen : calculé sur le brut (valeur à la commande) ; livré : net lui aussi ; nombre de commandes inchangé",
          k2["aov"] == (gross / valid_now.count()).quantize(Decimal("0.01")) and k2["delivered_revenue"] == Decimal("15300") - refunded and k2["orders"] == valid_now.count())
    check("série dans le temps : la somme des barres égale le chiffre d'affaires net (remboursement rattaché à la date de la commande)",
          sum(p["revenue"] for p in m2["series"]) == k2["revenue"])
    check("cartes retours : 2 demandes, 1 à traiter, 1 remboursée, total remboursé, taux = commandes avec retour ÷ commandes non annulées",
          r2["count"] == 2 and r2["open"] == 1 and r2["refunded_count"] == 1 and r2["refunded_total"] == refunded and r2["orders_with_return"] == 1
          and round(r2["rate"], 2) == round(100 / valid_now.count(), 2))
    check("à traiter maintenant : « retours à traiter » compte les retours vivants, ignore les filtres",
          metrics.live_numbers()["returns_to_process"] == 1 and metrics.build_metrics(metrics.parse_filters({"status": "cancelled"}))["live"]["returns_to_process"] == 1)
    page = w.superclient.get(reverse("statistiques"))
    page_html = page.content.decode()
    check("page : cartes « Retours » et « Remboursé » affichées, montant remboursé en DA, dix cartes, aucun style en ligne",
          page.status_code == 200 and "<h3>Retours</h3>" in page_html and "<h3>Remboursé</h3>" in page_html and format_money(refunded) in page_html
          and "Retours à traiter" in page_html and page_html.count('mx-kpi"') == 10 and not re.search(r"\sstyle=", page_html))
    csv2 = list(csv.reader(io.StringIO(w.superclient.get(reverse("statistiques"), {"export": "csv"}).content.decode().lstrip("\ufeff")), delimiter=";"))
    row_a2 = next(r for r in csv2 if r[0] == A.reference)
    check("CSV : colonnes « Retours » (demandes déposées, tous statuts) et « Remboursé (DA) » sur la commande, virgule décimale",
          row_a2[-2] == "2" and row_a2[-1] == str(refunded).replace(".", ",") and row_a2[14] == "15300,00")
    check("CSV et page lisent le même ensemble : somme des remboursés du fichier = total remboursé de la page",
          sum(Decimal(r[-1].replace(",", ".")) for r in csv2[1:]) == r2["refunded_total"] and sum(int(r[-2]) for r in csv2[1:]) == r2["count"])
    only_b = {"status": "processing", "preset": "all"}
    mb = metrics.build_metrics(metrics.parse_filters(only_b))
    csv_b = list(csv.reader(io.StringIO(w.superclient.get(reverse("statistiques"), {"export": "csv", **only_b}).content.decode().lstrip("\ufeff")), delimiter=";"))
    check("filtre « En traitement » : page et CSV excluent les retours de la commande livrée, ensemble identique",
          mb["returns"]["count"] == 0 and mb["kpi"]["refunded"] == 0 and sum(int(r[-2]) for r in csv_b[1:]) == 0 and sum(Decimal(r[-1].replace(",", ".")) for r in csv_b[1:]) == 0)
    from orders.returns import cancel_by_customer
    cancel_by_customer(live_return)
    m3 = metrics.build_metrics(metrics.parse_filters({}))
    check("un retour annulé n'est plus « à traiter » mais reste compté dans les demandes ; le remboursé ne bouge pas",
          m3["returns"]["open"] == 0 and m3["returns"]["count"] == 2 and metrics.live_numbers()["returns_to_process"] == 0 and m3["kpi"]["revenue"] == k2["revenue"])


@section
def returns(w):
    """[v2.1] 2d : décisions du personnel sur les retours, par rôle ; alerte du Commercial ; suppression ; la commande reste intacte."""
    from catalog.models import Product
    from orders.models import ItemCondition, RefundMethod, RefundRecord, ReturnRequest, ReturnStatus
    from orders.returns import create_return_request

    cust = User.objects.create_user("cliente_ret", "ret@x.dz", "Pass123!x")
    plain = User.objects.create_user("simple_ret", "simple@nayra.dz", "Pass123!x", is_staff=True)

    def delivered(email, lines):
        o = make_order(lines=lines, email=email, total=str(sum(p.price * q for p, q in lines)))
        Order.objects.filter(pk=o.pk).update(status=OrderStatus.DELIVERED, user=cust)
        return Order.objects.get(pk=o.pk)

    def new_return(order, reason="size"):
        line = order.items.first()
        rr = create_return_request(order, {line.pk: 1}, reason=reason)
        mail.outbox.clear()
        return rr

    def url(rr, kind):
        return reverse("admin:orders_returnrequest_decision", args=[rr.pk, kind])

    def change_url(rr):
        return reverse("admin:orders_returnrequest_change", args=[rr.pk])

    sc, cc = w.superclient, w.comclient
    plain_client = client_for(plain)
    order = delivered("r1@x.dz", [(w.dress, 2), (w.scarf, 1)])
    snapshot = Order.objects.filter(pk=order.pk).values("subtotal", "total", "status", "payment_state", "contact_email", "shipping_cost", "vat_amount").get()
    rr = new_return(order)

    # -- droits par rôle
    check("groupe Commercial : voir et modifier les retours, voir leurs articles ; ni suppression, ni remboursement, ni ajout",
          all(w.vendeuse.has_perm(f"orders.{c}") for c in ("view_returnrequest", "change_returnrequest", "view_returnitem"))
          and not any(w.vendeuse.has_perm(f"orders.{c}") for c in ("delete_returnrequest", "add_returnrequest", "view_refundrecord", "add_refundrecord", "delete_returnitem")))
    check("personnel simple (hors groupe) : aucun accès à la liste des retours",
          plain_client.get(reverse("admin:orders_returnrequest_changelist")).status_code == 403)
    check("liste des retours : l'administrateur et le Commercial la voient",
          sc.get(reverse("admin:orders_returnrequest_changelist")).status_code == 200 and cc.get(reverse("admin:orders_returnrequest_changelist")).status_code == 200)
    check("aucun bouton d'ajout (un retour naît de la demande de la cliente)",
          sc.get(reverse("admin:orders_returnrequest_add")).status_code == 403)
    page = sc.get(change_url(rr))
    html = page.content.decode()
    check("fiche, administrateur, retour « Demandé » : consultation seule (pas de bouton Enregistrer), liens Approuver et Refuser seulement",
          page.status_code == 200 and 'name="_save"' not in html and url(rr, "approve") in html and url(rr, "reject") in html
          and url(rr, "receive") not in html and url(rr, "refund") not in html)
    page = cc.get(change_url(rr))
    check("fiche, Commercial, retour « Demandé » : aucun lien de décision, aucun remboursement affiché",
          page.status_code == 200 and url(rr, "approve") not in page.content.decode() and url(rr, "reject") not in page.content.decode()
          and not any(i.formset.model is RefundRecord for i in page.context["inline_admin_formsets"]))
    check("la fiche refuse d'enregistrer : un POST sur la fiche ne change rien",
          sc.post(change_url(rr), {"status": ReturnStatus.APPROVED}).status_code == 403 and ReturnRequest.objects.get(pk=rr.pk).status == ReturnStatus.REQUESTED)

    # -- le Commercial ne peut ni approuver, ni refuser, ni rembourser (même en connaissant l'adresse)
    before = ReturnRequest.objects.get(pk=rr.pk)
    for kind, data in (("approve", {"note": "ok"}), ("reject", {"note": "non"}), ("refund", {"method": "ccp", "reference": "X", "amount": "1", "paid_at": "2026-12-01"})):
        resp = cc.post(url(rr, kind), data)
        check(f"Commercial : POST direct sur « {kind} » refusé (retour inchangé, message d'erreur)",
              resp.status_code == 302 and ReturnRequest.objects.get(pk=rr.pk).status == before.status and not mails_to("r1@x.dz"))
    check("Commercial : les actions de la liste n'offrent que « Marquer comme reçu »",
          {c[0] for c in cc.get(reverse("admin:orders_returnrequest_changelist")).context["action_form"].fields["action"].choices} - {""} == {"receive_selected"})
    acts = {c[0] for c in cc.get(reverse("admin:orders_returnrequest_changelist")).context["action_form"].fields["action"].choices}
    check("Commercial : ni « approuver », ni « refuser », ni « rembourser », ni « supprimer » dans les actions", not acts & {"approve_selected", "reject_selected", "refund_selected", "delete_selected"})
    check("administrateur : les quatre décisions sont proposées dans la liste",
          {"approve_selected", "reject_selected", "receive_selected", "refund_selected"} <= {c[0] for c in sc.get(reverse("admin:orders_returnrequest_changelist")).context["action_form"].fields["action"].choices})
    check("Commercial : la page « reçu » d'un retour « Demandé » renvoie à la fiche sans rien changer",
          cc.get(url(rr, "receive")).status_code == 302 and ReturnRequest.objects.get(pk=rr.pk).status == ReturnStatus.REQUESTED)
    check("décision inconnue ou retour inconnu : 404", sc.get(url(rr, "bogus")).status_code == 404
          and sc.get(reverse("admin:orders_returnrequest_decision", args=[999999, "approve"])).status_code == 404)

    # -- refuser : note obligatoire, envoyée telle quelle
    check("refus sans note : la page se ré-affiche avec l'erreur, rien n'est enregistré, aucun e-mail",
          (lambda r: r.status_code == 200 and b"Indiquez" in r.content and ReturnRequest.objects.get(pk=rr.pk).status == ReturnStatus.REQUESTED and not mail.outbox)(sc.post(url(rr, "reject"), {"note": "   "})))
    rr_reject = new_return(delivered("r2@x.dz", [(w.dress, 1)]))
    resp = sc.post(url(rr_reject, "reject"), {"note": "Pièce portée : le retour est refusé."})
    got = ReturnRequest.objects.get(pk=rr_reject.pk)
    check("refus avec note : statut « Refusé », note, auteur et date enregistrés, redirection (PRG)",
          resp.status_code == 302 and got.status == ReturnStatus.REJECTED and got.decision_note == "Pièce portée : le retour est refusé." and got.reviewed_by == w.admin and got.reviewed_at)
    check("refus : un seul e-mail, à la cliente (le texte de la note est vérifié dans verify_emails)",
          len(mail.outbox) == 1 and mail.outbox[0].to == ["r2@x.dz"] and "refusé" in mail.outbox[0].subject.lower())
    mail.outbox.clear()
    check("retour refusé : plus aucune décision proposée, la page de décision renvoie à la fiche",
          sc.get(url(rr_reject, "approve")).status_code == 302 and url(rr_reject, "approve") not in sc.get(change_url(rr_reject)).content.decode())

    # -- approuver : note facultative
    mail.outbox.clear()
    resp = sc.post(url(rr, "approve"), {"note": "Renvoyez le colis à la boutique d'Alger."})
    got = ReturnRequest.objects.get(pk=rr.pk)
    check("approbation : statut « Approuvé », note = consigne de renvoi, auteur et date, PRG",
          resp.status_code == 302 and got.status == ReturnStatus.APPROVED and got.decision_note == "Renvoyez le colis à la boutique d'Alger." and got.reviewed_by == w.admin)
    check("approbation : un seul e-mail, à la cliente", len([m for m in mail.outbox if "r1@x.dz" in m.to]) == 1 and len(mail.outbox) == 1)
    mail.outbox.clear()
    check("double clic ou onglet périmé : une seconde approbation est refusée avec un message, sans second e-mail",
          sc.post(url(rr, "approve"), {"note": "encore"}).status_code == 302 and ReturnRequest.objects.get(pk=rr.pk).decision_note == "Renvoyez le colis à la boutique d'Alger." and not mail.outbox)

    # -- recevoir (Commercial) : un état par article, alerte à l'administration, stock
    page = cc.get(url(rr, "receive"))
    check("page « reçu » (Commercial) : un champ d'état par article retourné",
          page.status_code == 200 and all(f"condition_{i.pk}" in page.content.decode() for i in rr.items.all()))
    resp = cc.post(url(rr, "receive"), {})
    check("réception sans état : erreur, rien n'est enregistré",
          resp.status_code == 200 and ReturnRequest.objects.get(pk=rr.pk).status == ReturnStatus.APPROVED)
    stock_before = stock(w.dress)
    item = rr.items.first()
    resp = cc.post(url(rr, "receive"), {f"condition_{item.pk}": ItemCondition.GOOD})
    got = ReturnRequest.objects.get(pk=rr.pk)
    check("réception par le Commercial : « Reçu », réceptrice et date enregistrées, état de l'article enregistré, PRG",
          resp.status_code == 302 and got.status == ReturnStatus.RECEIVED and got.received_by == w.vendeuse and got.received_at
          and got.items.first().condition == ItemCondition.GOOD)
    check("réception en bon état : le stock remonte d'une unité, une seule fois", stock(w.dress) == stock_before + 1 and got.items.first().restocked_at)
    time_alerts = [m for m in mail.outbox if f"Retour {rr.reference} modifié par" in m.subject]
    check("alerte du Commercial : un seul e-mail à l'administration, qui dit quoi", len(time_alerts) == 1 and not mails_to("r1@x.dz"))
    mail.outbox.clear()
    check("le Commercial ne peut plus rien faire sur un retour « Reçu » : ni refuser, ni rembourser (et pas de seconde réception)",
          cc.post(url(rr, "refund"), {"method": "ccp", "reference": "R", "amount": "1", "paid_at": "2026-12-01"}).status_code == 302
          and cc.post(url(rr, "reject"), {"note": "x"}).status_code == 302 and ReturnRequest.objects.get(pk=rr.pk).status == ReturnStatus.RECEIVED
          and sc.post(url(rr, "receive"), {f"condition_{item.pk}": ItemCondition.GOOD}).status_code == 302 and stock(w.dress) == stock_before + 1)

    # -- rembourser (administrateur) : mode, référence, montant plafonné
    est = ReturnRequest.objects.get(pk=rr.pk).estimated_refund
    def refund_post(**kw):
        data = {"method": RefundMethod.CCP, "reference": "CCP-0042", "amount": str(est), "paid_at": "2026-12-11", "note": ""}
        data.update(kw)
        return sc.post(url(rr, "refund"), data)
    resp = refund_post(reference="  ")
    check("remboursement sans référence : erreur, aucun enregistrement", resp.status_code == 200 and not RefundRecord.objects.filter(return_request=rr).exists())
    resp = refund_post(amount=str(est + 1))
    check("remboursement au-dessus de l'estimation figée : refusé avec le plafond affiché", resp.status_code == 200 and b"d\xc3\xa9passe" in resp.content and not RefundRecord.objects.filter(return_request=rr).exists())
    resp = refund_post(amount="0")
    check("remboursement de zéro DA : refusé", resp.status_code == 200 and not RefundRecord.objects.filter(return_request=rr).exists())
    resp = refund_post(method="")
    check("remboursement sans mode : refusé", resp.status_code == 200 and not RefundRecord.objects.filter(return_request=rr).exists())
    resp = refund_post()
    got = ReturnRequest.objects.get(pk=rr.pk)
    check("remboursement valide : « Remboursé », un enregistrement (mode, référence, montant, date, auteur), PRG",
          resp.status_code == 302 and got.status == ReturnStatus.REFUNDED and got.refund.amount == est and got.refund.reference == "CCP-0042"
          and got.refund.method == RefundMethod.CCP and got.refund.recorded_by == w.admin and got.refunded_at)
    check("remboursement : un seul e-mail, à la cliente", len([m for m in mail.outbox if "r1@x.dz" in m.to]) == 1 and len(mail.outbox) == 1)
    mail.outbox.clear()
    check("deuxième remboursement (onglet périmé) : refusé, un seul enregistrement", refund_post(reference="CCP-9").status_code == 302 and RefundRecord.objects.filter(return_request=rr).count() == 1)

    # -- la commande n'a pas bougé
    check("la commande n'est jamais modifiée par les décisions : prix, contact, statut, état du paiement",
          Order.objects.filter(pk=order.pk).values("subtotal", "total", "status", "payment_state", "contact_email", "shipping_cost", "vat_amount").get() == snapshot)

    # -- refuser après réception (marchandise non conforme) ; réception « abîmée » : pas de remise en stock
    rr3 = new_return(delivered("r3@x.dz", [(w.scarf, 1)]), reason="defect")
    sc.post(url(rr3, "approve"), {"note": ""})
    stock_scarf = stock(w.scarf)
    cc.post(url(rr3, "receive"), {f"condition_{rr3.items.first().pk}": ItemCondition.DAMAGED})
    check("réception « abîmé » d'un défaut : pas de remise en stock", stock(w.scarf) == stock_scarf and not ReturnRequest.objects.get(pk=rr3.pk).items.first().restocked_at)
    page = sc.get(change_url(rr3)).content.decode()
    check("retour « Reçu » : l'administrateur peut refuser (non conforme) ou rembourser ; pas approuver", url(rr3, "reject") in page and url(rr3, "refund") in page and url(rr3, "approve") not in page)
    mail.outbox.clear()
    sc.post(url(rr3, "reject"), {"note": "Le colis ne correspond pas à la demande."})
    check("refus après réception : « Refusé », note verbatim, un e-mail", ReturnRequest.objects.get(pk=rr3.pk).status == ReturnStatus.REJECTED and len([m for m in mail.outbox if "r3@x.dz" in m.to]) == 1)

    # -- actions de la liste : un seul retour à la fois, redirection vers la page de décision
    rr4 = new_return(delivered("r4@x.dz", [(w.dress, 1)]))
    rr5 = new_return(delivered("r5@x.dz", [(w.dress, 1)]))
    resp = sc.post(reverse("admin:orders_returnrequest_changelist"), {"action": "approve_selected", "_selected_action": [rr4.pk]})
    check("action « Approuver » (un retour) : redirige vers sa page de décision", resp.status_code == 302 and resp["Location"].endswith(url(rr4, "approve")))
    resp = sc.post(reverse("admin:orders_returnrequest_changelist"), {"action": "approve_selected", "_selected_action": [rr4.pk, rr5.pk]})
    check("action sur deux retours : refusée avec un message, rien ne change",
          resp.status_code in (200, 302) and ReturnRequest.objects.filter(pk__in=[rr4.pk, rr5.pk], status=ReturnStatus.REQUESTED).count() == 2)
    resp = cc.post(reverse("admin:orders_returnrequest_changelist"), {"action": "approve_selected", "_selected_action": [rr4.pk]})
    check("Commercial : l'action « Approuver » forgée n'a aucun effet", ReturnRequest.objects.get(pk=rr4.pk).status == ReturnStatus.REQUESTED)

    # -- suppression : administrateur seul ; un retour remboursé est protégé
    check("suppression : le Commercial n'a pas le droit", cc.post(reverse("admin:orders_returnrequest_delete", args=[rr4.pk]), {"post": "yes"}).status_code == 403
          and ReturnRequest.objects.filter(pk=rr4.pk).exists())
    check("suppression d'un retour remboursé : impossible (le remboursement est protégé)",
          b"prot" in sc.get(reverse("admin:orders_returnrequest_delete", args=[rr.pk])).content.lower())
    sc.post(reverse("admin:orders_returnrequest_delete", args=[rr.pk]), {"post": "yes"})
    check("un retour remboursé survit à une suppression forcée", ReturnRequest.objects.filter(pk=rr.pk).exists() and RefundRecord.objects.filter(return_request=rr).exists())
    sc.post(reverse("admin:orders_returnrequest_delete", args=[rr4.pk]), {"post": "yes"})
    check("l'administrateur supprime un retour non remboursé ; ses unités sont libérées",
          not ReturnRequest.objects.filter(pk=rr4.pk).exists() and Order.objects.get(pk=rr4.order_id).items.first().returnable_quantity == 1)

    # -- langue, droits des sauvegardes, aucun style en ligne
    page = sc.get(url(rr5, "approve")).content.decode()
    check("page de décision : française, jeton CSRF, aucun attribut style", "csrfmiddlewaretoken" in page and "Instructions de renvoi" in page and not re.search(r"\sstyle=", page))
    rr6 = new_return(delivered("r6@x.dz", [(w.dress, 1)]))
    sc.post(url(rr6, "approve"), {"note": ""})
    sc.post(url(rr6, "receive"), {f"condition_{rr6.items.first().pk}": ItemCondition.GOOD})
    page = sc.get(url(rr6, "refund")).content.decode()
    check("page de remboursement : modes en français, plafond affiché", "Virement bancaire" in page and "CCP / BaridiMob" in page and "Espèces en magasin" in page and "Plafond" in page)


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else None)
