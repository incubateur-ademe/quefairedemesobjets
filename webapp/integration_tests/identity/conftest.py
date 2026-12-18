import time

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django_otp import DEVICE_ID_SESSION_KEY
from django_otp.oath import TOTP
from django_otp.plugins.otp_totp.models import TOTPDevice

PASSWORD = "un-mot-de-passe-de-test"  # pragma: allowlist secret


def totp_token(device: TOTPDevice) -> str:
    totp = TOTP(device.bin_key, device.step, device.t0, device.digits, device.drift)
    totp.time = time.time()
    return str(totp.token()).zfill(device.digits)


def verify_session(client, user) -> None:
    """Mark the client's session as having passed the second factor, as
    wagtail-2fa does, without typing a code."""
    device, _ = TOTPDevice.objects.get_or_create(
        user=user, name="test", defaults={"confirmed": True}
    )
    session = client.session
    session[DEVICE_ID_SESSION_KEY] = device.persistent_id
    session.save()


@pytest.fixture
def otp_required(settings):
    settings.WAGTAIL_2FA_REQUIRED = True


@pytest.fixture
def user(db):
    user = get_user_model().objects.create_user(
        "camille",
        email="camille@example.org",
        password=PASSWORD,
        first_name="Camille",
        last_name="Dupont",
    )
    user.groups.add(Group.objects.get(name="airflow-op"))
    return user


@pytest.fixture
def staff_user(db):
    return get_user_model().objects.create_user(
        "admin-test", password=PASSWORD, is_staff=True, is_superuser=True
    )


@pytest.fixture
def password():
    return PASSWORD


@pytest.fixture
def mark_verified():
    return verify_session


@pytest.fixture
def current_totp():
    return totp_token
