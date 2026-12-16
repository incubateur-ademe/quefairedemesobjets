import pytest
from django.urls import reverse
from sites_conformes.core.models import CustomScriptsSettings
from wagtail.models import Site

BANNER_SCRIPT = "lib/tarteaucitronjs/tarteaucitron"
MANAGE_BUTTON = 'id="tarteaucitronManager"'


@pytest.mark.django_db
@pytest.mark.parametrize("is_enabled", [True, False])
def test_consent_banner_follows_the_wagtail_setting(client, is_enabled):
    CustomScriptsSettings.objects.update_or_create(
        site=Site.objects.get(is_default_site=True),
        defaults={"use_tarteaucitron": is_enabled},
    )

    response = client.get(reverse("wagtailadmin_login"))

    assert response.status_code == 200
    content = response.content.decode()
    assert (BANNER_SCRIPT in content) is is_enabled
    assert (MANAGE_BUTTON in content) is is_enabled
