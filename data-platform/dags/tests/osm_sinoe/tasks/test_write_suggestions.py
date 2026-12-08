"""Tests for the SINOE × OSM pairing suggestions write task."""

import pandas as pd
import pytest

from osm_sinoe.tasks.write_suggestions import (
    CHANGE_KEEP_AS_PARENT,
    CHANGE_UPDATE_PARENT_ID,
    MODELE_PARENT_REVISION_ACTEUR,
    MODELE_REVISION_ACTEUR,
    READ_COLUMNS,
    _json_ready,
    _prepare_groupe,
    _prepare_groupes,
    _write_groupes,
)

pytestmark = pytest.mark.django_db


def _pair_row(**overrides):
    """A single int_osm_sinoe row exposing every READ_COLUMNS column."""
    row = {
        "cluster_id": "osm_sinoe_1001_123456",
        "osm_identifiant_externe": 123456,
        "osm_identifiant_unique": "osm_123456",
        "osm_nom": "Déchèterie de la Ville",
        "osm_nom_commercial": None,
        "osm_adresse": "1 rue du Triage",
        "osm_code_postal": "69001",
        "osm_ville": "Lyon",
        "osm_latitude": 45.7640,
        "osm_longitude": 4.8357,
        "sinoe_identifiant_unique": "ademesinoedecheteries_1001",
        "sinoe_identifiant_externe": "1001",
        "sinoe_nom": "Déchèterie de la Ville (SINOE)",
        "sinoe_adresse": "1 rue du Triage",
        "sinoe_code_postal": "69001",
        "sinoe_ville": "Lyon",
        "sinoe_siret": "12345678901234",
        "osm_parent_id": None,
        "is_already_linked": False,
    }
    row.update(overrides)
    return row


def _pair_df(**overrides) -> pd.DataFrame:
    return pd.DataFrame([{col: _pair_row(**overrides)[col] for col in READ_COLUMNS}])


def _groupe_df() -> pd.DataFrame:
    """Two rows: one new pair, one already linked pair."""
    already_linked = _pair_row(
        cluster_id="osm_sinoe_1002_654321",
        osm_identifiant_externe=654321,
        osm_identifiant_unique="osm_654321",
        sinoe_identifiant_unique="ademesinoedecheteries_1002",
        sinoe_identifiant_externe="1002",
        osm_parent_id="ademesinoedecheteries_1002",
        is_already_linked=True,
    )
    return pd.DataFrame(
        [
            {col: _pair_row()[col] for col in READ_COLUMNS},
            {col: already_linked[col] for col in READ_COLUMNS},
        ]
    )


class TestJsonReady:
    def test_numpy_float_nan_becomes_none(self):
        assert _json_ready(float("nan")) is None

    def test_numpy_scalar_becomes_python_scalar(self):
        assert _json_ready(pd.Series([1])[0]) == 1

    def test_none_stays_none(self):
        assert _json_ready(None) is None

    def test_dict_is_recursed(self):
        assert _json_ready({"a": [1.0, None], "b": "x"}) == {"a": [1.0, None], "b": "x"}


