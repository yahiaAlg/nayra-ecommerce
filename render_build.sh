#!/usr/bin/env bash
# Phase BUILD sur Render (render.yaml : buildCommand). Elle tourne sur un calcul séparé SANS le disque persistant :
# ici, rien qui touche à la base ou aux fichiers envoyés (migrations, graine, variantes d'image : voir render_start.sh).
set -o errexit
set -o pipefail

pip install -r requirements.txt
python manage.py collectstatic --noinput
# Django ouvre la base pour certains contrôles (champs JSON) : /var/data n'existe pas ici, on pointe donc vers une base TEMPORAIRE
# jetable. Une erreur de configuration fait échouer le build, et l'ancienne version reste en ligne (au démarrage, l'instance
# précédente est déjà arrêtée : un échec y coûte de l'indisponibilité).
DJANGO_DB_PATH="$(mktemp -d)/check.sqlite3" python manage.py check --deploy --fail-level ERROR
