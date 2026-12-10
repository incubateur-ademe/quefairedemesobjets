"""Tests for the SINOE × OSM pairing suggestions write task."""

import pandas as pd
import pytest
from cluster.tasks.business_logic.cluster_acteurs_parents_choose_new import (
    parent_id_generate,
)

from osm_sinoe.tasks.write_suggestions import (
    ACTEUR_TYPE_DECHETERIE,
    CHANGE_CREATE_AS_PARENT,
    CHANGE_UPDATE_PARENT_ID,
    CHANGE_VERIFY_REVISION,
    MODELE_PARENT_REVISION_ACTEUR,
    MODELE_REVISION_ACTEUR,
    OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT,
    READ_COLUMNS,
    _json_ready,
    _parent_data_new,
    _prepare_groupe,
    _prepare_groupes,
    _write_groupes,
)

pytestmark = pytest.mark.django_db

SINOE_IU = "ademesinoedecheteries_1001"
OSM_IU = "osm_123456"


def _pair_row(**overrides):
    """A single int_osm_sinoe row exposing every READ_COLUMNS column."""
    row = {
        "cluster_id": "osm_sinoe_1001_123456",
        "osm_identifiant_externe": 123456,
        "osm_identifiant_unique": OSM_IU,
        "osm_nom": "Déchèterie de la Ville",
        "osm_nom_commercial": None,
        "osm_adresse": "1 rue du Triage",
        "osm_code_postal": "69001",
        "osm_ville": "Lyon",
        "osm_latitude": 45.7640,
        "osm_longitude": 4.8357,
        "osm_telephone": None,
        "osm_email": "contact@example.org",
        "osm_url": "https://example.org",
        "osm_siret": None,
        "osm_horaires_osm": "Mo-Fr 09:00-12:00",
        "sinoe_identifiant_unique": SINOE_IU,
        "sinoe_identifiant_externe": "1001",
        "sinoe_nom": "Déchèterie de la Ville (SINOE)",
        "sinoe_adresse": "1 rue du Triage",
        "sinoe_code_postal": "69001",
        "sinoe_ville": "Lyon",
        "sinoe_siret": "12345678901234",
        "sinoe_telephone": "04 00 00 00 00",
        "sinoe_public_accueilli": "Particuliers",
        "sinoe_parent_id": None,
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


class TestParentDataNew:
    """Merge rules of the attributes of the parent to create."""

    def test_osm_value_priority_for_default_attributes(self):
        data = _parent_data_new(_pair_df().iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT)
        assert data["nom"] == "Déchèterie de la Ville"  # OSM, not "(SINOE)"
        assert data["adresse"] == "1 rue du Triage"
        assert data["telephone"] == "04 00 00 00 00"  # OSM empty → SINOE
        assert data["siret"] == "12345678901234"  # OSM empty → SINOE
        assert data["email"] == "contact@example.org"
        assert data["horaires_osm"] == "Mo-Fr 09:00-12:00"
        assert data["latitude"] == 45.7640
        assert data["longitude"] == 4.8357

    def test_sinoe_fallback_when_osm_value_empty(self):
        row = _pair_row(osm_nom="", osm_adresse=None, osm_telephone="  ")
        data = _parent_data_new(
            pd.DataFrame([row]).iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT
        )
        assert data["nom"] == "Déchèterie de la Ville (SINOE)"
        assert data["adresse"] == "1 rue du Triage"
        assert data["telephone"] == "04 00 00 00 00"

    def test_non_listed_attribute_always_uses_sinoe(self):
        attributes = [a for a in OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT if a != "nom"]
        data = _parent_data_new(_pair_df().iloc[0], attributes)
        assert data["nom"] == "Déchèterie de la Ville (SINOE)"

    def test_empty_list_propagates_nothing_but_sinoe(self):
        data = _parent_data_new(_pair_df().iloc[0], [])
        assert data == {
            "acteur_type": ACTEUR_TYPE_DECHETERIE,
            "nom": "Déchèterie de la Ville (SINOE)",
            "adresse": "1 rue du Triage",
            "code_postal": "69001",
            "ville": "Lyon",
            "telephone": "04 00 00 00 00",
            "siret": "12345678901234",
            "public_accueilli": "Particuliers",
        }

    def test_public_accueilli_always_from_sinoe(self):
        data = _parent_data_new(_pair_df().iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT)
        assert data["public_accueilli"] == "Particuliers"

    def test_no_source_id(self):
        data = _parent_data_new(_pair_df().iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT)
        assert "source_id" not in data
        assert "source" not in data
        assert "identifiant_unique" not in data


class TestPrepareGroupe:
    def test_creates_new_parent_by_default(self):
        groupe = _prepare_groupe(
            _pair_df().iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT
        )
        expected_parent = parent_id_generate([SINOE_IU, OSM_IU])
        assert groupe["fks"] == {"parent_revision_acteur_id": expected_parent}
        assert groupe["cluster_id"] == "osm_sinoe_1001_123456"
        assert groupe["contexte"]["parent_id"] == expected_parent

    def test_new_parent_id_is_deterministic(self):
        parent_a = _prepare_groupe(
            _pair_df().iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT
        )["fks"]["parent_revision_acteur_id"]
        parent_b = _prepare_groupe(
            _pair_df().iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT
        )["fks"]["parent_revision_acteur_id"]
        assert parent_a == parent_b
        # Same acteurs, different order of the ids → same parent
        other = parent_id_generate([OSM_IU, SINOE_IU])
        assert parent_a == other

    def test_parent_unitaires_create_as_parent_with_merged_data(self):
        groupe = _prepare_groupe(
            _pair_df().iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT
        )
        parent_id = groupe["fks"]["parent_revision_acteur_id"]
        parent_unitaires = [
            u
            for u in groupe["unitaires"]
            if u["modele"] == MODELE_PARENT_REVISION_ACTEUR
        ]
        assert all(
            u["parametres"] == {"change_model_name": CHANGE_CREATE_AS_PARENT}
            for u in parent_unitaires
        )
        assert all(u["ordre"] == 1 for u in parent_unitaires)
        assert all(u["identifiant_unique"] == parent_id for u in parent_unitaires)

        by_champs = {tuple(u["champs"]): u for u in parent_unitaires}
        assert by_champs[("acteur_type",)]["valeurs"] == [ACTEUR_TYPE_DECHETERIE]
        assert by_champs[("nom",)]["valeurs"] == ["Déchèterie de la Ville"]
        assert by_champs[("adresse",)]["valeurs"] == ["1 rue du Triage"]
        assert by_champs[("siret",)]["valeurs"] == ["12345678901234"]
        assert by_champs[("telephone",)]["valeurs"] == ["04 00 00 00 00"]
        assert by_champs[("public_accueilli",)]["valeurs"] == ["Particuliers"]
        # Coordinates are grouped in the same unitaire
        assert by_champs[("latitude", "longitude")]["valeurs"] == ["45.764", "4.8357"]
        # The parent never carries a source
        assert all("source" not in champ for champ in by_champs)

    def test_children_point_to_new_parent(self):
        groupe = _prepare_groupe(
            _pair_df().iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT
        )
        parent_id = groupe["fks"]["parent_revision_acteur_id"]
        enfants = [
            u for u in groupe["unitaires"] if u["modele"] == MODELE_REVISION_ACTEUR
        ]
        assert len(enfants) == 2
        for enfant in enfants:
            assert enfant["champs"] == ["parent_id"]
            assert enfant["valeurs"] == [parent_id]
            assert enfant["ordre"] == 2
            assert enfant["parametres"] == {
                "change_model_name": CHANGE_UPDATE_PARENT_ID
            }
        assert {e["identifiant_unique"] for e in enfants} == {SINOE_IU, OSM_IU}

    def test_contexte_compatible_avec_le_cluster(self):
        groupe = _prepare_groupe(
            _pair_df().iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT
        )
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
        parent_id = groupe["fks"]["parent_revision_acteur_id"]
        acteurs = contexte["acteurs"]
        assert [a["identifiant_unique"] for a in acteurs] == [
            parent_id,
            SINOE_IU,
            OSM_IU,
        ]
        parent, sinoe, osm = acteurs
        assert parent["change_model_name"] == CHANGE_CREATE_AS_PARENT
        assert parent["source_code"] is None
        assert sinoe["source_code"] == "ademesinoedecheteries"
        assert osm["source_code"] == "osm"

    def test_attaches_osm_to_existing_sinoe_parent(self):
        row = _pair_row(sinoe_parent_id="parent_sinoe_42")
        groupe = _prepare_groupe(
            pd.DataFrame([row]).iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT
        )
        assert groupe["fks"] == {"parent_revision_acteur_id": "parent_sinoe_42"}
        assert groupe["contexte"]["parent_id"] == "parent_sinoe_42"

    def test_existing_parent_no_parent_unitaire(self):
        row = _pair_row(sinoe_parent_id="parent_sinoe_42")
        groupe = _prepare_groupe(
            pd.DataFrame([row]).iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT
        )
        unitaires = groupe["unitaires"]
        assert len(unitaires) == 2
        assert all(u["modele"] == MODELE_REVISION_ACTEUR for u in unitaires)
        assert all(u["ordre"] == 2 for u in unitaires)
        assert {u["identifiant_unique"] for u in unitaires} == {SINOE_IU, OSM_IU}

    def test_existing_parent_sinoe_verify_osm_update(self):
        row = _pair_row(sinoe_parent_id="parent_sinoe_42")
        groupe = _prepare_groupe(
            pd.DataFrame([row]).iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT
        )
        by_id = {u["identifiant_unique"]: u for u in groupe["unitaires"]}
        assert by_id[SINOE_IU]["parametres"] == {
            "change_model_name": CHANGE_VERIFY_REVISION
        }
        assert by_id[SINOE_IU]["valeurs"] == ["parent_sinoe_42"]
        assert by_id[OSM_IU]["parametres"] == {
            "change_model_name": CHANGE_UPDATE_PARENT_ID
        }
        assert by_id[OSM_IU]["valeurs"] == ["parent_sinoe_42"]

    def test_skip_already_linked(self):
        already_linked = _pair_row(is_already_linked=True, osm_parent_id="parent_osm")
        groupe = _prepare_groupe(
            pd.DataFrame([already_linked]).iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT
        )
        assert groupe is None


class TestPrepareGroupes:
    def test_prepares_groups_and_cohorte_metadata(self):
        groupes, metadata = _prepare_groupes(
            _groupe_df(), OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT
        )
        assert len(groupes) == 1
        assert groupes[0]["cluster_id"] == "osm_sinoe_1001_123456"
        assert metadata == {
            "1) 🏷 Nombre de paires SINOE × OSM": 2,
            "2) 🔗 Nombre de paires déjà liées (ignorées)": 1,
            "3) ➕ Nombre de nouveaux parents à créer": 1,
            "4) 🔀 Nombre de rattachements à un parent SINOE existant": 0,
            "5) 🎯 Nombre de nouvelles paires (suggestions)": 1,
        }

    def test_metadata_counts_existing_parent_attachment(self):
        row_attach = _pair_row(
            cluster_id="osm_sinoe_1003_111222",
            osm_identifiant_externe=111222,
            osm_identifiant_unique="osm_111222",
            sinoe_identifiant_unique="ademesinoedecheteries_1003",
            sinoe_identifiant_externe="1003",
            sinoe_parent_id="parent_sinoe_42",
        )
        df = pd.DataFrame(
            [
                {col: _pair_row()[col] for col in READ_COLUMNS},
                {col: row_attach[col] for col in READ_COLUMNS},
            ]
        )
        groupes, metadata = _prepare_groupes(df, OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT)
        assert len(groupes) == 2
        assert metadata["3) ➕ Nombre de nouveaux parents à créer"] == 1
        assert metadata["4) 🔀 Nombre de rattachements à un parent SINOE existant"] == 1
        assert metadata["5) 🎯 Nombre de nouvelles paires (suggestions)"] == 2


class TestWriteGroupes:
    def test_writes_cohorte_groupe_and_unitaires(self):
        groupes, _ = _prepare_groupes(_pair_df(), OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT)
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
        parent_id = parent_id_generate([SINOE_IU, OSM_IU])
        assert groupe.parent_revision_acteur_id == parent_id
        assert groupe.contexte["cluster_id"] == "osm_sinoe_1001_123456"

        unitaires = SuggestionUnitaire.objects.filter(suggestion_groupe=groupe)
        assert unitaires.count() == 14

        parents = unitaires.filter(parent_revision_acteur_id=parent_id)
        assert parents.count() == 12
        assert all(
            su.parametres == {"change_model_name": CHANGE_CREATE_AS_PARENT}
            for su in parents
        )
        by_champs = {tuple(su.champs): su for su in parents}
        assert set(by_champs) == {
            ("acteur_type",),
            ("nom",),
            ("adresse",),
            ("code_postal",),
            ("ville",),
            ("telephone",),
            ("siret",),
            ("email",),
            ("url",),
            ("horaires_osm",),
            ("public_accueilli",),
            ("latitude", "longitude"),
        }
        assert by_champs[("acteur_type",)].valeurs == [ACTEUR_TYPE_DECHETERIE]

        enfants = unitaires.filter(revision_acteur_id__in=[SINOE_IU, OSM_IU])
        assert enfants.count() == 2
        assert all(su.champs == ["parent_id"] for su in enfants)
        assert all(su.valeurs == [parent_id] for su in enfants)
        assert all(
            su.parametres == {"change_model_name": CHANGE_UPDATE_PARENT_ID}
            for su in enfants
        )
