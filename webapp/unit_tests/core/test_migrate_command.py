import json
from datetime import datetime, timezone

import pytest
from django.apps import apps
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder
from sites_conformes.customimages.models import CustomImage
from taggit.models import Tag, TaggedItem
from wagtail.images.models import Image
from wagtail.models import Collection, Page, Revision

from core.management.commands.migrate import (
    APP_LABEL,
    LEGACY_APP_LABEL,
    copy_wagtail_images,
    move_centered_image_alt,
    rename_legacy_content_manager,
)


@pytest.mark.django_db
def test_legacy_content_manager_tables_and_records_take_the_core_label():
    # Arrange
    with connection.cursor() as cursor:
        cursor.execute(f"CREATE TABLE {LEGACY_APP_LABEL}_dummy (id integer)")
    MigrationRecorder(connection).record_applied(LEGACY_APP_LABEL, "0001_dummy")
    ContentType.objects.create(app_label=LEGACY_APP_LABEL, model="dummy")

    # Act
    renamed = rename_legacy_content_manager(connection)

    # Assert
    assert renamed == [f"{LEGACY_APP_LABEL}_dummy"]
    assert f"{APP_LABEL}_dummy" in connection.introspection.table_names()
    assert (APP_LABEL, "0001_dummy") in MigrationRecorder(
        connection
    ).applied_migrations()
    assert ContentType.objects.filter(app_label=APP_LABEL, model="dummy").exists()
    assert not ContentType.objects.filter(app_label=LEGACY_APP_LABEL).exists()


@pytest.mark.django_db
def test_renaming_does_nothing_on_an_upgraded_database():
    assert rename_legacy_content_manager(connection) == []


def _copy_wagtail_images():
    with connection.schema_editor() as schema_editor:
        copy_wagtail_images(apps, schema_editor)


@pytest.mark.django_db
def test_wagtail_images_are_copied_with_their_ids_columns_and_tags():
    # Arrange
    created_at = datetime(2024, 1, 2, tzinfo=timezone.utc)
    image = Image.objects.create(
        id=4242,
        title="Barbecue",
        file="original_images/barbecue.png",
        width=800,
        height=600,
        focal_point_x=10,
        collection=Collection.get_first_root_node(),
    )
    Image.objects.filter(id=image.id).update(created_at=created_at)
    tag = Tag.objects.create(name="jardin", slug="jardin")
    TaggedItem.objects.create(
        tag=tag, content_type=ContentType.objects.get_for_model(Image), object_id=4242
    )

    # Act
    _copy_wagtail_images()
    _copy_wagtail_images()

    # Assert
    copy = CustomImage.objects.get(id=4242)
    assert (copy.title, copy.file.name, copy.width, copy.height) == (
        "Barbecue",
        "original_images/barbecue.png",
        800,
        600,
    )
    assert copy.focal_point_x == 10
    assert copy.created_at == created_at
    assert list(copy.tags.values_list("name", flat=True)) == ["jardin"]
    assert (
        CustomImage.objects.create(
            title="New", file="original_images/new.png", width=1, height=1
        ).id
        > 4242
    )


def _revision(body):
    page_type = ContentType.objects.get_for_model(Page)
    return Revision.objects.create(
        content_type=page_type,
        base_content_type=page_type,
        object_id="1",
        content={"pk": 1, "title": "Vélo", "body": json.dumps(body)},
    )


@pytest.mark.django_db
def test_legacy_centered_images_of_revisions_take_an_image_block():
    # Arrange
    legacy = _revision(
        [
            {
                "type": "image",
                "id": "a",
                "value": {
                    "image": 12,
                    "alt": "Un vélo",
                    "width": "",
                    "image_ratio": "h-16-9",
                },
            }
        ]
    )
    converted_body = [
        {
            "type": "card",
            "id": "b",
            "value": {
                "image": {"image": 7, "alt_text": "", "decorative": True},
                "image_ratio": "",
            },
        }
    ]
    converted = _revision(converted_body)

    # Act
    with connection.schema_editor() as schema_editor:
        move_centered_image_alt(apps, schema_editor)

    # Assert
    legacy.refresh_from_db()
    (block,) = json.loads(legacy.content["body"])
    assert block["value"] == {
        "image": {"image": 12, "decorative": False, "alt_text": "Un vélo"},
        "width": "",
        "image_ratio": "h-16-9",
    }
    assert legacy.content["title"] == "Vélo"
    converted.refresh_from_db()
    assert json.loads(converted.content["body"]) == converted_body
