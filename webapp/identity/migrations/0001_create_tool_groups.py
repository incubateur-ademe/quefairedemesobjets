from django.db import migrations

# Copied from identity.groups: a migration must not change when the code does.
TOOL_GROUPS = ["metabase", "airflow-admin", "airflow-op", "airflow-viewer"]


def create_tool_groups(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    for name in TOOL_GROUPS:
        Group.objects.get_or_create(name=name)


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        # Not removed on rollback: members may have been added since.
        migrations.RunPython(create_tool_groups, migrations.RunPython.noop),
    ]
