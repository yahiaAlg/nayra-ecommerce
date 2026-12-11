"""
Vérification des e-mails : les VRAIS gabarits, rendus par le VRAI pipeline (`core.emails`), déclenchés par les vrais événements
(signaux et notifications), base éphémère à vrais commits. On lit ce que la boîte de réception recevrait : HTML et version texte.

    python verify_emails.py
"""
import os
import re
import sys
import tempfile
from datetime import date, timedelta
from decimal import Decimal

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.conf import settings
from django.test.utils import setup_test_environment

setup_test_environment()
settings.MEDIA_ROOT = tempfile.mkdtemp(prefix="nayra_media_")
settings.ALLOWED_HOSTS = ["testserver", "localhost"]
settings.NOTIFY_ASYNC = False

from django.db import connection

connection.creation.create_test_db(verbosity=0)

import core.emails as core_emails
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.utils import timezone

import core.notifications as notifications
from accounts.models import WardrobeEntry
from bookings.models import AlterationBooking, AlterationTier, FittingBooking, TimeSlot
from cart.models import Cart, CartItem
from catalog.models import Category, Favorites, Product, ProductType, Review
from core.models import CompanyInfo
from core.utils import format_money
from orders.models import Order, OrderItem, OrderStatus, PaymentMethod, PaymentProof, PaymentProofStatus, PaymentState
from orders.notifications import send_shipment_update
from stores.models import Store
from support.models import ContactMessage
from accounts.utils import get_user_for_password_reset

User = get_user_model()
PASSED = []
USED = set()
NB = "\u202f"

# -- Observation du pipeline : quels gabarits sont réellement rendus ----------------------------------------------------
_real_render = core_emails.render_to_string


def _spy(name, ctx):
    USED.add(name.removeprefix("emails/").removesuffix(".html"))  # core.emails rend « emails/<nom>.html »
    return _real_render(name, ctx)


core_emails.render_to_string = _spy

EXPECTED_TEMPLATES = {
    "order_confirmation_customer", "order_confirmation_staff", "payment_instructions_customer", "order_status_update_customer",
    "shipment_update_customer", "payment_proof_received_customer", "payment_proof_admin", "payment_confirmed_customer",
    "payment_rejected_customer", "card_payment_incomplete_customer", "booking_received_customer", "booking_received_staff",
    "booking_status_update_customer", "contact_ack_customer", "contact_alert_staff", "customer_registered_admin",
    "customer_updated_admin", "cart_item_added_staff", "favorites_event_staff", "review_event_staff", "order_commercial_action_admin",
    "password_reset_customer", "password_changed_customer",
    "return_requested_customer", "return_requested_staff", "return_approved_customer", "return_rejected_customer",
    "return_refunded_customer", "return_commercial_action_admin",
}
ENGLISH = re.compile(
    r"\b(the|and|your|you|with|has|have|thanks|hi|hello|customer|status|payment|shipping|subtotal|view|open|track|upload|"
    r"review|rating|cart|added|order|please|click|here|dear|regards)\b",
    re.IGNORECASE,
)


def check(label, condition):
    assert condition, f"ÉCHEC : {label}"
    PASSED.append(label)
    print(f"  ok  {label}")


def html_of(message):
    return message.alternatives[0][0]


def with_subject(fragment):
    return [m for m in mail.outbox if fragment in m.subject]


def audit(message, label):
    """Contrôles communs à TOUT e-mail : marque, français, liens absolus, texte propre, aucun gabarit mal rendu."""
    html, text = html_of(message), message.body.replace("<script>alert(1)</script>", "[charge]").replace("<b>et lisible</b>", "[charge]").replace("<i>M</i>", "[charge]")  # saisies piégées : littérales dans le texte brut, voulu
    problems = []
    if 'lang="fr"' not in html:
        problems.append("lang")
    if not message.subject.startswith(core_emails._brand_context()["site_name"] + " — "):
        problems.append("sujet sans marque")
    if "{{" in html or "{%" in html or "{#" in html or "None" in html or "&amp;amp;" in html:
        problems.append("gabarit mal rendu")
    if re.search(r"&[a-z]+;|&#\d+;", text) or re.search(r"<[a-z/][^>]*>", text) or "\n\n\n" in text:
        problems.append("texte brut sale")
    hrefs = re.findall(r'href="([^"]*)"', html)
    if any(not (h.startswith("http://") or h.startswith("https://") or h.startswith("mailto:")) for h in hrefs):
        problems.append(f"lien non absolu {hrefs}")
    missing = [h for h in set(hrefs) if h.startswith("http") and h not in text]
    if missing:
        problems.append(f"URL absente du texte {missing}")
    leaked = sorted({m.group(0).lower() for m in ENGLISH.finditer(re.sub(r"https?://\S+|\S+@\S+", "", text))})  # les chemins d'URL et adresses ne sont pas du texte
    if leaked:
        problems.append(f"anglais {leaked}")
    if CompanyInfo.get_solo().email not in html:
        problems.append("pied de page sans e-mail")
    check(f"{label} : marque, français, liens absolus répétés dans le texte, aucun gabarit cassé" + (f" ({problems})" if problems else ""), not problems)


