from django.conf import settings

from core.views import healthz, livez

PROBES = {"/healthz/": healthz, "/livez/": livez}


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
