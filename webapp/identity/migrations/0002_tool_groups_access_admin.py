from django.db import migrations

# Copied from identity.groups: a migration must not change when the code does.
TOOL_GROUPS = ["metabase", "airflow-admin", "airflow-op", "airflow-viewer"]


def grant_admin_access(apps, schema_editor):
    """Members of the tool groups log in through the Wagtail admin and enrol
    their second factor there: Wagtail only lets them in with access_admin."""
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    access_admin = Permission.objects.get(
        content_type__app_label="wagtailadmin", codename="access_admin"
    )
    for group in Group.objects.filter(name__in=TOOL_GROUPS):
        group.permissions.add(access_admin)


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0001_create_tool_groups"),
        ("wagtailadmin", "0001_create_admin_access_permissions"),
    ]

    operations = [
        migrations.RunPython(grant_admin_access, migrations.RunPython.noop),
    ]
