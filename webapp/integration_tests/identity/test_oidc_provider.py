"""The OpenID Connect provider, as Airflow and Metabase use it."""

import json
from base64 import b64encode, urlsafe_b64encode
from hashlib import sha256
from urllib.parse import parse_qs, urlencode, urlparse

import pytest
from django.conf import settings
from django.contrib.auth.models import Group
from django.core.management import call_command
from django_otp.plugins.otp_totp.models import TOTPDevice
from jwcrypto.jwk import JWK
from jwcrypto.jwt import JWT
from oauth2_provider.models import get_application_model

pytestmark = pytest.mark.django_db

CLIENT_ID = "airflow"
CLIENT_SECRET = "secret-de-test"  # pragma: allowlist secret
REDIRECT_URI = "http://localhost:8080/auth/oauth-authorized/django"
POST_LOGOUT_REDIRECT_URI = "http://localhost:8080/"
CODE_VERIFIER = "v" * 64
SCOPE = "openid email profile groups"


def code_challenge(verifier: str) -> str:
    return urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=")


def basic_auth(client_id=CLIENT_ID, secret=CLIENT_SECRET) -> str:
    return "Basic " + b64encode(f"{client_id}:{secret}".encode()).decode()


def decode_id_token(id_token: str) -> dict:
    key = JWK.from_pem(settings.OAUTH2_PROVIDER["OIDC_RSA_PRIVATE_KEY"].encode())
    token = JWT(jwt=id_token, key=key, algs=["RS256"])
    return json.loads(token.claims)


@pytest.fixture
def application(monkeypatch):
    monkeypatch.setenv("OIDC_CLIENT_AIRFLOW_SECRET", CLIENT_SECRET)
    monkeypatch.setenv("OIDC_CLIENT_AIRFLOW_REDIRECT_URIS", REDIRECT_URI)
    monkeypatch.setenv(
        "OIDC_CLIENT_AIRFLOW_POST_LOGOUT_REDIRECT_URIS", POST_LOGOUT_REDIRECT_URI
    )
    call_command("register_oidc_clients")
    return get_application_model().objects.get(client_id=CLIENT_ID)


def authorize(client, **params):
    query = {
        "response_type": "code",
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "scope": SCOPE,
        "state": "etat",
        "nonce": "nonce",
        "code_challenge": code_challenge(CODE_VERIFIER),
        "code_challenge_method": "S256",
        **params,
    }
    return client.get(f"/oidc/authorize/?{urlencode(query)}")


def redirect_params(response) -> dict:
    assert response.status_code == 302, response.content
    location = urlparse(response["Location"])
    return {key: values[0] for key, values in parse_qs(location.query).items()}


def get_code(client) -> str:
    response = authorize(client)
    assert response["Location"].startswith(REDIRECT_URI)
    params = redirect_params(response)
    assert params["state"] == "etat"
    return params["code"]


def exchange(client, code, data=None, **headers):
    return client.post(
        "/oidc/token/",
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "code_verifier": CODE_VERIFIER,
            **(data or {}),
        },
        **headers,
    )


@pytest.fixture
def logged_in(client, user, otp_required, mark_verified):
    client.force_login(user)
    mark_verified(client, user)
    return client


@pytest.fixture
def tokens(logged_in, application):
    response = exchange(logged_in, get_code(logged_in), HTTP_AUTHORIZATION=basic_auth())
    assert response.status_code == 200, response.content
    return response.json()


EXPECTED_CLAIMS = {
    "email": "camille@example.org",
    "email_verified": True,
    "given_name": "Camille",
    "family_name": "Dupont",
    "preferred_username": "camille",
    "groups": ["airflow-op"],
}


class TestDiscovery:
    def test_issuer_and_endpoints_derive_from_base_url(self, client):
        # Another Host and plain http, as behind the platform's proxy: the
        # document does not change.
        response = client.get(
            "/oidc/.well-known/openid-configuration", HTTP_HOST="localhost"
        )
        assert response.status_code == 200
        data = response.json()
        issuer = f"{settings.BASE_URL.rstrip('/')}/oidc"
        assert data["issuer"] == issuer
        for endpoint in (
            "authorization_endpoint",
            "token_endpoint",
            "userinfo_endpoint",
            "jwks_uri",
            "end_session_endpoint",
        ):
            assert data[endpoint].startswith(issuer + "/"), endpoint

    def test_advertises_the_contract(self, client):
        data = client.get("/oidc/.well-known/openid-configuration").json()
        assert data["authorization_endpoint"].endswith("/oidc/authorize/")
        assert data["code_challenge_methods_supported"] == ["S256"]
        assert set(data["token_endpoint_auth_methods_supported"]) == {
            "client_secret_basic",
            "client_secret_post",
        }
        assert "RS256" in data["id_token_signing_alg_values_supported"]
        assert set(data["scopes_supported"]) == {"openid", "email", "profile", "groups"}
        assert {"sub", "email", "groups", "preferred_username"} <= set(
            data["claims_supported"]
        )

    def test_is_never_cached(self, client):
        response = client.get("/oidc/.well-known/openid-configuration")
        assert "no-store" in response["Cache-Control"]

    def test_jwks_publishes_the_signing_key(self, client):
        keys = client.get("/oidc/.well-known/jwks.json").json()["keys"]
        assert [key["alg"] for key in keys] == ["RS256"]


