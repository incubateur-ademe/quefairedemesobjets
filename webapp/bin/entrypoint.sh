#!/usr/bin/env bash
# Container entrypoint for preview environments.
#
# Nginx listens on the Scaleway container port (8000) and proxies to
# gunicorn on 127.0.0.1:8001, matching production's two-tier setup.
set -euo pipefail


if [ "${RUN_MIGRATIONS_ON_START:-true}" = "true" ]; then
  echo "Applying database migrations..."
  python manage.py migrate --noinput
  # No-op once the menus are converted.
  # TODO: remove once every environment has been through it.
  python manage.py convert_wagtailmenus
  python manage.py populate_libelle_court
  python manage.py seed_lieux_de_depot
  # TODO: remove once the consignes grid is live in production.
  # Grid of consignes of the live fiches, as bin/post_deploy does in
  # production: the preview database is only seeded once, so redeploys
  # would otherwise never convert the fiches. No-op once they have one.
  python manage.py generate_consignes || echo "generate_consignes failed, starting anyway" >&2
fi

# Start nginx in the background (proxies :8000 → :8001).
# If nginx dies, the liveness probe on :8000 will fail and Scaleway
# restarts the container.
nginx -g 'daemon off;' &

exec gunicorn core.wsgi \
  --bind "127.0.0.1:8001" \
  --timeout 120 \
  --workers "${GUNICORN_WORKERS:-2}" \
  --max-requests 1000 \
  --max-requests-jitter 100
