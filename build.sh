#!/usr/bin/env bash
# Construction d'un déploiement : dépendances, migrations, graine minimale, fichiers statiques, contrôle.
# Variables facultatives : SEED_ADMIN_EMAIL / SEED_ADMIN_PASSWORD (crée l'administrateur s'il n'existe pas).
set -o errexit
set -o pipefail

pip install -r requirements.txt
python manage.py migrate --noinput
python manage.py seed_minimal
python manage.py build_image_variants
python manage.py collectstatic --noinput
python manage.py check --deploy --fail-level ERROR
