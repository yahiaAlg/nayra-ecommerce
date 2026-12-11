"""
accounts.signals

Chaque `User` Django doit avoir son `UserProfile` (relation OneToOne). Le
créer à l'instant où l'utilisateur est créé permet à toutes les autres apps de
supposer que `request.user.profile` existe, sans get_or_create défensif.

BR-ORD-05 (« l'achat d'un vêtement crée une entrée de garde-robe ») n'est
*pas* traitée ici bien que WardrobeEntry vive dans cette app : c'est une
conséquence de la commande, elle vit donc dans orders.signals avec la
décrémentation du stock (BR-ORD-03), pour garder tous les effets d'une
commande au même endroit.
"""

from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import UserProfile


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def create_user_profile(sender, instance, created, **kwargs):
    """Donne à chaque nouvel utilisateur un UserProfile par défaut (rôle cliente)."""
    if created:
        UserProfile.objects.get_or_create(user=instance)
