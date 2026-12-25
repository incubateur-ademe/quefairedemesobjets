from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import transaction
from wagtail.blocks.migrations.migrate_operation import MigrateStreamData
from wagtail.blocks.migrations.operations import BaseBlockOperation


class MarkDecorativeOperation(BaseBlockOperation):
    """Tick "decorative" on an image, whatever the format it was stored in."""

    def apply(self, block_value):
        if block_value is None:
            return None
        if isinstance(block_value, int):
            # Stored by the ImageChooserBlock that ImageBlock replaced
            return {"image": block_value, "decorative": True, "alt_text": ""}
        return {**block_value, "decorative": True}

    @property
    def operation_name_fragment(self):
        return "mark_decorative"


class Command(BaseCommand):
    help = (
        "Coche « image décorative » sur toutes les images infotri existantes "
        "(ProduitPage, leurs révisions, et Produit legacy). Idempotent, lancé "
        "par bin/post_deploy."
    )

    def handle(self, *args, **options):
        with transaction.atomic():
            for model_name in ("ProduitPage", "Produit"):
                # Reuse Wagtail's stream data migration, which also rewrites
                # the revisions of versioned models.
                MigrateStreamData(
                    "qfdmd",
                    model_name,
                    "infotri",
                    [(MarkDecorativeOperation(), "image")],
                ).migrate_stream_data_forward(apps, None)
                self.stdout.write(
                    f"{model_name}.infotri : images marquées décoratives."
                )
