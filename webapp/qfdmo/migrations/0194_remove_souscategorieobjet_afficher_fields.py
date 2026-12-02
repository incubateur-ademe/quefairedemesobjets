from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("qfdmo", "0193_alter_acteur_exclusivite_de_reprisereparation_and_more"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="souscategorieobjet",
            name="afficher",
        ),
        migrations.RemoveField(
            model_name="souscategorieobjet",
            name="afficher_carte",
        ),
    ]