class TestAuthorizationCodeFlow:
    def test_id_token_carries_the_contract_claims(self, tokens, user):
        claims = decode_id_token(tokens["id_token"])
        assert claims["iss"] == settings.OAUTH2_PROVIDER["OIDC_ISS_ENDPOINT"]
        assert claims["aud"] == CLIENT_ID
        assert claims["nonce"] == "nonce"
        assert claims["sub"] == str(user.pk)
        assert claims.items() >= EXPECTED_CLAIMS.items()

    def test_userinfo_is_plain_json_with_the_same_claims(self, client, tokens, user):
        response = client.get(
            "/oidc/userinfo/", HTTP_AUTHORIZATION=f"Bearer {tokens['access_token']}"
        )
        assert response.status_code == 200
        assert response["Content-Type"].startswith("application/json")
        assert "no-store" in response["Cache-Control"]
        userinfo = response.json()
        assert userinfo["sub"] == decode_id_token(tokens["id_token"])["sub"]
        assert userinfo.items() >= EXPECTED_CLAIMS.items()

    def test_client_secret_post(self, logged_in, application):
        response = exchange(
            logged_in,
            get_code(logged_in),
            data={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET},
        )
        assert response.status_code == 200, response.content
        assert "id_token" in response.json()

    def test_wrong_secret_is_refused(self, logged_in, application):
        response = exchange(
            logged_in,
            get_code(logged_in),
            HTTP_AUTHORIZATION=basic_auth(secret="mauvais"),
        )
        assert response.status_code == 401

    def test_pkce_is_required(self, logged_in, application):
        params = redirect_params(
            authorize(logged_in, code_challenge="", code_challenge_method="")
        )
        assert params["error"] == "invalid_request"
        assert "code" not in params

    def test_plain_pkce_is_refused(self, logged_in, application):
        params = redirect_params(
            authorize(
                logged_in,
                code_challenge=CODE_VERIFIER,
                code_challenge_method="plain",
            )
        )
        assert "error" in params
        assert "code" not in params

    def test_wrong_code_verifier_is_refused(self, logged_in, application):
        response = logged_in.post(
            "/oidc/token/",
            {
                "grant_type": "authorization_code",
                "code": get_code(logged_in),
                "redirect_uri": REDIRECT_URI,
                "code_verifier": "w" * 64,
            },
            HTTP_AUTHORIZATION=basic_auth(),
        )
        assert response.status_code == 400
        assert response.json()["error"] == "invalid_grant"

    def test_unknown_redirect_uri_is_refused(self, logged_in, application):
        response = authorize(logged_in, redirect_uri="https://evil.example/cb")
        assert response.status_code == 400


class TestWhoGetsACode:
    def test_anonymous_user_goes_to_the_wagtail_login(self, client, application):
        response = authorize(client)
        assert response.status_code == 302
        assert response["Location"].startswith("/cms/login/?next=/oidc/authorize/")

    def test_tool_user_without_device_goes_to_enrolment(
        self, client, user, application, otp_required
    ):
        # The tool groups have access to the Wagtail admin: the sites-conformes
        # middleware sends them to the second factor.
        client.force_login(user)
        response = authorize(client)
        assert response.status_code == 302
        assert response["Location"].startswith(
            "/cms/2fa/devices/new?next=/oidc/authorize/"
        )

    def test_tool_user_with_a_device_goes_to_verify(
        self, client, user, application, otp_required
    ):
        TOTPDevice.objects.create(user=user, name="app", confirmed=True)
        client.force_login(user)
        response = authorize(client)
        assert response["Location"].startswith("/cms/2fa/auth?next=/oidc/authorize/")

    def test_unverified_user_without_admin_access_is_refused(
        self, client, django_user_model, application, otp_required
    ):
        # Ignored by the wagtail-2fa middleware, refused by the view.
        client.force_login(django_user_model.objects.create_user("sans-groupe"))
        assert authorize(client).status_code == 403

    def test_inactive_user_gets_no_code(self, logged_in, user, application):
        user.is_active = False
        user.save()
        response = authorize(logged_in)
        assert response.status_code == 302
        assert not response["Location"].startswith(REDIRECT_URI)
        assert response["Location"].startswith("/cms/login/")

    def test_login_then_second_factor_then_code(
        self, client, user, password, application, otp_required, current_totp
    ):
        """The whole browser journey: authorize, Wagtail login, wagtail-2fa,
        back to authorize, code."""
        device = TOTPDevice.objects.create(user=user, name="app", confirmed=True)

        login_url = authorize(client)["Location"]
        response = client.post(login_url, {"username": "camille", "password": password})
        authorize_url = response["Location"]
        assert authorize_url.startswith("/oidc/authorize/?")

        verify_url = client.get(authorize_url)["Location"]
        assert verify_url.startswith("/cms/2fa/auth?next=")
        response = client.post(verify_url, {"otp_token": current_totp(device)})
        assert response["Location"] == authorize_url

        response = client.get(authorize_url)
        assert response["Location"].startswith(REDIRECT_URI)
        assert "code" in redirect_params(response)


