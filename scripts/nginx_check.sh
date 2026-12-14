#!/bin/sh
# Render servers.conf.erb in every mode it serves and run `nginx -t` on each
# rendering, in a container without network.
set -eu

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
OUT_DIR="$WORK/out"
mkdir -p "$OUT_DIR"

render() {
  mode="$1"
  shift
  # Only the mode's variables, plus what is needed to find ruby
  env -i PATH="$PATH" HOME="$HOME" "$@" ruby -e "require 'erb'; puts ERB.new(File.read(ARGV[0])).result(binding)" \
    "$ROOT/servers.conf.erb" > "$OUT_DIR/$mode.conf"
}

# Environment of each mode, as set by its platform
render scalingo-production PORT=5000 ENVIRONMENT=production \
  BASE_DOMAIN=quefairedemesdechets.ademe.fr
render scalingo-staging PORT=5000 ENVIRONMENT=staging \
  BASE_DOMAIN=quefairedemesdechets.incubateur.ademe.dev
# docker-compose.yml, proxy
render local PORT=80 BASE_SCHEME=http DEBUG=True NGINX_DISABLE_CACHE=0 \
  BASE_DOMAIN=quefairedemesdechets.localhost UPSTREAM_HOST=webapp:8000
render gateway PORT=8080 ENVIRONMENT=production \
  BASE_DOMAIN=quefairedemesdechets.ademe.fr \
  NGINX_SERVER_NAMES="quefairedemesdechets.ademe.fr quefairedemesobjets.ademe.fr" \
  UPSTREAM_HOST=https://lvaoprodwebapp-webapp.functions.fnc.fr-par.scw.cloud \
  NGINX_PROXY_STATIC=1 NGINX_GZIP=1 NGINX_ADMIN_MAX_BODY_SIZE=100m \
  NGINX_CACHE_PATH=/var/cache/nginx/assistant NGINX_CACHE_MAX_SIZE=256m
# The previews of the preprod gateway, next to its webapp rendering
render gateway-previews PORT=8080 ENVIRONMENT=preview NGINX_SERVER_ONLY=1 NGINX_DISABLE_CACHE=1 \
  NGINX_SERVER_NAMES='~^pr-(?<pr>[1-9][0-9]*)\.preview\.quefairedemesdechets\.fr$' \
  UPSTREAM_HOST='https://qfdmodpreview6b0061c2-lvao-pr-${pr}-webapp.functions.fnc.fr-par.scw.cloud' \
  NGINX_PROXY_STATIC=1 NGINX_GZIP=1 NGINX_ADMIN_MAX_BODY_SIZE=100m

# Without network, nginx -t can only resolve the local upstream from /etc/hosts
printf '127.0.0.1 localhost webapp\n' > "$WORK/hosts"
chmod -R a+r "$WORK"

status=0
for conf in "$OUT_DIR"/*.conf; do
  mode="$(basename "$conf" .conf)"
  # The gateway includes the rendering from its own nginx.conf
  if [ "$mode" = gateway ]; then
    mounts="-v $ROOT/nginx/nginx.conf:/etc/nginx/nginx.conf:ro
      -v $conf:/etc/nginx/conf.d/default.conf:ro"
  elif [ "$mode" = gateway-previews ]; then
    mounts="-v $ROOT/nginx/nginx.conf:/etc/nginx/nginx.conf:ro
      -v $OUT_DIR/gateway.conf:/etc/nginx/conf.d/webapp.conf:ro
      -v $conf:/etc/nginx/conf.d/previews.conf:ro"
  else
    mounts="-v $ROOT/webapp/nginx/nginx.conf:/etc/nginx/nginx.conf:ro
      -v $conf:/etc/nginx/servers.conf:ro"
  fi
  # shellcheck disable=SC2086 # mounts is split on purpose
  if docker run --rm --network none --entrypoint nginx $mounts \
    -v "$WORK/hosts:/etc/hosts:ro" \
    nginx:1.30-alpine -t -q; then
    echo "ok      $mode"
  else
    echo "FAILED  $mode"
    status=1
  fi
done
exit $status
