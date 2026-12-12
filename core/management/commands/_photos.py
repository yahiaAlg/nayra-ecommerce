"""
Vraies photos pour le jeu de DÉMONSTRATION (seed_full), téléchargées une fois au semis puis enregistrées dans MEDIA_ROOT :
le site ne les appelle jamais depuis le navigateur (aucune dépendance au service après le semis).

NAYRA_PHOTOS :
  none    (défaut) aucune connexion : illustrations locales Pillow (_seed_utils.placeholder_image), comme avant ;
  pexels  photos de mode pertinentes (recherche par catégorie) via l'API gratuite de Pexels : PEXELS_API_KEY obligatoire
          (clé gratuite sur pexels.com/api) ; sans clé, repli sur picsum ;
  picsum  photos aléatoires mais stables par graine (picsum.photos, SANS clé) : fonctionne tout de suite, mais ce ne sont pas des photos de mode ;
  auto    pexels si PEXELS_API_KEY est définie, sinon picsum.

Toute panne (réseau, clé refusée, quota, fichier illisible) retombe sur l'illustration locale pour CETTE image ; après MAX_FAILURES échecs
de suite le service est abandonné pour la fin du semis (pas d'attente de 15 s par image). Les licences et crédits : voir DEPLOY_RENDER.md.
"""
import hashlib
import io
import os
from urllib.parse import quote

import requests
from django.core.files.base import ContentFile
from PIL import Image, ImageOps

MODES = ("none", "auto", "pexels", "picsum")
PEXELS_SEARCH = "https://api.pexels.com/v1/search"
PICSUM = "https://picsum.photos/seed/{seed}/{w}/{h}"
TIMEOUT = 15
MAX_BYTES = 12 * 1024 * 1024
MAX_FAILURES = 3
PER_PAGE = 30

# Requêtes de recherche (anglais : Pexels indexe en anglais) par catégorie de produit ou par emplacement du site.
TOPICS = {
    "Robes": "woman dress fashion",
    "Manteaux et vestes": "woman coat jacket fashion",
    "Jupes et pantalons": "woman skirt trousers fashion",
    "Tailleurs": "woman suit blazer fashion",
    "Tenues de soirée": "woman evening gown",
    "Foulards": "silk scarf fashion",
    "Sacs": "women handbag fashion",
    "Ceintures": "leather belt fashion",
    "Bijoux": "jewelry necklace",
    "vitrine": "fashion boutique woman",
    "accueil": "elegant woman fashion",
    "journal": "fashion atelier fabric",
}
DEFAULT_TOPIC = "women fashion"


class PhotoSource:
    def __init__(self, mode=None, api_key=None):
        mode = (mode if mode is not None else os.environ.get("NAYRA_PHOTOS", "none")).strip().lower() or "none"
        if mode not in MODES:
            raise ValueError(f"NAYRA_PHOTOS doit valoir {', '.join(MODES)} (reçu : {mode}).")
        self.api_key = (api_key if api_key is not None else os.environ.get("PEXELS_API_KEY", "")).strip()
        if mode == "auto":
            mode = "pexels" if self.api_key else "picsum"
        elif mode == "pexels" and not self.api_key:
            mode = "picsum"  # clé absente : on ne bloque pas le semis, on retombe sur le service sans clé
        self.mode = mode
        self.failures = 0
        self.disabled = False
        self.credits = []  # (graine, photographe, page de la photo) : Pexels demande de créditer les auteurs
        self._results = {}  # (requête, orientation) -> photos
        self._used = {}  # (requête, orientation) -> identifiants déjà donnés

    @property
    def enabled(self):
        return self.mode != "none" and not self.disabled

    # -- API publique ---------------------------------------------------------------------------------------------------
    def fetch(self, seed, size, topic=None):
        """Un ContentFile JPEG exactement à `size`, ou None (l'appelant utilise alors l'illustration locale)."""
        if not self.enabled:
            return None
        try:
            if self.mode == "pexels":
                url, credit = self._pexels_url(seed, size, topic)
            else:
                url, credit = PICSUM.format(seed=quote(str(seed), safe=""), w=size[0], h=size[1]), None
            photo = self._download(url, size, seed)
        except (requests.RequestException, ValueError, KeyError, OSError, IndexError):
            self.failures += 1
            if self.failures >= MAX_FAILURES:
                self.disabled = True
            return None
        self.failures = 0
        if credit:
            self.credits.append((seed, *credit))
        return photo

    # -- Pexels -----------------------------------------------------------------------------------------------------------
    def _pexels_url(self, seed, size, topic):
        portrait = size[1] >= size[0]
        key = (TOPICS.get(topic, topic or DEFAULT_TOPIC), "portrait" if portrait else "landscape")
        if key not in self._results:
            response = requests.get(PEXELS_SEARCH, headers={"Authorization": self.api_key}, timeout=TIMEOUT,
                                    params={"query": key[0], "orientation": key[1], "per_page": PER_PAGE})
            response.raise_for_status()
            self._results[key] = response.json()["photos"]
        photos = self._results[key]
        if not photos:
            raise ValueError("aucune photo pour cette recherche")
        used = self._used.setdefault(key, set())
        start = int(hashlib.sha1(str(seed).encode()).hexdigest()[:8], 16) % len(photos)
        # Déterministe, mais deux produits d'une même catégorie ne reçoivent pas la même photo tant qu'il en reste.
        photo = next((photos[(start + i) % len(photos)] for i in range(len(photos)) if photos[(start + i) % len(photos)]["id"] not in used),
                     photos[start])
        used.add(photo["id"])
        return photo["src"]["portrait" if portrait else "large2x"], (photo.get("photographer", ""), photo.get("url", ""))

    # -- Téléchargement et mise au format -----------------------------------------------------------------------------------
    def _download(self, url, size, seed):
        response = requests.get(url, timeout=TIMEOUT)
        response.raise_for_status()
        data = response.content
        if len(data) > MAX_BYTES:
            raise ValueError("fichier trop lourd")
        image = Image.open(io.BytesIO(data))
        image.load()  # lève OSError si le fichier n'est pas une vraie image
        image = ImageOps.fit(image.convert("RGB"), size, method=Image.LANCZOS, centering=(0.5, 0.4))
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=82)
        return ContentFile(buffer.getvalue(), name=f"{seed}.jpg")
