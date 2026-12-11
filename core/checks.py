"""
core.checks

Contrôles de déploiement propres à NAYRA, lancés par `manage.py check --deploy` (donc par build.sh), en plus de ceux de
Django. Ils ne bloquent rien en développement. Seules les erreurs (E) font échouer `check --deploy --fail-level ERROR` ;
le reste est un avertissement lisible.
"""
import os

from django.conf import settings
from django.core.checks import Error, Warning, register
from django.db import DatabaseError

TEST_MARK = "/test/"


def _card_payments_enabled():
    """Case « paiement par carte » d'administration ; None si la base n'est pas lisible (avant `migrate`)."""
    from core.models import CheckoutSettings

    try:
        return CheckoutSettings.get_safe().card_payments_enabled
    except DatabaseError:
        return None


@register(deploy=True)
def nayra_deploy_checks(app_configs, **kwargs):
    if settings.DEBUG:
        return []
    found = []

    if not settings.EMAIL_HOST_PASSWORD:
        found.append(Warning(
            "EMAIL_HOST_PASSWORD est vide : les e-mails partent vers la console du serveur.",
            hint="Aucune cliente ne recevra de confirmation de commande ni de réservation. Renseigner EMAIL_HOST_PASSWORD.",
            id="nayra.W001",
        ))
    if set(settings.ALLOWED_HOSTS) <= {"localhost", "127.0.0.1"}:
        found.append(Warning(
            "DJANGO_ALLOWED_HOSTS ne contient que localhost.", hint="Y mettre le nom de domaine du site.", id="nayra.W002",
        ))
    if settings.DATABASES["default"]["ENGINE"].endswith("sqlite3") and not os.environ.get("DJANGO_DB_PATH"):
        found.append(Warning(
            "Base SQLite dans le dossier du projet.",
            hint="Un redéploiement peut l'effacer : définir DJANGO_DB_PATH vers un disque persistant, ou utiliser MySQL.",
            id="nayra.W003",
        ))

    # Paiement par carte (Chargily) : la case d'administration, les clés et l'URL doivent dire la même chose.
    secret, url = settings.CHARGILY_SECRET, settings.CHARGILY_API_URL
    url_is_test = TEST_MARK in url
    secret_is_test = secret.startswith("test_")
    secret_is_live = secret.startswith("live_")
    if secret and ((secret_is_test and not url_is_test) or (secret_is_live and url_is_test)):
        found.append(Error(
            "CHARGILY_SECRET et CHARGILY_API_URL ne sont pas du même environnement (test / réel).",
            hint="Clé test_sk_… avec https://pay.chargily.net/test/api/v2/ ; clé live_sk_… avec https://pay.chargily.net/api/v2/.",
            id="nayra.E001",
        ))
    if _card_payments_enabled():
        if not secret:
            found.append(Error(
                "Le paiement par carte est activé en administration mais CHARGILY_SECRET est vide.",
                hint="Chaque paiement par carte échouerait. Renseigner CHARGILY_KEY / CHARGILY_SECRET, ou décocher la case.",
                id="nayra.E002",
            ))
        elif url_is_test:
            found.append(Warning(
                "Le paiement par carte est activé mais CHARGILY_API_URL est l'URL de TEST.",
                hint="Aucun vrai paiement n'est encaissé. Pour la production : https://pay.chargily.net/api/v2/ et la clé live_sk_….",
                id="nayra.W004",
            ))
    return found
