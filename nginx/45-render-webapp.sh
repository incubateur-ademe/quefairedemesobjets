#!/bin/sh
# Serve the webapp from servers.conf.erb, the template Scalingo and the local
# proxy also render. Does nothing while WEBAPP_UPSTREAM is empty.
# The rendered file holds the IAM key: never print it, nor run `nginx -T`
# where its output is logged.
set -eu

[ -n "${WEBAPP_UPSTREAM:-}" ] || exit 0

CONF=/etc/nginx/conf.d/webapp.conf
umask 077
# env -i: the template sees none of the gateway's own variables
env -i \
  PORT=8080 \
  ENVIRONMENT="$WEBAPP_ENVIRONMENT" \
  BASE_DOMAIN="$WEBAPP_BASE_DOMAIN" \
  NGINX_SERVER_NAMES="${WEBAPP_SERVER_NAMES:-$WEBAPP_BASE_DOMAIN}" \
  UPSTREAM_HOST="$WEBAPP_UPSTREAM" \
  UPSTREAM_AUTH_TOKEN="${WEBAPP_AUTH_TOKEN:-}" \
  NGINX_PROXY_STATIC=1 \
  NGINX_GZIP=1 \
  NGINX_ADMIN_MAX_BODY_SIZE=100m \
  NGINX_CACHE_PATH=/var/cache/nginx/assistant \
  NGINX_CACHE_MAX_SIZE=256m \
  /usr/bin/ruby -e "require 'erb'; puts ERB.new(File.read(ARGV[0])).result(binding)" \
  /etc/nginx/servers.conf.erb > "$CONF.tmp"
mv "$CONF.tmp" "$CONF"
