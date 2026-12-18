import json
import re

import pytest
from django.urls import reverse
from qfdmd.models import ConsentSettings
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


def json_script(content: str, element_id: str):
    pattern = rf'<script id="{element_id}" type="application/json">(.*?)</script>'
    match = re.search(pattern, content)
    return json.loads(match.group(1))


@pytest.mark.django_db
def test_consent_texts_come_from_the_wagtail_setting(client):
    CustomScriptsSettings.objects.update_or_create(
        site=Site.objects.get(is_default_site=True),
        defaults={"use_tarteaucitron": True},
    )
    ConsentSettings.objects.update_or_create(
        defaults={
            "mandatory_text": "Cookies <b>nécessaires</b>",
            "posthog_name": "Mesure d'audience",
            "posthog_description": "Pour suivre votre parcours </script>",
        }
    )

    content = client.get(reverse("wagtailadmin_login")).content.decode()

    # tarteaucitron inserts this text as HTML: it must stay escaped.
    assert (
        json_script(content, "consent-mandatory-text")
        == "Cookies &lt;b&gt;nécessaires&lt;/b&gt;"
    )
    # Inserted as text, or escaped in JS.
    assert json_script(content, "consent-services") == {
        "posthogqf": {
            "name": "Mesure d'audience",
            "description": "Pour suivre votre parcours </script>",
        }
    }
