"""The « Indiquer un objet » filter of the carte and the objet list of the
formulaire, seen from the outside: what is suggested, how many suggestions,
and which acteurs the chosen objet keeps.

Only `un_objet` and `un_synonyme` know how an objet is stored.
"""

import json

import pytest
from bs4 import BeautifulSoup
from django.contrib.gis.geos import Point
from django.urls import reverse
from django.utils.text import slugify

from qfdmd.models import ProduitPageSearchTerm, SearchTag, TaggedSearchTag
from qfdmo.models.acteur import ActeurStatus
from search.models import SearchTerm
from unit_tests.qfdmd.qfdmod_factory import ProduitPageFactory
from unit_tests.qfdmo.acteur_factory import (
    DisplayedActeurFactory,
    DisplayedPropositionServiceFactory,
)
from unit_tests.qfdmo.action_factory import ActionFactory, GroupeActionFactory
from unit_tests.qfdmo.sscatobj_factory import SousCategorieObjetFactory

WIDGET_LIMIT = 5
DEFAULT_LIMIT = 10
FORMULAIRE_LIMIT = 10
FILTRE_OBJET = "carte_filtres-synonyme"


def un_objet(nom: str, *sous_categories) -> SearchTerm:
    """An objet is the title of a live fiche, or one of its synonymes de
    recherche (`un_synonyme`)."""
    fiche = ProduitPageFactory(parent=None, title=nom)
    fiche.sous_categorie_objet.set(sous_categories)
    fiche.save()
    return ProduitPageSearchTerm.objects.get(produit_page=fiche)


def un_synonyme(nom: str, objet: SearchTerm, legacy_ids=()) -> SearchTag:
    tag = SearchTag.objects.create(
        name=nom, slug=slugify(nom), legacy_synonyme_ids=list(legacy_ids)
    )
    TaggedSearchTag.objects.create(tag=tag, content_object=objet.produit_page)
    return tag


def un_acteur(nom: str, sous_categorie):
    acteur = DisplayedActeurFactory(
        nom=nom, location=Point(1, 1), statut=ActeurStatus.ACTIF
    )
    proposition = DisplayedPropositionServiceFactory(
        acteur=acteur,
        action=ActionFactory(code="donner", groupe_action=GroupeActionFactory()),
    )
    proposition.sous_categories.add(sous_categorie)
    return acteur


def suggestions(client, **params) -> list[dict]:
    """The options of the carte autocomplete, in display order."""
    response = client.get(reverse("autocomplete_synonyme"), params)
    assert response.status_code == 200
    # The option template repeats `data-value`: browsers keep the first one.
    soup = BeautifulSoup(
        response.content, "html.parser", on_duplicate_attribute="ignore"
    )
    return [
        {
            "value": option["data-value"],
            "label": option["data-selected-value"],
            "text": " ".join(option.get_text().split()),
        }
        for option in soup.find_all(attrs={"role": "option"})
    ]


def acteurs_for(client, **params) -> set[str]:
    response = client.get(
        "/carte", {"map-latitude": 1, "map-longitude": 1, **params}, follow=True
    )
    assert response.status_code == 200
    return {acteur.nom for acteur in response.context["acteurs"]}


@pytest.fixture
def meubles():
    return SousCategorieObjetFactory(libelle="Meubles", code="meubles")


@pytest.fixture
def outils():
    return SousCategorieObjetFactory(libelle="Outillage", code="outillage")


@pytest.mark.django_db
class TestCarteAutocomplete:
    def test_nothing_is_suggested_without_a_query(self, client, meubles):
        un_objet("Chaise", meubles)

        assert suggestions(client) == []
        assert suggestions(client, q="") == []

    def test_an_objet_shows_its_name_and_its_first_sous_categorie(
        self, client, meubles
    ):
        un_objet("Chaise", meubles)

        assert suggestions(client, q="chaise") == [
            {
                "value": suggestions(client, q="chaise")[0]["value"],
                "label": "Chaise",
                "text": "Chaise Meubles",
            }
        ]

    def test_an_objet_without_sous_categorie_is_not_suggested(self, client, meubles):
        un_objet("Chaise longue", meubles)
        un_objet("Chaise orpheline")

        labels = [s["label"] for s in suggestions(client, q="chaise")]

        assert labels == ["Chaise longue"]

    def test_the_widget_limit_caps_the_suggestions(self, client, meubles):
        for index in range(DEFAULT_LIMIT + 2):
            un_objet(f"Chaise numéro {index}", meubles)

        assert len(suggestions(client, q="chaise", limit=WIDGET_LIMIT)) == WIDGET_LIMIT
        assert len(suggestions(client, q="chaise")) == DEFAULT_LIMIT

    def test_the_closest_then_the_shortest_name_comes_first(self, client, outils):
        un_objet("Perceuse à colonne", outils)
        un_objet("Perceuse", outils)
        un_objet("Tournevis", outils)

        labels = [s["label"] for s in suggestions(client, q="perceuse")]

        assert labels[:2] == ["Perceuse", "Perceuse à colonne"]

    def test_accents_and_case_are_ignored(self, client, meubles):
        un_objet("Canapé", meubles)

        for query in ("canape", "CANAPÉ", "canapé"):
            assert suggestions(client, q=query)[0]["label"] == "Canapé"

    def test_an_objet_with_several_sous_categories_is_suggested_once(
        self, client, meubles, outils
    ):
        un_objet("Établi", meubles, outils)

        assert len(suggestions(client, q="etabli")) == 1


