#!/bin/sh
# Offline test of the gateway serving the webapp, see compose.yml.
set -eu

cd "$(dirname "$0")"
export NATIVE=lvaotestwebapp-webapp.functions.fnc.fr-par.scw.cloud
CERTS="$(mktemp -d)"
export CERTS
compose() { docker compose -p "qfdmo-gateway-test-$$" "$@"; }
trap 'compose down -v --rmi local > /dev/null 2>&1; rm -rf "$CERTS"' EXIT

# edge.pem is the certificate of the edge and the only one the gateway trusts
for name in edge other; do
  openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=$name" \
    -addext "subjectAltName=DNS:$NATIVE" \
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
    -w ' status=%{http_code} cache=%header{x-cache-status} enc=%header{content-encoding} location=%header{location}' \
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
check "webapp: gzip" "enc=gzip location=" \
  "$(get gateway site.test /page.html -o /dev/null -H 'Accept-Encoding: gzip')"
check "env -i: NGINX_ALLOW_ALL_HOSTS of the container ignored (alias redirected)" \
  "status=301 cache= enc= location=https://site.test/x" "$(get gateway alias.test /x)"
check "unknown host: default server" "status=404" "$(get gateway unknown.test /)"
check "healthz with an IP Host" "status=200" "$(get gateway 100.96.3.4:8080 /healthz)"
check "certificate not trusted: 502" "status=502" "$(get badca site.test /)"
burst() { # count, path, X-Forwarded-For: status codes of as many quick requests
  compose exec -T gateway sh -c 'for i in $(seq "$1"); do
    curl -s -o /dev/null -w "%{http_code} " -H "Host: site.test" \
      -H "X-Forwarded-For: $3" "http://127.0.0.1:8080$2"
  done' sh "$@"
}
check "login: rate limited per client IP" "429" "$(burst 12 /admin/login/ 203.0.113.1)"
check "login: forged first X-Forwarded-For entry ignored" "429" \
  "$(burst 1 /admin/login/ '198.51.100.7, 203.0.113.1')"
check "login: another client IP not limited" "200" "$(burst 1 /admin/login/ 203.0.113.2)"
check "cms login: rate limited" "429" "$(burst 12 /cms/login/ 203.0.113.3)"
check "api: rate limited beyond the burst" "429" "$(burst 100 /api/v1/x 203.0.113.4)"
case "$(burst 100 /page.html 203.0.113.5)" in
  *429*) echo "FAILED  pages: not rate limited"; fail=1 ;;
  *) echo "ok      pages: not rate limited" ;;
esac
exit $fail