def both(message):
    return html_of(message) + "\n" + message.body


# -- Jeu de données ------------------------------------------------------------------------------------------------------
company = CompanyInfo.get_solo()
CompanyInfo.objects.filter(pk=company.pk).update(
    trade_name="NAYRA", legal_name="NAYRA SARL", street="12 rue Didouche Mourad", city="Alger", postal_code="16000", email="contact@nayra.dz",
    phone="021 00 00 00", sales_account_holder="NAYRA SARL", sales_bank_name="Banque Test", sales_rip="00799999000000000001",
    sales_ccp_number="0000123 clé 45", sales_payment_email="paiements@nayra.dz", sales_payment_note="Indiquez la référence en commentaire.",
)
settings.ADMIN_NOTIFICATION_EMAIL = "admin@nayra.dz"
cat = Category.objects.create(name="Robes", product_type=ProductType.CLOTHING)
dress = Product.objects.create(slug="robe-soie", name="Robe en soie", product_type=ProductType.CLOTHING, category=cat, price=Decimal("6900"), stock_quantity=50)
coat = Product.objects.create(slug="manteau-laine", name="Manteau en laine", product_type=ProductType.CLOTHING, category=cat, price=Decimal("12500"), stock_quantity=50)
store = Store.objects.create(name="Boutique Alger Centre", city="Alger", wilaya="16", address="1 rue Didouche Mourad", phone="021 11 22 33",
                             email="alger@nayra.dz", latitude=Decimal("36.75"), longitude=Decimal("3.05"), hours="9h-19h")
for code, label in (("morning", "Matin (9h00 - 13h00)"), ("afternoon", "Après-midi (13h00 - 17h00)")):
    TimeSlot.objects.get_or_create(code=code, defaults={"label": label})
commercial_user = User.objects.create_user("com_user", "commercial@nayra.dz", "Pass123!x", first_name="Salima", is_staff=True)
commercial_user.groups.add(Group.objects.get(name=settings.COMMERCIAL_GROUP_NAME))
customer = User.objects.create_user("amel", "amel@x.dz", "Pass123!x", first_name="Amel", last_name="Benali")


def make_order(method, first="Amel", email="amel@x.dz", user=None, options=True):
    with transaction.atomic():
        order = Order.objects.create(
            user=user, guest_email="" if user else email, contact_first_name=first, contact_last_name="Benali", contact_email=email, contact_phone="0550123456",
            delivery_street="5 rue des Frères", delivery_city="Sétif", delivery_postal_code="19000", delivery_wilaya="16",
            payment_method=method, subtotal=Decimal("14000"), shipping_cost=Decimal("600"), vat_amount=Decimal("100"),
            discount_amount=Decimal("300"), total=Decimal("14400"),
        )
        snapshot = {"color": "Bordeaux", "size": "M", "options": [{"option_group": "Doublure", "option": "Soie naturelle", "price_delta": "1200"}]} if options else {}
        OrderItem.objects.create(order=order, product=dress, product_name_snapshot=dress.name, unit_price_snapshot=Decimal("6900"), quantity=2,
                                 selected_options_snapshot=snapshot)
    return order


def fresh():
    mail.outbox.clear()
    cache.clear()


# ================================================================================================================
print("commande")
fresh()
card = make_order(PaymentMethod.CIB, first="<script>alert(1)</script>")
customer_mail = with_subject(f"Commande confirmée — {card.reference}")[0]
staff_mail = with_subject(f"Nouvelle commande — {card.reference}")[0]
audit(customer_mail, "confirmation (cliente, carte)")
audit(staff_mail, "confirmation (équipe)")
h, t = html_of(customer_mail), customer_mail.body
check("confirmation : une ligne par article — quantité, nom, couleur, taille, personnalisation, total de ligne",
      "2 × Robe en soie" in t and "Couleur : Bordeaux" in t and "Taille : M" in t and "Doublure : Soie naturelle" in t and f"13{NB}800 DA" in t)
check("confirmation : récapitulatif en argent du design system (« 14 400 DA », remise, TVA, livraison)",
      f"14{NB}400 DA" in t and f"300 DA" in t and f"600 DA" in t and "TVA" in t)
check("confirmation : adresse et nom de la wilaya (pas son code)", "5 rue des Frères, Sétif (" in t and "(16)" not in t and "Alger" in t)
check("confirmation par carte : l'explication carte et le lien de reprise du paiement", "CIB / Edahabia" in t and f"/commandes/{card.reference}/paiement/" in t)
check("confirmation : le prénom saisi est ÉCHAPPÉ dans le HTML (aucun script injecté)", "<script>" not in h and "&lt;script&gt;" in h)
check("confirmation : le lien de suivi est celui de la commande", f"/commandes/{card.reference}/" in t and "Suivre ma commande" in t)
check("confirmation (équipe) : adresse admin, mode de paiement et consigne propre au paiement par carte",
      "/admin/orders/order/" in staff_mail.body and "Chargily" in staff_mail.body and "E-mail" in staff_mail.body and card.reference in staff_mail.subject)
