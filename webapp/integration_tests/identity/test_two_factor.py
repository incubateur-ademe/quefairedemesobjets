"""Login followed by the second factor on every back-office."""

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django_otp.plugins.otp_static.models import StaticDevice
from django_otp.plugins.otp_totp.models import TOTPDevice

pytestmark = pytest.mark.django_db

PASSWORD = "un-mot-de-passe-de-test"  # pragma: allowlist secret

PROTECTED_PATHS = ["/admin/", "/cms/", "/data/revue/", "/iframe/configurateur"]


def login(client, username, next_url="/admin/"):
    return client.post(
        f"/auth/login/?next={next_url}",
        {"username": username, "password": PASSWORD, "next": next_url},
    )


@pytest.mark.parametrize("path", PROTECTED_PATHS)
def test_back_office_requires_the_second_factor(client, staff_user, otp_required, path):
    client.force_login(staff_user)
    response = client.get(path)
    assert response.status_code == 302
    assert response["Location"].startswith(f"/auth/2fa/setup/?next={path}")


@pytest.mark.parametrize("path", ["/admin/", "/cms/"])
def test_back_office_opens_once_verified(
    client, staff_user, otp_required, mark_verified, path
):
    client.force_login(staff_user)
    mark_verified(client, staff_user)
    assert client.get(path).status_code == 200


def test_public_site_does_not_ask_for_the_second_factor(
    client, staff_user, otp_required
):
    client.force_login(staff_user)
    assert client.get("/robots.txt").status_code == 200


def test_back_office_without_otp_required(client, staff_user):
    client.force_login(staff_user)
    assert client.get("/admin/").status_code == 200


@pytest.mark.parametrize(
    "path, login_path",
    [
        ("/admin/login/", "/auth/login/?next=%2Fadmin%2F"),
        ("/cms/login/?next=/cms/pages/", "/auth/login/?next=%2Fcms%2Fpages%2F"),
        ("/cms/", "/auth/login/?next=/cms/"),
        ("/admin/", "/admin/login/?next=/admin/"),
    ],
)
def test_one_login_for_every_back_office(client, path, login_path):
    response = client.get(path)
    assert response.status_code == 302
    assert response["Location"] == login_path


def test_first_login_enrols_an_authenticator_app(
    client, staff_user, otp_required, current_totp
):
    response = login(client, "admin-test")
    assert response["Location"] == "/auth/2fa/?next=%2Fadmin%2F"
    response = client.get(response["Location"])
    assert response["Location"] == "/auth/2fa/setup/?next=%2Fadmin%2F"

    response = client.get(response["Location"])
    assert response.status_code == 200
    assert "data:image/svg+xml;base64," in response.text
    # Still the back-office's door
    assert client.get("/admin/").status_code == 302

    device = TOTPDevice.objects.get(user=staff_user, confirmed=False)
    response = client.post("/auth/2fa/setup/", {"token": "000000", "next": "/admin/"})
    assert "Code invalide" in response.text
    # A wrong code delays the next attempt (django-otp throttling).
    device.throttle_reset()

    response = client.post(
        "/auth/2fa/setup/", {"token": current_totp(device), "next": "/admin/"}
    )
    assert response.status_code == 200
    codes = response.context["codes"]
    assert len(codes) == 10
    device.refresh_from_db()
    assert device.confirmed
    assert client.get("/admin/").status_code == 200


def test_next_login_asks_for_a_code_again(client, staff_user, otp_required):
    TOTPDevice.objects.create(user=staff_user, name="app", confirmed=True)
    static = StaticDevice.objects.create(user=staff_user, name="backup")
    static.token_set.create(token="secours1")

    login(client, "admin-test")
    assert client.get("/admin/").status_code == 302

    response = client.post("/auth/2fa/", {"token": "mauvais", "next": "/admin/"})
    assert "Code invalide" in response.text
    # A wrong code delays the next attempt (django-otp throttling).
    static.refresh_from_db()
    static.throttle_reset()

    response = client.post("/auth/2fa/", {"token": "secours1", "next": "/admin/"})
    assert response["Location"] == "/admin/"
    assert client.get("/admin/").status_code == 200
    # A backup code works once
    assert not static.token_set.exists()

    # Logging in again, even in the same session, asks again.
    login(client, "admin-test")
    assert client.get("/admin/").status_code == 302


def test_setup_is_closed_to_an_account_that_has_a_device(
    client, staff_user, otp_required
):
    TOTPDevice.objects.create(user=staff_user, name="app", confirmed=True)
    client.force_login(staff_user)
    response = client.get("/auth/2fa/setup/?next=/admin/")
    assert response["Location"] == "/auth/2fa/?next=%2Fadmin%2F"


def test_next_must_stay_on_the_site(client, staff_user, otp_required):
    static = StaticDevice.objects.create(user=staff_user, name="backup")
    static.token_set.create(token="secours1")
    client.force_login(staff_user)
    response = client.post(
        "/auth/2fa/", {"token": "secours1", "next": "https://evil.example/"}
    )
    assert response["Location"] == "/admin/"


def test_reset_2fa_command(client, staff_user, otp_required, mark_verified):
    client.force_login(staff_user)
    mark_verified(client, staff_user)
    StaticDevice.objects.create(user=staff_user, name="backup")

    call_command("reset_2fa", "admin-test")

    assert not TOTPDevice.objects.filter(user=staff_user).exists()
    assert not StaticDevice.objects.filter(user=staff_user).exists()
    # The session verified with the deleted device must enrol again.
    assert client.get("/admin/")["Location"].startswith("/auth/2fa/setup/")


def test_reset_2fa_admin_action(client, staff_user, mark_verified):
    other = get_user_model().objects.create_user("autre")
    TOTPDevice.objects.create(user=other, name="app", confirmed=True)
    client.force_login(staff_user)
    response = client.post(
        "/admin/auth/user/",
        {"action": "reset_two_factor", "_selected_action": [other.pk]},
    )
    assert response.status_code == 302
    assert not TOTPDevice.objects.filter(user=other).exists()
