"""
python manage.py test_staff_mail [--to quelqu-un@exemple.com]

Envoie UN vrai message par le serveur de messagerie configuré et affiche le résultat : permet de vérifier l'envoi depuis l'hôte de production
lui-même. Sans --to, il part vers les destinataires internes (administration + Commercial).
"""
from django.conf import settings
from django.core.management.base import BaseCommand

from core.emails import send_branded_email, staff_recipients


class Command(BaseCommand):
    help = "Envoyer un message de test par les vrais réglages de messagerie."

    def add_arguments(self, parser):
        parser.add_argument("--to", help="Un seul destinataire (par défaut : tous les destinataires internes).")

    def handle(self, *args, **options):
        to = [options["to"]] if options["to"] else staff_recipients()
        self.stdout.write(f"Serveur : {settings.EMAIL_BACKEND}")
        self.stdout.write(f"SMTP : {settings.EMAIL_HOST}:{settings.EMAIL_PORT} (compte {settings.EMAIL_HOST_USER or 'aucun'})")
        self.stdout.write(f"Destinataires : {to}")
        ok = send_branded_email(
            to=to, subject="Message de test", template_name="customer_registered_admin",
            context={"customer_name": "Cliente de test", "customer_email": "test@example.com", "customer_url": settings.SITE_URL, "user": None},
        )
        self.stdout.write(self.style.SUCCESS("Envoyé.") if ok else self.style.ERROR("ÉCHEC — voir logs/notifications.log"))