check("confirmation (équipe) : envoyée à l'administration ET au Commercial", {"admin@nayra.dz", "commercial@nayra.dz"} <= set(staff_mail.to))
check("confirmation (équipe) : réponse directe à la cliente", staff_mail.reply_to == ["amel@x.dz"])

fresh()
transfer = make_order(PaymentMethod.BARIDIMOB)
c_mail = with_subject(f"Commande confirmée — {transfer.reference}")[0]
i_mail = with_subject(f"Instructions de paiement — {transfer.reference}")[0]
audit(c_mail, "confirmation (virement)")
audit(i_mail, "instructions de paiement")
check("confirmation par virement : annonce l'e-mail d'instructions, sans lien de paiement carte", "second e-mail" in c_mail.body and "CIB / Edahabia" not in c_mail.body)
it = i_mail.body
check("instructions : titulaire, banque, RIP, CCP, montant et référence — tous lus dans l'identité de l'entreprise",
      all(v in it for v in ("NAYRA SARL", "Banque Test", "00799999000000000001", "0000123 clé 45", f"14{NB}400 DA", transfer.reference, "Indiquez la référence en commentaire.")))
check("instructions : lien de téléversement et boîte de secours", f"/commandes/{transfer.reference}/paiement/" in it and "paiements@nayra.dz" in it)
check("instructions : un seul e-mail à la cliente pour le virement (reçu + instructions = deux e-mails distincts, pas de doublon)",
      len([m for m in mail.outbox if "amel@x.dz" in m.to]) == 2)

fresh()
manual = make_order(PaymentMethod.MANUAL, options=False)
m_mail = with_subject(f"Commande confirmée — {manual.reference}")[0]
audit(m_mail, "confirmation (commande manuelle)")
check("confirmation manuelle : « Nous vous contacterons… » et aucune ligne d'option vide", "notre équipe vous contactera" in m_mail.body and "Couleur :" not in m_mail.body)
check("commande manuelle : aucun e-mail d'instructions de virement", not with_subject("Instructions de paiement"))

# -- statuts et suivi
print("statut et suivi")
order = transfer
fresh()
order.shipment_events.filter(stage="shipped").update(carrier="Yalidine", tracking_number="YAL123", is_complete=True, occurred_at=timezone.now())
order.status = OrderStatus.SHIPPED
order._tracking_change_lines = ["Expédiée — Transporteur : — → Yalidine", "Expédiée — Numéro de suivi : — → YAL123"]
order.save()
s_mail = with_subject(f"Commande {order.reference} — Expédiée")[0]
audit(s_mail, "statut « Expédiée »")
check("statut « Expédiée » : texte propre au statut, lignes de suivi « ancien → nouveau », transporteur et numéro",
      "en route" in s_mail.body and "Transporteur : — → Yalidine" in s_mail.body and "Numéro de suivi" in s_mail.body and "YAL123" in s_mail.body and "Modifications du suivi" in s_mail.body)
check("statut : un seul e-mail pour ce changement", len(mail.outbox) == 1)
fresh()
order._tracking_change_lines = []  # l'attribut ne vit que le temps d'une requête d'administration
order.status = OrderStatus.DELIVERED
order.save()
d_mail = with_subject("— Livrée")[0]
audit(d_mail, "statut « Livrée »")
check("statut « Livrée » : message de livraison, aucun bloc de modifications quand il n'y en a pas", "a été livrée" in d_mail.body and "Modifications du suivi" not in d_mail.body)
fresh()
order.status = OrderStatus.CANCELLED
order.save()
x_mail = with_subject("— Annulée")[0]
audit(x_mail, "statut « Annulée »")
check("statut « Annulée » : message d'annulation, avec l'invitation à écrire", "a été annulée" in x_mail.body and "écrivez-nous" in x_mail.body)
fresh()
send_shipment_update(order, ["Livraison en cours — État : En attente → Terminée"])
u_mail = with_subject("Mise à jour de l'expédition")[0]
audit(u_mail, "mise à jour de l'expédition")
check("mise à jour de l'expédition : les lignes de changement, lisibles telles quelles", "Livraison en cours — État : En attente → Terminée" in u_mail.body and "Suivre ma commande" in u_mail.body)

# -- paiement
print("paiement par virement")
fresh()
proof_order = make_order(PaymentMethod.BARIDIMOB, email="sara@x.dz", first="Sara")
mail.outbox.clear()
proof = PaymentProof.objects.create(
    order=proof_order, file=SimpleUploadedFile("recu.pdf", b"%PDF-1.4 recu", content_type="application/pdf"), original_filename="recu.pdf",
    amount_declared=Decimal("14400"), transaction_reference="TX998", sender_note="Virement fait ce matin.\nMerci !",
)
r_mail = with_subject(f"Justificatif reçu — {proof_order.reference}")[0]
a_mail = with_subject(f"Justificatif à vérifier — {proof_order.reference}")[0]
audit(r_mail, "justificatif reçu (cliente)")
audit(a_mail, "justificatif à vérifier (administration)")
check("justificatif reçu : montant indiqué, référence du virement, état « en cours de vérification »", f"14{NB}400 DA" in r_mail.body and "TX998" in r_mail.body)
check("justificatif (administration) : destiné à la seule boîte admin, jamais au Commercial", a_mail.to == ["admin@nayra.dz"])
check("justificatif (administration) : fichier JOINT, note de la cliente avec ses retours à la ligne, lien de vérification",
      len(a_mail.attachments) == 1 and a_mail.attachments[0][0] == "recu.pdf" and "Virement fait ce matin." in a_mail.body and "/admin/orders/paymentproof/" in a_mail.body)
