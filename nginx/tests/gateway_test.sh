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
get gateway site.test /cms/pages/ > /dev/null
check "cms: never cached, like the admin" "status=200 cache= " \
  "$(get gateway site.test /cms/pages/)"
check "cms: public X-Forwarded-Host" "host=$NATIVE sni=$NATIVE xfh=site.test" \
  "$(get gateway site.test /cms/pages/)"
# 35 s: above the timeout of the public pages, below the one of the back offices
check "cms: a slow preview is not cut" "status=200" "$(get gateway site.test /cms/slow)"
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

# Behind the WAF: the WAF calls the gateway's endpoint, with the visitor's host
# in X-Forwarded-Host and its IAM key in X-Auth-Token.
ENDPOINT=lvaoprodgatewayabcd-lvao-nginx.functions.fnc.fr-par.scw.cloud
waf() { # X-Forwarded-Host, path, extra curl arguments
  xfh="$1" path="$2"
  shift 2
  get gateway "$ENDPOINT" "$path" -H "X-Forwarded-Host: $xfh" -H "X-Auth-Token: cle-du-waf" "$@"
}
# /cle: a path no earlier call cached, so the edge sees this very request
check "WAF: served under the visitor's host, key not forwarded" \
  "host=$NATIVE sni=$NATIVE xfh=site.test key=[]" "$(waf site.test /cle)"
check "WAF: admin, key not forwarded" "xfh=site.test key=[]" "$(waf site.test /admin/)"
check "WAF: cached under the visitor's host" "status=200 cache=HIT" "$(waf site.test /cle)"
check "WAF: alias redirected to the base domain" \
  "status=301 cache= enc= location=https://site.test/x" "$(waf alias.test /x)"
check "WAF: unknown host, default server" "status=404" "$(waf unknown.test /)"
check "WAF: without X-Forwarded-Host, refused" "status=421" \
  "$(get gateway "$ENDPOINT" / -H "X-Auth-Token: cle-du-waf")"
check "WAF: an endpoint as X-Forwarded-Host, refused (no loop)" "status=421" "$(waf "$ENDPOINT" /)"
for path in /admin/import /cms/images/add/; do
  check "WAF: 2 MB upload to $path goes through" "status=200" \
    "$(compose exec -T gateway sh -c "head -c 2000000 /dev/zero | curl -s -o /dev/null -w 'status=%{http_code}' \
      -H 'Host: $ENDPOINT' -H 'X-Forwarded-Host: site.test' --data-binary @- http://127.0.0.1:8080$path")"
done
exit $fail
