from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.urls import Resolver404, resolve
from django_otp.middleware import OTPMiddleware

from identity.two_factor import has_confirmed_device, is_verified

# Reached before the second factor: logging in and out of each back-office.
EXEMPT_URL_NAMES = {
    "admin:login",
    "admin:logout",
    "wagtailadmin_login",
    "wagtailadmin_logout",
}


def second_factor_redirect(request):
    """Send the user to the second factor, then back to the page asked for."""
    if has_confirmed_device(request.user):
        login_url = "identity:verify"
    else:
        login_url = "identity:setup"
    return redirect_to_login(request.get_full_path(), login_url=login_url)


class TwoFactorMiddleware(OTPMiddleware):
    """Require the second factor on the back-office and on the OIDC
    authorization endpoint, for every authenticated user.

    Also does the job of django-otp's OTPMiddleware: `request.user.is_verified()`
    tells whether the session has passed the second factor. Must come after
    AuthenticationMiddleware.

    Off when settings.OTP_REQUIRED is False (local development, e2e tests).
    """

    sync_capable = True
    async_capable = False

    def __call__(self, request):
        self._install_lazy_accessors(request)
        if self._requires_second_factor(request):
            return second_factor_redirect(request)
        return self.get_response(request)

    @staticmethod
    def _requires_second_factor(request) -> bool:
        if not settings.OTP_REQUIRED:
            return False
        if not request.path_info.startswith(settings.OTP_PROTECTED_PATH_PREFIXES):
            return False
        user = request.user
        if not user.is_authenticated or is_verified(user):
            return False
        try:
            view_name = resolve(request.path_info).view_name
        except Resolver404:
            return True
        return view_name not in EXEMPT_URL_NAMES
