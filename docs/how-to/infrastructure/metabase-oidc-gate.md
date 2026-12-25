# Metabase behind the OIDC gate

Metabase OSS has no OIDC (SSO is a paid feature). To put a login in front of it, the production Metabase container can run [oauth2-proxy](https://oauth2-proxy.github.io/oauth2-proxy/) next to Metabase, in the same container, with the **Django webapp as OIDC provider**. Users log in to the webapp first (password and TOTP), and only the members of the Django group `metabase` get through; then they log in to Metabase with their Metabase account as before.

ProConnect, when it comes, is plugged into the Django webapp, not into oauth2-proxy: the gate does not change.

> **See also**: [Authentication](../../reference/security/authentication.md), [Secrets](../../reference/security/secrets.md), [Provisioning](../../reference/infrastructure/provisioning.md), [Onboarding & offboarding](../team/onboarding-offboarding.md).

The gate is a toggle of the `metabase_containers` stack, `oidc_gate_enabled`, off by default. Off, the stack deploys the upstream `metabase/metabase` image on port 3000, exactly as before.

## How it works

```
browser ─▶ nginx gateway (metabase.<domain>) ─▶ Metabase container, port 8080
                                                 ├─ oauth2-proxy  0.0.0.0:8080  ──▶ Django webapp (OIDC, /oidc)
                                                 └─ Metabase      127.0.0.1:3000
```

- Image: `metabase/metabase.Dockerfile`, the upstream Metabase image plus the static oauth2-proxy binary taken from its official image. Both versions are pinned there (tag and digest).
- `metabase/entrypoint.sh` starts the base image's entrypoint (`/app/run_metabase.sh`) and oauth2-proxy (as `nobody`). It forces `MB_JETTY_HOST=127.0.0.1`: the container's public Scaleway domain only reaches oauth2-proxy, so the gate cannot be bypassed. If either process exits, the container exits non-zero and Scaleway restarts it.
- oauth2-proxy refuses to start without its OIDC client (issuer, client id and secret, cookie secret). The entrypoint refuses to start when no allowed group is given: oauth2-proxy would otherwise let in every Django account.
- Each process only gets its own secrets: Metabase does not see `OAUTH2_PROXY_*`, oauth2-proxy does not see `MB_*`.
- `GET /api/health` is left open so that the Scaleway probes reach Metabase through the proxy, and so are the routes of the [public links](#public-links). Everything else needs a session of a member of an allowed group. Under `/api/`, an unauthenticated request gets a 401 instead of a redirect.

### What the gate expects from Django

| Item            | Value                                                                                                                                        |
| --------------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| Issuer          | `https://<webapp_base_domain>/oidc` (prod: `webapp_base_domain` in `infrastructure/environments/prod/env.hcl`), discovery under it           |
| Client          | Confidential, authorization code, PKCE `S256` required, `client_secret_basic` or `client_secret_post`                                        |
| Redirect URIs   | `https://metabase.quefairedemesobjets.ademe.fr/oauth2/callback` (prod), `http://localhost:4180/oauth2/callback` (local)                      |
| Post-logout URI | `https://metabase.quefairedemesobjets.ademe.fr/` (see [Logout](#logout))                                                                     |
| ID token        | `RS256`, with the `nonce` of the authorization request                                                                                       |
| Scopes, claims  | `openid email profile groups`: `sub`, `email`, `email_verified` (true), `groups` (names of the user's Django groups), …                      |
| Refresh tokens  | Issued with the access token. A refresh returns a new ID token with the **current** groups, and fails (`invalid_grant`) for an inactive user |

### oauth2-proxy settings

oauth2-proxy is configured by its own `OAUTH2_PROXY_*` environment variables only, shown below as the flags they stand for. The fixed ones are in `metabase/metabase.Dockerfile`; the client, the allowed groups, the whitelisted domain and the open routes come from the environment (`infrastructure/modules/metabase_containers/metabase.tf`).

| Setting                                                                  | Why                                                                                                       |
| ------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------- |
| `--provider=oidc`, discovery from the issuer                             | Django is a standard OIDC provider.                                                                       |
| `--scope="openid email profile groups"`                                  | `groups` carries the Django groups.                                                                       |
| `--oidc-groups-claim=groups`, `--allowed-group=…`                        | From `OAUTH2_PROXY_ALLOWED_GROUPS` (`oidc_allowed_groups`, default `metabase`). Checked on every request. |
| `--email-domain=*`                                                       | Authorization is by group, not by email.                                                                  |
| `--insecure-oidc-skip-nonce=false`                                       | oauth2-proxy sends no `nonce` by default; the ID token must carry it back.                                |
| `--code-challenge-method=S256`                                           | PKCE, required by the Django client.                                                                      |
| `--cookie-refresh=5m`, `--cookie-expire=12h`                             | See [Session](#session).                                                                                  |
| `--whitelist-domain=<issuer host>`                                       | `/oauth2/sign_out` may redirect to Django, see [Logout](#logout).                                         |
| `--upstream=http://127.0.0.1:3000/`, `--upstream-timeout=300s`           | The gateway waits 300 s for Metabase; the proxy's default (30 s) would cut long queries.                  |
| `--reverse-proxy=true`                                                   | Behind the nginx gateway.                                                                                 |
| `--cookie-secure=true`, `--cookie-samesite=lax`                          | The session cookie, encrypted, on the public host only.                                                   |
| `--skip-auth-route=GET=^/api/health$`, plus `oidc_gate_skip_auth_routes` | Scaleway probes, [public links](#public-links).                                                           |
| `--api-route=^/api/`                                                     | The Metabase frontend gets a 401 instead of a redirect to Django.                                         |

### Session

The session lives in an encrypted cookie (tokens and claims, split into several cookies if needed). Every 5 minutes (`--cookie-refresh=5m`), on the next request, oauth2-proxy refreshes it at Django's token endpoint with the refresh token and reads the groups again from the new ID token:

- removed from the group `metabase`: refused (403, session cleared) at the first request after the refresh;
- deactivated in Django: the refresh fails with `invalid_grant`, the session is cleared;
- Django unreachable: the session is kept while its access token is valid, then the user has to log in again.

So a revocation takes effect within 5 minutes, without restarting anything. After 12 hours (`--cookie-expire=12h`) the cookie expires and the user goes back through Django, where a live Django session logs in again without a prompt.

On the Django side this needs: an access token lifetime longer than 5 minutes (10 minutes, say), refresh tokens valid at least 12 hours, an ID token in every refresh response, and, if refresh tokens rotate, a grace period (django-oauth-toolkit: `REFRESH_TOKEN_GRACE_PERIOD_SECONDS`, e.g. 120). The grace period matters: the session is a cookie, so the Metabase frontend's parallel requests can refresh with the same refresh token at the same time; without a grace period the second gets `invalid_grant` and the user is logged out.

## Register the client in Django

The webapp registers the client `metabase` at each deployment (`register_oidc_clients`), as soon as `OIDC_CLIENT_METABASE_SECRET` is set in the secret of the `webapp_container` stack, see [OIDC provider](./oidc-provider.md). The same secret goes in the `metabase_containers` stack (`OIDC_CLIENT_SECRET`, with `OIDC_CLIENT_ID=metabase`). The Django group `metabase` is created by a migration.

## Enable the gate

1. Build the image: run the _🐳 Docker image for Metabase behind the OIDC gate_ workflow (`_metabase-build-and-push-docker.yml`, environment `prod`). It pushes `rg.fr-par.scw.cloud/ns-qfdmo/metabase-oidc:<Metabase version>-<short sha>` and prints the tag.
2. Store the client in the stack secret (`OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, see [Configuration](../../reference/infrastructure/provisioning.md#configuration)):

   ```sh
   make -C infrastructure secrets-show ENV=prod STACK=metabase_containers > secrets.json
   # fill in the two keys, then
   make -C infrastructure secrets-push ENV=prod STACK=metabase_containers FILE=secrets.json
   rm secrets.json
   ```

   Copy the client secret to Vaultwarden.

3. In `infrastructure/environments/prod/metabase_containers/terragrunt.hcl`, set `oidc_gate_enabled = true` and `oidc_gate_image_tag` to the tag of step 1. `oidc_issuer_url` is derived from `webapp_base_domain`; `oidc_allowed_groups` defaults to `["metabase"]`.
4. Apply the stack (`terragrunt plan`, then `apply`, in that directory). The container switches to port 8080; the nginx gateway needs no change. The cookie secret of oauth2-proxy is generated by the stack (`random_password.oidc_gate_cookie_secret`).
5. Check: `https://metabase.quefairedemesobjets.ademe.fr/` redirects to the webapp's login; a member of `metabase` then gets the Metabase login page, anyone else a 403; `https://<native Scaleway domain>/` also goes through the gate.

## Grant or revoke access

Add the person's Django account to the group `metabase` (Django admin → _Users_ → _Groups_), or remove it ([onboarding & offboarding](../team/onboarding-offboarding.md)). Nothing to apply: a removal takes effect within 5 minutes (see [Session](#session)), a deactivation of the account too.

The Metabase account is separate: create it, or deactivate it when someone leaves, in Metabase as well.

## Logout

`/oauth2/sign_out` alone deletes the oauth2-proxy cookie only: with a live Django session, going back to Metabase logs in again without a prompt. To close the Django session too, sign out through Django's `end_session_endpoint` (in the discovery document; `/oidc/logout/` with django-oauth-toolkit), which oauth2-proxy accepts as `rd` because the issuer's host is whitelisted, and which receives the ID token through the `{id_token}` placeholder:

```
https://metabase.quefairedemesobjets.ademe.fr/oauth2/sign_out?rd=https%3A%2F%2F<webapp_base_domain>%2Foidc%2Flogout%2F%3Fid_token_hint%3D%7Bid_token%7D%26post_logout_redirect_uri%3Dhttps%253A%252F%252Fmetabase.quefairedemesobjets.ademe.fr%252F
```

That is `rd` = `https://<webapp_base_domain>/oidc/logout/?id_token_hint={id_token}&post_logout_redirect_uri=https://metabase.quefairedemesobjets.ademe.fr/`, URL-encoded. Metabase's own logout button only closes the Metabase session and cannot be pointed there: share this link (bookmark) with the users.

## Public links

Metabase public links (`/public/…`, made in Metabase with _Sharing → Create a public link_) open without a login, for instance the dashboard in the iframe of the page [Suivi d'usage et d'impact](https://quefairedemesdechets.ademe.fr/qui-sommes-nous/suivi-usage-et-impact/). Their routes are listed in `oidc_gate_skip_auth_routes` (`[METHOD=]path_regex`, no comma) in `infrastructure/environments/prod/metabase_containers/terragrunt.hcl`. They are the requests a public dashboard or question makes in the browser:

| Route                                                                              | Why                                                                                |
| ---------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------- |
| `GET=^/public/`                                                                    | The page                                                                           |
| `GET=^/app/`                                                                       | Frontend static files: scripts, styles, fonts, built-in maps                       |
| `GET=^/api/public/`                                                                | Content of public dashboards and questions, filter values, downloads of a question |
| `GET=^/api/session/properties$`                                                    | Settings the frontend loads first, the ones Metabase gives to anonymous visitors   |
| `GET=^/api/geojson/[^/]+$`                                                         | Custom region maps (_Admin → Maps_)                                                |
| `POST=^/api/public/dashboard/[^/]+/dashcard/[0-9]+/card/[0-9]+/(csv\|json\|xlsx)$` | Downloads of a dashboard card                                                      |

Under these routes Metabase serves only what has a public link: to make a dashboard or a question private again, remove its public link in Metabase. The rest of the API stays behind the gate, public actions (`POST /api/public/action/…`) included. oauth2-proxy redirects a path with `..` to its clean form, which goes through the gate again, and does not let encoded forms (`%2e%2e`, `..;`) through.

Static embeds (`/embed/…`, `/api/embed/…`) stay behind the gate.

## Upgrade Metabase

Behind the gate, the Metabase version is the one of the image:

1. In `metabase/metabase.Dockerfile`, set `METABASE_VERSION` and `METABASE_DIGEST` (`docker buildx imagetools inspect metabase/metabase:<tag>`). Update `tag_docker` in the stack's `terragrunt.hcl` too, so that turning the gate off does not downgrade.
2. Run `make metabase-proxy-test`, then build the image and apply the stack with the new tag, as in [Enable the gate](#enable-the-gate).

oauth2-proxy is upgraded the same way (`OAUTH2_PROXY_VERSION`, `OAUTH2_PROXY_DIGEST`): read its changelog for the OIDC provider and the session refresh.

## Break-glass

If the webapp is down or the gate misbehaves: set `oidc_gate_enabled = false` and apply the stack. Metabase comes back on the upstream image (`tag_docker`), port 3000, protected by its own login only, as before.

## Test

- `make metabase-proxy-test` (also run by the CI): builds the image and checks the gate offline, against a stub of the Django provider (`metabase/tests/idp.py`, the contract above): redirect to the authorization endpoint with the scopes, nonce and PKCE; a whole login as a member of `metabase` (page and API reach Metabase) and as a non-member (403); sign-out redirect to the provider with the ID token, and not to another domain; 401 on the API; `/api/health` open; port 3000 unreachable; oauth2-proxy unprivileged and configured with the groups claim and allowed groups; refusal to start without client or allowed group; container exit when oauth2-proxy dies.
- Against the local webapp (`make up`, OIDC client registered with the redirect URI `http://localhost:4180/oauth2/callback`, your account in the group `metabase`):

  ```sh
  docker build -t metabase-oidc -f metabase/metabase.Dockerfile metabase
  docker run --rm -p 4180:8080 \
    --add-host quefairedemesdechets.localhost:host-gateway \
    -e OAUTH2_PROXY_OIDC_ISSUER_URL=http://quefairedemesdechets.localhost/oidc \
    -e OAUTH2_PROXY_CLIENT_ID=… -e OAUTH2_PROXY_CLIENT_SECRET=… \
    -e OAUTH2_PROXY_COOKIE_SECRET="$(openssl rand -hex 16)" \
    -e OAUTH2_PROXY_REDIRECT_URL=http://localhost:4180/oauth2/callback \
    -e OAUTH2_PROXY_ALLOWED_GROUPS=metabase \
    -e OAUTH2_PROXY_WHITELIST_DOMAINS=quefairedemesdechets.localhost \
    metabase-oidc
  ```

  Then open `http://localhost:4180/` (Chrome or Firefox: they keep `Secure` cookies on `http://localhost`). `--add-host` lets the container reach the local nginx under the issuer's name, which the browser reaches too.
