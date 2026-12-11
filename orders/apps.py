from django.apps import AppConfig
from django.db.models.signals import post_migrate


def ensure_commercial_group(sender, **kwargs):
    """
    Crée le groupe à accès limité « Commercial » avec le strict nécessaire aux
    liens des e-mails d'alerte : voir / modifier les commandes (statut), voir
    les lignes, gérer le suivi d'expédition, voir les retours et les marquer « reçus », confirmer / terminer / annuler les
    réservations, et lecture seule des paniers, favoris et avis. Ni suppression,
    ni ajout de commande, ni justificatifs de paiement, ni autre modèle.
    Idempotent ; sans risque à chaque `migrate`.
    """
    from django.apps import apps as django_apps
    from django.conf import settings
    from django.contrib.auth.management import create_permissions
    from django.contrib.auth.models import Group, Permission
    from django.db.models import Q

    wanted = {
        "orders": [
            "view_order", "change_order", "view_orderitem",
            "view_shipmentevent", "add_shipmentevent", "change_shipmentevent",
            # Retours : consulter, et — par la seule page « reçu » — recevoir ; ni approuver, ni refuser, ni rembourser, ni supprimer.
            "view_returnrequest", "change_returnrequest", "view_returnitem",
        ],
        "bookings": [
            "view_fittingbooking", "change_fittingbooking",
            "view_alterationbooking", "change_alterationbooking",
        ],
        "cart": ["view_cart", "view_cartitem"],
        "catalog": ["view_review", "view_favorites", "view_favoriteitem"],
    }
    # Les permissions des autres apps peuvent ne pas exister quand le post_migrate de celle-ci s'exécute.
    for label in wanted:
        try:
            create_permissions(django_apps.get_app_config(label), verbosity=0)
        except LookupError:
            pass

    group, _ = Group.objects.get_or_create(name=settings.COMMERCIAL_GROUP_NAME)
    query = Q()
    for label, codenames in wanted.items():
        query |= Q(content_type__app_label=label, codename__in=codenames)
    group.permissions.add(*Permission.objects.filter(query))  # additif : ne retire jamais ce qu'un admin a accordé à la main


class OrdersConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "orders"
    verbose_name = "Commandes"

    def ready(self):
        from . import signals  # noqa: F401  (stock, garde-robe, suivi, règlement, e-mails)

        post_migrate.connect(ensure_commercial_group, sender=self)
