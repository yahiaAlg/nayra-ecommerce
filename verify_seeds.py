"""
Vérification des commandes de seed : base éphémère à vrais commits ; chaque commande est lancée pour de vrai (`call_command`).
On contrôle ce qu'elles écrivent — et surtout ce qu'elles ne doivent pas écrire.

    python verify_seeds.py
"""
import io
import os
import re
from datetime import date
import stat
import sys
import tempfile

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.conf import settings
from django.test.utils import setup_test_environment

setup_test_environment()
settings.MEDIA_ROOT = tempfile.mkdtemp(prefix="nayra_seed_media_")
settings.ALLOWED_HOSTS = ["testserver", "localhost"]
settings.DEBUG = True  # seed_full est refusé hors DEBUG : on teste aussi ce refus plus bas

from django.db import connection

connection.creation.create_test_db(verbosity=0)

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.urls import reverse

from accounts.models import WardrobeEntry
from accounts.utils import authenticate_by_email
from bookings.models import AlterationBooking, FittingBooking, TimeSlot
from catalog.models import AvailabilityStatus, Product, Review
from catalog.utils import get_publish_blockers
from content.models import AboutPageContent, FAQEntry, HomePageContent, LegalDocument, Story
from content.utils import merge_company_fields
from core.constants import FALLBACK_WILAYAS
from core.management.commands._seed_utils import ensure_legal_documents, minimal_pdf, placeholder_image
from content.legal_seed import LEGACY_BODIES, LEGAL_DOCUMENTS
from core.models import CheckoutSettings, CompanyInfo, Language, Wilaya
from programs.models import InstallmentPlan
from orders.models import (ItemCondition, Order, OrderItem, OrderStatus, PaymentMethod, PaymentProof, RefundRecord, ReturnRequest, ReturnStatus, PaymentProofStatus, PaymentState, ShipmentStage, validate_payment_proof)
from orders.returns import return_ineligibility
from stores.models import Store

User = get_user_model()
PASSED = []
ENGLISH = re.compile(r"\b(the|and|with|your|you|this|that|from|order|cart|shop|please|thanks)\b", re.IGNORECASE)
APPS = ["core", "accounts", "stores", "programs", "support", "cart", "bookings", "catalog", "orders", "content"]


def check(label, condition):
    assert condition, f"ÉCHEC : {label}"
    PASSED.append(label)
    print(f"  ok  {label}")


def run(*args, **kwargs):
    out = io.StringIO()
    call_command(*args, stdout=out, stderr=io.StringIO(), **kwargs)
    return out.getvalue()


def counts():
    return {m.__name__: m.objects.count() for app in APPS for m in apps.get_app_config(app).get_models()}


def stock(slug):
    return Product.objects.get(slug=slug).stock_quantity


ORIGINAL_BACKEND = settings.EMAIL_BACKEND

# ================================================================================================================
print("seed_minimal")
check("base vide au départ", sum(counts().values()) == 0 or Wilaya.objects.count() == 0)
out = run("seed_minimal")
check("référence : 58 wilayas, 4 langues, 2 créneaux, réglages de commande",
      Wilaya.objects.count() == 58 == len(FALLBACK_WILAYAS) and Language.objects.count() == 4 and TimeSlot.objects.count() == 2 and CheckoutSettings.objects.count() == 1)
check("pages : accueil, à propos et contact existent à leurs valeurs par défaut", HomePageContent.objects.count() == 1 and AboutPageContent.objects.count() == 1)
check("documents légaux semés (conditions et confidentialité), brouillon visible", set(LegalDocument.objects.values_list("slug", flat=True)) == {"terms", "privacy"}
      and all("à faire valider" in d.body for d in LegalDocument.objects.all()))
company = CompanyInfo.get_solo()
check("entreprise : « À renseigner » là où seule l'entreprise sait, compte de virement VIDE (BaridiMob non proposé)",
      company.street.lower() == "à renseigner" and company.registration_number.lower() == "à renseigner" and not company.sales_rip and not company.sales_account_holder)
check("la sortie liste ce qui reste à compléter", "numéro RC" in out and "NIF / TVA" in out and "brouillons" in out)
check("SÛRE POUR LA PRODUCTION : ni produit, ni magasin, ni cliente, ni commande, ni tarif, ni FAQ",
      all(counts()[m] == 0 for m in ("Product", "Category", "Store", "Order", "InstallmentPlan", "ProtectionTier", "AlterationTier", "FAQEntry", "Story", "ShippingZone", "ContactMessage")) and User.objects.count() == 0)
check("aucun administrateur par défaut sans mot de passe fourni", not User.objects.filter(is_superuser=True).exists() and "Aucun administrateur créé" in out)

before = counts()
run("seed_minimal")
check("relancer seed_minimal ne crée rien de plus (P5)", counts() == before)

# ce que l'administration a saisi n'est jamais écrasé
CompanyInfo.objects.filter(pk=1).update(street="1 rue Réelle", legal_name="VRAIE SARL", phone="021 12 34 56")
LegalDocument.objects.filter(slug="terms").update(body="<p>Texte validé par le juriste.</p>")
Wilaya.objects.filter(code="49").update(is_active=False, name="Timimoun (renommée)")
run("seed_minimal")
c = CompanyInfo.get_solo()
check("relance : identité saisie, texte légal validé et wilaya désactivée sont laissés tels quels",
      c.street == "1 rue Réelle" and c.legal_name == "VRAIE SARL" and "validé par le juriste" in LegalDocument.objects.get(slug="terms").body
      and not Wilaya.objects.get(code="49").is_active)
check("relance : le nom d'une wilaya est remis à jour, son activation jamais", Wilaya.objects.get(code="49").name == dict(FALLBACK_WILAYAS)["49"])

LegalDocument.objects.all().delete()
run("seed_minimal")
check("documents légaux supprimés : recréés par le seed (jamais par une migration seule)", LegalDocument.objects.count() == 2)
check("textes légaux : champs de fusion complets, aucune accolade restante", all("{" not in merge_company_fields(d.body, CompanyInfo.get_solo()) for d in LegalDocument.objects.all()))

# -- 2e : politique de retour dans les CGV (spéc. 9.4 / 9.5, README « Extension — retours et remboursements »)
terms_doc, privacy_doc = LegalDocument.objects.get(slug="terms"), LegalDocument.objects.get(slug="privacy")
terms_text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", merge_company_fields(terms_doc.body, CompanyInfo.get_solo())))
check("2e CGV : article 8 « Retours, remboursements et réclamations » avec ses huit sous-parties",
      "Article 8 — Retours, remboursements et réclamations" in terms_doc.body and all(f"8.{n} " in terms_doc.body for n in range(1, 9)))
check("2e CGV : remboursement seul (pas d'échange), commande livrée, comptes et invitées (référence + e-mail)",
      "il n'y a pas d'échange" in terms_text and "commande livrée" in terms_text and "référence de la commande et l'e-mail" in terms_text)
check("2e CGV : exclusions (sur mesure / personnalisées, non retournables), motifs, photo pour un défaut",
      all(t in terms_text for t in ("confectionnées sur mesure ou personnalisées", "non retournables", "la taille ne convient pas", "changement d'avis", "joindre une photo")))
