"""
accounts.notifications — e-mails du mot de passe oublié (extension, tranche 23).

Deux messages à la cliente, jamais d'alerte au personnel :
  * le lien de réinitialisation (uniquement si le compte existe, est actif et a un mot de passe utilisable) ;
  * la confirmation « mot de passe modifié » après une réinitialisation réussie.

Comme les e-mails de paiement, ils ignorent `order_notifications_opt_in` : ce sont des messages de sécurité du compte, pas des
notifications de commande. Envoi au mieux, après validation de la transaction et hors du fil de la requête (core.emails).
La recherche du compte se fait DANS la tâche d'arrière-plan : la vue répond avant de savoir si l'e-mail existe.
"""
from django.conf import settings

from core.emails import send_after_commit, send_branded_email

from .utils import build_password_reset_url, can_receive_password_reset, find_user_by_email


def send_password_reset_email(email):
    user = find_user_by_email(email)
    if not can_receive_password_reset(user):
        return False  # même réponse côté site ; aucun e-mail pour un compte inconnu, inactif ou sans mot de passe
    return send_branded_email(
        to=user.email,
        subject="Réinitialisation de votre mot de passe",
        template_name="password_reset_customer",
        context={
            "first_name": user.first_name,
            "reset_url": build_password_reset_url(user),
            "valid_minutes": settings.PASSWORD_RESET_TIMEOUT // 60,
        },
    )


def send_password_changed_email(user):
    return send_branded_email(
        to=user.email,
        subject="Votre mot de passe a été modifié",
        template_name="password_changed_customer",
        context={"first_name": user.first_name},
    )


def notify_password_reset_requested(email):
    send_after_commit(send_password_reset_email, email)


def notify_password_changed(user):
    send_after_commit(send_password_changed_email, user)
