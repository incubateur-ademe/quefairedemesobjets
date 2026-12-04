import pytest
from django.test import RequestFactory
from django.urls import resolve

from core.templatetags.share_tags import get_sharer_content
from qfdmd.models import AccessibilitySettings


def _sharer(shared_object):
    request = RequestFactory().get("/")
    request.resolver_match = resolve("/")
    return get_sharer_content(request, shared_object)


@pytest.mark.django_db
def test_share_titles_use_the_new_window_mention_setting():
    AccessibilitySettings.objects.create(new_window_mention="nouvel onglet")

    sharer = _sharer("Un objet")

    assert sharer["facebook"]["title"] == (
        "Partager sur Facebook : Un objet - nouvel onglet"
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    "network, label",
    [
        ("facebook", "Partager sur Facebook"),
        ("twitter", "Partager sur X (anciennement Twitter)"),
        ("linkedin", "Partager sur LinkedIn"),
        ("email", "Partager par email"),
    ],
)
class TestShareTitleRepeatsTheVisibleLabel:
    def test_with_a_shared_object(self, network, label):
        sharer = _sharer("Un objet")

        assert sharer[network]["label"] == label
        assert sharer[network]["title"] == f"{label} : Un objet - nouvelle fenêtre"

    @pytest.mark.parametrize("shared_object", ["", None])
    def test_without_a_shared_object(self, network, label, shared_object):
        sharer = _sharer(shared_object)

        assert sharer[network]["title"] == f"{label} - nouvelle fenêtre"