class TestRefresh:
    def refresh(self, client, refresh_token):
        return client.post(
            "/oidc/token/",
            {"grant_type": "refresh_token", "refresh_token": refresh_token},
            HTTP_AUTHORIZATION=basic_auth(),
        )

    def test_refresh_returns_a_new_id_token_with_current_groups(
        self, client, tokens, user
    ):
        user.groups.add(Group.objects.get(name="metabase"))
        response = self.refresh(client, tokens["refresh_token"])
        assert response.status_code == 200, response.content
        refreshed = response.json()
        assert refreshed["id_token"] != tokens["id_token"]
        claims = decode_id_token(refreshed["id_token"])
        assert claims["groups"] == ["airflow-op", "metabase"]
        assert claims["sub"] == str(user.pk)
        assert claims["email"] == "camille@example.org"

    def test_parallel_refreshes_of_the_same_token_succeed(self, client, tokens):
        assert self.refresh(client, tokens["refresh_token"]).status_code == 200
        assert self.refresh(client, tokens["refresh_token"]).status_code == 200

    def test_refresh_of_an_inactive_user_fails(self, client, tokens, user):
        user.is_active = False
        user.save()
        response = self.refresh(client, tokens["refresh_token"])
        assert response.status_code == 400
        assert response.json()["error"] == "invalid_grant"

    def test_userinfo_of_an_inactive_user_fails(self, client, tokens, user):
        user.is_active = False
        user.save()
        response = client.get(
            "/oidc/userinfo/", HTTP_AUTHORIZATION=f"Bearer {tokens['access_token']}"
        )
        assert response.status_code == 401

    def test_token_lifetimes(self, tokens):
        assert 300 < tokens["expires_in"] <= 600
        assert settings.OAUTH2_PROVIDER["REFRESH_TOKEN_EXPIRE_SECONDS"] >= 12 * 3600


class TestLogout:
    def test_rp_initiated_logout_redirects_and_ends_the_session(
        self, logged_in, tokens
    ):
        response = logged_in.get(
            "/oidc/logout/?"
            + urlencode(
                {
                    "id_token_hint": tokens["id_token"],
                    "post_logout_redirect_uri": POST_LOGOUT_REDIRECT_URI,
                    "state": "s",
                }
            )
        )
        assert response.status_code == 302
        assert response["Location"].startswith(POST_LOGOUT_REDIRECT_URI)
        assert "_auth_user_id" not in logged_in.session

    def test_unregistered_post_logout_redirect_is_refused(self, logged_in, tokens):
        response = logged_in.get(
            "/oidc/logout/?"
            + urlencode(
                {
                    "id_token_hint": tokens["id_token"],
                    "post_logout_redirect_uri": "https://evil.example/",
                }
            )
        )
        assert response.status_code == 400


class TestRegisterClients:
    def test_is_idempotent(self, application, monkeypatch):
        call_command("register_oidc_clients")
        apps = get_application_model().objects.filter(client_id=CLIENT_ID)
        assert apps.count() == 1
        app = apps.get()
        assert app.skip_authorization
        assert app.algorithm == "RS256"
        assert app.client_type == "confidential"
        assert app.redirect_uris == REDIRECT_URI
        assert app.post_logout_redirect_uris == POST_LOGOUT_REDIRECT_URI
        # Hashed, not stored as given
        assert app.client_secret != CLIENT_SECRET

    def test_skips_a_client_without_secret(self, monkeypatch, settings):
        monkeypatch.delenv("OIDC_CLIENT_METABASE_SECRET", raising=False)
        call_command("register_oidc_clients")
        assert not get_application_model().objects.filter(client_id="metabase")

    def test_default_uris_keep_http_only_in_debug(self, monkeypatch, settings):
        monkeypatch.setenv("OIDC_CLIENT_METABASE_SECRET", "s")
        settings.DEBUG = False
        call_command("register_oidc_clients")
        app = get_application_model().objects.get(client_id="metabase")
        assert app.redirect_uris == (
            "https://metabase.quefairedemesobjets.ademe.fr/oauth2/callback"
        )
        assert app.post_logout_redirect_uris == (
            "https://metabase.quefairedemesobjets.ademe.fr/"
        )


def test_tool_groups_exist_with_wagtail_admin_access():
    groups = Group.objects.filter(
        name__in=["metabase", "airflow-admin", "airflow-op", "airflow-viewer"],
        permissions__codename="access_admin",
    )
    assert groups.count() == 4