check("justificatif (administration) : réponse directe à la cliente", a_mail.reply_to == ["sara@x.dz"])

fresh()
proof.status = PaymentProofStatus.CONFIRMED
proof.save()
c_mail = with_subject(f"Paiement confirmé — {proof_order.reference}")[0]
audit(c_mail, "paiement confirmé (virement)")
check("paiement confirmé (virement) : « rapproché », montant réglé, lien de suivi, un seul e-mail", "rapproché votre virement" in c_mail.body and f"14{NB}400 DA" in c_mail.body
      and f"/commandes/{proof_order.reference}/" in c_mail.body and len(mail.outbox) == 1)

fresh()
rej_order = make_order(PaymentMethod.BARIDIMOB, email="lina@x.dz", first="Lina")
rej = PaymentProof.objects.create(order=rej_order, file=SimpleUploadedFile("r.pdf", b"%PDF-1.4", content_type="application/pdf"), original_filename="r.pdf")
mail.outbox.clear()
rej.status = PaymentProofStatus.REJECTED
rej.review_note = "Le montant viré (900 DA) ne correspond pas.\nMerci d'envoyer le reçu complet <b>et lisible</b>."
rej.save()
j_mail = with_subject(f"Justificatif à corriger — {rej_order.reference}")[0]
audit(j_mail, "justificatif refusé")
jh = html_of(j_mail)
check("refus : la note du vérificateur est reproduite MOT POUR MOT, retours à la ligne conservés", "Le montant viré (900 DA) ne correspond pas." in j_mail.body and "Merci d'envoyer le reçu complet <b>et lisible</b>." in j_mail.body
      and "white-space:pre-line" in jh)
check("refus : la note est échappée dans le HTML (aucune balise de la vérificatrice n'est interprétée)", "<b>et lisible</b>" not in jh and "&lt;b&gt;et lisible&lt;/b&gt;" in jh)
check("refus : coordonnées du virement rappelées dans le même e-mail, lien de nouveau téléversement, boîte de secours",
      "00799999000000000001" in j_mail.body and f"/commandes/{rej_order.reference}/paiement/" in j_mail.body and "paiements@nayra.dz" in j_mail.body)
check("refus : un seul e-mail", len(mail.outbox) == 1)

print("paiement par carte")
for state, phrase in ((PaymentState.EXPIRED, "a expiré"), (PaymentState.CANCELED, "interrompu"), (PaymentState.FAILED, "n'a pas validé")):
    fresh()
    o = make_order(PaymentMethod.CIB, email=f"{state}@x.dz")
    mail.outbox.clear()
    o.payment_state = state
    o.save()
    m = with_subject(f"Paiement non abouti — {o.reference}")[0]
    audit(m, f"paiement non abouti ({state})")
    check(f"paiement non abouti ({state}) : phrase adaptée, bouton « Réessayer », jamais « refusé »", phrase in m.body and "Réessayer le paiement" in m.body and "refusé" not in m.body.lower()
          and f"/commandes/{o.reference}/paiement/" in m.body and len(mail.outbox) == 1)
fresh()
o = make_order(PaymentMethod.CIB, email="carte@x.dz")
mail.outbox.clear()
o.payment_state = PaymentState.CONFIRMED
o.save()
cm = with_subject(f"Paiement confirmé — {o.reference}")[0]
audit(cm, "paiement confirmé (carte)")
check("paiement confirmé (carte) : texte propre à la carte", "paiement par carte" in cm.body and "virement" not in cm.body)

# -- réservations
print("réservations")
day = timezone.localdate() + timedelta(days=4)
fresh()
fit = FittingBooking.objects.create(product=dress, store=store, date=day, time_slot="morning", first_name="Nadia", last_name="K", email="nadia@x.dz",
                                    phone="0550777777", usual_size="M", terms_acknowledged=True)
fc = with_subject("Essayage — demande reçue")[0]
fs = with_subject("Nouvel essayage — Boutique Alger Centre")[0]
audit(fc, "essayage reçu (cliente)")
audit(fs, "essayage reçu (équipe)")
check("essayage (cliente) : date en français (jour de la semaine et mois), créneau, magasin, adresse et téléphone du magasin",
      re.search(r"(lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche) \d{1,2} (janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre) \d{4}", fc.body) is not None and "Matin (9h00 - 13h00)" in fc.body and "Boutique Alger Centre" in fc.body
      and "1 rue Didouche Mourad" in fc.body and "021 11 22 33" in fc.body and "Demandé" in fc.body)
check("essayage (cliente) : aucune ligne de formule (réservé aux retouches)", "Formule" not in fc.body)
check("essayage (équipe) : taille habituelle, lien de la réservation, boîte du magasin en destinataire",
      "Taille habituelle" in fs.body and "/admin/bookings/fittingbooking/" in fs.body and "alger@nayra.dz" in fs.to and "admin@nayra.dz" in fs.to)
