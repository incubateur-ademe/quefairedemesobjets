#!/usr/bin/env bash
# Container entrypoint, shared by the webapp and worker containers.
#
# CONTAINER_ROLE=worker  → django-tasks worker, next to a stub listener
#                          (Scaleway probes the port over TCP)
# anything else (default) → gunicorn on :$PORT, behind the nginx gateway
set -euo pipefail

if [[ "${CONTAINER_ROLE:-web}" == "worker" ]]; then
  # db_worker stays in the foreground so that if it dies the container exits
  # and Scaleway restarts it. The listener is only there for Scaleway's TCP
  # probe, which opens a connection without sending a request, so nothing is
  # logged. stdout (the startup banner) is dropped; stderr is kept, so that a
  # failed bind shows in the logs.
  python -m http.server "${PORT:-8000}" --bind 0.0.0.0 \
    --directory "$(mktemp -d)" >/dev/null &
  exec python manage.py db_worker
fi

# Same settings as bin/start. Keep-alive well above gunicorn's 2 s: the
# proxy in front reuses its connections.
exec gunicorn core.wsgi \
  --bind "0.0.0.0:${PORT:-8000}" \
  --worker-class gthread \
  --preload \
  --timeout 120 \
  --workers "${GUNICORN_WORKERS:-2}" \
  --threads "${GUNICORN_THREADS:-4}" \
  --max-requests 10000 \
  --max-requests-jitter 2500 \
  --keep-alive 75
