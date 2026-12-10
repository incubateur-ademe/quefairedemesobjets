"""Move the wagtailmenus menus to the menus of sites-conformes.

- the main menu becomes a `sites_conformes_menus.MainMenu`, as a flat list of
  links (the header never displayed sub-levels);
- the flat menu `footer_assistant` becomes a `FooterBottomMenu`.

The flat menu `surfooter_assistant` stays in wagtailmenus: sites-conformes has
no menu for the top part of the footer.

A converted menu replaces whatever the target held, then its wagtailmenus
entries are deleted. Running the command again is therefore a no-op, and never
overwrites what editors changed since.

Links typed as absolute URLs to our own hosts then become page links: left as
URLs, they open in a new tab as external links on any other host (preview…).
"""

from urllib.parse import urlparse

from django.core.management.base import BaseCommand
from django.db import transaction
from qfdmd.models import OWN_HOSTS
from sites_conformes.menus.models import FooterBottomMenu, MainMenu
from wagtail.models import Page
from wagtailmenus.models import FlatMenu
from wagtailmenus.models import MainMenu as LegacyMainMenu

FOOTER_BOTTOM_HANDLE = "footer_assistant"


def to_link(item) -> tuple[str, dict]:
    """A wagtailmenus item, as a link block of the sites-conformes menus."""
    value = {"text": item.link_text or "", "page": None, "external_url": None}
    if item.link_page_id:
        query_string, _, anchor = item.url_append.partition("#")
        value |= {
            "link_type": "page",
            "page": item.link_page,
            "anchor": anchor,
            "query_string": query_string,
        }
    else:
        value |= {"link_type": "external_url", "external_url": item.link_url}
    return ("link", value)


def convert(legacy_menu, target_model) -> int:
    """Copy the items of a wagtailmenus menu to the menu of its site."""
    links = [to_link(item) for item in legacy_menu.menu_items.order_by("sort_order")]
    if not links:
        return 0
    site = legacy_menu.site
    menu, _ = target_model.objects.get_or_create(
        site=site, locale=site.root_page.locale
    )
    menu.items = links
    menu.save()
    return len(links)


def internalize(menu) -> int:
    """Turn the links of a menu to live pages of our own hosts into page links."""
    count = 0
    for block in menu.items:
        value = block.value
        if block.block_type != "link" or value.get("link_type") != "external_url":
            continue
        parsed = urlparse(value.get("external_url") or "")
        if parsed.hostname not in OWN_HOSTS:
            continue
        path = parsed.path.strip("/")
        page = (
            Page.objects.live()
            .filter(url_path=menu.site.root_page.url_path + (path and f"{path}/"))
            .first()
        )
        if not page:
            continue
        value.update(
            link_type="page",
            page=page,
            external_url=None,
            anchor=parsed.fragment,
            query_string=parsed.query and f"?{parsed.query}",
        )
        count += 1
    if count:
        menu.items = [(block.block_type, block.value) for block in menu.items]
        menu.save()
    return count


class Command(BaseCommand):
    help = "Move the wagtailmenus main and footer menus to sites-conformes menus."

    @transaction.atomic
    def handle(self, *args, **options):
        for legacy_menu in LegacyMainMenu.objects.all():
            if count := convert(legacy_menu, MainMenu):
                legacy_menu.menu_items.all().delete()
                self.stdout.write(f"Main menu of {legacy_menu.site}: {count} links.")

        for legacy_menu in FlatMenu.objects.filter(handle=FOOTER_BOTTOM_HANDLE):
            if count := convert(legacy_menu, FooterBottomMenu):
                legacy_menu.delete()
                self.stdout.write(f"Footer menu of {legacy_menu.site}: {count} links.")

        for model in (MainMenu, FooterBottomMenu):
            for menu in model.objects.select_related("site__root_page"):
                if count := internalize(menu):
                    self.stdout.write(f"{menu}: {count} links to our own pages.")
