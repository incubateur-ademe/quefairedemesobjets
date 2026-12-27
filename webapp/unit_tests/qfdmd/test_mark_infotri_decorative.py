import json

import pytest
from django.core.files.images import ImageFile
from django.core.management import call_command
from django.template.loader import render_to_string
from wagtail.images import get_image_model
from wagtail.images.tests.utils import get_test_image_file

from unit_tests.qfdmd.qfdmod_factory import ProduitFactory, ProduitPageFactory


@pytest.fixture
def image():
    return get_image_model().objects.create(
        title="Infotri pour Chaussures",
        file=ImageFile(get_test_image_file(), name="infotri.png"),
    )


def _infotri(value):
    return json.dumps([{"type": "image", "id": "infotri-1", "value": value}])


@pytest.mark.django_db
class TestMarkInfotriDecorative:
    @pytest.mark.parametrize(
        "build_value",
        [
            lambda pk: {"image": pk, "decorative": False, "alt_text": "Infotri"},
            lambda pk: {"image": pk, "alt_text": "Infotri"},
            lambda pk: pk,
        ],
        ids=["image_block", "without_decorative_key", "image_chooser_block"],
    )
    def test_page_revision_and_produit_are_marked(self, image, build_value):
        infotri = _infotri(build_value(image.pk))
        page = ProduitPageFactory(infotri=infotri)
        page.save_revision()
        produit = ProduitFactory(infotri=infotri)

        # Twice: bin/post_deploy runs it on every deploy
        call_command("mark_infotri_decorative")
        call_command("mark_infotri_decorative")

        page.refresh_from_db()
        produit.refresh_from_db()
        draft = page.get_latest_revision_as_object()
        for instance in (page, draft, produit):
            block = instance.infotri[0]
            assert block.value.pk == image.pk
            assert block.value.decorative is True

        html = render_to_string(
            "ui/components/produit/_infotri.html", {"infotri": page.infotri}
        )
        assert 'alt=""' in html

    def test_page_without_infotri_is_untouched(self):
        page = ProduitPageFactory(infotri=[])

        call_command("mark_infotri_decorative")

        page.refresh_from_db()
        assert len(page.infotri) == 0
