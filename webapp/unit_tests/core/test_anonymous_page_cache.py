"""`Vary: Cookie` would make nginx keep one copy of a page per Cookie header."""

import pytest
from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.urls import path


def reads_the_user(request):
    # Reading the session makes SessionMiddleware add `Vary: Cookie`.
    return HttpResponse(f"authenticated={request.user.is_authenticated}")


urlpatterns = [path("page/", reads_the_user)]

pytestmark = [pytest.mark.django_db, pytest.mark.urls(__name__)]


def vary(response) -> list[str]:
    return [v.strip().lower() for v in response.get("Vary", "").split(",")]


def test_anonymous_page_does_not_vary_on_cookie(client):
    response = client.get("/page/")
    assert response.status_code == 200
    assert "cookie" not in vary(response)
    assert "sec-fetch-dest" in vary(response)


def test_other_cookies_do_not_bring_vary_cookie_back(client):
    client.cookies["sc-sticky-session"] = "abc"
    client.cookies["csrftoken"] = "xyz"
    assert "cookie" not in vary(client.get("/page/"))


def test_page_with_a_session_still_varies_on_cookie(client):
    client.force_login(get_user_model().objects.create_user("editor"))
    response = client.get("/page/")
    assert response.text == "authenticated=True"
    assert "cookie" in vary(response)
