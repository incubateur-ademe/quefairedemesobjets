#!/bin/sh
# Serve the webapp from servers.conf.erb, the template Scalingo and the local
# proxy also render. Does nothing while WEBAPP_UPSTREAM is empty.
# With WEBAPP_PREVIEW_DOMAIN, also serves https://pr-<n>.<that domain> from
# WEBAPP_PREVIEW_UPSTREAM, {pr} replaced by n.
set -eu

[ -n "${WEBAPP_UPSTREAM:-}" ] || exit 0

render() { # file, variables of this rendering
  out="$1"
  shift
  # env -i: the template sees none of the gateway's own variables
  env -i \
    PORT=8080 \
    NGINX_PROXY_STATIC=1 \
    NGINX_GZIP=1 \
    NGINX_ADMIN_MAX_BODY_SIZE=100m \
    "$@" \
    /usr/bin/ruby -e "require 'erb'; puts ERB.new(File.read(ARGV[0])).result(binding)" \
    /etc/nginx/servers.conf.erb > "$out.tmp"
  mv "$out.tmp" "$out"
}

render /etc/nginx/conf.d/webapp.conf \
  ENVIRONMENT="$WEBAPP_ENVIRONMENT" \
  BASE_DOMAIN="$WEBAPP_BASE_DOMAIN" \
  NGINX_SERVER_NAMES="${WEBAPP_SERVER_NAMES:-$WEBAPP_BASE_DOMAIN}" \
  UPSTREAM_HOST="$WEBAPP_UPSTREAM" \
  NGINX_CACHE_PATH=/var/cache/nginx/assistant \
  NGINX_CACHE_MAX_SIZE=256m
if [ -n "${WEBAPP_PREVIEW_DOMAIN:-}" ]; then
  case "$WEBAPP_PREVIEW_UPSTREAM" in
    https://*"{pr}"*) ;;
    *)
      echo "45-render-webapp.sh: WEBAPP_PREVIEW_UPSTREAM must be https://<host> with {pr} in the host" >&2
      exit 1
      ;;
  esac
  # Reuses the maps of webapp.conf. No cache: nothing purges it when a PR is
  # pushed.
  render /etc/nginx/conf.d/previews.conf \
    NGINX_SERVER_ONLY=1 \
    NGINX_DISABLE_CACHE=1 \
    ENVIRONMENT=preview \
    NGINX_SERVER_NAMES="~^pr-(?<pr>[1-9][0-9]*)\\.$(printf '%s' "$WEBAPP_PREVIEW_DOMAIN" | sed 's/\./\\./g')\$" \
    UPSTREAM_HOST="$(printf '%s' "$WEBAPP_PREVIEW_UPSTREAM" | sed 's/{pr}/${pr}/')"
fi
