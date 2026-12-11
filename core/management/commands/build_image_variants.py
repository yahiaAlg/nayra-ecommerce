"""Crée d'avance les variantes WebP des images du catalogue, du journal, de l'accueil et de l'équipe (sinon : à la première demande)."""
from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import models

from core import images


class Command(BaseCommand):
    help = "Génère les variantes d'image responsives (WebP 320 / 640 / 960 / 1280 px)."

    def handle(self, *args, **options):
        done = skipped = 0
        for model in apps.get_models():
            fields = [f for f in model._meta.get_fields() if isinstance(f, models.ImageField)]
            for field in fields:
                for obj in model.objects.exclude(**{field.name: ""}).exclude(**{f"{field.name}__isnull": True}).iterator():
                    if images.srcset(getattr(obj, field.name)):
                        done += 1
                    else:
                        skipped += 1
        self.stdout.write(f"Variantes prêtes pour {done} image(s) ; {skipped} sans variante (trop petites, absentes ou illisibles).")
