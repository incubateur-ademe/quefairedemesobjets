"""A minimal browser, run in the stub IdP's container, i.e. from outside.

    browser.py get|post <path or URL> [Header:value ...]
        One request, no redirect followed: status=… location=… cookie=…
    browser.py login <user> [rd]
        Logs in through oauth2-proxy and the stub IdP as <user>, then opens a
        page and the Metabase API, then signs out with rd (if given). One line
        per step: <step> status=… location=…

Cookies are kept by hand: oauth2-proxy's are Secure, and this runs over HTTP.
"""

import sys
from http.client import HTTPConnection
from urllib.parse import urlsplit

PROXY = "http://metabase:8080"


def request(url, headers=None, cookies=None, method="GET"):
    if url.startswith("/"):
        url = PROXY + url
    parts = urlsplit(url)
    headers = dict(headers or {})
    if cookies:
        headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    path = parts.path + (f"?{parts.query}" if parts.query else "")
    try:
        connection = HTTPConnection(parts.hostname, parts.port or 80, timeout=5)
        connection.request(method, path, headers=headers)
        response = connection.getresponse()
        response.read()
    except OSError:
        return "000", "", []
    set_cookies = response.headers.get_all("Set-Cookie") or []
    if cookies is not None:
        for header in set_cookies:
            name, _, value = header.split(";", 1)[0].partition("=")
            if value:
                cookies[name] = value
            else:
                cookies.pop(name, None)
    return str(response.status), response.headers.get("Location", ""), set_cookies


def get(url, *raw_headers, method="GET"):
    headers = dict(h.split(":", 1) for h in raw_headers)
    status, location, set_cookies = request(url, headers, method=method)
    print(f"status={status} location={location} cookie={' | '.join(set_cookies)}")


def post(url, *raw_headers):
    get(url, *raw_headers, method="POST")


def login(user, rd=None):
    # Metabase answers it without a Metabase session, and it stays behind the
    # gate (/api/session/properties is open for the public links)
    api = "/api/session/password_reset_token_valid?token=x"
    cookies = {}
    html = {"Accept": "text/html"}
    status, authorize, _ = request("/question/1", html, cookies)
    print(f"start status={status}")
    status, callback, _ = request(authorize + f"&test_user={user}")
    print(f"authorize status={status}")
    # The callback is registered on the public host: replay it on the proxy
    callback_parts = urlsplit(callback)
    status, location, _ = request(
        f"{callback_parts.path}?{callback_parts.query}", html, cookies
    )
    print(f"callback status={status} location={location}")
    status, _, _ = request("/question/1", html, cookies)
    print(f"page status={status}")
    status, _, _ = request(api, cookies=cookies)
    print(f"api status={status}")
    if rd:
        status, location, _ = request(f"/oauth2/sign_out?rd={rd}", cookies=cookies)
        print(f"sign_out status={status} location={location}")
        status, _, _ = request(api, cookies=cookies)
        print(f"after sign_out api status={status}")


if __name__ == "__main__":
    {"get": get, "post": post, "login": login}[sys.argv[1]](*sys.argv[2:])
