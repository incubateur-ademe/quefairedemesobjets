"""`migrate`, preceded by what a database from before sites-conformes 4 needs.

sites-conformes 4 merged its `content_manager` app into `core`: the tables,
migration records and content types of a database created with an earlier
version still carry the old app label. They are renamed here, then bern (the
"bernard" app) moves the content pages to our own model, and Django migrates.

Both steps do nothing on a new or an already upgraded database.

sites-conformes 4.4 also deletes every wagtailmenus entry, having converted
them to its own menus. That deletion is turned into a no-op: our menus are
converted afterwards by `convert_wagtailmenus`, and the top part of the footer
still renders a wagtailmenus flat menu.

TODO: remove the renaming once every environment has been upgraded, and the
menu part once the top of the footer no longer uses wagtailmenus.
"""

from importlib import import_module

from bernard.management.commands.migrate import Command as BernardMigrate
from django.db import connections, migrations, transaction

LEGACY_APP_LABEL = "sites_conformes_content_manager"
APP_LABEL = "sites_conformes_core"


def rename_legacy_content_manager(connection) -> list[str]:
    """Give the tables and records of the legacy app label the current one."""
    with transaction.atomic(using=connection.alias), connection.cursor() as cursor:
        tables = connection.introspection.table_names(cursor)
        if "django_migrations" not in tables:
            return []
        legacy_tables = [t for t in tables if t.startswith(f"{LEGACY_APP_LABEL}_")]
        quote = connection.ops.quote_name
        for table in legacy_tables:
            renamed = APP_LABEL + table.removeprefix(LEGACY_APP_LABEL)
            cursor.execute(f"ALTER TABLE {quote(table)} RENAME TO {quote(renamed)}")
        cursor.execute(
            "UPDATE django_migrations SET app = %s WHERE app = %s",
            [APP_LABEL, LEGACY_APP_LABEL],
        )
        if "django_content_type" in tables:
            cursor.execute(
                "UPDATE django_content_type SET app_label = %s WHERE app_label = %s",
                [APP_LABEL, LEGACY_APP_LABEL],
            )
        return legacy_tables


def keep_wagtailmenus_entries() -> None:
    """Neutralise the migration of sites-conformes that deletes them."""
    module = import_module(
        "sites_conformes.menus.migrations.0004_delete_legacy_menu_entries"
    )
    (operation,) = module.Migration.operations
    operation.code = migrations.RunPython.noop


class Command(BernardMigrate):
    def handle(self, *args, **options):
        keep_wagtailmenus_entries()
        renamed = rename_legacy_content_manager(connections[options["database"]])
        if renamed:
            self.stdout.write(
                f"Renamed {len(renamed)} tables from {LEGACY_APP_LABEL} to {APP_LABEL}."
            )
        return super().handle(*args, **options)
