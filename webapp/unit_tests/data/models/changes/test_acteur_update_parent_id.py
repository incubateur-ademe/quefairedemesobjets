"""
Test file for the ChangeActeurUpdateParentId model.

"""

import pytest

from data.models.changes import ChangeActeurUpdateParentId
from qfdmo.models import Acteur, RevisionActeur
from unit_tests.qfdmo.acteur_factory import ActeurFactory, RevisionActeurFactory


@pytest.mark.django_db
class TestChangeActeurUpdateParentId:
    def test_model_name(self):
        assert ChangeActeurUpdateParentId.name() == "acteur_update_parent_id"

    def test_raise_if_not_in_base(self):
        # If acteur doesn't exist in base, we should raise an error
        with pytest.raises(Acteur.DoesNotExist):
            ChangeActeurUpdateParentId(id="not found").validate()

    def test_ok_if_missing_in_revision(self):
        ActeurFactory(identifiant_unique="exists_in_base_only")
        ChangeActeurUpdateParentId(id="exists_in_base_only").validate()

    def test_created_in_revision_if_not_there(self):
        # Acteur should be updated in revision if not there
        ActeurFactory(identifiant_unique="child2")
        RevisionActeurFactory(identifiant_unique="parent2")
        data = {"parent_id": "parent2"}
        change = ChangeActeurUpdateParentId(id="child2", data=data)
        change.apply()

        rev = RevisionActeur.objects.get(pk="child2")
        assert rev.parent.identifiant_unique == "parent2"

    def test_created_revision_inherits_statut_from_acteur(self):
        # When the revision has to be created, its statut must be inherited
        # from the Acteur: a new revision defaults to ACTIF, which would
        # silently activate INACTIF acteurs (e.g. OSM acteurs kept INACTIF to
        # stay unpublished) as soon as the suggestion is applied.
        ActeurFactory(identifiant_unique="child_inactif", statut="INACTIF")
        RevisionActeurFactory(identifiant_unique="parent_inactif")
        data = {"parent_id": "parent_inactif"}
        ChangeActeurUpdateParentId(id="child_inactif", data=data).apply()

        rev = RevisionActeur.objects.get(pk="child_inactif")
        assert rev.statut == "INACTIF"
        assert rev.parent.identifiant_unique == "parent_inactif"

    def test_existing_revision_statut_is_not_modified(self):
        # The change only updates the parent: an existing revision keeps its
        # own statut (INACTIF here).
        ActeurFactory(identifiant_unique="child4", statut="INACTIF")
        RevisionActeurFactory(identifiant_unique="parent4")
        RevisionActeurFactory(identifiant_unique="child4", statut="INACTIF")
        data = {"parent_id": "parent4"}
        ChangeActeurUpdateParentId(id="child4", data=data).apply()

        rev = RevisionActeur.objects.get(pk="child4")
        assert rev.statut == "INACTIF"
        assert rev.parent.identifiant_unique == "parent4"

    def test_not_duplicated_in_revision_if_there(self):
        # Acteur should not be duplicated in revision if already there
        # and its parent id should be changed to the new one
        ActeurFactory(identifiant_unique="child3")
        old = RevisionActeurFactory(identifiant_unique="old")
        RevisionActeurFactory(identifiant_unique="parent3")
        RevisionActeurFactory(identifiant_unique="child3", parent=old)
        data = {"parent_id": "parent3"}
        change = ChangeActeurUpdateParentId(id="child3", data=data)
        change.apply()

        rev = RevisionActeur.objects.get(pk="child3")
        assert rev.parent.identifiant_unique == "parent3"