@pytest.mark.django_db
class TestCarteFiltreObjet:
    def test_without_objet_every_acteur_is_kept(self, client, meubles, outils):
        un_acteur("Ressourcerie", meubles)
        un_acteur("Quincaillerie", outils)

        assert acteurs_for(client) == {"Ressourcerie", "Quincaillerie"}

    def test_the_suggested_objet_keeps_the_acteurs_of_its_sous_categorie(
        self, client, meubles, outils
    ):
        un_objet("Chaise", meubles)
        un_objet("Perceuse", outils)
        un_acteur("Ressourcerie", meubles)
        un_acteur("Quincaillerie", outils)
        chaise = suggestions(client, q="chaise")[0]["value"]

        assert acteurs_for(client, **{FILTRE_OBJET: chaise}) == {"Ressourcerie"}

    def test_an_objet_with_several_sous_categories_keeps_the_acteurs_of_each(
        self, client, meubles, outils
    ):
        autres = SousCategorieObjetFactory(libelle="Jouets", code="jouets")
        un_objet("Établi", meubles, outils)
        un_acteur("Ressourcerie", meubles)
        un_acteur("Quincaillerie", outils)
        un_acteur("Ludothèque", autres)
        etabli = suggestions(client, q="etabli")[0]["value"]

        assert acteurs_for(client, **{FILTRE_OBJET: etabli}) == {
            "Ressourcerie",
            "Quincaillerie",
        }

    def test_a_synonyme_keeps_the_acteurs_of_its_fiche(self, client, meubles, outils):
        un_synonyme("Fauteuil", un_objet("Chaise", meubles))
        un_acteur("Ressourcerie", meubles)
        un_acteur("Quincaillerie", outils)
        fauteuil = suggestions(client, q="fauteuil")[0]

        assert fauteuil["text"] == "Fauteuil Meubles"
        assert acteurs_for(client, **{FILTRE_OBJET: fauteuil["value"]}) == {
            "Ressourcerie"
        }

    def test_a_link_shared_with_a_legacy_synonyme_id_still_filters(
        self, client, meubles, outils
    ):
        un_synonyme("Fauteuil", un_objet("Chaise", meubles), legacy_ids=[987654])
        un_acteur("Ressourcerie", meubles)
        un_acteur("Quincaillerie", outils)

        assert acteurs_for(client, **{FILTRE_OBJET: 987654}) == {"Ressourcerie"}

    def test_an_unknown_objet_filters_nothing_out(self, client, meubles, outils):
        un_acteur("Ressourcerie", meubles)
        un_acteur("Quincaillerie", outils)

        for value in ("987654", "pas-un-id"):
            assert acteurs_for(client, **{FILTRE_OBJET: value}) == {
                "Ressourcerie",
                "Quincaillerie",
            }


@pytest.mark.django_db
class TestFormulaireListeObjets:
    def get(self, client, **params) -> list[dict]:
        response = client.get(reverse("qfdmo:get_synonyme_list"), params)
        assert response.status_code == 200
        return json.loads(response.content)

    def test_nothing_is_listed_without_a_query(self, client, meubles):
        un_objet("Chaise", meubles)

        assert self.get(client) == []

    def test_an_objet_carries_its_name_and_its_first_sous_categorie(
        self, client, meubles
    ):
        un_objet("Chaise", meubles)

        assert self.get(client, q="chaise") == [
            {"label": "Chaise", "sub_label": "Meubles", "identifier": meubles.id}
        ]

    def test_an_objet_without_sous_categorie_is_not_listed(self, client, meubles):
        un_objet("Chaise longue", meubles)
        un_objet("Chaise orpheline")

        assert [o["label"] for o in self.get(client, q="chaise")] == ["Chaise longue"]

    def test_the_list_is_capped(self, client, meubles):
        for index in range(FORMULAIRE_LIMIT + 5):
            un_objet(f"Chaise numéro {index}", meubles)

        assert len(self.get(client, q="chaise")) == FORMULAIRE_LIMIT

    def test_only_reemploi_drops_objets_that_cannot_be_reused(self, client, meubles):
        dechets = SousCategorieObjetFactory(
            libelle="Déchets dangereux", code="dechets", reemploi_possible=False
        )
        un_objet("Chaise", meubles)
        un_objet("Chaise amiantée", dechets)

        assert [
            o["label"] for o in self.get(client, q="chaise", only_reemploi="true")
        ] == ["Chaise"]
        assert len(self.get(client, q="chaise")) == 2
