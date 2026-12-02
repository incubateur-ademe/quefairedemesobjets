import logging

from django.conf import settings

from core.emoji_aria import hide_emojis_from_assistive_tech
from core.views import healthz, livez
from qfdmd.models import AccessibilitySettings

logger = logging.getLogger(__name__)


PROBES = {"/healthz/": healthz, "/livez/": livez}
SITE_VIEW_NAMES = frozenset(
    {"wagtail_serve", "qfdmd:home", "qfdmd:synonyme-detail", "readable_sitemap"}
)


class HealthzMiddleware:
    """Answer the probes before any middleware validates the Host header.

    Container platforms probe with the container's internal IP as Host
    (Scaleway: 100.96.x.x:8000, changing per deployment), which no
    ALLOWED_HOSTS entry can list.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if probe := PROBES.get(request.path):
            return probe(request)
        return self.get_response(request)


class AnonymousPageCacheMiddleware:
    """Drop `Vary: Cookie` from responses to visitors without a session.

    `SessionMiddleware` adds it as soon as the session is read (`request.user`),
    and nginx then keeps one copy per Cookie header: every visitor carrying any
    cookie misses the page cache. Without a session the page is the same for
    everyone. Must come before `SessionMiddleware` in MIDDLEWARE, to see the
    header it adds.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if settings.SESSION_COOKIE_NAME not in request.COOKIES and response.has_header(
            "Vary"
        ):
            vary = [v.strip() for v in response["Vary"].split(",")]
            vary = [v for v in vary if v and v.lower() != "cookie"]
            if vary:
                response["Vary"] = ", ".join(vary)
            else:
                del response["Vary"]
        return response


class HideEmojisMiddleware:
    """Keep decorative emojis typed in the CMS out of the accessibility tree.

    Only the "Que faire" site pages are processed: map, form, info-tri, data
    back-office, turbo frames and the assistant are left untouched.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if self._should_skip(request, response):
            return response

        try:
            charset = response.charset or "utf-8"
            labels = AccessibilitySettings.load(request_or_site=request)
            content = hide_emojis_from_assistive_tech(
                response.content.decode(charset),
                labels.rating_label_singular,
                labels.rating_label_plural,
            ).encode(charset)
        except Exception:
            logger.warning(
                "Emojis not hidden from assistive technologies on %s",
                request.path,
                exc_info=True,
            )
            return response

        response.content = content
        return response

    @staticmethod
    def _should_skip(request, response) -> bool:
        resolver_match = request.resolver_match
        return (
            resolver_match is None
            or resolver_match.view_name not in SITE_VIEW_NAMES
            or "Turbo-Frame" in request.headers
            or response.streaming
            or response.status_code != 200
            or response.has_header("Content-Encoding")
            or not response.get("Content-Type", "").startswith("text/html")
        )
