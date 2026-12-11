"""Variantes d'image responsives (design system 10.5 : WebP, `srcset`, chargement léger sur mobile).

Une image téléversée (JPG / PNG, souvent 1200×1600 ou plus) n'est jamais envoyée telle quelle à un téléphone :
le gabarit déclare des variantes WebP en 320 / 640 / 960 / 1280 px de large (jamais agrandies) et le navigateur choisit.
Les variantes vivent sous `MEDIA_ROOT/_variants/<largeur>/<chemin d'origine>.webp`, créées à la première demande
(ou d'avance : `manage.py build_image_variants`). L'original reste l'attribut `src` : sans variante ou sans Pillow / WebP,
la page s'affiche exactement comme avant. Aucune erreur d'image ne casse jamais un rendu.
"""
import logging
import os
import tempfile
from functools import lru_cache

from django.conf import settings

logger = logging.getLogger(__name__)

WIDTHS = (320, 640, 960, 1280)
VARIANT_DIR = "_variants"
WEBP_QUALITY = 80


def _webp_available():
    try:
        from PIL import features

        return bool(features.check("webp"))
    except Exception:  # Pillow absent
        return False


def variant_name(name, width):
    """Chemin relatif d'une variante ; l'extension d'origine est gardée pour que `a.jpg` et `a.png` ne se confondent pas."""
    return f"{VARIANT_DIR}/{width}/{name}.webp"


def _build_variants(storage, name):
    """Crée les variantes manquantes d'un original ; renvoie les largeurs réellement disponibles (jamais plus larges que l'original)."""
    from PIL import Image, ImageOps

    available = []
    original = None
    for width in WIDTHS:
        target = storage.path(variant_name(name, width))
        if os.path.exists(target):
            available.append(width)
            continue
        if original is None:
            with Image.open(storage.path(name)) as src:
                src.load()
                original = ImageOps.exif_transpose(src)
                original.load()
        if original.width < width:
            continue  # pas d'agrandissement
        height = round(original.height * width / original.width)
        resized = original.convert("RGBA" if "A" in original.getbands() else "RGB").resize((width, height), Image.LANCZOS)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        fd, tmp = tempfile.mkstemp(suffix=".webp", dir=os.path.dirname(target))
        os.close(fd)
        try:
            resized.save(tmp, "WEBP", quality=WEBP_QUALITY, method=4)
            os.replace(tmp, target)  # écriture atomique : jamais de fichier à moitié écrit servi
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        available.append(width)
    return available


@lru_cache(maxsize=4096)
def _srcset_for(media_root, name):
    from django.core.files.storage import default_storage

    available = _build_variants(default_storage, name)
    return tuple((default_storage.url(variant_name(name, w)), w) for w in available)


def srcset(field_file):
    """Valeur d'attribut `srcset` (« url 320w, url 640w ») pour un champ image, ou chaîne vide si aucune variante n'est possible."""
    name = getattr(field_file, "name", "") or ""
    if not name or not _webp_available():
        return ""
    try:
        candidates = _srcset_for(str(settings.MEDIA_ROOT), name)
    except Exception as exc:  # fichier absent, format inconnu, disque en lecture seule : on garde l'original
        logger.warning("Variantes d'image impossibles pour %s : %s", name, exc)
        return ""
    # Une seule variante ne sert à rien : le navigateur n'aurait aucun choix.
    return ", ".join(f"{url} {w}w" for url, w in candidates) if len(candidates) > 1 else ""


def clear_cache():
    _srcset_for.cache_clear()
