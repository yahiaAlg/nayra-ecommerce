"""
core.emails

Couche d'envoi commune à toutes les notifications du site : commande
(reçu, statut, suivi), paiement (instructions, justificatif reçu / confirmé /
refusé, carte), réservations (essayage, retouche), contact, et alertes
internes. Chaque module `<app>/notifications.py` appelle
send_branded_email() / send_admin_email() / send_staff_email() au lieu de
construire lui-même un EmailMultiAlternatives : le choix du gabarit,
l'habillage HTML (templates/emails/base_email.html) et la gestion des échecs
vivent ici, une seule fois.

Les e-mails sont *au mieux* (best-effort) : un SMTP cassé ne doit jamais
casser une commande, une réservation ou un formulaire de contact. Tout envoi
passe par send_branded_email(), qui journalise et avale l'exception.

Deux garde-fous de livraison, exigés par la spécification (10.7) :
- **après commit** : send_after_commit() n'exécute l'envoi qu'une fois la
  transaction validée (les lignes d'une commande n'existent qu'à ce moment) ;
- **hors du fil de la requête** : run_in_background() (settings.NOTIFY_ASYNC).
"""

import html as html_lib
import logging
import mimetypes
import re

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.template.loader import render_to_string
from django.utils.html import strip_tags

logger = logging.getLogger("core.emails")


def _brand_context():
    """Valeurs tirées de CompanyInfo dont chaque gabarit a besoin (nom du site, adresse, contact)."""
    from core.models import CompanyInfo

    company = CompanyInfo.get_solo()
    return {
        "site_name": company.trade_name or company.legal_name,
        "company": company,
        "site_url": settings.SITE_URL,
    }


