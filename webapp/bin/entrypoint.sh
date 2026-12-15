#!/usr/bin/env bash
# Container entrypoint, shared by the webapp and worker containers.
#
# CONTAINER_ROLE=worker  → django-tasks worker, next to an HTTP listener
#                          (Scaleway needs one on the port for its probe)
# anything else (default) → gunicorn on :$PORT, behind the nginx gateway
set -euo pipefail

if [[ "${CONTAINER_ROLE:-web}" == "worker" ]]; then
  # db_worker stays in the foreground so that if it dies the container exits
  # and Scaleway restarts it. The listener answers 200 with an empty listing.
  # Its per-request log lines are dropped: they are only the Scaleway probe,
  # every 30 s. Errors (a failed bind) still reach stderr.
  python -c '
import functools, http.server, os, tempfile
class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass
handler = functools.partial(Handler, directory=tempfile.mkdtemp())
port = int(os.environ.get("PORT", "8000"))
http.server.ThreadingHTTPServer(("0.0.0.0", port), handler).serve_forever()
' &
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
