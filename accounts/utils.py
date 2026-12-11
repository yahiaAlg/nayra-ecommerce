"""
accounts.utils

Code pièce (BR-ORD-05), force du mot de passe (BR-ACC-03) et résolution du
compte par e-mail (piège P6 : la connexion par e-mail ne doit pas supposer
que le nom d'utilisateur est l'e-mail).
"""

import hashlib
import re
import secrets
import string

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.utils.text import slugify

# Sans I, O, Q (confusion avec 1 / 0), comme un code d'identification réel.
_PIECE_CODE_ALPHABET = "".join(c for c in string.ascii_uppercase + string.digits if c not in "IOQ")
PIECE_CODE_PREFIX = "NAY"
PIECE_CODE_LENGTH = 17


def generate_unique_piece_code():
    """
    Code pièce affiché sur la carte « Ma garde-robe » : 17 caractères, préfixe
    `NAY`, sans I, O ni Q. Unique en base (WardrobeEntry.piece_code). Utilisé
    par orders.signals quand l'achat d'un vêtement crée une entrée (BR-ORD-05).
    """
    from .models import WardrobeEntry

    body_length = PIECE_CODE_LENGTH - len(PIECE_CODE_PREFIX)
    while True:
        candidate = PIECE_CODE_PREFIX + "".join(secrets.choice(_PIECE_CODE_ALPHABET) for _ in range(body_length))
        if not WardrobeEntry.objects.filter(piece_code=candidate).exists():
            return candidate


# -- BR-ACC-03 : force du mot de passe ----------------------------------------
# Critères : longueur, majuscule, chiffre, caractère spécial. La spéc. (6.18)
# fixe 8 caractères minimum.
MIN_PASSWORD_LENGTH = 8
_SPECIAL_CHAR_RE = re.compile(r"""[!@#$%^&*(),.?":{}|<>_\-+=\[\]/\\~`]""")


def password_criteria(password):
    """
    Les quatre critères avec leur état, dans l'ordre d'affichage — pour la
    liste « en direct » de l'inscription (le même ordre côté serveur et côté
    navigateur). Retourne [(message, satisfait), ...].
    """
    password = password or ""
    return [
        (f"Au moins {MIN_PASSWORD_LENGTH} caractères.", len(password) >= MIN_PASSWORD_LENGTH),
        ("Au moins une lettre majuscule.", any(c.isupper() for c in password)),
        ("Au moins un chiffre.", any(c.isdigit() for c in password)),
        ("Au moins un caractère spécial.", bool(_SPECIAL_CHAR_RE.search(password))),
    ]


def validate_password_strength(password):
    """
    BR-ACC-03. Lève une ValidationError listant **tous** les critères non
    satisfaits à la fois (spéc. 6.18), pas seulement le premier. Fonction simple
    plutôt qu'un validateur AUTH_PASSWORD_VALIDATORS, pour que le formulaire
    d'inscription l'appelle directement.
    """
    errors = [message for message, ok in password_criteria(password) if not ok]
    if errors:
        raise ValidationError(errors)


# -- Identité : nom complet, nom d'utilisateur, connexion par e-mail ---------

def split_full_name(full_name):
    """« Amina Bensalem Haddad » -> (« Amina », « Bensalem Haddad »). Un seul mot : prénom seul."""
    parts = (full_name or "").split()
    if not parts:
        return "", ""
    return parts[0], " ".join(parts[1:])


def generate_unique_username(email):
    """
    Nom d'utilisateur dérivé de la partie locale de l'e-mail, rendu unique par
    un suffixe numérique. L'e-mail reste l'identifiant de connexion (voir
    authenticate_by_email) : le nom d'utilisateur n'est jamais saisi.
    """
    User = get_user_model()
    max_length = User._meta.get_field("username").max_length
    base = slugify((email or "").split("@")[0]).replace("-", "_")[: max_length - 6] or "cliente"
    candidate, counter = base, 1
    while User.objects.filter(username__iexact=candidate).exists():
        counter += 1
        candidate = f"{base}{counter}"
    return candidate


def find_user_by_email(email):
    """Le compte actif portant cet e-mail (insensible à la casse), ou None."""
    email = (email or "").strip()
    if not email:
        return None
    return (
        get_user_model().objects.filter(email__iexact=email, is_active=True).order_by("id").first()
    )


def authenticate_by_email(request, email, password):
    """
    Piège P6 : résout d'abord l'e-mail vers le vrai nom d'utilisateur, puis
    authentifie. Renvoie l'utilisateur ou None — le même None pour un e-mail
    inconnu et pour un mauvais mot de passe, afin qu'un seul message générique
    soit possible (spéc. 6.18).
    """
    user = find_user_by_email(email)
    if user is None:
        return None
    return authenticate(request, username=user.get_username(), password=password)


# -- Mot de passe oublié (extension, tranche 23) ------------------------------
# Jeton : django.contrib.auth.tokens.default_token_generator. Il signe l'identifiant, le mot de passe actuel et la dernière
# connexion : il expire seul (PASSWORD_RESET_TIMEOUT), ne sert qu'une fois (le mot de passe change, la signature aussi) et
# devient caduc si la cliente se connecte entre-temps.

def can_receive_password_reset(user):
    """Compte actif avec un mot de passe utilisable (un compte sans mot de passe n'a rien à réinitialiser)."""
    return bool(user and user.is_active and user.has_usable_password())


def build_password_reset_url(user):
    """Lien absolu bâti sur SITE_URL (jamais sur l'en-tête Host de la requête : il est falsifiable)."""
    path = reverse(
        "accounts:password_reset_confirm",
        kwargs={"uidb64": urlsafe_base64_encode(force_bytes(user.pk)), "token": default_token_generator.make_token(user)},
    )
    return f"{settings.SITE_URL}{path}"


def get_user_for_password_reset(uidb64, token):
    """Le compte désigné par un lien valide (non expiré, non utilisé, bien formé), sinon None — un seul « non » pour tout."""
    try:
        user = get_user_model().objects.get(pk=force_str(urlsafe_base64_decode(uidb64)))
    except (TypeError, ValueError, OverflowError, get_user_model().DoesNotExist):
        return None
    if not can_receive_password_reset(user) or not default_token_generator.check_token(user, token or ""):
        return None
    return user


def _throttle_hit(key, limit, window):
    """Compte un appel sous `key` ; True si la limite de la fenêtre est dépassée."""
    cache.add(key, 0, window)
    try:
        return cache.incr(key) > limit
    except ValueError:  # clé expirée entre add et incr
        cache.set(key, 1, window)
        return 1 > limit


def password_reset_throttled(email, ip):
    """
    Compte la demande — que l'e-mail existe ou non, pour qu'on ne puisse rien en déduire — contre la limite par adresse
    et contre la limite par IP. True : demande refusée. Les deux compteurs avancent toujours (pas de court-circuit).
    """
    digest = hashlib.sha256((email or "").strip().lower().encode()).hexdigest()
    by_email = _throttle_hit(f"pwreset:email:{digest}", settings.PASSWORD_RESET_LIMIT, settings.PASSWORD_RESET_WINDOW)
    by_ip = _throttle_hit(f"pwreset:ip:{ip}", settings.PASSWORD_RESET_LIMIT, settings.PASSWORD_RESET_WINDOW)
    return by_email or by_ip
