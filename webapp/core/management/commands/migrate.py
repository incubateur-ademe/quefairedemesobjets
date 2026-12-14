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

Its copy of the Wagtail images to its CustomImage runs a dozen queries per
image: about 25 minutes for the 1,131 images of preprod, while the live
containers cannot serve the renamed tables. It is replaced by two statements.

TODO: remove the renaming and the image copy once every environment has been
upgraded, and the menu part once the top of the footer no longer uses
wagtailmenus.
"""

from importlib import import_module

from bernard.management.commands.migrate import Command as BernardMigrate
from django.core.management.color import no_style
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


def copy_wagtail_images(apps, schema_editor) -> None:
    """What sites-conformes' copy does, in bulk: same ids, every column, tags.

    Existing copies are updated and existing tags kept, as its
    update_or_create calls do. Unlike them, created_at keeps its value instead
    of auto_now_add's.
    """
    old_image = apps.get_model("wagtailimages", "Image")
    new_image = apps.get_model("sites_conformes_customimages", "CustomImage")
    content_type = apps.get_model("contenttypes", "ContentType")
    tagged_item = apps.get_model("taggit", "TaggedItem")

    connection = schema_editor.connection
    quote = connection.ops.quote_name
    columns = [
        quote(field.column)
        for field in old_image._meta.concrete_fields
        if field.column in {f.column for f in new_image._meta.concrete_fields}
    ]
    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in columns if c != quote("id"))
    old_type = content_type.objects.get_for_model(old_image)
    new_type = content_type.objects.get_for_model(new_image)

    with connection.cursor() as cursor:
        cursor.execute(
            f"INSERT INTO {quote(new_image._meta.db_table)} ({', '.join(columns)}) "
            f"SELECT {', '.join(columns)} FROM {quote(old_image._meta.db_table)} "
            f"ON CONFLICT (id) DO UPDATE SET {updates}"
        )
        cursor.execute(
            f"INSERT INTO {quote(tagged_item._meta.db_table)} "
            "(object_id, content_type_id, tag_id) "
            "SELECT DISTINCT src.object_id, %(new)s, src.tag_id "
            f"FROM {quote(tagged_item._meta.db_table)} src "
            "WHERE src.content_type_id = %(old)s AND NOT EXISTS ("
            f"  SELECT 1 FROM {quote(tagged_item._meta.db_table)} dst"
            "   WHERE dst.content_type_id = %(new)s"
            "   AND dst.object_id = src.object_id AND dst.tag_id = src.tag_id)",
            {"old": old_type.id, "new": new_type.id},
        )
        # Images keep their ids: the sequence moves past the highest one.
        for sql in connection.ops.sequence_reset_sql(no_style(), [new_image]):
            cursor.execute(sql)


def copy_wagtail_images_in_bulk() -> None:
    """Swap the per-image copy of sites-conformes for copy_wagtail_images."""
    module = import_module(
        "sites_conformes.customimages.migrations.0002_copy_wagtail_images"
    )
    (operation,) = module.Migration.operations
    operation.code = copy_wagtail_images


class Command(BernardMigrate):
    def handle(self, *args, **options):
        keep_wagtailmenus_entries()
        copy_wagtail_images_in_bulk()
        renamed = rename_legacy_content_manager(connections[options["database"]])
        if renamed:
            self.stdout.write(
                f"Renamed {len(renamed)} tables from {LEGACY_APP_LABEL} to {APP_LABEL}."
            )
        return super().handle(*args, **options)
