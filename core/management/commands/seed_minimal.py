"""
python manage.py seed_minimal [--admin-email E --admin-password P | variables SEED_ADMIN_EMAIL / SEED_ADMIN_PASSWORD]

La graine SÛRE POUR LA PRODUCTION : elle rend le site démarrable sans y mettre une seule fausse donnée visible d'une cliente.

Elle sème
  * les données de référence (58 wilayas, langues, créneaux de réservation, réglages de commande) ;
  * l'identité de l'entreprise, avec la mention « À renseigner » là où seule l'entreprise sait (RC, NIF, adresse, téléphone) : un oubli se
    voit sur la facture plutôt que de s'y cacher ; le compte de virement reste VIDE (BaridiMob n'est proposé qu'une fois un vrai RIP saisi) ;
  * les textes éditables des pages (accueil, à propos, contact, 404) à leurs valeurs par défaut ;
  * les documents légaux, en BROUILLON visible (voir `content.legal_seed`) ;
  * un compte administrateur — seulement si on lui donne un mot de passe. Jamais d'identifiant par défaut.

Elle ne sème PAS de produits, de magasins, de clientes, de commandes ni de tarifs : ce sont des décisions de l'entreprise (importez-les, ou
utilisez `seed_full` pour un jeu de démonstration). Idempotente : la relancer ne crée rien de plus et n'écrase rien de saisi en administration.
"""
import os
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from ._seed_utils import ensure_legal_documents, ensure_reference_data, fill_blank

TO_FILL = "À renseigner"
STANDARD_TVA_RATE = Decimal("19.00")  # taux national unique : pas de table par wilaya


class Command(BaseCommand):
    help = "Semer les données de référence, l'identité de l'entreprise, les textes de pages et les documents légaux (sans données fictives)."

    def add_arguments(self, parser):
        parser.add_argument("--admin-email", default=os.environ.get("SEED_ADMIN_EMAIL", ""), help="E-mail de l'administrateur à créer.")
        parser.add_argument("--admin-password", default=os.environ.get("SEED_ADMIN_PASSWORD", ""), help="Son mot de passe (ou SEED_ADMIN_PASSWORD).")

    def handle(self, *args, **options):
        email, password = options["admin_email"].strip(), options["admin_password"]
        if bool(email) != bool(password):
            raise CommandError("--admin-email et --admin-password vont ensemble (ou ne donnez ni l'un ni l'autre : aucun compte ne sera créé).")
        with transaction.atomic():
            ensure_reference_data(self.stdout)
            self.seed_company()
            self.seed_page_content()
            ensure_legal_documents(self.stdout)
            if email:
                self.seed_admin(email, password)
        placeholders = self.placeholder_fields()
        self.stdout.write(self.style.SUCCESS("Données minimales prêtes."))
        if placeholders:
            self.stdout.write(self.style.WARNING(
                "À compléter dans l'administration (Core › Identité de l'entreprise) : " + ", ".join(placeholders) + "."))
        if not email:
            self.stdout.write("Aucun administrateur créé : `createsuperuser`, ou relancez avec --admin-email et --admin-password.")
        self.stdout.write("Les documents légaux sont des brouillons : à faire valider avant la mise en ligne.")

    # -- étapes ---------------------------------------------------------------------------------------------------------
    def seed_company(self):
        from core.models import CompanyInfo

        company = CompanyInfo.get_solo()
        fill_blank(
            company,
            legal_name="NAYRA SARL", trade_name="NAYRA", registration_number=TO_FILL, vat_number=TO_FILL,
            street=TO_FILL, city="Alger", postal_code="16000", email="contact@nayra.dz", phone=TO_FILL,
        )
        if not company.default_vat_rate:
            company.default_vat_rate = STANDARD_TVA_RATE
            company.save(update_fields=["default_vat_rate"])
        self.stdout.write("  entreprise : identité (champs « À renseigner » à compléter)")

    def seed_page_content(self):
        from content.models import AboutPageContent, HomePageContent, NotFoundPageContent, SupportPageContent

        for model in (HomePageContent, AboutPageContent, SupportPageContent, NotFoundPageContent):
            model.get_solo()
        self.stdout.write("  pages : accueil, à propos, contact, 404")

    def seed_admin(self, email, password):
        User = get_user_model()
        user = User.objects.filter(email__iexact=email).first()
        if user is not None:
            self.stdout.write(f"  administrateur : {email} existe déjà, laissé tel quel")
            return
        username = email.split("@")[0]
        base, n = username, 1
        while User.objects.filter(username=username).exists():
            n += 1
            username = f"{base}{n}"
        User.objects.create_superuser(username=username, email=email, password=password)
        self.stdout.write(f"  administrateur : {email} créé")

    @staticmethod
    def placeholder_fields():
        from core.models import CompanyInfo

        company = CompanyInfo.get_solo()
        labels = {"registration_number": "numéro RC", "vat_number": "NIF / TVA", "street": "rue", "phone": "téléphone"}
        # Le modèle pose déjà « À RENSEIGNER » en majuscules sur RC et NIF : on compare sans tenir compte de la casse.
        return [label for name, label in labels.items() if str(getattr(company, name)).strip().lower() == TO_FILL.lower()]
