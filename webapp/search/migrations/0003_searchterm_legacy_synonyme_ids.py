import django.contrib.postgres.fields
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("search", "0002_searchterm_disabled"),
    ]

    operations = [
        migrations.AddField(
            model_name="searchterm",
            name="legacy_synonyme_ids",
            field=django.contrib.postgres.fields.ArrayField(
                base_field=models.IntegerField(),
                default=list,
                editable=False,
                size=None,
            ),
        ),
    ]
