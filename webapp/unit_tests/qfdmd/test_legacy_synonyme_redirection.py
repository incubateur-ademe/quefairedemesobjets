"""`/dechet/<slug>/` of a removed legacy synonyme leads to the fiche that
replaced it, through a Wagtail redirect."""

import pytest
from wagtail.contrib.redirects.models import Redirect
from wagtail.models import Page, Site

from core.constants import SEARCH_TERM_ID_QUERY_PARAM
from qfdmd.models import ProduitIndexPage, ProduitPage


@pytest.fixture
def wagtail_site():
    """Ensure a default Wagtail site exists."""
    root_page = Page.objects.get(depth=1)
    site, _ = Site.objects.get_or_create(
        hostname="localhost",
        defaults={
            "root_page": root_page,
            "is_default_site": True,
            "site_name": "Test Site",
        },
    )
    return site


@pytest.fixture
def root_page(wagtail_site):
    """Create a root page for Wagtail."""
    return wagtail_site.root_page


@pytest.fixture
def produit_index_page(root_page):
    """Create a ProduitIndexPage."""
    page = ProduitIndexPage(
        title="Produits",
        slug="produits",
    )
    root_page.add_child(instance=page)
    page.save()
    return page


@pytest.fixture
def produit_page_a(produit_index_page):
    """Create a ProduitPage A."""
    page = ProduitPage(
        title="Produit Page A",
        slug="produit-page-a",
    )
    produit_index_page.add_child(instance=page)
    page.save()
    return page


@pytest.fixture
def legacy_slug(produit_page_a):
    Redirect.objects.create(
        old_path="/dechet/synonyme-test", redirect_page=produit_page_a
    )
    return "synonyme-test"


@pytest.mark.django_db
class TestDechetDetailRedirection:
    def test_legacy_slug_redirects_to_its_fiche(
        self, client, produit_page_a, legacy_slug
    ):
        response = client.get(f"/dechet/{legacy_slug}/")

        assert response.status_code == 302
        assert response.url == produit_page_a.url

    def test_redirection_keeps_the_search_term(
        self, client, produit_page_a, legacy_slug
    ):
        response = client.get(
            f"/dechet/{legacy_slug}/", {SEARCH_TERM_ID_QUERY_PARAM: "42"}
        )

        assert response.status_code == 302
        assert response.url == f"{produit_page_a.url}?{SEARCH_TERM_ID_QUERY_PARAM}=42"

    def test_unknown_slug_is_not_found(self, client):
        assert client.get("/dechet/objet-inconnu/").status_code == 404