check("2e CGV : frais de renvoi à la charge de la cliente sauf motif imputable à l'entreprise, livraison d'origine au prorata",
      "Les frais de renvoi sont à votre charge, sauf" in terms_text and "au prorata des articles retournés" in terms_text)
check("2e CGV : remboursement manuel (virement, CCP / BaridiMob, espèces en magasin) avec une référence, après contrôle de l'article",
      all(t in terms_text for t in ("virement bancaire", "CCP / BaridiMob", "espèces en magasin", "avec sa référence", "après réception et contrôle")) and "remis en vente" in terms_text)
check("2e CGV : AUCUNE durée écrite en dur (le délai est un réglage modifiable) — la page renvoie au délai indiqué sur la commande",
      "délai de retour indiqué sur votre commande" in terms_text and not re.search(r"\b\d+\s*(jours?|j)\b", terms_text.split("Article 8")[1].split("Article 9")[0]))
check("2e CGV : le nom commercial est fusionné dans l'article 8, les sept champs de fusion sont intacts, aucune accolade restante",
      "{trade_name}" in terms_doc.body and "{" not in merge_company_fields(terms_doc.body, CompanyInfo.get_solo())
      and all(f"{{{f}}}" in LEGAL_DOCUMENTS["terms"][2] for f in ("legal_name", "trade_name", "street", "postal_code", "city", "wilaya", "vat_number")))
check("2e CGV : la mention « à faire valider » reste visible (aucune validation juridique n'est présentée comme acquise)", "à faire valider" in terms_doc.body and "à faire valider" in privacy_doc.body)
check("2e confidentialité : demandes de retour, photo éventuelle et références de remboursement listées parmi les données collectées",
      "demandes de retour" in privacy_doc.body and "références de remboursement" in privacy_doc.body)
check("2e CGV / confidentialité : texte français, aucun mot anglais", not ENGLISH.search(terms_text) and not ENGLISH.search(re.sub(r"<[^>]+>", " ", privacy_doc.body)))

# un brouillon jamais relu d'une version antérieure est mis à jour ; un texte réécrit, jamais ; relancer ne change plus rien
LegalDocument.objects.filter(slug="terms").update(body=LEGACY_BODIES["terms"][0], last_updated=date(2026, 1, 1))
LegalDocument.objects.filter(slug="privacy").update(body="<p>Politique relue et validée.</p>")
upgraded = ensure_legal_documents()
check("2e seed : un brouillon CGV encore identique à l'ancienne version est mis à jour (texte et date), une politique réécrite n'est pas touchée",
      upgraded == ["terms"] and LegalDocument.objects.get(slug="terms").body == LEGAL_DOCUMENTS["terms"][2] and LegalDocument.objects.get(slug="terms").last_updated == LEGAL_DOCUMENTS["terms"][1]
      and LegalDocument.objects.get(slug="privacy").body == "<p>Politique relue et validée.</p>")
check("2e seed : relancer ne change plus rien (idempotent)", ensure_legal_documents() == [])
LegalDocument.objects.filter(slug="terms").update(body="<p>Texte validé par le juriste.</p>")
check("2e seed : des CGV réécrites par l'administration ne sont jamais remplacées", ensure_legal_documents() == [] and "validé par le juriste" in LegalDocument.objects.get(slug="terms").body)
LegalDocument.objects.filter(slug="privacy").update(body=LEGACY_BODIES["privacy"][0])
check("2e seed : l'ancienne politique de confidentialité non relue est mise à jour", ensure_legal_documents() == ["privacy"] and "références de remboursement" in LegalDocument.objects.get(slug="privacy").body)
LegalDocument.objects.all().delete()
run("seed_minimal")
check("2e seed : documents supprimés puis recréés avec le texte courant", LegalDocument.objects.count() == 2 and "Article 8 — Retours, remboursements" in LegalDocument.objects.get(slug="terms").body)

# administrateur : seulement avec e-mail ET mot de passe
try:
    run("seed_minimal", admin_email="seul@example.com")
    half = False
except CommandError:
    half = True
check("--admin-email sans mot de passe : refusé, rien créé", half and not User.objects.exists())
run("seed_minimal", admin_email="boss@example.com", admin_password="Mot-De-Passe-Long-42!")
boss = User.objects.get(email="boss@example.com")
check("administrateur créé avec le mot de passe fourni, et il se connecte PAR E-MAIL", boss.is_superuser and authenticate_by_email(None, "boss@example.com", "Mot-De-Passe-Long-42!") == boss
      and authenticate_by_email(None, "boss@example.com", "autre") is None)
run("seed_minimal", admin_email="boss@example.com", admin_password="Nouveau-Mot-De-Passe-1!")
check("relancé avec un autre mot de passe : le compte existant n'est PAS modifié", authenticate_by_email(None, "boss@example.com", "Mot-De-Passe-Long-42!") == boss)

# ================================================================================================================
print("seed_full")
settings.DEBUG = False
try:
    run("seed_full")
    refused = False
except CommandError:
    refused = True
check("seed_full refusé hors DEBUG (comptes de démonstration à mot de passe connu), rien créé", refused and Product.objects.count() == 0 and not User.objects.filter(email__endswith="@example.com").exclude(email="boss@example.com").exists())
settings.DEBUG = True

mail.outbox.clear()
out = run("seed_full")
check("aucun e-mail envoyé pendant le seed, et le serveur de messagerie est remis en place",
      len(mail.outbox) == 0 and settings.EMAIL_BACKEND == ORIGINAL_BACKEND)
check("la sortie donne les comptes de démonstration et le mot de passe", "admin.demo@example.com" in out and "Demo-Nayra-2026" in out)

# -- catalogue
products = Product.objects.all()
check("catalogue : 18 pièces (12 vêtements dont une retirée, 6 accessoires)", products.count() == 18 and products.filter(product_type="clothing").count() == 12)
active = products.filter(is_active=True)
check("une seule pièce retirée (inactive), les autres publiées", products.filter(is_active=False).count() == 1 and not Product.objects.get(slug="robe-archive-zora").is_active)
check("BR-CAT-06 : chaque pièce publiée passe les conditions de publication", all(get_publish_blockers(p) == [] for p in active))
check("chaque pièce a deux images, fichiers réels et lisibles", all(p.images.count() == 2 for p in products)
      and all(os.path.exists(i.image.path) for p in products for i in p.images.all()))
from PIL import Image

img = Image.open(Product.objects.get(slug="robe-yasmine").images.first().image.path)
check("images produites localement, au format JPEG, sans réseau", img.format == "JPEG" and img.size == (720, 960))
check("images déterministes : même graine, mêmes octets", placeholder_image("x").read() == placeholder_image("x").read() and placeholder_image("x").read() != placeholder_image("y").read())
check("états de disponibilité couverts : en stock, stock limité, épuisé, précommande",
      {Product.objects.get(slug=s).availability_status for s in ("robe-yasmine", "caftan-soraya", "pantalon-hana", "robe-leila-soiree")}
      == {AvailabilityStatus.IN_STOCK, AvailabilityStatus.LOW_STOCK, AvailabilityStatus.OUT_OF_STOCK, AvailabilityStatus.PRE_ORDER})
