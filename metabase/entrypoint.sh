#!/bin/bash
# Starts Metabase (on 127.0.0.1 only) and oauth2-proxy in front of it, with the
# Django webapp as OIDC provider: only members of the allowed Django groups get
# through. The container stops, non-zero, as soon as one of the two exits:
# Scaleway then restarts it.
#
# Environment (all required, the container refuses to start without them):
#   OAUTH2_PROXY_OIDC_ISSUER_URL  Django issuer, e.g. https://quefairedemesdechets.ademe.fr/oidc
#   OAUTH2_PROXY_CLIENT_ID        client id of the Metabase OIDC client in Django
#   OAUTH2_PROXY_CLIENT_SECRET    its client secret
#   OAUTH2_PROXY_COOKIE_SECRET    16, 24 or 32 bytes
#   OAUTH2_PROXY_REDIRECT_URL     https://<public host>/oauth2/callback, registered in Django
#   PROXY_ALLOWED_GROUPS          Django groups allowed through, separated by commas,
#                                 e.g. "metabase"
# Optional:
#   PROXY_SKIP_AUTH_ROUTES        extra routes left open, space separated, in the
#                                 --skip-auth-route format ([METHOD=]path_regex)
#   OAUTH2_PROXY_*                any other oauth2-proxy setting
set -euo pipefail

log() { echo "oidc-gate-entrypoint: $*" >&2; }

missing=""
for var in OAUTH2_PROXY_OIDC_ISSUER_URL OAUTH2_PROXY_CLIENT_ID OAUTH2_PROXY_CLIENT_SECRET \
  OAUTH2_PROXY_COOKIE_SECRET OAUTH2_PROXY_REDIRECT_URL PROXY_ALLOWED_GROUPS; do
  [ -n "${!var:-}" ] || missing="$missing $var"
done
if [ -n "$missing" ]; then
  log "refusing to start, missing:$missing"
  exit 1
fi

# Without an allowed group, oauth2-proxy would let in every Django account
allowed_groups=()
IFS=',' read -ra groups <<< "$PROXY_ALLOWED_GROUPS"
for group in "${groups[@]}"; do
  # Trim: a Django group name may hold spaces, not start or end with one
  group="${group#"${group%%[![:space:]]*}"}"
  group="${group%"${group##*[![:space:]]}"}"
  [ -z "$group" ] || allowed_groups+=("$group")
done
if [ "${#allowed_groups[@]}" -eq 0 ]; then
  log "refusing to start, PROXY_ALLOWED_GROUPS holds no group"
  exit 1
fi
log "allowed group(s): ${allowed_groups[*]}"

# Host (and port) of the issuer: sign_out may redirect there, to Django's
# end_session_endpoint
issuer_authority="${OAUTH2_PROXY_OIDC_ISSUER_URL#*://}"
issuer_authority="${issuer_authority%%/*}"

# Metabase is only reachable through oauth2-proxy: whatever the environment says
export MB_JETTY_HOST=127.0.0.1
export MB_JETTY_PORT=3000

skip_auth_routes=(
  # Scaleway probes, which reach Metabase through the proxy
  "GET=^/api/health$"
)
# shellcheck disable=SC2206 # split on spaces on purpose
skip_auth_routes+=(${PROXY_SKIP_AUTH_ROUTES:-})

proxy_args=(
  --http-address=0.0.0.0:8080
  --upstream=http://127.0.0.1:3000/
  # The nginx gateway waits 300 s for Metabase: long queries must not be cut
  # sooner by the proxy (30 s by default)
  --upstream-timeout=300s
  # Behind the nginx gateway, which sets X-Forwarded-*
  --reverse-proxy=true
  --provider=oidc
  --skip-provider-button=true
  --scope="openid email profile groups"
  # Authorization by Django group, not by email
  --oidc-groups-claim=groups
  "--email-domain=*"
  # oauth2-proxy sends no nonce by default
  --insecure-oidc-skip-nonce=false
  --code-challenge-method=S256
  --cookie-secure=true
  --cookie-samesite=lax
  # Every 5 minutes the session is refreshed at Django with the refresh token:
  # the groups are read again, so removing someone from the group, or
  # deactivating them, takes effect within 5 minutes. 12 hours at most, then
  # a new login at Django.
  --cookie-refresh=5m
  --cookie-expire=12h
  # /oauth2/sign_out?rd=<Django end_session_endpoint> also logs out of Django
  --whitelist-domain="$issuer_authority"
  # The Metabase frontend gets a 401 rather than a redirect to Django
  --api-route=^/api/
  --silence-ping-logging=true
)
for group in "${allowed_groups[@]}"; do
  proxy_args+=("--allowed-group=$group")
done
for route in "${skip_auth_routes[@]}"; do
  proxy_args+=("--skip-auth-route=$route")
done

# Each process only sees its own secrets
metabase_env=() proxy_env=()
for name in $(compgen -e); do
  case "$name" in
    OAUTH2_PROXY_* | PROXY_*) metabase_env+=(-u "$name") ;;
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
# "--" stops busybox su's option parsing, else it takes the proxy's --flags
env "${proxy_env[@]}" su -s /bin/sh -c 'exec "$0" "$@"' -- nobody \
  /usr/local/bin/oauth2-proxy "${proxy_args[@]}" &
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
