from django.conf import settings
from django.core.exceptions import PermissionDenied
from oauth2_provider.views import AuthorizationView as BaseAuthorizationView


class AuthorizationView(BaseAuthorizationView):
    """OIDC authorization endpoint: with WAGTAIL_2FA_REQUIRED, a code is only
    issued to a session that has passed the second factor.

    Wagtail admins are sent to the second factor (then back here) by the
    sites-conformes middleware before reaching this view; it ignores the other
    users, who cannot reach the second factor of the Wagtail admin either: they
    are refused.
    """

    def dispatch(self, request, *args, **kwargs):
        user = request.user
        if (
            settings.WAGTAIL_2FA_REQUIRED
            and user.is_authenticated
            and not user.is_verified()
        ):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)
