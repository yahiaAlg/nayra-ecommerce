"""
catalog.signals

- Fusion à la connexion des favoris et de la liste « Comparer » d'une invitée
  dans ceux de son compte (même mécanique que cart.signals pour le panier,
  BR-CART-03). Deux récepteurs distincts : les favoris ne sont pas plafonnés,
  la comparaison respecte les 4 vêtements de la spécification 6.6 pendant la
  fusion.
- Piège P2 : `login()` fait tourner la clé de session *avant* `user_logged_in` ;
  les deux récepteurs lisent donc `request._pre_login_session_key` (posée par
  la vue de connexion) avant de se rabattre sur `request.session.session_key`.
- Note de la fiche produit : chaque avis enregistré, modifié, masqué ou
  supprimé -- depuis la boutique, l'admin ou un shell -- rafraîchit
  Product.rating_cached / review_count_cached (BR-REV-03), qui alimentent les
  cartes, le tri « Mieux notés » et la comparaison.
- Achat vérifié : `Review.is_verified_purchase` est recalculé côté serveur à
  chaque enregistrement (BR-REV-02), jamais repris de ce que soumet l'auteure.
"""

from django.contrib.auth.signals import user_logged_in
from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from .models import COMPARE_LIMIT, Compare, Favorites, Product, Review


def _guest_session_key(request):
    if request is None:
        return None
    return getattr(request, "_pre_login_session_key", None) or request.session.session_key


@receiver(user_logged_in)
def merge_guest_favorites_into_account(sender, request, user, **kwargs):
    """Fusionne les favoris de la session invitée dans ceux du compte (sans plafond), puis supprime la liste invitée."""
    session_key = _guest_session_key(request)
    if not session_key:
        return

    guest = Favorites.objects.filter(session_key=session_key, user__isnull=True).prefetch_related("items").first()
    if guest is None or not guest.items.exists():
        return

    with transaction.atomic():
        account, _ = Favorites.objects.get_or_create(user=user)
        existing = set(account.items.values_list("product_id", flat=True))
        for item in guest.items.all():
            if item.product_id not in existing:
                item.pk = None
                item.favorites = account
                item.save()
        guest.delete()


@receiver(user_logged_in)
def merge_guest_compare_into_account(sender, request, user, **kwargs):
    """Même fusion pour « Comparer », plafonnée à COMPARE_LIMIT vêtements une fois dans le compte."""
    session_key = _guest_session_key(request)
    if not session_key:
        return

    guest = Compare.objects.filter(session_key=session_key, user__isnull=True).prefetch_related("items").first()
    if guest is None or not guest.items.exists():
        return

    with transaction.atomic():
        account, _ = Compare.objects.get_or_create(user=user)
        existing = set(account.items.values_list("product_id", flat=True))
        slots_left = COMPARE_LIMIT - len(existing)
        for item in guest.items.all():
            if slots_left <= 0:
                break
            if item.product_id not in existing:
                item.pk = None
                item.compare = account
                item.save()
                slots_left -= 1
        guest.delete()


@receiver(pre_save, sender=Review)
def compute_verified_purchase(sender, instance, **kwargs):
    """
    BR-REV-02 : « Achat vérifié » vient des commandes non annulées de l'auteure
    contenant ce produit. Un avis sans compte (créé dans l'admin) garde la
    valeur saisie par l'équipe.
    """
    if not instance.user_id:
        return
    instance.is_verified_purchase = (
        instance.product.order_items.filter(order__user_id=instance.user_id)
        .exclude(order__status="cancelled")
        .exists()
    )


@receiver(post_save, sender=Review)
@receiver(post_delete, sender=Review)
def refresh_product_rating(sender, instance, **kwargs):
    """Maintient Product.rating_cached / review_count_cached en phase avec les avis approuvés (BR-REV-03)."""
    product = Product.objects.filter(pk=instance.product_id).first()
    if product is not None:  # None quand le produit entier est supprimé (cascade)
        product.refresh_rating_cache()
