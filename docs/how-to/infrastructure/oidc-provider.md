# OpenID Connect provider: clients and signing key

The webapp is the identity provider of Airflow and Metabase: they log their users in through it, with the Wagtail (sites-conformes) login and its second factor (wagtail-2fa, TOTP). This page covers what an administrator does: configure an environment, register the clients, rotate the signing key.

> **See also**: [Authentication](../../reference/security/authentication.md), [Secrets](../../reference/security/secrets.md), [Onboarding & offboarding](../team/onboarding-offboarding.md).

## What the clients see

| Item        | Value                                                                                                                                                                 |
| ----------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Issuer      | `${BASE_URL}/oidc`, e.g. `https://quefairedemesdechets.ademe.fr/oidc`                                                                                                 |
| Discovery   | `${BASE_URL}/oidc/.well-known/openid-configuration`                                                                                                                   |
| Flow        | Authorization code, PKCE `S256` required, confidential client                                                                                                         |
| Client auth | `client_secret_basic` or `client_secret_post`                                                                                                                         |
| id_token    | Signed `RS256`                                                                                                                                                        |
| Scopes      | `openid email profile groups`                                                                                                                                         |
| Claims      | `sub` (user id), `email`, `email_verified`, `given_name`, `family_name`, `preferred_username`, `groups` (list of Django group names), in the id_token and in userinfo |
| Lifetimes   | Access token and id_token 10 min, refresh token 24 h (rotated, 2 min grace period)                                                                                    |
| Logout      | `end_session_endpoint` (`/oidc/logout/`), with `id_token_hint` and a registered `post_logout_redirect_uri`                                                            |

The issuer and every endpoint derive from `BASE_URL`, never from the request: the document is the same whatever the Host or scheme behind a proxy.

A code is only issued to an **active** user who has passed the **second factor** in the current session (`WAGTAIL_2FA_REQUIRED`, on by default). A deactivated user can no longer exchange a code, refresh a token or read userinfo.

The browser goes: `/oidc/authorize/` → Wagtail login `/cms/login/` → second factor `/cms/2fa/auth` → back to `/oidc/authorize/` → client. On the very first login the user enrols an authenticator app at `/cms/2fa/devices/new` instead, lands on their device list, and opens the tool again.

Groups used by the clients, created by a migration (`identity/migrations/0001_create_tool_groups.py`). They also grant `wagtailadmin.access_admin` (`0002`): their members log in and enrol their second factor in the Wagtail admin, where they see an empty dashboard.

| Group            | Effect                 |
| ---------------- | ---------------------- |
| `metabase`       | May log in to Metabase |
| `airflow-admin`  | Airflow role `Admin`   |
| `airflow-op`     | Airflow role `Op`      |
| `airflow-viewer` | Airflow role `Viewer`  |

## Environment variables

Secrets go in the `webapp_container` secret of the environment (`make -C infrastructure secrets-push ENV=<env> STACK=webapp_container`, see [Provisioning](../../reference/infrastructure/provisioning.md#configuration)), and in the vault. Empty values are left out of the container.

| Variable                                       | Secret | Purpose                                                                                         |
| ---------------------------------------------- | ------ | ----------------------------------------------------------------------------------------------- |
| `OIDC_RSA_PRIVATE_KEY`                         | yes    | Key signing the id_tokens. Without it the OIDC endpoints answer 404.                            |
| `OIDC_RSA_PRIVATE_KEY_PREVIOUS`                | yes    | Previous key during a rotation, still published in the JWKS                                     |
| `OIDC_CLIENT_AIRFLOW_SECRET`                   | yes    | Secret of the `airflow` client, also set on the Airflow side                                    |
| `OIDC_CLIENT_METABASE_SECRET`                  | yes    | Secret of the `metabase` client, also set on the oauth2-proxy side                              |
| `OIDC_CLIENT_<NAME>_ID`                        | no     | Client id, `airflow` / `metabase` by default                                                    |
| `OIDC_CLIENT_<NAME>_REDIRECT_URIS`             | no     | Space-separated. Set per environment in `_envcommon/webapp_container.hcl`                       |
| `OIDC_CLIENT_<NAME>_POST_LOGOUT_REDIRECT_URIS` | no     | Space-separated. Same                                                                           |
| `WAGTAIL_2FA_REQUIRED`                         | no     | `True` by default. `False` only locally, or as a break-glass (second factor no longer required) |

Without `*_REDIRECT_URIS`, the command registers the defaults of `identity/management/commands/register_oidc_clients.py`, keeping the `http://localhost` ones only when `DEBUG` is on.

## Generate the signing key

```sh
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out oidc.pem
```

Put the content of `oidc.pem` in `OIDC_RSA_PRIVATE_KEY` (newlines kept, or written `\n` on one line), save it in the vault, then delete the file. Locally, without the variable, a throwaway key is generated at each start: set it in the root `.env` to keep the local clients' sessions across restarts.

## Register the clients

```sh
openssl rand -hex 32   # one secret per client
```

Hex, not base64: a client using `client_secret_basic` without URL-encoding the secret (Authlib does not) is refused when the secret contains `+`, `/` or `=`.

1. Put the secret in `OIDC_CLIENT_<NAME>_SECRET` of the webapp and on the client side (Airflow, oauth2-proxy of Metabase).
2. Deploy. `bin/post_deploy` runs `python manage.py register_oidc_clients`, which creates or updates each client whose secret is set: confidential, authorization code, `RS256`, no consent screen. It is idempotent; a client without a secret is skipped.

Locally: set the variables in the root `.env`, then `docker compose run --rm webapp python manage.py register_oidc_clients`.

To rotate a client secret, change it on both sides and deploy: the previous secret stops working as soon as the command has run.

The clients show in Django admin, _Django OAuth Toolkit_ → _Applications_; tokens can be revoked there.

## Rotate the signing key

Clients fetch the JWKS (`/oidc/.well-known/jwks.json`) to check the id_tokens: a key must stay published while tokens it signed may still be checked.

1. Generate a new key (above).
2. Set `OIDC_RSA_PRIVATE_KEY_PREVIOUS` to the current key and `OIDC_RSA_PRIVATE_KEY` to the new one. Deploy: new tokens are signed with the new key, the JWKS publishes both.
3. After at least the id_token lifetime plus the clients' JWKS cache (a day is plenty), empty `OIDC_RSA_PRIVATE_KEY_PREVIOUS` and deploy.
4. Update the vault.

If the key leaked, skip the waiting: replace it without keeping it as previous, deploy, and expect every user to log in again.

## Second factor

It is wagtail-2fa's, as for the Wagtail admin (see [Authentication](../../reference/security/authentication.md#connexion-et-second-facteur)):

- First login: enrolment of an authenticator app (QR code) in the Wagtail admin.
- A user who lost their phone: an administrator removes their device from Wagtail, _Users_ → _Manage 2FA_. They enrol a new app at their next login.
