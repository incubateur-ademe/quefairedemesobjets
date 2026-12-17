"""OpenID Connect provider, mounted at /oidc/: the issuer is BASE_URL + "/oidc".

Only what the clients use: no application management, device flow or
dynamic client registration (clients are registered by the
register_oidc_clients command).
"""

from django.urls import path, re_path
from django.views.decorators.cache import never_cache
from oauth2_provider.views import (
    ConnectDiscoveryInfoView,
    JwksInfoView,
    RevokeTokenView,
    RPInitiatedLogoutView,
    TokenView,
    UserInfoView,
)

from identity.views import AuthorizationView

# The names are django-oauth-toolkit's: its views reverse them.
app_name = "oauth2_provider"

# never_cache: per-user responses (codes, tokens, userinfo behind a Bearer
# token that no cache key holds) must never be kept by a proxy.
urlpatterns = [
    path("authorize/", never_cache(AuthorizationView.as_view()), name="authorize"),
    path("token/", never_cache(TokenView.as_view()), name="token"),
    path("revoke_token/", never_cache(RevokeTokenView.as_view()), name="revoke-token"),
    re_path(
        r"^\.well-known/openid-configuration/?$",
        never_cache(ConnectDiscoveryInfoView.as_view()),
        name="oidc-connect-discovery-info",
    ),
    path(
        ".well-known/jwks.json", never_cache(JwksInfoView.as_view()), name="jwks-info"
    ),
    path("userinfo/", never_cache(UserInfoView.as_view()), name="user-info"),
    path(
        "logout/",
        never_cache(RPInitiatedLogoutView.as_view()),
        name="rp-initiated-logout",
    ),
]
