"""OpenID Connect login for the Airflow UI against the Django webapp.

Read by ``webserver_config.py``. Airflow puts ``$AIRFLOW_HOME/config`` on
``sys.path``, so this module is importable as ``oidc_security``.

The login is switched on by the environment: with ``AIRFLOW_OIDC_CLIENT_ID``,
``AIRFLOW_OIDC_CLIENT_SECRET`` and ``AIRFLOW_OIDC_DISCOVERY_URL`` all set, the UI
logs in through the webapp, which is the OpenID provider (with its own 2FA);
otherwise it keeps the password login (``AUTH_DB``).

The webapp is the source of truth for the access: the Airflow roles come from
the Django groups of the user at each login (``ROLES_MAPPING``), and a user
without any of these groups cannot log in.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from airflow.configuration import conf
from airflow.providers.fab.auth_manager.security_manager.override import (
    FabAirflowSecurityManagerOverride,
)
from airflow.providers.fab.auth_manager.views.auth_oauth import CustomAuthOAuthView
from authlib.integrations.base_client import OAuthError
from authlib.integrations.flask_client import FlaskOAuth2App
from flask import flash, has_request_context

log = logging.getLogger(__name__)

PROVIDER_NAME = "django"
# Path of the callback under the Airflow base URL: Airflow 3 mounts the FAB
# Flask views under /auth, and AuthOAuthView exposes /oauth-authorized/<provider>
CALLBACK_PATH = f"/auth/oauth-authorized/{PROVIDER_NAME}"
SCOPES = "openid email profile groups"
# Django group -> Airflow roles
ROLES_MAPPING = {
    "airflow-admin": ["Admin"],
    "airflow-op": ["Op"],
    "airflow-viewer": ["Viewer"],
}
# Added to the mapped roles by FAB; grants nothing on its own
REGISTRATION_ROLE = "Public"

# Shown on the login page when a login is refused, in French like the webapp
GROUPS_HINT = ", ".join(f"« {group} »" for group in ROLES_MAPPING)
MESSAGE_NO_GROUP = (
    "Accès refusé : votre compte n'a aucun des groupes "
    f"{GROUPS_HINT}. Demandez-en un à un administrateur "
    "(webapp, Wagtail → Utilisateurs)."
)
MESSAGE_NO_EMAIL = (
    "Accès refusé : votre compte n'a pas d'adresse e-mail dans la webapp. "
    "Demandez à un administrateur de la renseigner (Wagtail → Utilisateurs)."
)
MESSAGE_INACTIVE = (
    "Accès refusé : votre compte Airflow est désactivé. "
    "Contactez un administrateur d'Airflow."
)
MESSAGE_NOT_CREATED = (
    "Votre compte Airflow n'a pas pu être créé. "
    "Contactez un administrateur d'Airflow."
)
MESSAGE_REFUSED = "Connexion à Airflow refusée."
MESSAGE_EXCHANGE_REFUSED = (
    "La webapp a refusé la connexion d'Airflow ({error}). "
    "Contactez un administrateur : le client OIDC d'Airflow est sans doute "
    "mal configuré."
)


def tell_user(message: str) -> None:
    """Show a message on the login page (no-op outside a request)."""
    if has_request_context():
        flash(message, "warning")


@dataclass(frozen=True)
class OidcSettings:
    client_id: str
    client_secret: str
    discovery_url: str


def oidc_settings(environ: Mapping[str, str] = os.environ) -> OidcSettings | None:
    """Return the OIDC settings, or None when the login is switched off.

    A partial configuration switches it off too, with an error in the logs: the
    password login stays available rather than a login that cannot work.
    """
    client_id = environ.get("AIRFLOW_OIDC_CLIENT_ID", "").strip()
    client_secret = environ.get("AIRFLOW_OIDC_CLIENT_SECRET", "").strip()
    discovery_url = environ.get("AIRFLOW_OIDC_DISCOVERY_URL", "").strip()
    values = (client_id, client_secret, discovery_url)
    if not any(values):
        return None
    if not all(values):
        log.error(
            "OIDC login disabled: AIRFLOW_OIDC_CLIENT_ID, AIRFLOW_OIDC_CLIENT_SECRET "
            "and AIRFLOW_OIDC_DISCOVERY_URL must all be set. Falling back to the "
            "password login."
        )
        return None
    return OidcSettings(
        client_id=client_id,
        client_secret=client_secret,
        discovery_url=discovery_url,
    )


def oauth_provider(settings: OidcSettings) -> dict[str, Any]:
    """Entry of the FAB ``OAUTH_PROVIDERS`` list for the webapp."""
    return {
        "name": PROVIDER_NAME,
        "icon": "fa-user-circle",
        "token_key": "access_token",
        "remote_app": {
            "client_cls": OidcOAuth2App,
            "client_id": settings.client_id,
            "client_secret": settings.client_secret,
            "server_metadata_url": settings.discovery_url,
            # Not client_secret_basic: Authlib does not URL-encode the secret in
            # the Basic header (RFC 6749 2.3.1) and the webapp decodes it, so a
            # "+" in the secret would be refused.
            "token_endpoint_auth_method": "client_secret_post",
            # PKCE, required by the webapp
            "client_kwargs": {"scope": SCOPES, "code_challenge_method": "S256"},
        },
    }


def userinfo_from_claims(claims: Mapping[str, Any]) -> dict[str, Any]:
    """Map the OIDC claims to the FAB user fields.

    The username is built from ``sub`` (the Django user pk), never from the
    email: the email can change in Django without creating a second Airflow
    account, and no OIDC user can collide with a local (password) account.
    """
    sub = claims.get("sub")
    email = claims.get("email")
    if not sub or not email:
        raise ValueError("OIDC userinfo lacks sub or email")
    groups = claims.get("groups") or []
    if not isinstance(groups, list):
        raise ValueError("OIDC userinfo groups is not a list")
    return {
        "username": f"{PROVIDER_NAME}_{sub}",
        "email": str(email).strip().lower(),
        "first_name": claims.get("given_name") or "",
        "last_name": claims.get("family_name") or "",
        "role_keys": [str(group) for group in groups],
    }


def public_redirect_uri(base_url: str | None, fallback: str | None) -> str | None:
    """Callback URL sent to the provider.

    The provider compares it with the registered one. Built from
    ``[api] base_url`` when it is an absolute URL, rather than from the request,
    which may carry the internal scheme or host behind the proxy.
    """
    if base_url and urlsplit(base_url).scheme in ("http", "https"):
        return base_url.rstrip("/") + CALLBACK_PATH
    return fallback


class OidcOAuth2App(FlaskOAuth2App):
    """Authlib Flask client that sends the public callback URL."""

    def authorize_redirect(self, redirect_uri=None, **kwargs):
        redirect_uri = public_redirect_uri(
            conf.get("api", "base_url", fallback=None), redirect_uri
        )
        return super().authorize_redirect(redirect_uri, **kwargs)

    def authorize_access_token(self, **kwargs):
        try:
            return super().authorize_access_token(**kwargs)
        except OAuthError as error:
            # FAB only says "The request to sign in was denied."
            log.error("OIDC code exchange refused: %s", error)
            tell_user(MESSAGE_EXCHANGE_REFUSED.format(error=error.error))
            raise


class OidcAuthOAuthView(CustomAuthOAuthView):
    # FAB adds it after the precise message of OidcSecurityManager, if any
    invalid_login_message = MESSAGE_REFUSED


class OidcSecurityManager(FabAirflowSecurityManagerOverride):
    """FAB security manager that reads the user and their groups from the webapp."""

    authoauthview = OidcAuthOAuthView

    def get_oauth_user_info(self, provider: str, resp: dict[str, Any]):
        if provider != PROVIDER_NAME:
            return super().get_oauth_user_info(provider, resp)
        claims = self.oauth_remotes[provider].userinfo()
        # Authlib has validated the id_token (signature, iss, aud, nonce) and
        # put its claims in resp["userinfo"]: both must be about the same user
        id_token_claims = resp.get("userinfo") or {}
        if not id_token_claims.get("sub") or (
            str(id_token_claims["sub"]) != str(claims.get("sub"))
        ):
            raise ValueError("OIDC userinfo sub differs from the id_token")
        if not claims.get("email"):
            tell_user(MESSAGE_NO_EMAIL)
        return userinfo_from_claims(claims)

    def auth_user_oauth(self, userinfo, rotate_session_id=True):
        """Refuse the login of a user without any mapped group.

        FAB would let them in with the registration role only; refusing keeps
        accounts without access out of the database, and locks out at their next
        login a user whose groups were removed in Django.
        """
        role_keys = set(userinfo.get("role_keys") or [])
        if not role_keys & set(self.auth_roles_mapping):
            log.warning(
                "OIDC login refused for %s: none of the groups %s",
                userinfo.get("username"),
                ", ".join(sorted(self.auth_roles_mapping)),
            )
            tell_user(MESSAGE_NO_GROUP)
            return None
        self._adopt_account_with_same_email(userinfo)
        existing = self.find_user(username=userinfo["username"])
        user = super().auth_user_oauth(userinfo, rotate_session_id)
        if user is None:
            if existing is not None and not existing.is_active:
                log.warning("OIDC login refused for %s: inactive", existing.username)
                tell_user(MESSAGE_INACTIVE)
            elif existing is None:
                tell_user(MESSAGE_NOT_CREATED)
        return user

    def _adopt_account_with_same_email(self, userinfo) -> None:
        """Give an existing account with the same email (a password account
        from before OIDC) the OIDC username.

        FAB looks users up by username and the email is unique: without this,
        creating the OIDC account fails and the login is refused. The email
        comes from the webapp, where accounts are created by admins.
        """
        username, email = userinfo["username"], userinfo.get("email")
        if not email or self.find_user(username=username):
            return
        user = self.find_user(email=email)
        if user is None:
            return
        log.info("OIDC login: account %s renamed to %s", user.username, username)
        user.username = username
        self.update_user(user)
