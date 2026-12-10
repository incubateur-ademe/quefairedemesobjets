import pytest
from django.core.management import call_command
from sites_conformes.menus.models import FooterBottomMenu, MainMenu
from wagtail.models import Page, Site
from wagtailmenus.models import FlatMenu, FlatMenuItem
from wagtailmenus.models import MainMenu as LegacyMainMenu
from wagtailmenus.models import MainMenuItem


@pytest.fixture
def legacy_menus():
    site = Site.objects.get(is_default_site=True)
    main_menu = LegacyMainMenu.get_for_site(site)
    MainMenuItem.objects.create(
        menu=main_menu, link_page=site.root_page, url_append="?a=b#top", sort_order=0
    )
    MainMenuItem.objects.create(
        menu=main_menu, link_url="https://example.org", link_text="Ext", sort_order=1
    )
    footer = FlatMenu.objects.create(site=site, handle="footer_assistant", title="F")
    FlatMenuItem.objects.create(menu=footer, link_page=site.root_page, link_text="Home")
    surfooter = FlatMenu.objects.create(
        site=site, handle="surfooter_assistant", title="S"
    )
    FlatMenuItem.objects.create(menu=surfooter, link_page=site.root_page)
    return site


@pytest.mark.django_db
def test_main_and_footer_menus_become_sites_conformes_menus(legacy_menus):
    site = legacy_menus

    call_command("convert_wagtailmenus")

    page_link, external_link = MainMenu.objects.get(site=site).items
    assert page_link.value["page"].pk == site.root_page.pk
    assert page_link.value["query_string"] == "?a=b"
    assert page_link.value["anchor"] == "top"
    assert external_link.value.url() == "https://example.org"
    assert external_link.value.label() == "Ext"
    (footer_link,) = FooterBottomMenu.objects.get(site=site).items
    assert footer_link.value.label() == "Home"
    # The converted entries are gone, the surfooter stays in wagtailmenus
    assert not MainMenuItem.objects.exists()
    assert list(FlatMenu.objects.values_list("handle", flat=True)) == [
        "surfooter_assistant"
    ]


@pytest.mark.django_db
def test_converting_again_keeps_what_editors_changed(legacy_menus):
    call_command("convert_wagtailmenus")
    menu = MainMenu.objects.get()
    menu.items = []
    menu.save()

    call_command("convert_wagtailmenus")

    assert len(MainMenu.objects.get().items) == 0


@pytest.mark.django_db
def test_urls_to_our_own_pages_become_page_links(legacy_menus):
    site = legacy_menus
    page = site.root_page.add_child(instance=Page(title="Réduction", slug="reduction"))
    own_url = "https://quefairedemesdechets.ademe.fr/reduction/?a=b#top"
    for sort_order, url in enumerate([own_url, own_url.replace("reduction", "nope")]):
        MainMenuItem.objects.create(
            menu=LegacyMainMenu.get_for_site(site),
            link_url=url,
            link_text="Own",
            sort_order=sort_order + 2,
        )

    call_command("convert_wagtailmenus")

    _, external_link, own_link, unknown_link = MainMenu.objects.get(site=site).items
    assert external_link.value.url() == "https://example.org"
    assert own_link.value["link_type"] == "page"
    assert own_link.value["page"].pk == page.pk
    assert own_link.value["query_string"] == "?a=b"
    assert own_link.value["anchor"] == "top"
    assert own_link.value.label() == "Own"
    assert unknown_link.value["link_type"] == "external_url"
