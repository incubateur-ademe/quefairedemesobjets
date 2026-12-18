import base64
import hashlib
import runpy
import time
from pathlib import Path
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlsplit

import pytest
from authlib.integrations.flask_client import OAuth
from flask import Flask, session
from flask_appbuilder.const import AUTH_DB, AUTH_OAUTH
import oidc_security
from oidc_security import (
    CALLBACK_PATH,
    MESSAGE_EXCHANGE_REFUSED,
    MESSAGE_INACTIVE,
    MESSAGE_NO_EMAIL,
    MESSAGE_NO_GROUP,
    MESSAGE_NOT_CREATED,
    MESSAGE_REFUSED,
    PROVIDER_NAME,
    ROLES_MAPPING,
    SCOPES,
    OidcOAuth2App,
    OidcSecurityManager,
    OidcSettings,
    oauth_provider,
    oidc_settings,
    public_redirect_uri,
    userinfo_from_claims,
)

WEBSERVER_CONFIG = (
    Path(__file__).resolve().parents[3] / "config" / "webserver_config.py"
)
ISSUER = "http://quefairedemesdechets.localhost/oidc"
CLIENT_ID = "airflow-client-id"
DISCOVERY_URL = f"{ISSUER}/.well-known/openid-configuration"
OIDC_ENV = {
    "AIRFLOW_OIDC_CLIENT_ID": CLIENT_ID,
    "AIRFLOW_OIDC_CLIENT_SECRET": "not-a-real-secret",  # pragma: allowlist secret
    "AIRFLOW_OIDC_DISCOVERY_URL": DISCOVERY_URL,
}
CLAIMS = {
    "sub": "42",
    "email": "Jean.Dupont@Example.fr",
    "email_verified": True,
    "given_name": "Jean",
    "family_name": "Dupont",
    "preferred_username": "jdupont",
    "groups": ["airflow-op", "editors"],
}


class TestOidcSettings:
    def test_off_without_variables(self):
        assert oidc_settings({}) is None

    def test_off_with_empty_variables(self):
        assert oidc_settings({name: " " for name in OIDC_ENV}) is None

    @pytest.mark.parametrize("missing", list(OIDC_ENV))
    def test_off_when_partially_set(self, missing, caplog):
        assert oidc_settings({**OIDC_ENV, missing: ""}) is None
        assert "OIDC login disabled" in caplog.text

    def test_on_when_all_set(self):
        assert oidc_settings(OIDC_ENV) == OidcSettings(
            client_id=CLIENT_ID,
            client_secret=OIDC_ENV["AIRFLOW_OIDC_CLIENT_SECRET"],
            discovery_url=DISCOVERY_URL,
        )


class TestWebserverConfig:
    def load(self, monkeypatch, environ):
        for name in OIDC_ENV:
            monkeypatch.delenv(name, raising=False)
        for name, value in environ.items():
            monkeypatch.setenv(name, value)
        config = runpy.run_path(str(WEBSERVER_CONFIG))
        # What Flask's from_pyfile keeps
        return {key: value for key, value in config.items() if key.isupper()}

    def test_toggle_off_keeps_password_login(self, monkeypatch):
        assert self.load(monkeypatch, {}) == {"AUTH_TYPE": AUTH_DB}

    def test_partial_keeps_password_login(self, monkeypatch, caplog):
        environ = {**OIDC_ENV, "AIRFLOW_OIDC_CLIENT_SECRET": ""}
        assert self.load(monkeypatch, environ) == {"AUTH_TYPE": AUTH_DB}
        assert "OIDC login disabled" in caplog.text

    def test_toggle_on_configures_the_webapp_provider(self, monkeypatch):
        config = self.load(monkeypatch, OIDC_ENV)

        assert config["AUTH_TYPE"] == AUTH_OAUTH
        assert config["SECURITY_MANAGER_CLASS"] is OidcSecurityManager
        assert config["AUTH_USER_REGISTRATION"] is True
        assert config["AUTH_USER_REGISTRATION_ROLE"] == "Public"
        assert config["AUTH_ROLES_SYNC_AT_LOGIN"] is True
        assert config["AUTH_ROLES_MAPPING"] == {
            "airflow-admin": ["Admin"],
            "airflow-op": ["Op"],
            "airflow-viewer": ["Viewer"],
        }
        [provider] = config["OAUTH_PROVIDERS"]
        assert provider["name"] == "django"
        assert provider["remote_app"]["server_metadata_url"] == DISCOVERY_URL
        assert "whitelist" not in provider


