#!/bin/sh
# Offline test of Metabase behind oauth2-proxy, with a stub of the Django OIDC
# provider, see compose.yml.
set -eu

cd "$(dirname "$0")"
compose() { docker compose -p "qfdmo-metabase-proxy-test-$$" "$@"; }
trap 'compose down -v --rmi local > /dev/null 2>&1' EXIT

# Metabase (JVM) takes a minute or two to start
compose up -d --build --wait --quiet-pull > /dev/null 2>&1 || {
  compose logs --tail 40
  exit 1
}

browser() { # from the stub IdP's container, i.e. from outside
  compose exec -T idp python /stub/browser.py "$@"
}
fail=0
check() { # description, expected substring, actual
  case "$3" in
    *"$2"*) echo "ok      $1" ;;
    *) echo "FAILED  $1: expected '$2' in '$3'"; fail=1 ;;
  esac
}

page="$(browser get /question/1 Accept:text/html)"
check "page: redirected to the authorization endpoint" \
  "status=302 location=http://idp.test/oidc/authorize/?" "$page"
check "page: client id" "client_id=test-client" "$page"
check "page: redirect_uri" "redirect_uri=https%3A%2F%2Fmetabase.test%2Foauth2%2Fcallback" "$page"
check "page: scopes" "scope=openid+email+profile+groups" "$page"
check "page: nonce sent" "nonce=" "$page"
check "page: PKCE" "code_challenge_method=S256" "$page"
check "page: CSRF cookie secure" "Secure" "$page"
check "API: 401, no redirect" "status=401 location= " "$(browser get /api/user/current)"
check "health: open, served by Metabase" "status=200" "$(browser get /api/health)"

# Public links: open, as far as Metabase; the rest stays behind the gate
uuid=00000000-0000-0000-0000-000000000000
check "public link: page open" "status=200" "$(browser get /public/dashboard/$uuid Accept:text/html)"
check "public link: static files open" "status=200" "$(browser get /app/assets/img/favicon.ico)"
check "public link: settings open" "status=200" "$(browser get /api/session/properties)"
check "public link: API answered by Metabase" "status=404" "$(browser get /api/public/dashboard/$uuid)"
check "public link: custom map answered by Metabase" "status=400" "$(browser get /api/geojson/none)"
check "public link: card download answered by Metabase" "status=404" \
  "$(browser post /api/public/dashboard/$uuid/dashcard/1/card/1/csv)"
check "public link: other POST closed" "status=401" "$(browser post /api/public/action/$uuid/execute)"
check "public link: rest of the API closed" "status=401" \
  "$(browser get /api/session/password_reset_token_valid?token=x)"
check "public link: embeds closed" "status=302 location=http://idp.test/oidc/authorize/?" \
  "$(browser get /embed/dashboard/x Accept:text/html)"
check "public link: .. redirected to the clean path" "status=301 location=/api/user/current " \
  "$(browser get /api/public/../user/current)"
check "public link: encoded .. closed" "status=401" "$(browser get /api/public/%2e%2e/user/current)"
check "public link: ..; closed" "status=401" "$(browser get '/api/public/..;/user/current')"
check "Metabase port not reachable from outside" "status=000" \
  "$(browser get http://metabase:3000/api/health)"
check "Metabase listens on 127.0.0.1" "status=200" \
  "$(compose exec -T metabase curl -s -o /dev/null -w 'status=%{http_code}' http://127.0.0.1:3000/api/health)"

check "oauth2-proxy runs unprivileged" "nobody" \
  "$(compose exec -T metabase sh -c 'ps -o user,args | grep "[o]auth2-proxy"')"

# The whole login, against the stub IdP: ID token signature, nonce, PKCE,
# groups claim
member="$(browser login member 'http%3A%2F%2Fidp.test%2Foidc%2Flogout%2F%3Fid_token_hint%3D%7Bid_token%7D')"
check "member: authorize" "authorize status=302" "$member"
check "member: logged in, back to the page" "callback status=302 location=/question/1" "$member"
check "member: page served by Metabase" "page status=200" "$member"
check "member: API reachable" "api status=200" "$member"
check "member: sign_out redirects to Django, with the ID token" \
  "sign_out status=302 location=http://idp.test/oidc/logout/?id_token_hint=ey" "$member"
check "member: signed out" "after sign_out api status=401" "$member"
check "sign_out: no redirect to another domain" "location=/ " \
  "$(browser get '/oauth2/sign_out?rd=http%3A%2F%2Fevil.test%2F')"

outsider="$(browser login outsider)"
check "outsider (not in the group): refused at the callback" "callback status=403" "$outsider"
check "outsider: API refused" "api status=401" "$outsider"

# Fail closed: no client, or no allowed group, no container
check "no client id: refuses to start" "missing setting: client-id" \
  "$(compose run --rm --no-deps -e OAUTH2_PROXY_CLIENT_ID= metabase 2>&1 || true)"
check "no client secret: refuses to start" "missing setting: client-secret" \
  "$(compose run --rm --no-deps -e OAUTH2_PROXY_CLIENT_SECRET= metabase 2>&1 || true)"
check "no allowed group: refuses to start" "refusing to start, OAUTH2_PROXY_ALLOWED_GROUPS holds no group" \
  "$(compose run --rm --no-deps -e 'OAUTH2_PROXY_ALLOWED_GROUPS= , ' metabase 2>&1 || true)"

# The container stops, non-zero, when oauth2-proxy dies
container="$(compose ps -q metabase)"
compose exec -T metabase sh -c 'kill $(pidof oauth2-proxy)'
code="$(timeout 120 docker wait "$container" || echo timeout)"
check "oauth2-proxy killed: container exits non-zero" "nonzero" \
  "$([ "$code" != 0 ] && [ "$code" != timeout ] && echo nonzero || echo "exit=$code")"

exit $fail