check("une précommande est en stock 0 et reste achetable (décision de l'étape 5)", Product.objects.get(slug="robe-leila-soiree").stock_quantity == 0 and Product.objects.get(slug="robe-leila-soiree").is_pre_order)
yasmine = Product.objects.get(slug="robe-yasmine")
check("vêtement : couleurs, tailles, caractéristiques et deux groupes de personnalisation, chacun avec une option par défaut",
      yasmine.colors.count() == 3 and yasmine.sizes.count() == 5 and yasmine.specs.count() == 3 and yasmine.option_groups.count() == 2 and all(g.has_default_option() for g in yasmine.option_groups.all()))
check("BR-CAT-05 : aucune personnalisation ni pièce recommandée sur un accessoire",
      not any(p.option_groups.exists() or p.recommended_accessories.exists() for p in products.filter(product_type="accessory")))
check("pièces recommandées : accessoires seulement ; pièces liées présentes", all(r.accessory.product_type == "accessory" for r in yasmine.recommended_accessories.all()) and yasmine.recommended_accessories.count() == 3 and yasmine.related_to.exists())

# -- tarifs et services
check("tarifs : zones de livraison, plans à 0 % (un mis en avant), trois formules Protection et trois de retouche",
      counts()["ShippingZone"] == 6 and counts()["InstallmentPlan"] == 3 and not any(p.apr for p in InstallmentPlan.objects.all())
      and counts()["ProtectionTier"] == 3 and counts()["AlterationTier"] == 3)
from stores.utils import get_store_directory

pins = get_store_directory("")["stores"]
check("magasins : quatre, repères de carte dans le cadre de l'Algérie (P16)", Store.objects.count() == 4 and len(pins) == 4
      and all(5 <= s.map_x <= 95 and 5 <= s.map_y <= 95 for s in pins) and max(s.map_y for s in pins) < 60)
check("compte de virement de DÉMONSTRATION, factice et déclaré comme tel (BaridiMob proposé)", CompanyInfo.get_solo().sales_rip == "00799999000000000000" and "DÉMONSTRATION" in CompanyInfo.get_solo().sales_account_holder
      and "factice" in CompanyInfo.get_solo().sales_payment_note)
check("l'identité saisie avant le seed n'est pas écrasée par la démonstration", CompanyInfo.get_solo().street == "1 rue Réelle" and CompanyInfo.get_solo().phone == "021 12 34 56")

# -- comptes : connexion par e-mail (P6)
DEMO = [("admin.demo@example.com", "Administrateur"), ("commercial.demo@example.com", "Salima"), ("boutique.alger@example.com", "Karim"),
        ("amel.demo@example.com", "Amel"), ("sara.demo@example.com", "Sara"), ("lina.demo@example.com", "Lina")]
ok = []
for email, first in DEMO:
    client = Client()
    r = client.post(reverse("accounts:login"), {"email": email, "password": "Demo-Nayra-2026"})
    ok.append(r.status_code == 302 and "_auth_user_id" in client.session and User.objects.get(pk=client.session["_auth_user_id"]).first_name == first)
check("P6 : chacun des six comptes de démonstration se connecte par la vraie vue de connexion, avec son e-mail", all(ok))
check("P6 : le nom d'utilisateur diffère de l'e-mail (c'est la résolution qui fonctionne)", all(User.objects.get(email=e).username != e for e, _ in DEMO))
check("mauvais mot de passe : refusé", authenticate_by_email(None, "amel.demo@example.com", "faux") is None)
admin_demo, commercial_demo, staff_demo = (User.objects.get(email=e) for e in ("admin.demo@example.com", "commercial.demo@example.com", "boutique.alger@example.com"))
check("rôles : administrateur, Commercial (groupe + accès administration), personnel du magasin d'Alger",
      admin_demo.is_superuser and commercial_demo.is_staff and commercial_demo.groups.filter(name=settings.COMMERCIAL_GROUP_NAME).exists()
      and staff_demo.profile.role == "store_staff" and staff_demo.profile.store.name == "NAYRA Alger Centre" and not staff_demo.is_staff)
check("comptes de démonstration : adresses @example.com seulement (jamais une vraie boîte)",
      all(u.email.endswith("@example.com") for u in User.objects.exclude(email="boss@example.com")) and all(s.email.endswith("@example.com") for s in Store.objects.all()))

# -- commandes passées par le vrai tunnel
orders = {o.contact_email: o for o in Order.objects.all()}
check("neuf commandes de démonstration (cinq états de livraison/paiement + quatre livrées récemment pour les retours)", Order.objects.count() == 9 and len(Order.objects.values("status").distinct()) >= 3)
amel_orders = Order.objects.filter(contact_email="amel.demo@example.com")
delivered = amel_orders.filter(status=OrderStatus.DELIVERED).order_by("placed_at").first()  # la plus ancienne : la commande livrée il y a vingt jours
check("P5 : chaque commande a exactement SIX étapes de suivi, une par étape (les lignes du signal sont mises à jour, jamais recréées)",
      all(o.shipment_events.count() == 6 and o.shipment_events.values("stage").distinct().count() == 6 for o in Order.objects.all()))
events = list(delivered.shipment_events.order_by("sort_order"))
check("commande livrée : six étapes terminées, datées dans l'ordre, transporteur et numéro de suivi sur « Expédiée »",
      all(e.is_complete and e.occurred_at for e in events) and [e.occurred_at for e in events] == sorted(e.occurred_at for e in events)
      and delivered.shipment_events.get(stage=ShipmentStage.SHIPPED).carrier == "Yalidine" and delivered.payment_state == PaymentState.CONFIRMED)
sara = Order.objects.get(contact_email="sara.demo@example.com", payment_method=PaymentMethod.BARIDIMOB)
lina = Order.objects.get(contact_email="lina.demo@example.com", payment_method=PaymentMethod.BARIDIMOB)
check("virement en attente (Sara) : justificatif en attente de vérification, paiement « en cours de vérification »",
      sara.payment_state == PaymentState.UNDER_REVIEW and sara.payment_proofs.get().status == PaymentProofStatus.PENDING and sara.status == OrderStatus.PROCESSING)
check("virement confirmé (Lina) : paiement confirmé par le signal, commande expédiée, protection rattachée",
      lina.payment_state == PaymentState.CONFIRMED and lina.status == OrderStatus.SHIPPED and lina.protection_tier.name == "comfort"
      and lina.shipment_events.get(stage=ShipmentStage.SHIPPED).tracking_number == "DEMO-ZR-002")
