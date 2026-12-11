"""
Aides communes aux commandes `seed_minimal` / `seed_full`.

Module privé (préfixe `_`) : Django ne le prend pas pour une commande. Principe de toute graine ici : **idempotente** (la relancer ne
crée rien de plus, P5) et **respectueuse** (une ligne qui existe déjà — surtout si l'administration l'a réécrite — n'est jamais écrasée).
"""
import io
import random
from contextlib import contextmanager
from datetime import date, timedelta

from django.conf import settings
from django.core.files.base import ContentFile

# Palette du design system : prune, grenade, rose, poudre, porcelaine, + deux tons chauds.
PALETTE = [
    (34, 18, 27), (163, 22, 74), (242, 167, 191), (241, 231, 228), (250, 246, 243), (120, 56, 78), (196, 150, 128), (88, 62, 74),
]


def placeholder_image(seed, size=(900, 1200), label=None):
    """
    Image d'illustration DÉTERMINISTE, produite localement avec Pillow : aucune connexion, aucun service tiers, le même résultat à
    chaque lancement (le nom de fichier ne change donc pas non plus). Dégradé vertical aux couleurs de la marque + quelques formes.
    """
    from PIL import Image, ImageDraw

    rng = random.Random(str(seed))
    top, bottom = rng.sample(PALETTE, 2)
    width, height = size
    image = Image.new("RGB", size)
    draw = ImageDraw.Draw(image)
    for y in range(height):
        t = y / max(height - 1, 1)
        draw.line([(0, y), (width, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    for _ in range(3):  # trois disques doux : de la matière sans prétendre être une photo
        r = rng.randint(width // 8, width // 3)
        cx, cy = rng.randint(0, width), rng.randint(0, height)
        tone = rng.choice(PALETTE)
        overlay = Image.new("RGBA", size, (0, 0, 0, 0))
        ImageDraw.Draw(overlay).ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*tone, 70))
        image = Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=82)
    return ContentFile(buffer.getvalue(), name=f"{label or seed}.jpg")


def minimal_pdf(text="Justificatif de démonstration"):
    """Un PDF valide d'une page (démonstration : un justificatif de virement de test)."""
    safe = text.replace("(", "[").replace(")", "]")
    stream = f"BT /F1 14 Tf 72 720 Td ({safe}) Tj ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = "%PDF-1.4\n", []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return out.encode("latin-1")


@contextmanager
def quiet_mail():
    """Un seed n'envoie JAMAIS d'e-mail (clientes de démonstration, alertes, justificatifs) : serveur de messagerie neutralisé le temps du seed."""
    previous = settings.EMAIL_BACKEND, getattr(settings, "NOTIFY_ASYNC", False)
    settings.EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"
    settings.NOTIFY_ASYNC = False  # un envoi en tâche de fond survivrait au seed et partirait par le vrai serveur
    try:
        yield
    finally:
        settings.EMAIL_BACKEND, settings.NOTIFY_ASYNC = previous


def fill_blank(instance, **values):
    """Renseigne seulement les champs encore VIDES : ce que l'administration a saisi n'est jamais écrasé. Retourne les champs posés."""
    changed = []
    for name, value in values.items():
        current = getattr(instance, name)
        if current in ("", None):
            setattr(instance, name, value)
            changed.append(name)
    if changed:
        instance.save(update_fields=changed)
    return changed


def days_ago(n):
    from django.utils import timezone

    return timezone.now() - timedelta(days=n)


def in_days(n):
    from django.utils import timezone

    return timezone.localdate() + timedelta(days=n)


def ensure_reference_data(stdout=None):
    """
    Wilayas (58 codes des transporteurs), langues, créneaux de réservation, réglages de commande. Données de RÉFÉRENCE : les migrations
    ne les sèment pas, et une base vidée puis re-migrée doit pouvoir être réparée par une relance. Les lignes existantes ne gardent que
    leur nom mis à jour : un `is_active` décidé par l'administration n'est jamais défait.
    """
    from bookings.models import TimeSlot
    from core.constants import FALLBACK_LANGUAGES, FALLBACK_TIME_SLOTS, FALLBACK_WILAYAS, clear_choice_cache
    from core.models import CheckoutSettings, Language, Wilaya

    for code, name in FALLBACK_WILAYAS:
        Wilaya.objects.update_or_create(code=code, defaults={"name": name})
    for index, (code, name) in enumerate(FALLBACK_LANGUAGES):
        Language.objects.update_or_create(code=code, defaults={"name": name, "sort_order": index})
    for index, (code, label) in enumerate(FALLBACK_TIME_SLOTS):
        TimeSlot.objects.update_or_create(code=code, defaults={"label": label, "sort_order": index})
    CheckoutSettings.get_solo()
    clear_choice_cache()
    if stdout is not None:
        stdout.write("  référence : wilayas, langues, créneaux, réglages de commande")


def ensure_legal_documents(stdout=None):
    """
    Recrée les conditions générales et la politique de confidentialité si leurs lignes manquent (spéc. 9.4 : jamais par une migration seule —
    elle ne tourne qu'une fois, et une base vidée la laisserait en 404). Une ligne réécrite par l'administration n'est pas touchée ;
    une ligne encore identique à une version antérieure des seeds (brouillon jamais relu) est mise à jour vers le texte courant,
    pour que la politique de retour affichée suive le comportement du site. Retourne les identifiants créés ou mis à jour.
    """
    from content.legal_seed import LEGACY_BODIES, LEGAL_DOCUMENTS
    from content.models import LegalDocument

    created, upgraded = [], []
    for slug, (title, last_updated, body) in LEGAL_DOCUMENTS.items():
        document, was_created = LegalDocument.objects.get_or_create(slug=slug, defaults={"title": title, "last_updated": last_updated, "body": body})
        if was_created:
            created.append(slug)
        elif document.body in LEGACY_BODIES.get(slug, ()):
            document.body, document.last_updated = body, last_updated
            document.save(update_fields=["body", "last_updated"])
            upgraded.append(slug)
    if stdout is not None and created:
        stdout.write(f"  documents légaux (brouillons à faire valider) : {', '.join(created)}")
    if stdout is not None and upgraded:
        stdout.write(f"  documents légaux mis à jour (brouillon non modifié) : {', '.join(upgraded)}")
    return created + upgraded