check("essayage : un seul e-mail à la cliente, un seul à l'équipe", len(mail.outbox) == 2)

tier, _ = AlterationTier.objects.get_or_create(name="hem", defaults={"price": Decimal("800")})
AlterationTier.objects.filter(pk=tier.pk).update(price=Decimal("800"))
entry = WardrobeEntry.objects.create(user=customer, product=dress, piece_code="NAYMAIL000000001")
fresh()
alt = AlterationBooking.objects.create(wardrobe_entry=entry, product=dress, store=store, alteration_tier=AlterationTier.objects.get(pk=tier.pk), date=day, time_slot="afternoon", user=customer,
                                       contact_first_name="Amel", contact_last_name="B", contact_email="amel@x.dz", contact_phone="0550123456")
ac = with_subject("Retouche — demande reçue")[0]
as_ = with_subject("Nouvelle retouche — Boutique Alger Centre")[0]
audit(ac, "retouche reçue (cliente)")
audit(as_, "retouche reçue (équipe)")
formula = AlterationTier.objects.get(pk=tier.pk)
check("retouche (cliente) : « Formule (800 DA) » — le prix de la ligne réservée", f"{formula.get_name_display()} (800 DA)" in ac.body)
check("retouche (équipe) : code de la pièce de la garde-robe", "NAYMAIL000000001" in as_.body and "Pièce de la garde-robe" in as_.body)
status_mails = {}
for status, phrase in (("confirmed", "C'est confirmé"), ("completed", "Merci de votre visite"), ("cancelled", "a été annulé")):
    fresh()
    AlterationBooking.objects.filter(pk=alt.pk).update(status="requested")
    a = AlterationBooking.objects.get(pk=alt.pk)
    a.status = status
    a.save()
    sm = with_subject(f"Retouche — {a.get_status_display()}")[0]
    status_mails[status] = sm
    audit(sm, f"retouche {status}")
    check(f"retouche {status} : message adapté, un seul e-mail", phrase in sm.body and len(mail.outbox) == 1)
check("retouche confirmée : rappelle d'apporter la pièce, que « terminée » et « annulée » ne disent pas",
      "apporter la pièce à retoucher" in status_mails["confirmed"].body and not any("apporter la pièce" in status_mails[k].body for k in ("completed", "cancelled")))
fresh()
fit.status = "confirmed"
fit.save()
fm = with_subject("Essayage — Confirmé")[0]
check("essayage confirmé : adresse du magasin rappelée, rien sur les retouches", "1 rue Didouche Mourad" in fm.body and "apporter la pièce" not in fm.body)

# -- contact
print("contact")
fresh()
msg = ContactMessage.objects.create(department="sales", name="Sara <i>M</i>", email="sara@x.dz", subject="Taille 44", message="Bonjour,\navez-vous la robe en 44 ?")
ka = with_subject("Nous avons bien reçu votre message")[0]
kw = with_subject("Nouveau message — ")[0]
audit(ka, "contact (accusé)")
audit(kw, "contact (alerte)")
check("contact : l'accusé recopie le message, retours à la ligne conservés, nom échappé", "avez-vous la robe en 44 ?" in ka.body and "white-space:pre-wrap" in html_of(ka) and "<i>M</i>" not in html_of(ka))
check("contact (alerte) : réponse directe à l'expéditrice, lien d'administration", kw.reply_to == ["sara@x.dz"] and "/admin/support/contactmessage/" in kw.body)
check("contact : un accusé et une alerte, pas plus", len(mail.outbox) == 2)

# -- alertes internes (notifications des vues)
print("alertes internes")
from django.test import RequestFactory


def request_for(user=None):
    request = RequestFactory().get("/")
    request.user = user if user else type("Anon", (), {"is_authenticated": False, "pk": None, "email": ""})()
    request.session = type("S", (), {"session_key": "sess-xyz"})()
    return request


fresh()
notifications.notify_customer_registered(customer)
rm = with_subject("Nouvelle cliente")[0]
audit(rm, "cliente inscrite")
check("cliente inscrite : nom, e-mail, identifiant, date, lien de la fiche, à l'administration seule", all(v in rm.body for v in ("Amel Benali", "amel@x.dz", "amel", "/admin/auth/user/")) and rm.to == ["admin@nayra.dz"])
fresh()
notifications.notify_customer_updated(customer, "Profil", [("Téléphone", "0550", "0661"), ("Date de naissance", "", "01/02/1990")])
um = with_subject("Cliente modifiée")[0]
audit(um, "cliente modifiée")
check("cliente modifiée : ancien → nouveau, valeur vide rendue « — »", "Téléphone" in um.body and "0550" in um.body and "0661" in um.body and re.search(r"—\s*→\s*01/02/1990", um.body) is not None)
fresh()
notifications.notify_customer_updated(customer, "Profil", [])
check("cliente modifiée sans changement : aucun e-mail", not mail.outbox)

cart = Cart.objects.create(user=customer)
line = CartItem.objects.create(cart=cart, product=dress, quantity=2, selected_color="Bordeaux", selected_size="M",
                               selected_options=[{"option_group": "Doublure", "option": "Soie naturelle", "price_delta": "1200"}])