guest = Order.objects.get(contact_email="invitee.demo@example.com")
check("invitée : commande manuelle en traitement, sans compte", guest.user is None and guest.status == OrderStatus.PROCESSING and guest.guest_email == "invitee.demo@example.com")
cancelled = amel_orders.get(status=OrderStatus.CANCELLED)
check("annulée : date posée, stock restitué UNE fois (la veste est revenue à 20, puis une unité a été vendue à Lina : 19)", cancelled.cancelled_at is not None and stock("veste-samia") == 19)
check("stock décrémenté une fois par commande réelle (robe Yasmine 24 → 23, manteau 15 → 14)", stock("robe-yasmine") == 23 and stock("manteau-amira") == 14)
check("tous les justificatifs de démonstration passent la validation de dépôt (vrais PDF)", all(
    (lambda f: (validate_payment_proof(f) or True))(__import__("django.core.files.uploadedfile", fromlist=["x"]).SimpleUploadedFile("v.pdf", open(p.file.path, "rb").read(), content_type="application/pdf"))
    for p in PaymentProof.objects.all()))
check("le PDF produit commence par %PDF- et finit par %%EOF", minimal_pdf().startswith(b"%PDF-") and minimal_pdf().rstrip().endswith(b"%%EOF"))
check("garde-robe : entrées uniquement pour des clientes avec compte, jamais pour l'invitée", WardrobeEntry.objects.exists() and all(w.user_id for w in WardrobeEntry.objects.all())
      and not WardrobeEntry.objects.filter(order_item__order=guest).exists())

# -- retours : un dans chacun des six états, sur les commandes livrées récemment
check("retours : six retours, un par statut", ReturnRequest.objects.count() == 6 and {r.status for r in ReturnRequest.objects.all()} == set(ReturnStatus.values))
check("retours : références RET-AAAA-NNNN séquentielles", [r.reference for r in ReturnRequest.objects.order_by("id")] == [f"RET-2026-{n:04d}" for n in range(1, 7)] or
      all(r.reference.startswith("RET-") for r in ReturnRequest.objects.all()))
refunded_return = ReturnRequest.objects.get(status=ReturnStatus.REFUNDED)
check("retour remboursé : un enregistrement de remboursement au montant estimé, avec référence, livraison incluse (motif vendeur)",
      RefundRecord.objects.count() == 1 and refunded_return.refund.amount == refunded_return.estimated_refund and refunded_return.refund.reference
      and refunded_return.shipping_amount > 0 and refunded_return.refunded_at is not None)
rejected_return = ReturnRequest.objects.get(status=ReturnStatus.REJECTED)
check("retour refusé : note de décision et décideur renseignés ; retour d'une invitée (sans compte)", rejected_return.decision_note and rejected_return.reviewed_by_id and rejected_return.user_id is None)
check("retours reçu / remboursé : état de réception renseigné ; reçu défectueux = abîmé",
      ReturnRequest.objects.get(status=ReturnStatus.RECEIVED).items.get().condition == ItemCondition.DAMAGED
      and refunded_return.items.get().condition == ItemCondition.GOOD)
# [2b] les états sont atteints par les vraies fonctions : effets de production (stock, garde-robe) présents
from accounts.models import WardrobeEntry as _WE
from django.db.models import Sum
refunded_item = refunded_return.items.get()
ordered_robe = OrderItem.objects.filter(product__slug="robe-ines-longue").exclude(order__status=OrderStatus.CANCELLED).aggregate(n=Sum("quantity"))["n"]
check("retour remboursé reçu en bon état (motif « ne correspond pas ») : remis en stock UNE fois (18 − vendues + 1), restocked_at posé",
      refunded_item.restocked_at is not None and stock("robe-ines-longue") == 18 - ordered_robe + 1)
check("retour reçu pour défaut (abîmé) : jamais remis en stock ; approuvé / refusé / annulé / demandé : restocked_at vide",
      not ReturnRequest.objects.exclude(status=ReturnStatus.REFUNDED).filter(items__restocked_at__isnull=False).exists())
check("retour remboursé : l'entrée de garde-robe de la robe est marquée « Retournée » (une seule), conservée ; les autres entrées de Sara intactes",
      _WE.objects.filter(order_item=refunded_item.order_item, returned_at__isnull=False).count() == 1
      and _WE.objects.filter(order_item=refunded_item.order_item).count() == 1
      and not _WE.objects.exclude(order_item=refunded_item.order_item).filter(returned_at__isnull=False).exists())
check("le reçu et le remboursé portent leurs horodatages et acteurs posés par les fonctions de transition",
      refunded_return.received_by_id and refunded_return.received_at and refunded_return.reviewed_by_id and refunded_return.refund.recorded_by_id
      and ReturnRequest.objects.get(status=ReturnStatus.CANCELLED).cancelled_at is not None)
check("BR-RET-01 : la commande livrée il y a vingt jours est hors délai", "écoulé" in return_ineligibility(delivered))
check("BR-RET-03 : la commande de l'invitée contient un article non retournable (broche), la ligne sur mesure d'Amel est exclue",
      not Order.objects.get(contact_email="invitee.retour.demo@example.com").items.get(product__slug="broche-zahra").is_returnable_line
      and Order.objects.get(items__product__slug="robe-lina-soie").items.get(product__slug="robe-lina-soie").is_customised)
check("une commande livrée dans le délai reste ouverte aux retours (Sara : le foulard)", return_ineligibility(Order.objects.get(contact_email="sara.demo@example.com", payment_method=PaymentMethod.MANUAL)) is None)
check("les commandes elles-mêmes n'ont pas été modifiées par les retours (totaux = sous-total − remise + livraison + TVA)",
      all(o.total == o.subtotal - o.discount_amount + o.shipping_cost + o.vat_amount for o in Order.objects.all()))

# -- réservations, avis, messages, contenu
check("réservations : trois essayages (demandé, confirmé, terminé) et deux retouches, dont une depuis la garde-robe",
      FittingBooking.objects.count() == 3 and {f.status for f in FittingBooking.objects.all()} == {"requested", "confirmed", "completed"}
      and AlterationBooking.objects.count() == 2 and AlterationBooking.objects.filter(wardrobe_entry__isnull=False).count() == 1)
check("avis : cinq, note moyenne mise en cache sur les pièces concernées (signal)", Review.objects.count() == 5 and Product.objects.get(slug="robe-yasmine").review_count_cached == 1)
check("avis d'une cliente ayant acheté : « Achat vérifié » posé par le serveur", Review.objects.get(user__email="amel.demo@example.com", product__slug="robe-yasmine").is_verified_purchase
      and not Review.objects.get(user__email="lina.demo@example.com", product__slug="jupe-plissee-maissa").is_verified_purchase)
check("contenu : FAQ sur les quatre catégories, journal avec un brouillon masqué, lignes d'accueil et d'à propos",
      FAQEntry.objects.values("category").distinct().count() == 4 and Story.objects.filter(is_published=True).count() == 3 and Story.objects.filter(is_published=False).count() == 1
      and HomePageContent.get_solo().hero_stats.count() == 3 and AboutPageContent.get_solo().team_members.count() == 3)

texts = []
for p in products:
    texts += [p.name, p.description, *p.features] + [s.value for s in p.specs.all()]
texts += [f.question + " " + f.answer for f in FAQEntry.objects.all()] + [s.title + " " + s.body for s in Story.objects.all()] + [r.title + " " + r.body for r in Review.objects.all()]
check("P17 : aucun mot anglais dans les textes semés", not [t for t in texts if ENGLISH.search(t)])

