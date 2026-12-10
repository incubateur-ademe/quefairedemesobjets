#!/bin/sh
# Offline test of the gateway serving the webapp, see compose.yml.
set -eu

cd "$(dirname "$0")"
export NATIVE=lvaotestwebapp-webapp.functions.fnc.fr-par.scw.cloud
export PREVIEW_UPSTREAM='https://lvaotestpreview-lvao-pr-{pr}-webapp.functions.fnc.fr-par.scw.cloud'
export PREVIEW=lvaotestpreview-lvao-pr-123-webapp.functions.fnc.fr-par.scw.cloud
CERTS="$(mktemp -d)"
export CERTS
compose() { docker compose -p "qfdmo-gateway-test-$$" "$@"; }
trap 'compose down -v --rmi local > /dev/null 2>&1; rm -rf "$CERTS"' EXIT

# edge.pem is the certificate of the edge and the only one the gateway trusts
for name in edge other; do
  openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=$name" \
    -addext "subjectAltName=DNS:$NATIVE,DNS:$PREVIEW" \
    -keyout "$CERTS/$name.key" -out "$CERTS/$name.pem" 2> /dev/null
done
chmod -R a+rX "$CERTS"

compose up -d --build --wait --quiet-pull > /dev/null 2>&1 || {
  compose logs --tail 20
  exit 1
}

get() { # service, host, path, extra curl arguments
  service="$1" host="$2" path="$3"
  shift 3
  compose exec -T "$service" curl -s "$@" -H "Host: $host" \
    -w ' status=%{http_code} cache=%header{x-cache-status} enc=%header{content-encoding} location=%header{location} robots=%header{x-robots-tag}' \
    "http://127.0.0.1:8080$path"
}
fail=0
check() { # description, expected substring, actual
  case "$3" in
    *"$2"*) echo "ok      $1" ;;
    *) echo "FAILED  $1: expected '$2' in '$3'"; fail=1 ;;
  esac
}

check "webapp: native Host, SNI, public X-Forwarded-Host" \
  "host=$NATIVE sni=$NATIVE xfh=site.test" "$(get gateway site.test /)"
check "env -i: NGINX_DISABLE_CACHE of the container ignored" "status=200 cache=HIT" \
  "$(get gateway site.test /)"
check "admin: public X-Forwarded-Host" "host=$NATIVE sni=$NATIVE xfh=site.test" \
  "$(get gateway site.test /admin/)"
get gateway site.test /static/app.css > /dev/null
check "static: cached" "status=200 cache=HIT" "$(get gateway site.test /static/app.css)"
get gateway site.test /static/missing.css > /dev/null
check "static: 404 not cached" "status=404 cache=MISS" \
  "$(get gateway site.test /static/missing.css)"
preview="$(get gateway pr-123.preview.site.test /)"
check "preview: Host and SNI of its container, public X-Forwarded-Host" \
  "host=$PREVIEW sni=$PREVIEW xfh=pr-123.preview.site.test" "$preview"
check "preview: not redirected, noindex, not cached" \
  "status=200 cache= enc= location= robots=noindex, nofollow" "$preview"
check "preview: never cached" "status=200 cache= " "$(get gateway pr-123.preview.site.test /)"
get gateway pr-123.preview.site.test /static/app.css > /dev/null
check "preview: static not cached either" "status=200 cache= " \
  "$(get gateway pr-123.preview.site.test /static/app.css)"
check "preview: regex location keeps the PR number" "host=$PREVIEW sni=$PREVIEW" \
  "$(get gateway pr-123.preview.site.test /iframe.js)"
check "preview: admin" "host=$PREVIEW sni=$PREVIEW xfh=pr-123.preview.site.test" \
  "$(get gateway pr-123.preview.site.test /admin/)"
check "preview: PR number not a number" "status=404" "$(get gateway pr-abc.preview.site.test /)"
check "preview: another zone" "status=404" "$(get gateway pr-123.preview.other.test /)"
check "preview: zone as a prefix only" "status=404" \
  "$(get gateway pr-123.preview.site.test.other.test /)"
check "webapp: gzip" "enc=gzip location=" \
  "$(get gateway site.test /page.html -o /dev/null -H 'Accept-Encoding: gzip')"
check "env -i: NGINX_ALLOW_ALL_HOSTS of the container ignored (alias redirected)" \
  "status=301 cache= enc= location=https://site.test/x" "$(get gateway alias.test /x)"
check "unknown host: default server" "status=404" "$(get gateway unknown.test /)"
check "healthz with an IP Host" "status=200" "$(get gateway 100.96.3.4:8080 /healthz)"
check "no preview domain: no previews rendered" "No such file" \
  "$(compose exec -T badca ls /etc/nginx/conf.d/previews.conf 2>&1)"
check "preview upstream without {pr}: gateway does not start" "WEBAPP_PREVIEW_UPSTREAM must be" \
  "$(compose run --rm -T -e WEBAPP_PREVIEW_UPSTREAM="https://$NATIVE" gateway 2>&1)"
check "certificate not trusted: 502" "status=502" "$(get badca site.test /)"
exit $fail
