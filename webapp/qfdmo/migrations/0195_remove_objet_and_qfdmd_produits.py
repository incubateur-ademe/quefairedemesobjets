from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("qfdmd", "0095_replace_legacy_synonymes"),
        ("qfdmo", "0194_remove_souscategorieobjet_afficher_fields"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="souscategorieobjet",
            name="qfdmd_produits",
        ),
        migrations.DeleteModel(
            name="Objet",
        ),
    ]
