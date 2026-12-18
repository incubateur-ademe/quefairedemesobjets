"""One login, the Wagtail (sites-conformes) one, and its second factor
(wagtail-2fa) for every back-office."""

import pytest

pytestmark = pytest.mark.django_db

BACK_OFFICE_PATHS = ["/admin/", "/cms/", "/data/revue/", "/iframe/configurateur"]


@pytest.mark.parametrize(
    "path, login_url",
    [
        ("/admin/login/", "/cms/login/?next=/admin/"),
        ("/admin/login/?next=/admin/qfdmo/", "/cms/login/?next=/admin/qfdmo/"),
        ("/admin/", "/admin/login/?next=/admin/"),
        ("/cms/", "/cms/login/?next=/cms/"),
        ("/iframe/configurateur", "/cms/login/?next=/iframe/configurateur"),
    ],
)
def test_anonymous_user_goes_to_the_wagtail_login(client, path, login_url):
    response = client.get(path)
    assert response.status_code == 302
    assert response["Location"] == login_url


def test_wagtail_login_goes_back_to_the_django_admin(client, staff_user, password):
    response = client.post(
        "/cms/login/?next=/admin/",
        {"username": staff_user.username, "password": password},
    )
    assert response.status_code == 302
    assert response["Location"] == "/admin/"


@pytest.mark.parametrize("path", BACK_OFFICE_PATHS)
def test_back_office_requires_enrolment(client, staff_user, otp_required, path):
    client.force_login(staff_user)
    response = client.get(path)
    assert response.status_code == 302
    assert response["Location"] == f"/cms/2fa/devices/new?next={path}"


@pytest.mark.parametrize("path", BACK_OFFICE_PATHS)
def test_back_office_requires_the_second_factor(
    client, staff_user, otp_required, mark_verified, path
):
    mark_verified(client, staff_user)  # creates a device…
    client.logout()  # …in a session that has not passed it
    client.force_login(staff_user)
    response = client.get(path)
    assert response.status_code == 302
    assert response["Location"] == f"/cms/2fa/auth?next={path}"


@pytest.mark.parametrize("path", ["/admin/", "/cms/"])
def test_back_office_opens_once_verified(
    client, staff_user, otp_required, mark_verified, path
):
    client.force_login(staff_user)
    mark_verified(client, staff_user)
    assert client.get(path).status_code == 200


def test_back_office_without_second_factor_required(client, staff_user):
    client.force_login(staff_user)
    assert client.get("/admin/").status_code == 200