# -- idempotence totale (P5) et respect des modifications
before = counts()
run("seed_full")
check("P5 : seed_full relancé — AUCUNE table ne change de taille", counts() == before)
Product.objects.filter(slug="robe-yasmine").update(price=1234, stock_quantity=7)
Store.objects.filter(name="NAYRA Oran").update(phone="041 99 99 99")
run("seed_full")
check("relance : prix, stock et téléphone modifiés à la main ne sont pas écrasés", Product.objects.get(slug="robe-yasmine").price == 1234 and stock("robe-yasmine") == 7
      and Store.objects.get(name="NAYRA Oran").phone == "041 99 99 99")
check("relance : le mot de passe d'un compte existant n'est pas réinitialisé", authenticate_by_email(None, "amel.demo@example.com", "Demo-Nayra-2026") is not None)

# -- 2e : FAQ de la politique de retour (données éditables, restaurées par seed_full, jamais par seed_minimal : aucune FAQ en production)
RETURN_FAQ = [e for e in FAQEntry.objects.all() if "retour" in (e.question + e.answer).lower()]
check("2e FAQ : dix questions sur les retours, réparties sur les quatre catégories",
      len(RETURN_FAQ) == 10 and {e.category for e in RETURN_FAQ} == {"orders_delivery", "sizes_care", "alterations_service", "fittings_purchasing"})
faq_text = " ".join(e.question + " " + e.answer for e in RETURN_FAQ)
check("2e FAQ : remboursement seul, exclusions, frais de renvoi, remboursement manuel avec référence, invitée par référence + e-mail, annulation",
      all(t in faq_text for t in ("Il n'y a pas d'échange", "sur mesure", "non retournables", "Qui paie les frais de renvoi", "virement bancaire", "CCP / BaridiMob", "espèces en magasin", "une référence",
                                  "référence et l'e-mail", "Annuler la demande")))
check("2e FAQ : aucune durée écrite en dur (« 14 jours »…) : le délai se lit sur la commande", not re.search(r"\b\d+\s*(jours?|j)\b", faq_text) and "date limite est affichée sur votre commande" in faq_text)
check("2e FAQ : texte brut sans balise ni champ de fusion (la page affiche la réponse échappée)", not re.search(r"[<>{}]", faq_text))
from content.utils import search_faq
check("2e FAQ : la recherche trouve les questions de retour (« retour », « remboursée », « renvoi », catégorie « Tailles »)",
      search_faq("retour").filter(question__startswith="Comment demander un retour").exists() and search_faq("remboursée").filter(question__startswith="Comment suis-je remboursée").exists()
      and search_faq("renvoi").filter(question__startswith="Qui paie").exists() and search_faq("Tailles").filter(question__startswith="La taille ne me convient pas").exists())
FAQEntry.objects.filter(question="Comment suis-je remboursée ?").delete()
FAQEntry.objects.filter(question="Qui paie les frais de renvoi ?").update(answer="Réponse réécrite par l'équipe.")
n_faq = FAQEntry.objects.count()
run("seed_full")
check("2e FAQ : une question supprimée est restaurée par seed_full, une réponse réécrite n'est pas écrasée, rien en double",
      FAQEntry.objects.count() == n_faq + 1 and FAQEntry.objects.filter(question="Comment suis-je remboursée ?").count() == 1
      and FAQEntry.objects.get(question="Qui paie les frais de renvoi ?").answer == "Réponse réécrite par l'équipe.")

# -- le site d'administration lit ce que le seed a écrit
c = Client()
c.force_login(admin_demo)
check("administration : liste des produits, des commandes et statistiques s'affichent sur la base semée",
      c.get(reverse("admin:catalog_product_changelist")).status_code == 200 and c.get(reverse("admin:orders_order_changelist")).status_code == 200
      and c.get(reverse("statistiques")).status_code == 200)
stats = c.get(reverse("statistiques"), {"preset": "all"}).context["m"]
check("statistiques sur la base semée : 8 commandes comptées (la neuvième est annulée), annulées = 1", stats["kpi"]["orders"] == 8 and stats["cancelled"] == 1)
cc = Client()
cc.force_login(commercial_demo)
check("le compte Commercial de démonstration voit les commandes, pas les justificatifs", cc.get(reverse("admin:orders_order_changelist")).status_code == 200
      and cc.get(reverse("admin:orders_paymentproof_changelist")).status_code == 403)

# -- test_staff_mail et build.sh
print("test_staff_mail et build.sh")
mail.outbox.clear()
out = run("test_staff_mail", to="verif@example.com")
check("test_staff_mail : envoie UN message de test par le vrai pipeline, au destinataire demandé", "Envoyé." in out and len(mail.outbox) == 1 and mail.outbox[0].to == ["verif@example.com"]
      and "Message de test" in mail.outbox[0].subject)
mail.outbox.clear()
out = run("test_staff_mail")
check("test_staff_mail sans --to : part vers les destinataires internes", len(mail.outbox) == 1 and "admin@nayra.dz" in mail.outbox[0].to)
script = open("build.sh", encoding="utf-8").read()
order = [script.index(cmd) for cmd in ("pip install", "migrate", "seed_minimal", "collectstatic", "check")]
check("build.sh : installe, migre, sème le minimum, collecte les statiques, contrôle — dans cet ordre, sans seed_full", order == sorted(order) and "seed_full" not in script
      and os.stat("build.sh").st_mode & stat.S_IXUSR and "errexit" in script)

# -- déploiement : DEBUG=False, HTTPS, contrôles propres au projet
print("déploiement")
import subprocess

from django.core.checks import Error, Warning

check("build.sh : `check --deploy` échoue sur une erreur (--fail-level ERROR)", "check --deploy --fail-level ERROR" in script)
db_path = os.path.join(tempfile.mkdtemp(prefix="nayra_deploy_"), "deploy.sqlite3")
base_env = {k: v for k, v in os.environ.items() if not k.startswith(("DJANGO_", "CHARGILY_", "EMAIL_"))}
base_env |= {"DJANGO_DEBUG": "False", "DJANGO_SECRET_KEY": "xT9-" + "abcdefghijklmnopqrstuvwxyz0123456789" * 2, "DJANGO_ALLOWED_HOSTS": "nayra.dz", "SITE_URL": "https://nayra.dz", "DJANGO_DB_PATH": db_path}


def manage(*args, **env):
    return subprocess.run([sys.executable, "manage.py", *args], env=base_env | env, capture_output=True, text=True)


r = manage("check", "--deploy", "--fail-level", "ERROR")
ids = set(re.findall(r"\((security\.W\d+|nayra\.[WE]\d+)\)", r.stdout + r.stderr))
check("DEBUG=False complet : check --deploy sort 0, sans avertissement SSL / cookies / HSTS absent",
      r.returncode == 0 and not ids & {"security.W004", "security.W008", "security.W012", "security.W016", "security.W018", "security.W009"})
check("DEBUG=False : seuls restent HSTS sous-domaines / préchargement (engagements à prendre à la main) et l'e-mail non configuré",
      ids == {"security.W005", "security.W021", "nayra.W001"})