fresh()
notifications.notify_cart_item_added(request_for(customer), line)
cm = with_subject("Ajout au panier")[0]
audit(cm, "ajout au panier")
check("ajout au panier : article, couleur, taille, personnalisation, contenu du panier et sous-total, lien du panier",
      all(v in cm.body for v in ("Robe en soie", "Bordeaux", "Doublure", "Soie naturelle", "Sous-total", "/admin/cart/cart/")) and {"admin@nayra.dz", "commercial@nayra.dz"} <= set(cm.to))
fresh()
notifications.notify_cart_item_added(request_for(), line)
gm = with_subject("Ajout au panier")[0]
check("ajout au panier d'une invitée : le dit explicitement", "visiteuse sans compte" in gm.body and "Visiteuse invitée" in gm.body)

favs = Favorites.objects.create(user=customer)
for event, label, phrase in (("added", "Ajouté aux favoris", "Un intérêt enregistré"), ("removed", "Retiré des favoris", "a retiré cette pièce")):
    fresh()
    notifications.notify_favorites_event(request_for(customer), event, [dress], favorites=favs)
    fm = with_subject(label)[0]
    audit(fm, f"favoris ({event})")
    check(f"favoris ({event}) : phrase adaptée, lien des favoris", phrase in fm.body and "/admin/catalog/favorites/" in fm.body)
fresh()
notifications.notify_favorites_event(request_for(customer), "moved", [dress, coat], cart=cart, favorites=favs)
mv = with_subject("Déplacé des favoris vers le panier")[0]
audit(mv, "favoris (déplacés vers le panier)")
check("favoris déplacés : les deux pièces avec leur prix, le panier et son sous-total, lien du panier", f"12{NB}500 DA" in mv.body and "Manteau en laine" in mv.body and "Sous-total" in mv.body and "/admin/cart/cart/" in mv.body)

rev = Review.objects.create(product=dress, user=customer, author_name="Amel B.", rating=5, title="Magnifique", body="Coupe parfaite.\nLivraison rapide.", is_approved=True)
fresh()
notifications.notify_review_event(customer, dress, "posted", rev)
pm = with_subject("Nouvelle note")[0]
audit(pm, "avis (déposé)")
check("avis déposé : note, titre, moyenne et nombre d'avis, lien d'administration", all(v in pm.body for v in ("5 / 5", "Magnifique", "Coupe parfaite.", "note moyenne", "avis", "/admin/catalog/review/")))
fresh()
notifications.notify_review_event(customer, dress, "updated", rev, changes=[("Note", 5, 4), ("Titre", "Magnifique", "Beau")])
vm = with_subject("Note modifiée")[0]
audit(vm, "avis (modifié)")
check("avis modifié : ce qui a changé, ancien → nouveau", "Ce qui a changé" in vm.body and "Note" in vm.body and "5" in vm.body and "4" in vm.body)
fresh()
notifications.notify_review_event(customer, dress, "removed", rev)
dm = with_subject("Note supprimée")[0]
audit(dm, "avis (supprimé)")
check("avis supprimé : « note retirée », texte de l'avis supprimé, lien vers la fiche (pas vers un avis qui n'existe plus)",
      "Note retirée" in dm.body and "Avis supprimé" in dm.body and "/admin/catalog/review/" not in dm.body and "/produits/robe-soie/" in dm.body)

fresh()
notifications.notify_commercial_order_action(transfer, commercial_user, "Statut : En traitement → Expédiée. Suivi mis à jour.", previous_status="processing")
om = with_subject("modifiée par Salima")[0]
audit(om, "action d'un commercial")
check("action d'un commercial : qui, statut précédent EN FRANÇAIS, statut actuel, résumé, lien — à l'administration seule",
      all(v in om.body for v in ("Salima", "En traitement", "Statut actuel", "Suivi mis à jour", "/admin/orders/order/")) and "processing" not in om.body and om.to == ["admin@nayra.dz"])

# -- transversal
print("transversal")
text = core_emails.html_to_text("<p>2 &times; Robe &amp; <b>soie</b></p>\n\n\n\n<p>Total &rarr; 5&nbsp;DA</p>")
check("texte brut : entités décodées, balises retirées, lignes vides écrasées", text == "2 × Robe & soie\n\nTotal → 5 DA")
check("texte brut : le <title>, les styles et les scripts n'y figurent pas", core_emails.html_to_text("<html><head><title>NAYRA</title><style>p{color:red}</style></head><body><p>Bonjour</p><script>x()</script></body></html>") == "Bonjour")
check("texte brut : la marque n'apparaît qu'une fois en tête d'un vrai e-mail", mail.outbox[-1].body.count("NAYRA") <= 3 and not mail.outbox[-1].body.startswith("NAYRA\n\nNAYRA"))
# --- mot de passe oublié (tranche 23) ------------------------------------------------------------------------------
from accounts.notifications import notify_password_changed, notify_password_reset_requested, send_password_changed_email, send_password_reset_email

