import pytest
from bs4 import BeautifulSoup
from wagtail.models import Page, Site

from qfdmd.models import ContentPage
from unit_tests.qfdmo.carte_config_factory import CarteConfigFactory


@pytest.fixture
def wagtail_site():
    root_page = Page.objects.get(depth=1)
    site, _ = Site.objects.get_or_create(
        hostname="testserver",
        defaults={
            "root_page": root_page,
            "is_default_site": True,
            "site_name": "Test Site",
        },
    )
    if site.root_page != root_page:
        site.root_page = root_page
        site.save()
    return site


@pytest.mark.django_db
class TestContentPageCarte:
    def test_renders_the_carte_block(self, client, wagtail_site):
        carte_config = CarteConfigFactory(slug="carte-content-page")
        page = ContentPage(
            title="Où déposer ses déchets",
            slug="ou-deposer",
            body=[{"type": "carte", "value": {"carte_config": carte_config.pk}}],
        )
        wagtail_site.root_page.add_child(instance=page)

        response = client.get(page.url)

        assert response.status_code == 200
        frame = BeautifulSoup(response.content, "html.parser").find(
            "turbo-frame", id=carte_config.slug
        )
        assert frame is not None
        assert frame["src"].startswith(carte_config.get_absolute_url())