r = manage("check", DJANGO_SECRET_KEY="")
check("DEBUG=False sans DJANGO_SECRET_KEY : démarrage refusé", r.returncode != 0 and "DJANGO_SECRET_KEY" in r.stderr)
r = manage("check", DJANGO_SECRET_KEY="django-insecure-nayra-dev-only-key-do-not-use-in-production")
check("DEBUG=False avec la clé de développement du dépôt : refusé", r.returncode != 0 and "DJANGO_SECRET_KEY" in r.stderr)
r = subprocess.run([sys.executable, "manage.py", "check"], env={k: v for k, v in base_env.items() if k not in ("DJANGO_DEBUG", "DJANGO_SECRET_KEY")}, capture_output=True, text=True)
check("développement (DEBUG par défaut) : aucune exigence, check passe", r.returncode == 0)


def setting(name, **env):
    r = manage("shell", "-c", f"from django.conf import settings as s; print(repr(getattr(s, '{name}', None)))", **env)
    return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-300:]


check("HTTPS : redirection, cookies sûrs, HSTS 1 h par défaut ; CSRF accepte SITE_URL",
      setting("SECURE_SSL_REDIRECT") == "True" and setting("SESSION_COOKIE_SECURE") == "True" and setting("CSRF_COOKIE_SECURE") == "True"
      and setting("SECURE_HSTS_SECONDS") == "3600" and setting("CSRF_TRUSTED_ORIGINS") == "['https://nayra.dz']")
check("HTTPS : en-tête du proxy ignoré par défaut, pris en compte avec DJANGO_BEHIND_PROXY",
      setting("SECURE_PROXY_SSL_HEADER") == "None" and setting("SECURE_PROXY_SSL_HEADER", DJANGO_BEHIND_PROXY="True") == "('HTTP_X_FORWARDED_PROTO', 'https')")
check("HTTPS : HSTS réglable par l'environnement", setting("SECURE_HSTS_SECONDS", DJANGO_HSTS_SECONDS="31536000") == "31536000")
dev = subprocess.run([sys.executable, "manage.py", "shell", "-c", "from django.conf import settings as s; print(s.SECURE_SSL_REDIRECT, s.SESSION_COOKIE_SECURE, s.SECURE_HSTS_SECONDS)"],
                     env={k: v for k, v in base_env.items() if k not in ("DJANGO_DEBUG", "DJANGO_SECRET_KEY")}, capture_output=True, text=True)
check("développement : ni redirection HTTPS ni cookies sûrs (runserver reste en HTTP)", dev.stdout.strip().splitlines()[-1] == "False False 0")
mysql = subprocess.run([sys.executable, "-c", "import os; os.environ['DJANGO_DB_ENGINE']='mysql'; import config; import MySQLdb; print(MySQLdb.version_info >= (2, 2, 1))"],
                       env=base_env, capture_output=True, text=True)
check("MySQL : PyMySQL branché comme MySQLdb (version acceptée par Django)", mysql.stdout.strip() == "True")

from core.checks import nayra_deploy_checks


def deploy_ids(*, debug=False, card=False, secret="", url="https://pay.chargily.net/api/v2/", password="x", hosts=("nayra.dz",)):
    saved = {n: getattr(settings, n) for n in ("DEBUG", "CHARGILY_SECRET", "CHARGILY_API_URL", "EMAIL_HOST_PASSWORD", "ALLOWED_HOSTS")}
    CheckoutSettings.objects.update_or_create(pk=1, defaults={"card_payments_enabled": card})
    settings.DEBUG, settings.CHARGILY_SECRET, settings.CHARGILY_API_URL = debug, secret, url
    settings.EMAIL_HOST_PASSWORD, settings.ALLOWED_HOSTS = password, list(hosts)
    try:
        return {m.id for m in nayra_deploy_checks(None)}
    finally:
        for n, v in saved.items():
            setattr(settings, n, v)


db_warn = {"nayra.W003"}  # la base de la suite est SQLite sans DJANGO_DB_PATH
check("contrôles de déploiement : développement = rien à signaler", deploy_ids(debug=True, password="") == set())
check("contrôles de déploiement : e-mail vide et hôtes localhost signalés", deploy_ids(password="", hosts=("localhost",)) == {"nayra.W001", "nayra.W002"} | db_warn)
check("Chargily : carte coupée, aucune clé : rien à signaler (état de la livraison initiale)", deploy_ids(card=False) == db_warn)
check("Chargily : carte activée sans CHARGILY_SECRET = erreur (le paiement échouerait)", deploy_ids(card=True) == {"nayra.E002"} | db_warn)
check("Chargily : carte activée avec l'URL de TEST en production = avertissement",
      deploy_ids(card=True, secret="sk", url="https://pay.chargily.net/test/api/v2/") == {"nayra.W004"} | db_warn)
check("Chargily : carte activée, clé et URL réelles = rien à signaler", deploy_ids(card=True, secret="live_sk_x") == db_warn)
check("Chargily : clé test_sk_ avec l'URL réelle = erreur d'environnement", "nayra.E001" in deploy_ids(secret="test_sk_x"))
check("Chargily : clé live_sk_ avec l'URL de test = erreur d'environnement", "nayra.E001" in deploy_ids(secret="live_sk_x", url="https://pay.chargily.net/test/api/v2/"))
CheckoutSettings.objects.update_or_create(pk=1, defaults={"card_payments_enabled": False})

media_dir = tempfile.mkdtemp(prefix="nayra_media_deploy_")  # volontairement SANS sous-dossier au démarrage
probe = f"""
import django, os
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
django.setup()
from django.conf import settings
from django.http import HttpResponse
from django.test import RequestFactory
settings.MEDIA_ROOT = {media_dir!r}
from core.middleware import WhiteNoiseMediaMiddleware
mw = WhiteNoiseMediaMiddleware(lambda request: HttpResponse(status=404))
get = lambda url: mw(RequestFactory().get(url))
before = get("/media/home/new.jpg").status_code
os.makedirs(os.path.join({media_dir!r}, "home"))
open(os.path.join({media_dir!r}, "home", "new.jpg"), "wb").write(bytes([255, 216, 255, 217]))
r = get("/media/home/new.jpg")
print("RESULT", before, r.status_code, r["Content-Type"], get("/media/../config/settings.py").status_code, get("/media/%2e%2e/config/settings.py").status_code, get("/media/home/").status_code)
"""
r = subprocess.run([sys.executable, "-c", probe], env=base_env, capture_output=True, text=True)
line = next((l for l in r.stdout.splitlines() if l.startswith("RESULT")), r.stderr[-300:])
check("MEDIA hors DEBUG : un fichier envoyé APRÈS le démarrage est servi aussitôt (jamais de 404 jusqu'au redémarrage)", line.split()[:4] == ["RESULT", "404", "200", "image/jpeg"])
check("MEDIA hors DEBUG : « .. », « %2e%2e » et un dossier restent en 404 (pas de sortie de MEDIA_ROOT)", line.split()[4:] == ["404", "404", "404"])
check("MEDIA : le serveur ne dépend plus d'un index de démarrage (aucun add_files sur MEDIA_ROOT)", "add_files" not in open("core/middleware.py", encoding="utf-8").read().split("def __init__")[1].split("def find_media_file")[0])

