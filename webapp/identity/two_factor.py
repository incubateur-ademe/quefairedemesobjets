"""Second factor of the back-office login: TOTP (authenticator app) and backup
codes, on top of django-otp. Its devices are the ones wagtail-2fa manages in
the Wagtail admin."""

from base64 import b32encode, b64encode
from io import BytesIO

from django.contrib.auth.base_user import AbstractBaseUser
from django.http import HttpRequest
from django_otp import devices_for_user, user_has_device, verify_token
from django_otp import login as otp_login
from django_otp.models import Device
from django_otp.plugins.otp_static.models import StaticDevice, StaticToken
from django_otp.plugins.otp_totp.models import TOTPDevice
from django_otp.qr import write_qrcode_image

TOTP_DEVICE_NAME = "Application d'authentification"
BACKUP_DEVICE_NAME = "Codes de secours"
BACKUP_CODES_COUNT = 10


def has_confirmed_device(user: AbstractBaseUser) -> bool:
    return user_has_device(user, confirmed=True)


def is_verified(user: AbstractBaseUser) -> bool:
    """True once the user has passed the second factor in this session.

    `is_verified` is installed on request.user by the OTP middleware.
    """
    return bool(getattr(user, "is_verified", lambda: False)())


def _mark_session_verified(request: HttpRequest, device: Device) -> None:
    otp_login(request, device)
    # New privileges, new session key: a key captured before cannot reuse them.
    request.session.cycle_key()


def verify(request: HttpRequest, token: str) -> Device | None:
    """Check a TOTP code or a backup code against the user's devices."""
    token = "".join(token.split())
    if not token:
        return None
    user = request.user
    for device in list(devices_for_user(user, confirmed=True)):
        if verified := verify_token(user, device.persistent_id, token):
            _mark_session_verified(request, verified)
            return verified
    return None


def pending_totp_device(user: AbstractBaseUser) -> TOTPDevice:
    """The device being enrolled: the same until confirmed, so that reloading
    the page does not change the QR code already scanned."""
    device = (
        TOTPDevice.objects.filter(user=user, confirmed=False).order_by("pk").first()
    )
    return device or TOTPDevice.objects.create(
        user=user, name=TOTP_DEVICE_NAME, confirmed=False
    )


def qr_code_data_uri(device: TOTPDevice) -> str:
    out = BytesIO()
    write_qrcode_image(device.config_url, out)
    return "data:image/svg+xml;base64," + b64encode(out.getvalue()).decode()


def manual_entry_key(device: TOTPDevice) -> str:
    """The secret as authenticator apps ask for it when typed by hand."""
    return b32encode(device.bin_key).decode().rstrip("=")


def confirm_totp_device(
    request: HttpRequest, device: TOTPDevice, token: str
) -> list[str] | None:
    """Confirm the device with a first code. Returns new backup codes."""
    if not device.verify_token("".join(token.split())):
        return None
    device.confirmed = True
    device.save(update_fields=["confirmed"])
    codes = replace_backup_codes(request.user)
    _mark_session_verified(request, device)
    return codes


def replace_backup_codes(user: AbstractBaseUser) -> list[str]:
    device, _ = StaticDevice.objects.get_or_create(
        user=user, name=BACKUP_DEVICE_NAME, defaults={"confirmed": True}
    )
    device.token_set.all().delete()
    codes = [StaticToken.random_token() for _ in range(BACKUP_CODES_COUNT)]
    StaticToken.objects.bulk_create(
        StaticToken(device=device, token=code) for code in codes
    )
    return codes


def reset_devices(user: AbstractBaseUser) -> int:
    """Delete every second-factor device of the user: they enrol again at their
    next login. Sessions already verified with a deleted device lose it."""
    devices = list(devices_for_user(user, confirmed=None))
    for device in devices:
        device.delete()
    return len(devices)