def html_to_text(html_body):
    """
    Version texte brut d'un e-mail HTML : balises retirées, entités décodées (« &times; » -> « × », « &rarr; » -> « → »), lignes vides
    écrasées. `strip_tags` seul laisse les entités et des dizaines de lignes blanches issues des tableaux ; les liens restent lisibles
    parce que chaque bouton répète son URL en clair.
    """
    body = re.sub(r"(?is)<(head|style|script)\b.*?</\1>", "", html_body)  # le <title> et les styles ne sont pas du texte lisible
    text = html_lib.unescape(strip_tags(body))
    lines = [re.sub(r"[ \t\u00a0]+", " ", line).strip() for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def send_branded_email(*, to, subject, template_name, context, reply_to=None, attachments=None):
    """
    Rend templates/emails/{template_name}.html (qui étend emails/base_email.html)
    avec le contexte de marque, l'envoie avec une alternative texte brut tirée
    du même HTML, et ne lève jamais. Renvoie True/False.

    `to` : une adresse ou un itérable. `reply_to` : permet à la réponse du
    destinataire de revenir directement à la bonne boîte. `attachments` :
    itérable de tuples (nom, contenu, mimetype), lus en mémoire (réservé aux
    petits fichiers déjà plafonnés par orders.models.validate_payment_proof).
    """
    if not to:
        return False
    recipients = [to] if isinstance(to, str) else [addr for addr in to if addr]
    if not recipients:
        return False

    try:
        ctx = {**_brand_context(), **context}
        html_body = render_to_string(f"emails/{template_name}.html", ctx)
        text_body = html_to_text(html_body)
        message = EmailMultiAlternatives(
            subject=f"{ctx['site_name']} — {subject}",
            body=text_body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=recipients,
            reply_to=[reply_to] if reply_to else None,
        )
        message.attach_alternative(html_body, "text/html")
        for filename, content, mimetype in attachments or ():
            message.attach(filename, content, mimetype)
        message.send(fail_silently=False)
        logger.info("E-mail « %s » envoyé à %s", template_name, recipients)
        return True
    except Exception:
        logger.exception("Échec de l'envoi de l'e-mail « %s » à %s", template_name, recipients)
        return False


def send_admin_email(*, subject, template_name, context, reply_to=None, attachments=None):
    """Comme send_branded_email, vers la seule boîte de l'administration (settings.ADMIN_NOTIFICATION_EMAIL)."""
    return send_branded_email(
        to=settings.ADMIN_NOTIFICATION_EMAIL,
        subject=subject,
        template_name=template_name,
        context=context,
        reply_to=reply_to,
        attachments=attachments,
    )


def guess_mimetype(filename, default="application/octet-stream"):
    """Type MIME d'une pièce jointe d'après son nom (PDF, JPG, PNG, WEBP)."""
    return mimetypes.guess_type(filename or "")[0] or default


# ---------------------------------------------------------------------------
# Routage du personnel (administration + Commercial)
# ---------------------------------------------------------------------------

def is_commercial(user):
    """Un « Commercial » est un membre du personnel non super-utilisateur du groupe COMMERCIAL_GROUP_NAME (vue admin limitée)."""
    return bool(
        user
        and user.is_authenticated
        and not user.is_superuser
        and user.groups.filter(name=settings.COMMERCIAL_GROUP_NAME).exists()
    )


def commercial_recipients():
    """Boîtes Commercial configurées + e-mail de chaque membre actif du groupe Commercial."""
    from django.contrib.auth import get_user_model

    addresses = list(settings.COMMERCIAL_NOTIFICATION_EMAILS)
    members = (
        get_user_model().objects.filter(is_active=True, groups__name=settings.COMMERCIAL_GROUP_NAME)
        .exclude(email="").values_list("email", flat=True)
    )
    addresses.extend(members)
    return addresses


def staff_recipients(extra=None):
    """Boîte admin d'abord, puis Commercial (+ `extra`) ; dédoublonnées sans tenir compte de la casse."""
    seen, result = set(), []
    for address in [settings.ADMIN_NOTIFICATION_EMAIL, *commercial_recipients(), *(extra or [])]:
        if address and address.lower() not in seen:
            seen.add(address.lower())
            result.append(address)
    return result


def send_staff_email(*, subject, template_name, context, reply_to=None, attachments=None, extra_to=None):
    """Un seul message pour l'admin *et* les boîtes Commercial (fil partagé, pas des copies séparées)."""
    return send_branded_email(
        to=staff_recipients(extra_to),
        subject=subject,
        template_name=template_name,
        context=context,
        reply_to=reply_to,
        attachments=attachments,
    )


def admin_order_url(order):
    """Lien direct vers la page admin de la commande (statut + suivi d'expédition)."""
    from django.urls import reverse

    return f"{settings.SITE_URL}{reverse('admin:orders_order_change', args=[order.pk])}"


def admin_return_url(return_request):
    """Lien direct vers la fiche admin du retour (décisions, réception, remboursement)."""
    from django.urls import reverse

    return f"{settings.SITE_URL}{reverse('admin:orders_returnrequest_change', args=[return_request.pk])}"


def run_in_background(func, *args, **kwargs):
    """
    Exécute `func` hors du fil de la requête (settings.NOTIFY_ASYNC) pour que
    la latence SMTP n'atteigne jamais la cliente. Retombe sur une exécution
    directe si désactivé (tests, scripts de vérification). Ne lève jamais.
    """
    if not getattr(settings, "NOTIFY_ASYNC", False):
        try:
            func(*args, **kwargs)
        except Exception:
            logger.exception("Échec d'une notification en arrière-plan")
        return

    import threading

    from django.db import connection

    def runner():
        try:
            func(*args, **kwargs)
        except Exception:
            logger.exception("Échec d'une notification en arrière-plan")
        finally:
            connection.close()

    threading.Thread(target=runner, daemon=True).start()


def send_after_commit(func, *args, **kwargs):
    """
    Programme `func(*args, **kwargs)` une fois la transaction en cours validée
    (immédiatement s'il n'y en a pas), puis la lance via run_in_background.
    C'est le point d'entrée de tous les e-mails déclenchés par un signal :
    une transaction annulée n'envoie rien, et les lignes d'une commande
    existent quand le reçu est rendu.
    """
    transaction.on_commit(lambda: run_in_background(func, *args, **kwargs))