mail.outbox.clear()
pw_user = User.objects.create_user("pw_rita", "rita.pw@x.dz", "Secret1!pw", first_name="Rita")
pw_user.profile.order_notifications_opt_in = False
pw_user.profile.save(update_fields=["order_notifications_opt_in"])
notify_password_reset_requested("RITA.PW@x.dz")
check("réinitialisation : un e-mail à la cliente, même avec « Notifications de commande » désactivées (e-mail de sécurité)",
      len(mail.outbox) == 1 and mail.outbox[0].to == ["rita.pw@x.dz"])
reset_mail = mail.outbox[0]
audit(reset_mail, "réinitialisation")
reset_both = both(reset_mail)
reset_link = re.search(r'href="(https?://[^"]*/reinitialisation/[^"]+)"', html_of(reset_mail)).group(1)
check("réinitialisation : lien absolu sur SITE_URL vers /reinitialisation/<uid>/<jeton>/, répété en clair dans le texte",
      reset_link.startswith(settings.SITE_URL + "/reinitialisation/") and reset_link in reset_mail.body)
check("réinitialisation : sujet et corps en français, durée de validité (60 minutes), usage unique, prénom",
      reset_mail.subject.endswith("Réinitialisation de votre mot de passe") and "60 minutes" in reset_both and "une seule fois" in reset_both and "Rita" in reset_both)
check("réinitialisation : aucun mot de passe dans l'e-mail (ni l'actuel, ni un nouveau), aucune alerte au personnel",
      "Secret1!pw" not in reset_both and "mot de passe actuel reste valable" in reset_both and len(mail.outbox) == 1)
check("réinitialisation : le lien du message ouvre bien un jeton valide pour ce compte",
      get_user_for_password_reset(*reset_link.rstrip("/").split("/")[-2:]) == pw_user)
mail.outbox.clear()
User.objects.create_user("pw_off", "off.pw@x.dz", "Secret1!pw", is_active=False)
User.objects.create_user("pw_none", "none.pw@x.dz")
for address in ("off.pw@x.dz", "none.pw@x.dz", "personne@x.dz"):
    notify_password_reset_requested(address)
check("réinitialisation : compte désactivé, sans mot de passe ou inconnu -> aucun e-mail", not mail.outbox)
send_password_changed_email(pw_user)
changed = mail.outbox[-1]
audit(changed, "mot de passe modifié")
check("mot de passe modifié : à la cliente, en français, sans lien de réinitialisation ni mot de passe, renvoie vers le contact",
      changed.to == ["rita.pw@x.dz"] and "modifié" in changed.subject and "/reinitialisation/" not in both(changed) and "Secret1!pw" not in both(changed)
      and CompanyInfo.get_solo().email in html_of(changed))
mail.outbox.clear()


# -- Retours et remboursements (extension) -------------------------------------------------------------------------------
from orders.models import ItemCondition, RefundMethod, ReturnReason
from orders.returns import approve_return, cancel_by_customer, create_return_request, mark_received, record_refund, reject_return

rita = User.objects.create_user("rita.ret@x.dz", "rita.ret@x.dz", "Secret1!pw", first_name="Rita", last_name="Ret")
rita.profile.order_notifications_opt_in = False  # ces e-mails ignorent l'option (décisions sur son argent)
rita.profile.save()
staffer = User.objects.create_user("agent.ret@x.dz", "agent.ret@x.dz", "Secret1!pw", is_staff=True)
with transaction.atomic():
    ret_order = Order.objects.create(
        user=rita, contact_first_name="Rita", contact_last_name="Ret", contact_email="rita.contact@x.dz", contact_phone="0550123456",
        delivery_street="1 rue X", delivery_city="Alger", delivery_postal_code="16000", delivery_wilaya="16",
        payment_method=PaymentMethod.MANUAL, subtotal=Decimal("19400"), shipping_cost=Decimal("500"), total=Decimal("19900"),
        status=OrderStatus.DELIVERED,
    )
    ret_dress = OrderItem.objects.create(order=ret_order, product=dress, product_name_snapshot=dress.name, unit_price_snapshot=dress.price, quantity=1)
    ret_coat = OrderItem.objects.create(order=ret_order, product=coat, product_name_snapshot=coat.name, unit_price_snapshot=coat.price, quantity=1)
mail.outbox.clear()
defect = create_return_request(ret_order, {ret_coat.pk: 1}, reason=ReturnReason.DEFECT, comment="Une couture est défaite <b>et lisible</b>")
requested = with_subject("Demande de retour reçue")
alert = with_subject("Nouvelle demande de retour")
check("retour demandé : deux e-mails, l'accusé à l'adresse du contact (pas celle du compte) et l'alerte au personnel",
      len(mail.outbox) == 2 and len(requested) == 1 and len(alert) == 1 and requested[0].to == ["rita.contact@x.dz"]
      and "admin@nayra.dz" in alert[0].to and alert[0].reply_to == ["rita.contact@x.dz"])
audit(requested[0], "retour demandé (cliente)")
audit(alert[0], "retour demandé (personnel)")
check("retour demandé : référence, articles, motif, estimation (articles + livraison au prorata) et lien de suivi dans l'accusé",
      defect.reference in both(requested[0]) and coat.name in both(requested[0]) and "Article défectueux ou abîmé" in both(requested[0])
      and format_money(defect.estimated_refund) in both(requested[0]) and defect.shipping_amount == Decimal("322.16")
      and f"/retours/{defect.reference}/" in html_of(requested[0]) and "Suivre mon retour" in both(requested[0]) and "Estimation" in both(requested[0]))