class TestOAuthProvider:
    def test_remote_app(self):
        remote_app = oauth_provider(oidc_settings(OIDC_ENV))["remote_app"]

        assert remote_app["client_cls"] is OidcOAuth2App
        assert remote_app["client_id"] == CLIENT_ID
        assert remote_app["token_endpoint_auth_method"] == "client_secret_post"
        assert remote_app["client_kwargs"] == {
            "scope": "openid email profile groups",
            "code_challenge_method": "S256",
        }


class TestUserinfoFromClaims:
    def test_mapping(self):
        assert userinfo_from_claims(CLAIMS) == {
            "username": "django_42",
            "email": "jean.dupont@example.fr",
            "first_name": "Jean",
            "last_name": "Dupont",
            "role_keys": ["airflow-op", "editors"],
        }

    def test_optional_claims(self):
        userinfo = userinfo_from_claims({"sub": "1", "email": "a@b.fr"})
        assert userinfo["first_name"] == ""
        assert userinfo["last_name"] == ""
        assert userinfo["role_keys"] == []

    @pytest.mark.parametrize("missing", ["sub", "email"])
    def test_required_claims(self, missing):
        claims = {key: value for key, value in CLAIMS.items() if key != missing}
        with pytest.raises(ValueError):
            userinfo_from_claims(claims)

    def test_groups_must_be_a_list(self):
        with pytest.raises(ValueError):
            userinfo_from_claims({**CLAIMS, "groups": "airflow-admin"})


class TestPublicRedirectUri:
    def test_from_base_url(self):
        assert (
            public_redirect_uri("https://airflow.example.fr/", "http://internal/x")
            == "https://airflow.example.fr/auth/oauth-authorized/django"
        )

    @pytest.mark.parametrize("base_url", [None, "", "/"])
    def test_falls_back_to_request_url(self, base_url):
        assert public_redirect_uri(base_url, "http://localhost:8080/x") == (
            "http://localhost:8080/x"
        )

    def test_callback_path(self):
        assert CALLBACK_PATH == "/auth/oauth-authorized/django"


@pytest.fixture
def flask_app():
    app = Flask(__name__)
    app.secret_key = "test"  # pragma: allowlist secret
    return app


@pytest.fixture
def client(flask_app):
    remote_app = oauth_provider(oidc_settings(OIDC_ENV))["remote_app"]
    client = OAuth(flask_app).register(PROVIDER_NAME, **remote_app)
    client.server_metadata.update(
        {
            "_loaded_at": time.time(),
            "issuer": ISSUER,
            "authorization_endpoint": f"{ISSUER}/authorize/",
            "token_endpoint": f"{ISSUER}/token/",
            "userinfo_endpoint": f"{ISSUER}/userinfo/",
            "jwks_uri": f"{ISSUER}/.well-known/jwks.json",
        }
    )
    return client


class TestOidcOAuth2App:
    def authorize(self, flask_app, client, monkeypatch, base_url):
        monkeypatch.setattr("oidc_security.conf.get", lambda *args, **kwargs: base_url)
        with flask_app.test_request_context():
            response = client.authorize_redirect(
                "http://internal:8080/auth/oauth-authorized/django"
            )
            state_data = next(
                value["data"]
                for key, value in session.items()
                if key.startswith(f"_state_{PROVIDER_NAME}_")
            )
        return parse_qs(urlsplit(response.location).query), state_data

    def test_authorize_redirect_uses_pkce_s256(self, flask_app, client, monkeypatch):
        params, state_data = self.authorize(
            flask_app, client, monkeypatch, "https://airflow.example.fr"
        )

        assert params["code_challenge_method"] == ["S256"]
        verifier = state_data["code_verifier"]
        expected = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        assert params["code_challenge"] == [expected]
        assert params["response_type"] == ["code"]
        assert params["client_id"] == [CLIENT_ID]
        assert params["scope"] == [SCOPES]
        assert params["nonce"] == [state_data["nonce"]]
        assert params["redirect_uri"] == [
            "https://airflow.example.fr/auth/oauth-authorized/django"
        ]

    def test_authorize_redirect_without_base_url(self, flask_app, client, monkeypatch):
        params, _ = self.authorize(flask_app, client, monkeypatch, None)
        assert params["redirect_uri"] == [
            "http://internal:8080/auth/oauth-authorized/django"
        ]


