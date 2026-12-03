import pytest
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder

from core.management.commands.migrate import (
    APP_LABEL,
    LEGACY_APP_LABEL,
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