check("retour demandé : l'alerte porte le commentaire (échappé), le téléphone, l'estimation et le lien admin du retour",
      "&lt;b&gt;et lisible&lt;/b&gt;" in html_of(alert[0]) and "0550123456" in both(alert[0]) and format_money(defect.estimated_refund) in both(alert[0])
      and f"/admin/orders/returnrequest/{defect.pk}/change/" in html_of(alert[0]))

mail.outbox.clear()
approve_return(defect, staffer, "Renvoyez le manteau à NAYRA Alger Centre.\nFrais à notre charge.")
approved = mail.outbox[0]
audit(approved, "retour approuvé")
check("retour approuvé : un e-mail, la consigne du vérificateur telle quelle (sauts de ligne gardés), frais à NOTRE charge (motif défaut)",
      len(mail.outbox) == 1 and approved.to == ["rita.contact@x.dz"] and "Renvoyez le manteau à NAYRA Alger Centre.\nFrais à notre charge." in approved.body
      and "white-space:pre-line" in html_of(approved) and "à notre charge" in both(approved) and "à votre charge" not in both(approved))

size = create_return_request(ret_order, {ret_dress.pk: 1}, reason=ReturnReason.SIZE)
mail.outbox.clear()
approve_return(size, staffer, "")
approved_plain = mail.outbox[0]
audit(approved_plain, "retour approuvé (sans consigne, motif taille)")
check("retour approuvé sans note : texte de repli, frais de renvoi à la charge de la cliente (motif taille)",
      "Nous vous communiquerons les modalités" in both(approved_plain) and "à votre charge" in both(approved_plain) and "à notre charge" not in both(approved_plain))

mail.outbox.clear()
mark_received(defect, staffer, {i.pk: ItemCondition.GOOD for i in defect.items.all()})
check("réception : aucun e-mail à la cliente", len(mail.outbox) == 0)
record_refund(defect, staffer, method=RefundMethod.CCP, reference="CCP-12345", paid_at=date(2026, 3, 4))
refunded = mail.outbox[0]
audit(refunded, "remboursement effectué")
check("remboursement : un e-mail avec montant, mode, référence et date, articles listés",
      len(mail.outbox) == 1 and refunded.to == ["rita.contact@x.dz"] and format_money(defect.estimated_refund) in both(refunded)
      and "CCP / BaridiMob" in both(refunded) and "CCP-12345" in both(refunded) and "04/03/2026" in both(refunded) and coat.name in both(refunded))

mail.outbox.clear()
mark_received(size, staffer, {i.pk: ItemCondition.DAMAGED for i in size.items.all()})
reject_return(size, staffer, "L'article est abîmé : <i>M</i> il ne peut pas être repris — contactez-nous.")
rejected = mail.outbox[0]
audit(rejected, "retour refusé")
check("retour refusé : un e-mail, la note envoyée verbatim (échappée en HTML, décodée en texte)",
      len(mail.outbox) == 1 and "L'article est abîmé : <i>M</i> il ne peut pas être repris — contactez-nous." in rejected.body
      and "&lt;i&gt;M&lt;/i&gt;" in html_of(rejected) and "Notre réponse" in both(rejected))

mail.outbox.clear()
notifications.notify_commercial_return_action(size, commercial_user, "Colis marqué « reçu » ; état des articles : Robe — Abîmé ou non conforme.")
ca = with_subject(f"Retour {size.reference} modifié par Salima")[0]
audit(ca, "action d'un commercial sur un retour")
check("action d'un commercial sur un retour : qui, référence, commande, statut en français, résumé, lien vers la fiche — à l'administration seule",
      all(v in ca.body for v in ("Salima", size.reference, size.order.reference, "Statut actuel", "Colis marqué", f"/admin/orders/returnrequest/{size.pk}/")) and ca.to == ["admin@nayra.dz"])

mail.outbox.clear()
cancel_me = create_return_request(ret_order, {ret_dress.pk: 1}, reason=ReturnReason.CHANGED_MIND)
mail.outbox.clear()
cancel_by_customer(cancel_me)
check("annulation par la cliente : aucun e-mail", len(mail.outbox) == 0)

on_disk = {f[:-5] for f in os.listdir("templates/emails") if f.endswith(".html") and not f.startswith("_") and f != "base_email.html"}
check("les 29 gabarits annoncés par EMAILS.md existent, sans gabarit orphelin", on_disk == EXPECTED_TEMPLATES)
check(f"chacun des 29 gabarits a été rendu par un vrai événement dans ce script (manquants : {sorted(EXPECTED_TEMPLATES - USED) or 'aucun'})", EXPECTED_TEMPLATES <= USED)
check("aucun gabarit anglais hérité du modèle précédent", not any("Track Your Order" in open(f"templates/emails/{n}.html", encoding="utf-8").read() for n in on_disk))
print(f"\n{len(PASSED)} vérifications réussies.")