def security_manager():
    return OidcSecurityManager.__new__(OidcSecurityManager)


@pytest.fixture
def messages(monkeypatch):
    """Messages shown to the user on the login page."""
    shown = []
    monkeypatch.setattr(oidc_security, "tell_user", shown.append)
    return shown


class TestGetOAuthUserInfo:
    """The claims are those of the id_token, validated by Authlib."""

    def test_user_info(self):
        userinfo = security_manager().get_oauth_user_info(
            PROVIDER_NAME, {"userinfo": CLAIMS}
        )
        assert userinfo["username"] == "django_42"
        assert userinfo["role_keys"] == ["airflow-op", "editors"]

    def test_missing_email_is_explained(self, messages):
        with pytest.raises(ValueError):
            security_manager().get_oauth_user_info(
                PROVIDER_NAME, {"userinfo": {**CLAIMS, "email": ""}}
            )
        assert messages == [MESSAGE_NO_EMAIL]

    def test_response_without_id_token_is_refused(self):
        with pytest.raises(ValueError):
            security_manager().get_oauth_user_info(PROVIDER_NAME, {})


class Role:
    def __init__(self, name):
        self.name = name

    def __repr__(self):
        return self.name

    def __eq__(self, other):
        return self.name == other.name

    def __hash__(self):
        return hash(self.name)


