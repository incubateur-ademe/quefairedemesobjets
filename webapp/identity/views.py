from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import LoginView as BaseLoginView
from django.contrib.auth.views import LogoutView as BaseLogoutView
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render, resolve_url
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.generic import FormView
from django_otp import DEVICE_ID_SESSION_KEY
from oauth2_provider.views import AuthorizationView as BaseAuthorizationView

from identity.forms import TokenForm
from identity.middleware import second_factor_redirect
from identity.two_factor import (
    confirm_totp_device,
    has_confirmed_device,
    is_verified,
    manual_entry_key,
    pending_totp_device,
    qr_code_data_uri,
    replace_backup_codes,
    verify,
)

SITE_CONTEXT = {
    "site_header": settings.WAGTAIL_SITE_NAME,
    "site_title": settings.WAGTAIL_SITE_NAME,
}


def url_with_next(url_name: str, next_url: str) -> str:
    return f"{reverse(url_name)}?{urlencode({'next': next_url})}"


def safe_next_url(request) -> str:
    next_url = request.POST.get("next") or request.GET.get("next")
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url
    return resolve_url(settings.LOGIN_REDIRECT_URL)


class NextUrlMixin:
    """The page to go back to once done, from a `next` parameter."""

    def get_next_url(self) -> str:
        return safe_next_url(self.request)

    def get_context_data(self, **kwargs):
        return {
            **super().get_context_data(**kwargs),
            **SITE_CONTEXT,
            "next": self.get_next_url(),
        }


@method_decorator(never_cache, name="dispatch")
class LoginView(BaseLoginView):
    """The single login of the back-office (Django admin, Wagtail, /data/) and
    of the OIDC provider. The second factor comes next."""

    template_name = "identity/login.html"
    extra_context = SITE_CONTEXT

    def form_valid(self, form):
        response = super().form_valid(form)
        # Every login asks for the second factor, even in a session that
        # passed it before.
        self.request.session.pop(DEVICE_ID_SESSION_KEY, None)
        if settings.OTP_REQUIRED:
            return redirect(url_with_next("identity:verify", self.get_success_url()))
        return response


@method_decorator(never_cache, name="dispatch")
class LogoutView(BaseLogoutView):
    next_page = "identity:login"


class SecondFactorView(LoginRequiredMixin, NextUrlMixin, FormView):
    form_class = TokenForm


@method_decorator(never_cache, name="dispatch")
class VerifyView(SecondFactorView):
    """Second step of the login: a code from the authenticator app, or a
    backup code."""

    template_name = "identity/verify.html"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            if is_verified(request.user):
                return redirect(self.get_next_url())
            if not has_confirmed_device(request.user):
                return redirect(url_with_next("identity:setup", self.get_next_url()))
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        if not verify(self.request, form.cleaned_data["token"]):
            form.add_error(
                "token",
                "Code invalide ou expiré. Après une erreur, attendez quelques "
                "secondes avant de réessayer.",
            )
            return self.form_invalid(form)
        return redirect(self.get_next_url())


@method_decorator(never_cache, name="dispatch")
class SetupView(SecondFactorView):
    """Enrolment of an authenticator app, forced at the first login."""

    template_name = "identity/setup.html"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and has_confirmed_device(request.user):
            # An account that has a device adds another one from the Wagtail
            # admin, once verified.
            return redirect(url_with_next("identity:verify", self.get_next_url()))
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        device = pending_totp_device(self.request.user)
        return {
            **super().get_context_data(**kwargs),
            "qr_code": qr_code_data_uri(device),
            "manual_entry_key": manual_entry_key(device),
        }

    def form_valid(self, form):
        device = pending_totp_device(self.request.user)
        codes = confirm_totp_device(self.request, device, form.cleaned_data["token"])
        if codes is None:
            form.add_error(
                "token", "Code invalide : vérifiez l'heure du téléphone et réessayez."
            )
            return self.form_invalid(form)
        return render_backup_codes(self.request, codes, self.get_next_url())


@method_decorator(never_cache, name="dispatch")
class BackupCodesView(LoginRequiredMixin, View):
    """New backup codes: the previous ones stop working."""

    def post(self, request):
        if not is_verified(request.user):
            return second_factor_redirect(request)
        codes = replace_backup_codes(request.user)
        return render_backup_codes(request, codes, safe_next_url(request))


def login_redirect(request):
    """Send the login form of another back-office (Wagtail, Django admin) to
    ours, keeping where to go next."""
    return redirect(url_with_next("identity:login", safe_next_url(request)))


def render_backup_codes(request, codes: list[str], next_url: str):
    return render(
        request,
        "identity/backup_codes.html",
        {**SITE_CONTEXT, "codes": codes, "next": next_url},
    )


class AuthorizationView(BaseAuthorizationView):
    """OIDC authorization endpoint: issues a code only to an active user who
    has passed the second factor in this session.

    TwoFactorMiddleware already guards the path; this keeps the rule next to
    the code that issues the grant.
    """

    def dispatch(self, request, *args, **kwargs):
        user = request.user
        if user.is_authenticated:
            if not user.is_active:
                return HttpResponseForbidden("Compte désactivé.")
            if settings.OTP_REQUIRED and not is_verified(user):
                return second_factor_redirect(request)
        return super().dispatch(request, *args, **kwargs)
