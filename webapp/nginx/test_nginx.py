# Integration tests for the nginx container (nginx/Dockerfile).
# Requires the container to be running: docker compose up proxy -d
# Override the target with NGINX_TEST_URL. Django does not need to be running.

import time
from urllib.parse import urlparse

import pytest
import requests

import decouple

BASE_URL = decouple.config(
    "NGINX_TEST_URL", "http://quefairedemesdechets.localhost"
).rstrip("/")
BASE_DOMAIN = decouple.config("BASE_DOMAIN", "quefairedemesdechets.localhost")
LEGACY_DOMAIN = decouple.config("LEGACY_SITE_VITRINE_DOMAIN", "")
CACHE_DISABLED = decouple.config("NGINX_DISABLE_CACHE", "0") == "1"


def get(path="/", **kwargs) -> requests.Response:
    kwargs.setdefault("allow_redirects", False)
    kwargs.setdefault("timeout", 5)
    return requests.get(f"{BASE_URL}{path}", **kwargs)


@pytest.fixture(scope="session", autouse=True)
def wait_for_nginx():
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            requests.get(BASE_URL, timeout=2, allow_redirects=False)
            return
        except requests.ConnectionError:
            time.sleep(0.5)
    pytest.fail(
        f"nginx not reachable at {BASE_URL}. " "Run: docker compose up proxy -d"
    )


class TestHostValidation:
    def test_known_host_is_not_redirected(self):
        resp = get("/", headers={"Host": BASE_DOMAIN})
        assert resp.status_code != 301

    def test_unknown_host_redirects_to_base_domain(self):
        resp = get("/some/path", headers={"Host": "evil.example.com"})
        assert resp.status_code == 301
        location = resp.headers.get("Location", "")
        assert BASE_DOMAIN in location
        assert location.startswith(f"{urlparse(BASE_URL).scheme}://")

    @pytest.mark.skipif(not LEGACY_DOMAIN, reason="LEGACY_SITE_VITRINE_DOMAIN not set")
    def test_legacy_domain_redirects_to_base_domain(self):
        legacy_url = BASE_URL.replace(BASE_DOMAIN, LEGACY_DOMAIN)
        resp = requests.get(
            legacy_url + "/some/path",
            allow_redirects=False,
            timeout=5,
        )
        assert resp.status_code == 301
        location = resp.headers.get("Location", "")
        assert BASE_DOMAIN in location
        assert location.startswith(f"{urlparse(BASE_URL).scheme}://")


class TestCacheBypass:
    def test_logged_in_cookie_bypasses_cache(self):
        resp = get("/", headers={"Host": BASE_DOMAIN}, cookies={"logged_in": "1"})
        assert resp.headers.get("X-Cache-Status") == "BYPASS"

    def test_logged_in_cookie_does_not_bypass_embeddable_js(self):
        # The JS location intentionally omits proxy_cache_bypass - logged-in
        # users must still get cached responses for carte.js / iframe.js.
        for path in ("/carte.js", "/iframe.js"):
            resp = get(path, headers={"Host": BASE_DOMAIN}, cookies={"logged_in": "1"})
            assert resp.headers.get("X-Cache-Status") != "BYPASS", (
                f"{path}: expected cache-eligible response for logged-in user, "
                f"got {resp.headers.get('X-Cache-Status')!r}"
            )

    @pytest.mark.skipif(
        not CACHE_DISABLED, reason="Only valid when NGINX_DISABLE_CACHE=1"
    )
    def test_nginx_disable_cache_bypasses_all(self):
        resp = get("/", headers={"Host": BASE_DOMAIN})
        assert resp.headers.get("X-Cache-Status") == "BYPASS"

    @pytest.mark.skipif(CACHE_DISABLED, reason="Only valid when NGINX_DISABLE_CACHE=1")
    def test_anonymous_request_is_cache_eligible(self):
        resp = get("/", headers={"Host": BASE_DOMAIN})
        assert resp.headers.get("X-Cache-Status") in ("MISS", "HIT", "STALE", "EXPIRED")


class TestAuthIsNeverCached:
    @pytest.mark.parametrize(
        "path",
        [
            "/oidc/.well-known/openid-configuration",
            "/oidc/authorize/?client_id=airflow",
            "/oidc/userinfo/",
        ],
    )
    def test_oidc_bypasses_the_cache(self, path):
        # Twice: a cached location would answer HIT the second time.
        for _ in range(2):
            resp = get(path, headers={"Host": BASE_DOMAIN})
            assert "X-Cache-Status" not in resp.headers, path

    def test_wagtail_login_is_never_stored(self):
        # Under the default location, but the view answers no-cache.
        for _ in range(2):
            resp = get("/cms/login/", headers={"Host": BASE_DOMAIN})
            assert resp.headers.get("X-Cache-Status") != "HIT"


