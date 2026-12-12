#!/usr/bin/env bash
# Construction d'un déploiement : dépendances, migrations, graine minimale, fichiers statiques, contrôle.
# Variables facultatives : SEED_ADMIN_EMAIL / SEED_ADMIN_PASSWORD (crée l'administrateur s'il n'existe pas).
set -o errexit
set -o pipefail

pip install -r requirements.txt
python manage.py migrate --noinput
# Graine MINIMALE, toujours : ce script est celui d'un vrai serveur. Jamais le jeu de démonstration (comptes à mot de passe connu).
# Render a son propre couple render_build.sh / render_start.sh (son disque n'existe pas au build) : voir DEPLOY_RENDER.md.
python manage.py seed_minimal
python manage.py build_image_variants
python manage.py collectstatic --noinput
python manage.py check --deploy --fail-level ERROR
