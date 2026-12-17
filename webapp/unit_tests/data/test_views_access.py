import pytest

SUGGESTION_GROUPE_URLS = [
    "/data/suggestion-groupe/1/",
    "/data/suggestion-groupe/1/status/",
]


@pytest.mark.django_db
class TestSuggestionGroupeAccess:
    @pytest.mark.parametrize("url", SUGGESTION_GROUPE_URLS)
    def test_anonymous_user_is_sent_to_login(self, client, url):
        response = client.get(url)
        assert response.status_code == 302
        assert response.url.startswith("/auth/login/")

    @pytest.mark.parametrize("url", SUGGESTION_GROUPE_URLS)
    def test_non_staff_user_is_refused(self, client, django_user_model, url):
        # Any active user can log in since the webapp is an OIDC provider
        user = django_user_model.objects.create_user(username="metabase-only")
        client.force_login(user)
        response = client.get(url)
        assert response.status_code == 403
