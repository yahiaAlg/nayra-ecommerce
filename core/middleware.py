"""
core.middleware

WhiteNoise serves STATIC_ROOT out of the box, but it has no concept of
Django's MEDIA_ROOT: `WHITENOISE_ROOT` mounts a directory at the URL *root*,
so pointing it at MEDIA_ROOT would publish an uploaded file as
`/home/hero.jpg` rather than the `/media/home/hero.jpg` that MEDIA_URL (and
therefore every `{{ product.image.url }}` in a template) actually emits.

This subclass adds MEDIA_ROOT to the same file index WhiteNoise already
maintains for static, but under the MEDIA_URL prefix, so admin-uploaded
media is served by the app process alongside static with no nginx, no S3,
and no `static()` URL-conf hack that only works while DEBUG is on.

Media is deliberately *not* added to the hashed static manifest: its
filenames are stored in the database and must stay exactly as uploaded.
It therefore gets WHITENOISE_MAX_AGE (a short cache) rather than the
immutable far-future header hashed static files receive.
"""

import os
from urllib.parse import urlparse

from django.conf import settings
from whitenoise.middleware import WhiteNoiseMiddleware
from whitenoise.responders import MissingFileError
from whitenoise.string_utils import ensure_leading_trailing_slash


class WhiteNoiseMediaMiddleware(WhiteNoiseMiddleware):
    """
    Le STATIC est indexé une fois au démarrage (il ne change qu'au déploiement). Le MEDIA, lui, change sans redéploiement :
    une photo envoyée en administration après le démarrage doit être servie aussitôt. WhiteNoise n'actualise son index
    que si WHITENOISE_AUTOREFRESH (= DEBUG par défaut), donc hors DEBUG un téléversement renvoyait 404 jusqu'au prochain
    redémarrage (et un dossier media/ absent au démarrage laissait tout le MEDIA introuvable). Le MEDIA est donc cherché
    sur le disque à chaque requête, sans index.
    """

    def __init__(self, get_response=None, settings=settings):
        super().__init__(get_response, settings)
        self.media_root = str(getattr(settings, "MEDIA_ROOT", "") or "")
        media_url = urlparse(getattr(settings, "MEDIA_URL", "") or "").path
        self.media_prefix = ensure_leading_trailing_slash(media_url) if self.media_root and media_url else None

    def find_media_file(self, url):
        if not self.url_is_canonical(url):  # refuse « .. », doubles barres, etc. : pas de sortie de MEDIA_ROOT
            return None
        path = os.path.join(self.media_root, url[len(self.media_prefix):].replace("/", os.sep))
        try:
            return self.find_file_at_path(path, url)
        except MissingFileError:
            return None

    def __call__(self, request):
        if self.media_prefix and request.path_info.startswith(self.media_prefix):
            media_file = self.find_media_file(request.path_info)
            if media_file is not None:
                return self.serve(media_file, request)
            return self.get_response(request)
        return super().__call__(request)