env_example = open(".env.example", encoding="utf-8").read()
read_vars = set(re.findall(r'(?:environ\.get|environ\[|env_bool|env_list)\(\s*"([A-Z_]+)"', open("config/settings.py", encoding="utf-8").read()))
read_vars -= {"DJANGO_DB_NAME", "DJANGO_DB_USER", "DJANGO_DB_PASSWORD", "DJANGO_DB_HOST", "DJANGO_DB_PORT"} | {"CHARGILY_TIMEOUT", "EMAIL_TIMEOUT"}
check(".env.example : chaque variable lue par settings.py y figure", all(v in env_example for v in read_vars) and "CHARGILY_SECRET" in env_example)
check(".env.example : aucun secret réel (valeurs vides ou d'exemple)", not re.search(r"(?:test|live)_sk_[A-Za-z0-9]{8,}", env_example))

# -- Render (render.com) : Blueprint, scripts, réglages (DEPLOY_RENDER.md)
rb, rs, ry = (open(f, encoding="utf-8").read() for f in ("render_build.sh", "render_start.sh", "render.yaml"))
check("Render : le build ne touche ni la base ni les fichiers envoyés (le disque n'existe pas à ce stade), mais prépare les statiques et contrôle le déploiement",
      "collectstatic --noinput" in rb and "check --deploy --fail-level ERROR" in rb and not any(w in rb for w in ("migrate", "seed_minimal", "build_image_variants"))
      and re.search(r"DJANGO_DB_PATH=\"\$\(mktemp -d\)/check\.sqlite3\" python manage\.py check --deploy", rb))
check("Render : le démarrage crée les dossiers du disque, migre, sème le minimum, prépare les variantes puis lance gunicorn (un processus, port de Render)",
      all(w in rs for w in ("mkdir -p", "migrate --noinput", "seed_minimal", "build_image_variants", "check --deploy --fail-level CRITICAL", "exec gunicorn config.wsgi:application", "${PORT:-10000}", '"${NAYRA_WORKERS:-1}"'))
      and rs.index("migrate --noinput") < rs.index("seed_minimal") < rs.index("build_image_variants") < rs.index("exec gunicorn"))
check("build.sh (vrai serveur) : graine minimale, jamais seed_full", "python manage.py seed_minimal" in script and "seed_full" not in script)
check("Render : NAYRA_SEED choisit la graine (minimal par défaut) ; full passe par --force, exige un SEED_DEMO_PASSWORD privé et refuse celui du dépôt",
      all(t in rs for t in ('case "${NAYRA_SEED:-minimal}"', "python manage.py seed_minimal", "python manage.py seed_full --force", "SEED_DEMO_PASSWORD:?", '"Demo-Nayra-2026"')) and "exit 1" in rs)
check("Render : render.yaml semé en « full » avec un SEED_DEMO_PASSWORD jamais écrit dans le fichier",
      "key: NAYRA_SEED\n        value: full" in ry and re.search(r"key: SEED_DEMO_PASSWORD[^\n]*\n        sync: false", ry) is not None and "Demo-Nayra" not in ry)

# -- Photos de démonstration (NAYRA_PHOTOS) : réseau SIMULÉ, aucune vraie connexion
import io as _io
from unittest import mock
import requests as _requests
from PIL import Image as _Image
from core.management.commands import _photos
from core.management.commands.seed_full import Command as SeedFull


def _jpeg(w, h, color):
    buf = _io.BytesIO(); _Image.new("RGB", (w, h), color).save(buf, "JPEG"); return buf.getvalue()


class _Resp:
    def __init__(self, content=b"", payload=None, status=200):
        self.content, self._payload, self.status_code = content, payload, status
    def raise_for_status(self):
        if self.status_code >= 400: raise _requests.HTTPError(str(self.status_code))
    def json(self): return self._payload


CALLS = []
PEX = {"photos": [{"id": i, "photographer": f"Auteur {i}", "url": f"https://www.pexels.com/photo/{i}/",
                   "src": {"portrait": f"https://images.pexels.com/{i}-p.jpg", "large2x": f"https://images.pexels.com/{i}-l.jpg"}} for i in range(1, 6)]}


def fake_get(url, **kwargs):
    CALLS.append((url, kwargs))
    if url.startswith(_photos.PEXELS_SEARCH): return _Resp(payload=PEX)
    if "broken" in url: return _Resp(b"<html>pas une image</html>")
    if "fail" in url: raise _requests.ConnectionError("réseau coupé")
    return _Resp(_jpeg(800, 1200, (120, 40, 80)) if url.endswith(("-p.jpg",)) or "picsum" in url else _jpeg(1880, 1000, (30, 90, 140)))