class TestAuthUserOAuth:
    """FAB's role logic run against in-memory roles and users."""

    @pytest.fixture
    def manager(self, monkeypatch):
        manager = security_manager()
        roles = {name: Role(name) for name in ("Admin", "Op", "Viewer", "Public")}
        users = {}
        config = {
            "AUTH_ROLES_MAPPING": ROLES_MAPPING,
            "AUTH_USER_REGISTRATION": True,
            "AUTH_USER_REGISTRATION_ROLE": "Public",
            "AUTH_ROLES_SYNC_AT_LOGIN": True,
        }
        cls = OidcSecurityManager
        for name, key in (
            ("auth_roles_mapping", "AUTH_ROLES_MAPPING"),
            ("auth_user_registration", "AUTH_USER_REGISTRATION"),
            ("auth_user_registration_role", "AUTH_USER_REGISTRATION_ROLE"),
            ("auth_roles_sync_at_login", "AUTH_ROLES_SYNC_AT_LOGIN"),
        ):
            monkeypatch.setattr(cls, name, property(lambda self, k=key: config[k]))
        monkeypatch.setattr(
            cls, "auth_user_registration_role_jmespath", None, raising=False
        )

        def register(username, first_name, last_name, email, role):
            user = MagicMock(
                username=username, email=email, roles=list(role), is_active=True
            )
            users[username] = user
            return user

        def find_user(username=None, email=None):
            if username is not None:
                return users.get(username)
            return next((u for u in users.values() if u.email == email), None)

        def update_user(user):
            # FAB saves the row: the in-memory index follows the new username
            for key, value in list(users.items()):
                if value is user:
                    del users[key]
            users[user.username] = user

        manager.find_role = roles.get
        manager.find_user = find_user
        manager.update_user = update_user
        manager._register_user_on_login = register
        manager.update_user_auth_stat = MagicMock()
        manager.users = users
        return manager

    def login(self, manager, groups):
        userinfo = userinfo_from_claims({**CLAIMS, "groups": groups})
        return manager.auth_user_oauth(userinfo, rotate_session_id=False)

    @pytest.mark.parametrize(
        "groups, roles",
        [
            (["airflow-admin"], {"Admin", "Public"}),
            (["airflow-op", "editors"], {"Op", "Public"}),
            (["airflow-viewer"], {"Viewer", "Public"}),
            (["airflow-viewer", "airflow-op"], {"Op", "Viewer", "Public"}),
        ],
    )
    def test_roles_from_groups(self, manager, groups, roles):
        user = self.login(manager, groups)
        assert {role.name for role in user.roles} == roles

    @pytest.mark.parametrize("groups", [[], ["editors"], ["Admin"]])
    def test_no_mapped_group_refuses_the_login(self, manager, groups):
        assert self.login(manager, groups) is None
        assert manager.users == {}

    def test_roles_follow_the_groups_at_each_login(self, manager):
        self.login(manager, ["airflow-admin"])
        user = self.login(manager, ["airflow-viewer"])
        assert {role.name for role in user.roles} == {"Viewer", "Public"}

    def test_removed_groups_lock_out_an_existing_user(self, manager):
        self.login(manager, ["airflow-admin"])
        assert self.login(manager, ["editors"]) is None

    def test_absent_account_is_created_at_first_login(self, manager):
        user = self.login(manager, ["airflow-viewer"])
        assert user.username == f"django_{CLAIMS['sub']}"
        assert list(manager.users) == [user.username]

    def test_password_account_with_the_same_email_is_adopted(self, manager):
        # An account from before OIDC: FAB's unique email would make the
        # creation of the OIDC account fail
        old = MagicMock(
            username="jdoe", email=CLAIMS["email"].lower(), roles=[], is_active=True
        )
        manager.users["jdoe"] = old
        user = self.login(manager, ["airflow-admin"])
        assert user is old
        assert user.username == f"django_{CLAIMS['sub']}"
        assert {role.name for role in user.roles} == {"Admin", "Public"}
        assert list(manager.users) == [user.username]

    def test_other_oidc_account_with_the_same_email_is_not_adopted(self, manager):
        other = MagicMock(
            username="django_7", email=CLAIMS["email"].lower(), is_active=True
        )
        manager.users["django_7"] = other
        self.login(manager, ["airflow-admin"])
        assert other.username == "django_7"

    def test_inactive_account_with_the_same_email_stays_refused(self, manager):
        manager.users["jdoe"] = MagicMock(
            username="jdoe", email=CLAIMS["email"].lower(), roles=[], is_active=False
        )
        assert self.login(manager, ["airflow-admin"]) is None

    def test_no_mapped_group_is_explained(self, manager, messages):
        self.login(manager, ["editors"])
        assert messages == [MESSAGE_NO_GROUP]

    def test_inactive_account_is_explained(self, manager, messages):
        self.login(manager, ["airflow-admin"])
        next(iter(manager.users.values())).is_active = False
        assert self.login(manager, ["airflow-admin"]) is None
        assert messages == [MESSAGE_INACTIVE]

    def test_failed_creation_is_explained(self, manager, messages):
        manager._register_user_on_login = lambda **kwargs: None
        assert self.login(manager, ["airflow-admin"]) is None
        assert messages == [MESSAGE_NOT_CREATED]

    def test_successful_login_shows_nothing(self, manager, messages):
        assert self.login(manager, ["airflow-admin"]) is not None
        assert messages == []


def test_generic_refusal_message_is_replaced():
    assert OidcSecurityManager.authoauthview.invalid_login_message == MESSAGE_REFUSED


def test_refused_code_exchange_is_explained(monkeypatch, messages):
    from authlib.integrations.base_client import OAuthError
    from authlib.integrations.flask_client import FlaskOAuth2App

    def refuse(self, **kwargs):
        raise OAuthError(error="invalid_client")

    monkeypatch.setattr(FlaskOAuth2App, "authorize_access_token", refuse)
    app = OidcOAuth2App.__new__(OidcOAuth2App)
    with pytest.raises(OAuthError):
        app.authorize_access_token()
    assert messages == [MESSAGE_EXCHANGE_REFUSED.format(error="invalid_client")]
