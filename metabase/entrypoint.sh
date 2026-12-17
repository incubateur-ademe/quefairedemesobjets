#!/bin/bash
# Starts Metabase (on 127.0.0.1 only) and oauth2-proxy in front of it, with the
# Django webapp as OIDC provider: only members of the allowed Django groups get
# through. The container stops, non-zero, as soon as one of the two exits:
# Scaleway then restarts it.
#
# oauth2-proxy reads its settings from its own OAUTH2_PROXY_* variables: the
# fixed ones are in metabase.Dockerfile, the environment gives
#   OAUTH2_PROXY_OIDC_ISSUER_URL   Django issuer, e.g. https://quefairedemesdechets.ademe.fr/oidc
#   OAUTH2_PROXY_CLIENT_ID         client id of the Metabase OIDC client in Django
#   OAUTH2_PROXY_CLIENT_SECRET     its client secret
#   OAUTH2_PROXY_COOKIE_SECRET     16, 24 or 32 bytes
#   OAUTH2_PROXY_REDIRECT_URL      https://<public host>/oauth2/callback, registered in Django
#   OAUTH2_PROXY_ALLOWED_GROUPS    Django groups allowed through, separated by commas
#   OAUTH2_PROXY_WHITELIST_DOMAINS host of the issuer: sign_out may redirect to it
# oauth2-proxy refuses to start without the first five.
set -euo pipefail

log() { echo "oidc-gate-entrypoint: $*" >&2; }

# Without an allowed group, oauth2-proxy would let in every Django account
if [ -z "${OAUTH2_PROXY_ALLOWED_GROUPS//[, ]/}" ]; then
  log "refusing to start, OAUTH2_PROXY_ALLOWED_GROUPS holds no group"
  exit 1
fi

# Metabase is only reachable through oauth2-proxy: whatever the environment says
export MB_JETTY_HOST=127.0.0.1
export MB_JETTY_PORT=3000

# Each process only sees its own secrets
metabase_env=() proxy_env=()
for name in $(compgen -e); do
  case "$name" in
    OAUTH2_PROXY_*) metabase_env+=(-u "$name") ;;
    MB_*) proxy_env+=(-u "$name") ;;
  esac
done

signalled=""
pids=()
stop() { kill -TERM "${pids[@]}" 2> /dev/null || true; }
trap 'signalled=1; stop' TERM INT

# The base image's own entrypoint: it drops to the metabase user
env "${metabase_env[@]}" /app/run_metabase.sh "$@" &
pids+=($!)

# oauth2-proxy needs no privilege
env "${proxy_env[@]}" su -s /bin/sh -c 'exec /usr/local/bin/oauth2-proxy' nobody &
pids+=($!)

# Wait for the first of the two to exit, then stop the other
set +e
wait -n "${pids[@]}"
status=$?
[ -n "$signalled" ] || log "a process exited (status $status), stopping the container"
stop
wait
set -e
# Neither process is supposed to exit on its own
if [ -z "$signalled" ] && [ "$status" -eq 0 ]; then
  status=1
fi
exit "$status"
