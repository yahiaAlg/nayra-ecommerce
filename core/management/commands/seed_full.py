"""
python manage.py seed_full [--force] [--demo-password P]

Le jeu de DÉMONSTRATION : `seed_minimal`, puis un site qui vit — catalogue (vêtements et accessoires, avec couleurs, tailles, personnalisations,
caractéristiques, pièces liées et recommandées, une pièce épuisée, une en précommande, une presque épuisée, une retirée), quatre magasins, tarifs de
livraison, plans d'échelonnement à 0 %, formules Protection et retouches, textes de pages, FAQ, journal, trois clientes, un compte Commercial, un compte
de magasin, un administrateur, et des commandes, réservations, avis et messages dans tous les états.

Règles (spéc. 11.3)
  * **Idempotente** (P5) : la relancer ne crée rien de plus. Une ligne qui existe est laissée telle quelle — stock, prix et textes modifiés à la main ne sont pas
    écrasés. Les commandes de démonstration sont créées UNE fois (repérées par les e-mails `…demo@example.com`).
  * **Les commandes passent par le vrai code** (`create_order_from_cart`) : stock, garde-robe, six étapes de suivi, état de paiement et e-mails viennent des signaux ;
    la graine met à jour les lignes de suivi que le signal a créées, elle ne les recrée jamais (P5).
  * **Connexion par e-mail** (P6) : chaque compte de démonstration se connecte avec son adresse.
  * **Aucun e-mail n'est envoyé** pendant le seed, et aucune connexion réseau : les images d'illustration sont produites localement (Pillow). Pas d'option « sans
    images » : une pièce sans image ne peut pas être publiée (BR-CAT-06), donc aucune commande de démonstration ne pourrait la contenir.
  * **Refusée hors développement** : les comptes de démonstration ont un mot de passe connu. Sans `DEBUG`, il faut `--force`.
"""
import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from . import _seed_data as data
from ._photos import MODES, PhotoSource
from ._seed_utils import days_ago, in_days, minimal_pdf, placeholder_image, quiet_mail

DEFAULT_DEMO_PASSWORD = "Demo-Nayra-2026"
FAKE_RIP = "00799999000000000000"