class TestCacheKeySecFetchDest:
    @pytest.mark.skipif(CACHE_DISABLED, reason="Only valid when NGINX_DISABLE_CACHE=1")
    def test_iframe_and_document_have_separate_cache_entries(self):
        # Use a unique path to avoid hitting entries cached by other tests.
        path = f"/?_cache_test={time.time()}"

        resp_doc_1 = get(
            path, headers={"Host": BASE_DOMAIN, "Sec-Fetch-Dest": "document"}
        )
        assert resp_doc_1.headers.get("X-Cache-Status") == "MISS"

        # iframe request to the same URL must be a MISS too,
        # not a HIT from the document entry.
        resp_iframe = get(
            path, headers={"Host": BASE_DOMAIN, "Sec-Fetch-Dest": "iframe"}
        )
        assert resp_iframe.headers.get("X-Cache-Status") == "MISS"

        # Second document request must now be a HIT.
        resp_doc_2 = get(
            path, headers={"Host": BASE_DOMAIN, "Sec-Fetch-Dest": "document"}
        )
        assert resp_doc_2.headers.get("X-Cache-Status") == "HIT"


class TestCacheKeyIgnoresRef:
    @pytest.mark.skipif(CACHE_DISABLED, reason="Only valid when NGINX_DISABLE_CACHE=1")
    def test_different_ref_values_share_one_cache_entry(self):
        # ref=<base64 parent URL> is added by iframe.js for client-side analytics
        # only; a different ref must not bust the cache.
        stamp = time.time()
        headers = {"Host": BASE_DOMAIN, "Sec-Fetch-Dest": "iframe"}

        first = get(f"/infotri/embed?ref=AAAA&_t={stamp}", headers=headers)
        assert first.headers.get("X-Cache-Status") == "MISS"

        second = get(f"/infotri/embed?ref=BBBB&_t={stamp}", headers=headers)
        assert second.headers.get("X-Cache-Status") == "HIT"

        # Other params still matter.
        third = get(f"/infotri/embed?ref=BBBB&_t={stamp}&x=1", headers=headers)
        assert third.headers.get("X-Cache-Status") == "MISS"

    @pytest.mark.skipif(CACHE_DISABLED, reason="Only valid when NGINX_DISABLE_CACHE=1")
    @pytest.mark.parametrize("path", ["/", "/dechet", "/dechet/velo/", "/categories/"])
    def test_ref_is_kept_outside_analytics_only_routes(self, path):
        # Default: ref stays in the key, the middleware may read it.
        stamp = time.time()
        headers = {"Host": BASE_DOMAIN, "Sec-Fetch-Dest": "iframe"}

        get(f"{path}?ref=AAAA&_t={stamp}", headers=headers)
        other_ref = get(
            f"{path}?ref=BBBB&_t={stamp}", headers=headers, allow_redirects=False
        )
        assert other_ref.headers.get("X-Cache-Status") == "MISS"


class TestXCacheStatusHeader:
    @pytest.mark.parametrize(
        "path", ["/", "/carte.js", "/iframe.js", "/static/carte.js"]
    )
    def test_header_always_present(self, path):
        resp = get(path, headers={"Host": BASE_DOMAIN})
        assert "X-Cache-Status" in resp.headers


class TestIgnTilesProxy:
    def test_tiles_are_gzipped(self):
        resp = get(
            "/tuiles/plan-ign/13/4071/2878.pbf",
            headers={"Host": BASE_DOMAIN, "Accept-Encoding": "gzip"},
            timeout=15,
        )

        assert resp.status_code == 200, resp.text[:200]
        assert resp.headers.get("Content-Encoding") == "gzip"


class TestPostHogProxy:
    # https://posthog.com/docs/advanced/proxy/nginx : /static/, /array/ and /
    # must all reach PostHog EU through our /ph/ prefix.
    @pytest.mark.parametrize(
        "path",
        [
            "/ph/static/array.js",
            "/ph/array/phc_test/config.js",
            "/ph/decide/?v=3",
        ],
    )
    def test_routes_reach_posthog(self, path):
        resp = get(path, headers={"Host": BASE_DOMAIN}, timeout=15)
        # Any real PostHog answer (200, or 4xx for a bogus token) is fine;
        # 502/504 means nginx could not resolve or verify the upstream.
        assert resp.status_code < 500, (path, resp.status_code, resp.text[:200])