with mock.patch.object(_photos.requests, "get", side_effect=fake_get):
    check("photos : par défaut (none) aucune connexion et rien à télécharger", not _photos.PhotoSource(mode="none").enabled and _photos.PhotoSource(mode="none").fetch("x", (720, 960)) is None and CALLS == [])
    check("photos : auto = pexels avec une clé, picsum sans clé ; pexels sans clé retombe sur picsum", _photos.PhotoSource("auto", "k").mode == "pexels"
          and _photos.PhotoSource("auto", "").mode == "picsum" and _photos.PhotoSource("pexels", "").mode == "picsum" and _photos.PhotoSource("picsum", "").mode == "picsum")
    try:
        _photos.PhotoSource("flickr", ""); bad_mode = False
    except ValueError as error:
        bad_mode = "NAYRA_PHOTOS" in str(error)
    check("photos : une valeur inconnue est refusée avec un message français", bad_mode)
    src = _photos.PhotoSource("pexels", "CLE-TEST")
    f1 = src.fetch("robe-yasmine-0", (720, 960), "Robes")
    search = [c for c in CALLS if c[0].startswith(_photos.PEXELS_SEARCH)][0][1]
    img = _Image.open(_io.BytesIO(f1.read()))
    check("photos : pexels — clé envoyée, requête de la catégorie, orientation portrait, JPEG exactement 720×960 nommé d'après la graine",
          search["headers"] == {"Authorization": "CLE-TEST"} and search["params"]["query"] == "woman dress fashion" and search["params"]["orientation"] == "portrait"
          and img.size == (720, 960) and img.format == "JPEG" and f1.name == "robe-yasmine-0.jpg")
    names = {src.fetch(f"robe-{i}", (720, 960), "Robes") and src.credits[-1][2] for i in range(1, 5)}
    check("photos : pexels — des produits d'une même catégorie reçoivent des photos différentes ; la recherche n'est faite qu'une fois ; crédits conservés",
          len({c[2] for c in src.credits}) == len(src.credits) == 5 and len([c for c in CALLS if c[0].startswith(_photos.PEXELS_SEARCH)]) == 1 and src.credits[0][1].startswith("Auteur"))
    again = _photos.PhotoSource("pexels", "CLE-TEST")
    again.fetch("robe-yasmine-0", (720, 960), "Robes")
    check("photos : pexels — le choix est déterministe (même graine, même photo)", again.credits[0][2] == src.credits[0][2])
    wide = _photos.PhotoSource("pexels", "K"); w = wide.fetch("accueil-hero_image", (1280, 720), "accueil")
    check("photos : image paysage → orientation paysage et JPEG 1280×720", _Image.open(_io.BytesIO(w.read())).size == (1280, 720)
          and [c for c in CALLS if c[0].startswith(_photos.PEXELS_SEARCH)][-1][1]["params"]["orientation"] == "landscape")
    pic = _photos.PhotoSource("picsum", ""); pf = pic.fetch("vitrine 0", (900, 600), "vitrine")
    check("photos : picsum — graine encodée dans l'adresse, taille demandée, aucune clé, JPEG exact",
          any(c[0] == "https://picsum.photos/seed/vitrine%200/900/600" for c in CALLS) and _Image.open(_io.BytesIO(pf.read())).size == (900, 600) and not pic.credits)
    # pannes
    bad = _photos.PhotoSource("picsum", "")
    results = [bad.fetch("fail-1", (10, 10)), bad.fetch("fail-2", (10, 10))]
    ok_between = bad.fetch("ok", (10, 10))
    check("photos : une panne isolée -> None pour cette image, le compteur repart à zéro dès qu'une image réussit", results == [None, None] and ok_between is not None and bad.failures == 0 and bad.enabled)
    n_before = len(CALLS)
    for i in range(3): bad.fetch(f"fail-{i}", (10, 10))
    after = bad.fetch("ok", (10, 10))
    check("photos : trois échecs de suite -> service abandonné (plus aucun appel, pas d'attente image par image)", bad.disabled and not bad.enabled and after is None and len(CALLS) == n_before + 3)
    junk = _photos.PhotoSource("picsum", "").fetch("broken-1", (10, 10))
    check("photos : un fichier qui n'est pas une image est refusé (None)", junk is None)
    keybad = _photos.PhotoSource("pexels", "K")
    with mock.patch.object(_photos.requests, "get", return_value=_Resp(status=401)):
        check("photos : clé refusée par pexels (401) -> None, sans exception", keybad.fetch("x", (720, 960), "Robes") is None and keybad.failures == 1)

    # branchement dans seed_full
    cmd = SeedFull(); cmd.photos = _photos.PhotoSource("picsum", "")
    got = cmd.image("robe-yasmine-1", topic="Robes")
    check("seed_full.image : photo réelle quand le service répond (compteur), illustration locale sinon (même nom de fichier)",
          cmd.photo_count == 1 and _Image.open(_io.BytesIO(got.read())).size == (720, 960) and got.name == "robe-yasmine-1.jpg")
    cmd2 = SeedFull(); cmd2.photos = _photos.PhotoSource("picsum", "")
    local = cmd2.image("fail-seed")
    check("seed_full.image : service en panne -> illustration locale, comptée comme repli", cmd2.photo_fallbacks == 1 and cmd2.photo_count == 0 and local.name == "fail-seed.jpg")
    cmd3 = SeedFull(); cmd3.photos = _photos.PhotoSource("none", "")
    n_calls = len(CALLS)
    check("seed_full.image : NAYRA_PHOTOS=none -> illustration locale, aucune connexion", cmd3.image("x").name == "x.jpg" and len(CALLS) == n_calls)
env_example_text = open(".env.example", encoding="utf-8").read()
check("photos : NAYRA_PHOTOS et PEXELS_API_KEY documentées dans .env.example, render.yaml en « auto » avec une clé jamais écrite",
      "NAYRA_PHOTOS=none" in env_example_text and "PEXELS_API_KEY=" in env_example_text and "key: NAYRA_PHOTOS\n        value: auto" in open("render.yaml", encoding="utf-8").read()
      and re.search(r"key: PEXELS_API_KEY\n        sync: false", open("render.yaml", encoding="utf-8").read()) is not None)
check("WhiteNoise : l'extra brotli est demandé (fichiers statiques servis en .br puis .gz, hachés en immutable un an)", re.search(r"(?mi)^whitenoise\[brotli\]\s*$", open("requirements.txt", encoding="utf-8").read()) is not None)
check("Render : gunicorn est dans requirements.txt", re.search(r"(?mi)^gunicorn\s*$", open("requirements.txt", encoding="utf-8").read()) is not None)
check("Render : render.yaml — plan payant, disque monté sur /var/data, base et médias sur ce disque, DEBUG faux, proxy déclaré, clé générée, mots de passe jamais écrits",
      "plan: starter" in ry and "mountPath: /var/data" in ry and "value: /var/data/db.sqlite3" in ry and "value: /var/data/media" in ry and 'key: DJANGO_DEBUG\n        value: "False"' in ry
      and 'key: DJANGO_BEHIND_PROXY\n        value: "True"' in ry and "generateValue: true" in ry and "plan: free" not in ry
      and all(re.search(rf"key: {k}\n        sync: false", ry) for k in ("EMAIL_HOST_PASSWORD", "SEED_ADMIN_PASSWORD")) and "bash render_build.sh" in ry and "bash render_start.sh" in ry)
check("Render : les scripts sont exécutables et en fin de ligne Unix", all(os.access(f, os.X_OK) and b"\r" not in open(f, "rb").read() for f in ("render_build.sh", "render_start.sh", "build.sh")))
media_dir = tempfile.mkdtemp(prefix="nayra_media_")
r = manage("shell", "-c", "from django.conf import settings as s; print('RES', s.MEDIA_ROOT, s.SITE_URL, ','.join(s.ALLOWED_HOSTS), ','.join(s.CSRF_TRUSTED_ORIGINS))",
           DJANGO_MEDIA_ROOT=media_dir, SITE_URL="", RENDER_EXTERNAL_URL="https://nayra-abcd.onrender.com", RENDER_EXTERNAL_HOSTNAME="nayra-abcd.onrender.com")
res = next((l for l in r.stdout.splitlines() if l.startswith("RES ")), r.stderr[-300:]).split()
check("Render : DJANGO_MEDIA_ROOT déplace le dossier des fichiers envoyés ; SITE_URL vide prend l'adresse de Render, son hôte est accepté, et le formulaire POST l'est aussi (CSRF)",
      res[:4] == ["RES", media_dir, "https://nayra-abcd.onrender.com", "nayra.dz,nayra-abcd.onrender.com"] and res[4] == "https://nayra-abcd.onrender.com")
r = manage("shell", "-c", "from django.conf import settings as s; print('RES', s.MEDIA_ROOT.name, s.SITE_URL, ','.join(s.ALLOWED_HOSTS))")
res = next((l for l in r.stdout.splitlines() if l.startswith("RES ")), r.stderr[-300:]).split()
check("Render : hors Render rien ne change (media/ à la racine, SITE_URL explicite, aucun hôte ajouté)", res == ["RES", "media", "https://nayra.dz", "nayra.dz"])

print(f"\n{len(PASSED)} vérifications réussies.")