class TestPrepareGroupe:
    def test_prepares_fks_and_parent(self):
        groupe = _prepare_groupe(_pair_df().iloc[0])
        assert groupe["fks"] == {
            "parent_revision_acteur_id": "ademesinoedecheteries_1001"
        }
        assert groupe["cluster_id"] == "osm_sinoe_1001_123456"

    def test_two_unitaires_in_order(self):
        groupe = _prepare_groupe(_pair_df().iloc[0])
        unitaires = groupe["unitaires"]
        assert len(unitaires) == 2

        parent, enfant = unitaires
        assert parent["modele"] == MODELE_PARENT_REVISION_ACTEUR
        assert parent["identifiant_unique"] == "ademesinoedecheteries_1001"
        assert parent["champs"] == []
        assert parent["valeurs"] == []
        assert parent["ordre"] == 1
        assert parent["parametres"] == {"change_model_name": CHANGE_KEEP_AS_PARENT}

        assert enfant["modele"] == MODELE_REVISION_ACTEUR
        assert enfant["identifiant_unique"] == "osm_123456"
        assert enfant["champs"] == ["parent_id"]
        assert enfant["valeurs"] == ["ademesinoedecheteries_1001"]
        assert enfant["ordre"] == 2
        assert enfant["parametres"] == {"change_model_name": CHANGE_UPDATE_PARENT_ID}

    def test_contexte_compatible_avec_le_cluster(self):
        groupe = _prepare_groupe(_pair_df().iloc[0])
        contexte = groupe["contexte"]
        assert set(
            [
                "cluster_id",
                "parent_id",
                "cluster_fields_exact",
                "cluster_fields_fuzzy",
                "acteurs",
            ]
        ) <= set(contexte)
        assert contexte["parent_id"] == "ademesinoedecheteries_1001"
        acteurs = contexte["acteurs"]
        assert {a["identifiant_unique"] for a in acteurs} == {
            "ademesinoedecheteries_1001",
            "osm_123456",
        }

    def test_skip_already_linked(self):
        already_linked = _pair_row(is_already_linked=True)
        assert _prepare_groupe(pd.DataFrame([already_linked]).iloc[0]) is None


class TestPrepareGroupes:
    def test_skips_already_linked_rows(self):
        groupes, metadata = _prepare_groupes(_groupe_df())
        assert len(groupes) == 1
        assert groupes[0]["cluster_id"] == "osm_sinoe_1001_123456"
        assert metadata["1) 🏷 Nombre de paires SINOE × OSM"] == 2
        assert metadata["2) 🔗 Nombre de paires déjà liées (ignorées)"] == 1
        assert metadata["3) 🎯 Nombre de nouvelles paires (suggestions)"] == 1


class TestWriteGroupes:
    def test_writes_cohorte_groupe_and_unitaires(self):
        groupes, _ = _prepare_groupes(_pair_df())
        _write_groupes(
            groupes=groupes,
            identifiant_action="osm_sinoe_suggestions",
            identifiant_execution="run-1",
            metadata={"nombre_paires": 1},
        )

        from data.models.suggestion import (
            SuggestionAction,
            SuggestionCohorte,
            SuggestionGroupe,
            SuggestionStatut,
            SuggestionUnitaire,
        )

        cohortes = SuggestionCohorte.objects.filter(
            identifiant_action="osm_sinoe_suggestions"
        )
        assert cohortes.count() == 1
        cohorte = cohortes.first()
        assert cohorte.type_action == SuggestionAction.CLUSTERING
        assert cohorte.statut == SuggestionStatut.AVALIDER
        assert cohorte.identifiant_execution == "run-1"
        assert cohorte.metadata == {"nombre_paires": 1}

        groupes = SuggestionGroupe.objects.filter(suggestion_cohorte=cohorte)
        assert groupes.count() == 1
        groupe = groupes.first()
        assert groupe.statut == SuggestionStatut.AVALIDER
        assert groupe.parent_revision_acteur_id == "ademesinoedecheteries_1001"
        assert groupe.contexte["cluster_id"] == "osm_sinoe_1001_123456"

        unitaires = SuggestionUnitaire.objects.filter(suggestion_groupe=groupe)
        assert unitaires.count() == 2
        by_id = {
            su.parent_revision_acteur_id or su.revision_acteur_id: su
            for su in unitaires
        }
        parent = by_id["ademesinoedecheteries_1001"]
        assert parent.suggestion_modele == MODELE_PARENT_REVISION_ACTEUR
        assert parent.champs == []
        assert parent.valeurs == []
        enfant = by_id["osm_123456"]
        assert enfant.suggestion_modele == MODELE_REVISION_ACTEUR
        assert enfant.acteur_id == "osm_123456"
        assert enfant.revision_acteur_id == "osm_123456"
        assert (enfant.champs, enfant.valeurs) == (
            ["parent_id"],
            ["ademesinoedecheteries_1001"],
        )