class Command(BaseCommand):
    help = "Semer un jeu de démonstration complet (développement)."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Autoriser hors DEBUG (les comptes de démonstration ont un mot de passe connu).")
        parser.add_argument("--photos", choices=MODES, default=None, help="Vraies photos (défaut : variable NAYRA_PHOTOS, sinon none) : none, auto, pexels ou picsum.")
        parser.add_argument("--demo-password", default=os.environ.get("SEED_DEMO_PASSWORD", DEFAULT_DEMO_PASSWORD), help="Mot de passe des comptes de démonstration.")

    def handle(self, *args, **options):
        if not settings.DEBUG and not options["force"]:
            raise CommandError("seed_full crée des comptes dont le mot de passe est connu : refusé hors DEBUG (ajoutez --force si vous savez ce que vous faites).")
        self.password = options["demo_password"]
        self.counts = {}
        try:
            self.photos = PhotoSource(mode=options["photos"])
        except ValueError as error:
            raise CommandError(str(error))
        with quiet_mail(), transaction.atomic():
            call_command("seed_minimal", stdout=self.stdout, stderr=self.stderr)
            self.seed_company_demo()
            self.seed_shipping_and_programs()
            self.seed_stores()
            categories = self.seed_categories()
            products = self.seed_products(categories)
            self.seed_product_links(products)
            self.seed_page_rows()
            self.seed_faq_and_stories()
            users = self.seed_users()
            self.seed_orders(users, products)
            self.seed_returns(users)
            self.seed_bookings(users, products)
            self.seed_reviews(users, products)
            self.seed_messages(users)
        self.stdout.write(self.style.SUCCESS("Jeu de démonstration prêt."))
        if self.photos.mode != "none":
            self.stdout.write(f"Photos ({self.photos.mode}) : {self.photo_count} téléchargées, {self.photo_fallbacks} remplacées par l'illustration locale"
                              + (" (service abandonné après des échecs de suite)." if self.photos.disabled else "."))
            for seed, photographer, link in self.photos.credits:
                self.stdout.write(f"  crédit {seed} : {photographer} — {link}")
        self.stdout.write(f"Connexion par e-mail, mot de passe « {self.password} » : admin.demo@example.com (administrateur), commercial.demo@example.com, "
                          "boutique.alger@example.com (magasin d'Alger), amel.demo@example.com / sara.demo@example.com / lina.demo@example.com (clientes).")

    # -- aides ---------------------------------------------------------------------------------------------------------
    def note(self, label, created):
        if created:
            self.counts[label] = self.counts.get(label, 0) + created
            self.stdout.write(f"  {label} : +{created}")

    photos = None  # PhotoSource, créée à la demande (NAYRA_PHOTOS ; --photos la remplace)
    photo_count = 0
    photo_fallbacks = 0

    def image(self, seed, size=(720, 960), topic=None):
        """Photo réelle si NAYRA_PHOTOS le demande et que le service répond, sinon l'illustration locale (même nom de fichier)."""
        if self.photos is None:
            self.photos = PhotoSource()
        if self.photos.enabled:
            photo = self.photos.fetch(seed, size, topic)
            if photo is not None:
                self.photo_count += 1
                return photo
            self.photo_fallbacks += 1
        return placeholder_image(seed, size=size)

    # -- étapes --------------------------------------------------------------------------------------------------------
    def seed_company_demo(self):
        from core.models import CompanyInfo

        company = CompanyInfo.get_solo()
        changed = []
        for name, value in dict(
            street="12 rue Didouche Mourad", phone="021 00 10 00", registration_number="16/00-0000000 B 26", vat_number="000016000000000",
            sales_account_holder="COMPTE DE DÉMONSTRATION", sales_bank_name="Banque de démonstration", sales_rip=FAKE_RIP,
            sales_payment_email="paiements@example.com", sales_payment_note="Compte factice : ne virez rien, ceci est une démonstration.",
        ).items():
            if str(getattr(company, name)).strip().lower() in ("", "à renseigner"):
                setattr(company, name, value)
                changed.append(name)
        if changed:
            company.save(update_fields=changed)
            self.stdout.write("  entreprise : identité de démonstration (RIP FACTICE — BaridiMob est proposé)")

    def seed_shipping_and_programs(self):
        from bookings.models import AlterationTier
        from core.models import ShippingZone
        from programs.models import InstallmentPlan, ProtectionTier

        created = 0
        for wilaya, home, desk, dmin, dmax in data.SHIPPING_ZONES:
            created += ShippingZone.objects.get_or_create(wilaya=wilaya, defaults={"home_fee": home, "desk_fee": desk, "delivery_days_min": dmin, "delivery_days_max": dmax})[1]
        self.note("zones de livraison", created)
        created = 0
        for term, featured, zero_down, description in data.INSTALLMENT_PLANS:
            created += InstallmentPlan.objects.get_or_create(term_months=term, defaults={"apr": 0, "is_featured": featured, "zero_down_option": zero_down, "description": description})[1]
        self.note("plans d'échelonnement (0 %)", created)
        created = 0
        for name, price, excess, featured, features in data.PROTECTION_TIERS:
            created += ProtectionTier.objects.get_or_create(name=name, defaults={"price": price, "excess_amount": excess, "is_featured": featured, "features": features})[1]
        self.note("formules Protection", created)
        created = 0
        for name, price, description in data.ALTERATION_TIERS:
            created += AlterationTier.objects.get_or_create(name=name, defaults={"price": price, "description": description})[1]
        self.note("formules de retouche", created)

    def seed_stores(self):
        from stores.models import Store

        created = 0
        for name, city, wilaya, address, phone, email, lat, lng, hours in data.STORES:
            created += Store.objects.get_or_create(
                name=name, defaults={"city": city, "wilaya": wilaya, "address": address, "phone": phone, "email": email, "latitude": lat, "longitude": lng, "hours": hours},
            )[1]
        self.note("magasins", created)

    def seed_categories(self):
        from catalog.models import Category

        categories, created = {}, 0
        for name, ptype in data.CATEGORIES:
            category, was_created = Category.objects.get_or_create(name=name, product_type=ptype)
            categories[name] = category
            created += was_created
        self.note("catégories", created)
        return categories

    def seed_products(self, categories):
        from catalog.models import Option, OptionGroup, Product, ProductColor, ProductImage, ProductSize, ProductSpec

        products, created = {}, 0
        for spec in data.PRODUCTS:
            product, was_created = Product.objects.get_or_create(
                slug=spec["slug"],
                defaults=dict(
                    name=spec["name"], product_type=spec["type"], category=categories[spec["category"]], price=spec["price"], old_price=spec["old"],
                    description=spec["description"], features=spec["features"], stock_quantity=spec["stock"], low_stock_threshold=spec["low"],
                    is_pre_order=spec.get("pre_order", False), is_returnable=spec.get("returnable", True), badge=spec["badge"], is_active=False,  # activée après ses images (BR-CAT-06)
                ),
            )
            products[spec["slug"]] = product
            if was_created:
                created += 1
                for key in spec["colors"]:
                    ProductColor.objects.create(product=product, name=data.COLORS[key][0], hex_value=data.COLORS[key][1])
                for order, label in enumerate(spec["sizes"]):
                    ProductSize.objects.create(product=product, label=label, sort_order=order)
                for order, (key, value) in enumerate(spec["specs"]):
                    ProductSpec.objects.create(product=product, key=key, value=value, sort_order=order)
                for order, (group_name, options) in enumerate(spec["options"]):
                    group = OptionGroup.objects.create(product=product, name=group_name, sort_order=order)
                    for position, (label, delta, default) in enumerate(options):
                        Option.objects.create(option_group=group, label=label, price_delta=delta, is_default=default, sort_order=position)
            if not product.images.exists():
                for position in range(2):
                    ProductImage.objects.create(product=product, image=self.image(f"{spec['slug']}-{position}", topic=spec["category"]), alt_text=spec["name"], sort_order=position)
            if was_created and spec.get("active", True):
                Product.objects.filter(pk=product.pk).update(is_active=True)  # après ses images : BR-CAT-06
        self.note("produits", created)
        return products

    def seed_product_links(self, products):
        from catalog.models import RecommendedAccessory, RelatedProduct

        created = 0
        for slug, accessories in data.RECOMMENDED.items():
            for order, accessory in enumerate(accessories):
                created += RecommendedAccessory.objects.get_or_create(clothing=products[slug], accessory=products[accessory], defaults={"sort_order": order})[1]
        for slug, related in data.RELATED.items():
            for order, other in enumerate(related):
                created += RelatedProduct.objects.get_or_create(product=products[slug], related_product=products[other], defaults={"sort_order": order})[1]
        self.note("pièces liées et recommandées", created)

    def seed_page_rows(self):
        from content.models import (AboutPageContent, HomeHeroStat, HomeMarqueeItem, HomePageContent, HomeShowcasePanel, TeamMember, TimelineEvent, ValueProp)

        home, about = HomePageContent.get_solo(), AboutPageContent.get_solo()
        created = 0
        for order, (value, label) in enumerate(data.HERO_STATS):
            created += HomeHeroStat.objects.get_or_create(home=home, label=label, defaults={"value": value, "sort_order": order})[1]
        for order, text in enumerate(data.MARQUEE):
            created += HomeMarqueeItem.objects.get_or_create(home=home, text=text, defaults={"sort_order": order})[1]
        for order, (title, body) in enumerate(data.SHOWCASE):
            created += HomeShowcasePanel.objects.get_or_create(home=home, title=title, defaults={"body": body, "sort_order": order, "image": self.image(f"vitrine-{order}", topic="vitrine")})[1]
        for order, (icon, title, body) in enumerate(data.VALUES):
            created += ValueProp.objects.get_or_create(about=about, title=title, defaults={"icon": icon, "body": body, "sort_order": order})[1]
        for order, (year, title, body) in enumerate(data.TIMELINE):
            created += TimelineEvent.objects.get_or_create(about=about, title=title, defaults={"year": year, "body": body, "sort_order": order})[1]
        for order, (name, role) in enumerate(data.TEAM):
            created += TeamMember.objects.get_or_create(about=about, name=name, defaults={"role": role, "sort_order": order})[1]
        for field in ("hero_image", "craft_image", "cine_image", "final_cta_image"):
            if not getattr(home, field):
                getattr(home, field).save(f"accueil-{field}.jpg", self.image(f"accueil-{field}", size=(1280, 720), topic="accueil"), save=True)
                created += 1
        self.note("lignes de pages (accueil, à propos)", created)

    def seed_faq_and_stories(self):
        from content.models import FAQEntry, Story

        created = 0
        for order, (category, question, answer) in enumerate(data.FAQ):
            created += FAQEntry.objects.get_or_create(question=question, defaults={"category": category, "answer": answer, "sort_order": order})[1]
        self.note("questions d'aide", created)
        created = 0
        for title, excerpt, body, age, published in data.STORIES:
            story, was_created = Story.objects.get_or_create(
                title=title, defaults={"excerpt": excerpt, "body": body, "is_published": published, "published_at": days_ago(age) if published else None},
            )
            if was_created:
                story.cover_image.save(f"journal-{story.slug}.jpg", self.image(f"journal-{story.slug}", size=(1200, 800), topic="journal"), save=True)
            created += was_created
        self.note("articles du journal", created)

    def seed_users(self):
        from accounts.models import Address
        from stores.models import Store

        User = get_user_model()
        users, created = {}, 0

        def make(username, email, first, last, **flags):
            nonlocal created
            user = User.objects.filter(email__iexact=email).first()
            if user is None:
                user = User.objects.create_user(username=username, email=email, password=self.password, first_name=first, last_name=last, **flags)
                created += 1
            return user

        admin = make("admin_demo", "admin.demo@example.com", "Administrateur", "Démo", is_staff=True, is_superuser=True)
        commercial = make("commercial_demo", "commercial.demo@example.com", "Salima", "Démo", is_staff=True)
        commercial.groups.add(Group.objects.get(name=settings.COMMERCIAL_GROUP_NAME))
        staff = make("boutique_alger", "boutique.alger@example.com", "Karim", "Haddad")
        staff.profile.role, staff.profile.store = "store_staff", Store.objects.get(name="NAYRA Alger Centre")
        staff.profile.save()
        users.update(admin=admin, commercial=commercial, staff=staff)
        for username, email, first, last, phone, street, city, postal, wilaya in data.DEMO_CUSTOMERS:
            user = make(username, email, first, last)
            user.profile.phone = phone
            user.profile.save(update_fields=["phone"])
            Address.objects.get_or_create(user=user, street=street, defaults={"label": "Domicile", "city": city, "postal_code": postal, "wilaya": wilaya, "is_default": True})
            users[first.lower()] = user
        self.note("comptes de démonstration", created)
        return users

    def seed_orders(self, users, products):
        """Cinq commandes dans cinq états, par le vrai tunnel. Créées une seule fois : repérées par les adresses de démonstration."""
        from cart.models import Cart
        from cart.utils import add_item_to_cart, build_selected_options, default_color_and_size
        from orders.models import (DeliveryMethod, Order, OrderStatus, PaymentMethod, PaymentProof, PaymentProofStatus, PaymentState, ShipmentStage)
        from orders.utils import create_order_from_cart, sync_status_with_tracking

        if Order.objects.filter(contact_email__in=data.DEMO_EMAILS).exists():
            self.stdout.write("  commandes : déjà semées, laissées telles quelles")
            return
        from django.core.files.base import ContentFile

        def place(who, lines, *, method, wilaya, delivery=DeliveryMethod.STANDARD, age=0, guest_email=""):
            user = users.get(who) if who else None
            if user:
                cart, _ = Cart.objects.get_or_create(user=user)
            else:
                cart = Cart.objects.create(session_key=f"seed-{guest_email}")
            for slug, qty, *flags in lines:
                product = products[slug]
                color, size = default_color_and_size(product)
                # Troisième élément `True` : pièce personnalisée (option payante choisie) — non retournable (BR-RET-03).
                paid = [o.pk for g in product.option_groups.all() for o in g.options.all() if not o.is_default] if flags and flags[0] else None
                add_item_to_cart(cart, product, qty, color, size, build_selected_options(product, paid))
            first, last, email, phone, street, city, postal = (
                (user.first_name, user.last_name, user.email, user.profile.phone, *self._address(user)) if user
                else ("Invitée", "Démo", guest_email, "0555 44 44 44", "7 rue du Marché", "Béjaïa", "06000")
            )
            order = create_order_from_cart(
                cart, user=user, guest_email="" if user else guest_email, guest_name="" if user else "Invitée Démo", guest_phone="" if user else phone,
                contact_first_name=first, contact_last_name=last, contact_email=email, contact_phone=phone,
                delivery_street=street, delivery_city=city, delivery_postal_code=postal, delivery_wilaya=wilaya,
                delivery_method=delivery, payment_method=method,
            )
            if age:
                Order.objects.filter(pk=order.pk).update(placed_at=days_ago(age))
            return Order.objects.get(pk=order.pk)

        def advance(order, upto, carrier="Yalidine", number="DEMO-YAL-001", age=0):
            """P5 : les six lignes existent déjà (signal de création) — on les METTRE À JOUR, jamais on ne les recrée."""
            stages = [s for s, _ in ShipmentStage.choices]
            for index, stage in enumerate(stages[: stages.index(upto) + 1]):
                fields = {"is_complete": True, "occurred_at": days_ago(max(age - index, 0))}
                if stage == ShipmentStage.SHIPPED:
                    fields.update(carrier=carrier, tracking_number=number)
                order.shipment_events.filter(stage=stage).update(**fields)
            sync_status_with_tracking(order)

        # 1. Livrée, payée par carte (Amel, vêtement + accessoire) : crée aussi sa garde-robe.
        delivered = place("amel", [("robe-yasmine", 1), ("foulard-safia-soie", 1)], method=PaymentMethod.CIB, wilaya="16", age=21)
        Order.objects.filter(pk=delivered.pk).update(payment_state=PaymentState.CONFIRMED)
        advance(Order.objects.get(pk=delivered.pk), ShipmentStage.DELIVERED, age=20)
        # 2. Virement avec justificatif EN ATTENTE de vérification (Sara).
        review = place("sara", [("manteau-amira", 1)], method=PaymentMethod.BARIDIMOB, wilaya="19", age=2)
        PaymentProof.objects.create(
            order=review, file=ContentFile(minimal_pdf(f"Virement {review.reference}"), name=f"{review.reference}.pdf"), original_filename="virement.pdf",
            amount_declared=review.total, transaction_reference="DEMO-TX-001", sender_note="Virement effectué ce matin.",
        )
        # 3. Virement confirmé, expédiée (Lina, avec protection).
        from programs.models import ProtectionTier

        shipped = place("lina", [("tailleur-nour", 1), ("ceinture-dounia", 1)], method=PaymentMethod.BARIDIMOB, wilaya="31", age=6)
        proof = PaymentProof.objects.create(
            order=shipped, file=ContentFile(minimal_pdf(f"Virement {shipped.reference}"), name=f"{shipped.reference}.pdf"), original_filename="virement.pdf",
            amount_declared=shipped.total, transaction_reference="DEMO-TX-002",
        )
        proof.status = PaymentProofStatus.CONFIRMED
        proof.save()
        Order.objects.filter(pk=shipped.pk).update(protection_tier=ProtectionTier.objects.filter(name="comfort").first())
        advance(Order.objects.get(pk=shipped.pk), ShipmentStage.SHIPPED, carrier="Zr Express", number="DEMO-ZR-002", age=5)
        # 4. Invitée, commande manuelle en traitement.
        place(None, [("jupe-plissee-maissa", 2)], method=PaymentMethod.MANUAL, wilaya="06", age=1, guest_email="invitee.demo@example.com")
        # 5. Annulée (Amel) : le stock est restitué par le signal.
        cancelled = place("amel", [("veste-samia", 1)], method=PaymentMethod.MANUAL, wilaya="16", age=9)
        cancelled.status = OrderStatus.CANCELLED
        cancelled.save()
        # 6-9. Quatre commandes livrées depuis quelques jours, dans le délai de retour : matière des démonstrations de retours.
        for who, lines, wilaya, age, email in (
            ("sara", [("robe-ines-longue", 1), ("foulard-ikram", 2)], "19", 3, ""),
            ("lina", [("veste-samia", 1), ("ensemble-rym", 1)], "31", 5, ""),
            ("amel", [("robe-lina-soie", 1, True), ("pochette-lilia", 1)], "16", 2, ""),
            (None, [("ensemble-rym", 1), ("broche-zahra", 1)], "06", 4, "invitee.retour.demo@example.com"),
        ):
            order = place(who, lines, method=PaymentMethod.MANUAL, wilaya=wilaya, age=age + 2, guest_email=email)
            advance(Order.objects.get(pk=order.pk), ShipmentStage.DELIVERED, age=age + 1)
        self.note("commandes", 9)

    def seed_returns(self, users):
        """
        Un retour dans chacun des six états, sur les commandes livrées récemment par seed_orders, plus deux situations
        sans retour : une ligne personnalisée et un article non retournable (BR-RET-03), et la commande livrée il y a
        vingt jours, hors délai (BR-RET-01). Créés une fois (repérés par l'existence de ReturnRequest).

        Chaque état est atteint par les VRAIES fonctions de orders/returns.py : les effets (stock remis une fois, garde-robe
        marquée « Retournée », e-mails) sont donc ceux de la production, pas des états écrits à la main.
        """
        from orders.models import ItemCondition, Order, RefundMethod, ReturnReason, ReturnRequest
        from orders.returns import (
            approve_return, cancel_by_customer, create_return_request, mark_received, record_refund, reject_return,
        )

        if ReturnRequest.objects.exists():
            self.stdout.write("  retours : déjà semés, laissés tels quels")
            return

        def order_of(email):
            return Order.objects.filter(contact_email=email, status="delivered").order_by("-placed_at").first()

        def line(order, slug):
            return order.items.get(product__slug=slug)

        def conditions(ret, condition):
            return {item.pk: condition for item in ret.items.all()}

        admin, commercial = users["admin"], users["commercial"]
        sara, lina, amel = (order_of(f"{n}.demo@example.com") for n in ("sara", "lina", "amel"))
        guest = order_of("invitee.retour.demo@example.com")

        # Demandé — Sara, un foulard (deux unités commandées, une retournée), changement d'avis.
        create_return_request(sara, {line(sara, "foulard-ikram").pk: 1}, reason=ReturnReason.CHANGED_MIND, comment="Finalement la couleur ne me plaît pas.")
        # Approuvé — Lina, la veste, taille.
        approved = create_return_request(lina, {line(lina, "veste-samia").pk: 1}, reason=ReturnReason.SIZE, comment="Trop petite aux épaules.")
        approve_return(approved, admin, "Renvoyez la veste dans son emballage d'origine, avec l'étiquette, à NAYRA Alger Centre.")
        # Reçu — Lina, l'ensemble, défaut ; reçue abîmée (pas de remise en stock : défaut).
        received = create_return_request(lina, {line(lina, "ensemble-rym").pk: 1}, reason=ReturnReason.DEFECT, comment="Une couture est défaite sous la manche.")
        approve_return(received, admin, "Désolés pour ce défaut : renvoyez-la nous, les frais de retour sont à notre charge.")
        mark_received(received, commercial, conditions(received, ItemCondition.DAMAGED))
        # Remboursé — Sara, la robe, « ne correspond pas » (motif vendeur : livraison remboursée aussi) ; reçue en bon état :
        # remise en stock une fois, entrée de garde-robe marquée « Retournée ».
        refunded = create_return_request(sara, {line(sara, "robe-ines-longue").pk: 1}, reason=ReturnReason.NOT_AS_DESCRIBED, comment="Le tissu n'est pas celui de la photo.")
        approve_return(refunded, admin, "Renvoyez la robe, nous prenons le retour en charge.")
        mark_received(refunded, commercial, conditions(refunded, ItemCondition.GOOD))
        record_refund(refunded, admin, method=RefundMethod.CCP, reference="DEMO-CCP-0001")
        # Refusé — invitée, l'ensemble, changement d'avis, avec la note du personnel.
        rejected = create_return_request(guest, {line(guest, "ensemble-rym").pk: 1}, reason=ReturnReason.CHANGED_MIND)
        reject_return(rejected, admin, "L'ensemble a été porté : il ne peut pas être repris. Contactez-nous si vous pensez à une erreur.")
        # Annulé — Amel, la pochette, annulé par la cliente avant réception.
        cancelled = create_return_request(amel, {line(amel, "pochette-lilia").pk: 1}, reason=ReturnReason.CHANGED_MIND)
        cancel_by_customer(cancelled)
        self.note("retours", ReturnRequest.objects.count())

    @staticmethod
    def _address(user):
        address = user.addresses.filter(is_default=True).first() or user.addresses.first()
        return address.street, address.city, address.postal_code

    def seed_bookings(self, users, products):
        from accounts.models import WardrobeEntry
        from bookings.models import AlterationBooking, AlterationTier, FittingBooking
        from stores.models import Store

        if FittingBooking.objects.filter(email__in=data.DEMO_EMAILS).exists() or AlterationBooking.objects.filter(contact_email__in=data.DEMO_EMAILS).exists():
            self.stdout.write("  réservations : déjà semées, laissées telles quelles")
            return
        alger, setif = Store.objects.get(name="NAYRA Alger Centre"), Store.objects.get(name="NAYRA Sétif")
        fittings = [  # (cliente, magasin, pièce, jours, créneau, statut)
            ("sara", setif, "robe-lina-soie", 5, "morning", "requested"),
            ("lina", alger, "robe-ines-longue", 7, "afternoon", "confirmed"),
            ("amel", alger, "tailleur-nour", -10, "morning", "completed"),
        ]
        for who, store, slug, offset, slot, status in fittings:
            user = users[who]
            FittingBooking.objects.create(
                user=user, store=store, product=products[slug], date=in_days(offset), time_slot=slot, first_name=user.first_name, last_name=user.last_name,
                email=user.email, phone=user.profile.phone, usual_size="M", terms_acknowledged=True, status=status,
            )
        amel = users["amel"]
        entry = WardrobeEntry.objects.filter(user=amel, product=products["robe-yasmine"]).first()
        hem = AlterationTier.objects.get(name="hem")
        if entry is not None:
            AlterationBooking.objects.create(
                user=amel, wardrobe_entry=entry, product=entry.product, store=alger, alteration_tier=hem, date=in_days(4), time_slot="afternoon",
                contact_first_name=amel.first_name, contact_last_name=amel.last_name, contact_email=amel.email, contact_phone=amel.profile.phone,
            )
        AlterationBooking.objects.create(
            user=users["lina"], product=products["manteau-amira"], store=alger, alteration_tier=AlterationTier.objects.get(name="fit"), date=in_days(9), time_slot="morning",
            contact_first_name="Lina", contact_last_name="Meziane", contact_email=users["lina"].email, contact_phone=users["lina"].profile.phone, status="confirmed",
        )
        self.note("réservations", 5 if entry is not None else 4)

    def seed_reviews(self, users, products):
        from catalog.models import Review

        reviews = [  # (cliente, pièce, note, titre, texte)
            ("amel", "robe-yasmine", 5, "Exactement ce que j'attendais", "La coupe tombe parfaitement et le tissu est agréable. Livraison rapide."),
            ("amel", "foulard-safia-soie", 4, "Joli et léger", "Les couleurs sont fidèles à la photo."),
            ("sara", "robe-lina-soie", 5, "Superbe", "Un drapé magnifique, je la remettrai souvent."),
            ("lina", "manteau-amira", 4, "Belle matière", "Chaud sans être lourd. J'ai fait reprendre les manches en magasin."),
            ("lina", "jupe-plissee-maissa", 3, "Correcte", "Jolie, mais un peu courte pour moi."),
        ]
        created = 0
        for who, slug, rating, title, body in reviews:
            user = users[who]
            created += Review.objects.get_or_create(
                product=products[slug], user=user, defaults={"author_name": f"{user.first_name} {user.last_name[0]}.", "rating": rating, "title": title, "body": body},
            )[1]
        self.note("avis", created)

    def seed_messages(self, users):
        from support.models import ContactMessage

        created = 0
        for department, name, email, subject, text in (
            ("sales", "Nadia K.", "nadia.demo@example.com", "Taille 46", "Bonjour, proposez-vous la robe Yasmine en taille 46 ?"),
            ("support", "Amel Benali", users["amel"].email, "Retouche", "Bonjour, puis-je faire raccourcir ma robe en magasin ?"),
        ):
            created += ContactMessage.objects.get_or_create(email=email, subject=subject, defaults={"department": department, "name": name, "message": text})[1]
        self.note("messages de contact", created)
