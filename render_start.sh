#!/usr/bin/env bash
# Démarrage sur Render (render.yaml : startCommand). Le disque persistant n'existe qu'ici (pas au build, pas en pre-deploy) :
# migrations, graine minimale et variantes d'image se font donc au démarrage ; chacune est idempotente.
set -o errexit
set -o pipefail

: "${DJANGO_DB_PATH:?DJANGO_DB_PATH doit pointer vers le disque persistant (ex. /var/data/db.sqlite3)}"
: "${DJANGO_MEDIA_ROOT:?DJANGO_MEDIA_ROOT doit pointer vers le disque persistant (ex. /var/data/media)}"

mkdir -p "$(dirname "$DJANGO_DB_PATH")" "$DJANGO_MEDIA_ROOT"

python manage.py migrate --noinput

# NAYRA_SEED choisit la graine : « minimal » (défaut, PRODUCTION : 58 wilayas, réglages, textes légaux, administrateur si SEED_ADMIN_* sont définis)
# ou « full » (DÉMONSTRATION / pré-production : catalogue, magasins, comptes, commandes d'exemple). Les deux sont idempotentes.
case "${NAYRA_SEED:-minimal}" in
  minimal)
    python manage.py seed_minimal
    ;;
  full)
    # seed_full est refusé hors DEBUG sans --force (ses comptes de démonstration ont un mot de passe connu). Ici le mot de passe doit
    # donc être PRIVÉ : SEED_DEMO_PASSWORD obligatoire, et la valeur par défaut, publique dans le dépôt, est refusée.
    : "${SEED_DEMO_PASSWORD:?NAYRA_SEED=full exige SEED_DEMO_PASSWORD (mot de passe privé des comptes de démonstration)}"
    if [ "$SEED_DEMO_PASSWORD" = "Demo-Nayra-2026" ]; then
      echo "SEED_DEMO_PASSWORD ne doit pas être le mot de passe par défaut du dépôt (public)." >&2
      exit 1
    fi
    echo "ATTENTION : jeu de DÉMONSTRATION (NAYRA_SEED=full) : comptes et commandes fictifs. Jamais sur le site réel : passer NAYRA_SEED à minimal."
    python manage.py seed_full --force
    ;;
  *)
    echo "NAYRA_SEED doit valoir « minimal » ou « full » (reçu : ${NAYRA_SEED})." >&2
    exit 1
    ;;
esac
python manage.py build_image_variants
# Contrôles qui lisent la vraie base (ex. carte activée sans clé Chargily, nayra.E002) : affichés dans les journaux, jamais bloquants ici.
python manage.py check --deploy --fail-level CRITICAL || true

# UN processus (SQLite : un seul écrivain ; le compteur anti-abus du mot de passe oublié est par processus) et des threads pour la concurrence.
exec gunicorn config.wsgi:application \
  --bind "0.0.0.0:${PORT:-10000}" \
  --workers "${NAYRA_WORKERS:-1}" \
  --threads "${NAYRA_THREADS:-4}" \
  --timeout 60 \
  --access-logfile -
