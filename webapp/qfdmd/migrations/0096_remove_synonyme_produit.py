from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("qfdmd", "0095_replace_legacy_synonymes"),
        ("qfdmo", "0195_remove_objet_and_qfdmd_produits"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="searchtag",
            name="legacy_existing_synonyme",
        ),
        migrations.RemoveField(
            model_name="produitpage",
            name="migree_depuis_synonymes_legacy",
        ),
        migrations.RemoveField(
            model_name="lien",
            name="produits",
        ),
        migrations.DeleteModel(
            name="LegacyIntermediateProduitPageSynonymeExclusion",
        ),
        migrations.DeleteModel(
            name="LegacyIntermediateSynonymePage",
        ),
        migrations.DeleteModel(
            name="LegacyIntermediateProduitPage",
        ),
        migrations.DeleteModel(
            name="ProduitLien",
        ),
        migrations.DeleteModel(
            name="Synonyme",
        ),
        migrations.DeleteModel(
            name="Produit",
        ),
    ]
