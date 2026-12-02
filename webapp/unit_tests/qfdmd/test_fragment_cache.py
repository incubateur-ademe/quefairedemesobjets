import pytest
from django.core.cache import cache
from django.template.loader import render_to_string
from django.test import RequestFactory
from wagtail.models import Page, Site
from wagtailmenus.models import FlatMenu, FlatMenuItem

from qfdmd.models import AccessibilitySettings

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def locmem_cache(settings):
    settings.CACHES = {
        "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
    }
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def site():
    root = Page.objects.get(depth=1)
    site, _ = Site.objects.get_or_create(
        is_default_site=True,
        defaults={"hostname": "localhost", "root_page": root, "site_name": "Test"},
    )
    return site


def render_footer():
    return render_to_string(
        "ui/components/footer/base.html", request=RequestFactory().get("/")
    )


def make_menu(site, handle, link_text):
    menu = FlatMenu.objects.create(site=site, handle=handle, title=handle)
    FlatMenuItem.objects.create(menu=menu, link_text=link_text, link_url="/x/")
    return menu


def rename_first_item(menu, link_text):
    menu.menu_items.update(link_text=link_text)
    menu.save()


class TestFooterFragmentsAreRefreshed:
    @pytest.mark.parametrize(
        "handle,before,after",
        [
            ("surfooter_assistant", "Haut ancien", "Haut nouveau"),
            ("footer_assistant", "Bas ancien", "Bas nouveau"),
        ],
    )
    def test_saving_the_menu_refreshes_the_footer(self, site, handle, before, after):
        menu = make_menu(site, handle, before)
        assert before in render_footer()

        rename_first_item(menu, after)

        html = render_footer()
        assert after in html
        assert before not in html

    def test_saving_the_accessibility_settings_refreshes_the_footer_label(self, site):
        accessibility_settings = AccessibilitySettings.objects.create(
            footer_nav_label="Liens utiles"
        )
        assert 'aria-label="Liens utiles"' in render_footer()

        accessibility_settings.footer_nav_label = "Liens pratiques"
        accessibility_settings.save()

        assert 'aria-label="Liens pratiques"' in render_footer()


def svg_image(title, marker):
    from django.core.files.uploadedfile import SimpleUploadedFile
    from wagtail.images import get_image_model

    return get_image_model().objects.create(
        title=title,
        file=SimpleUploadedFile(
            f"{title}.svg",
            f'<svg xmlns="http://www.w3.org/2000/svg" id="{marker}"></svg>'.encode(),
            content_type="image/svg+xml",
        ),
        width=1,
        height=1,
    )


class TestHomeIconsFragmentIsRefreshed:
    def test_publishing_the_home_page_refreshes_the_icons(self, site):
        from qfdmd.models import HomePage

        home = HomePage(title="Accueil", slug="accueil-test")
        site.root_page.add_child(instance=home)
        home.icons = [("image", svg_image("avant", "icone-avant"))]
        home.save_revision().publish()
        home.refresh_from_db()

        def render_home():
            return render_to_string(
                "ui/pages/home.html",
                {"page": home},
                request=RequestFactory().get("/"),
            )

        assert "icone-avant" in render_home()

        home.icons = [("image", svg_image("apres", "icone-apres"))]
        home.save_revision().publish()
        home.refresh_from_db()

        html = render_home()
        assert "icone-apres" in html
        assert "icone-avant" not in html
