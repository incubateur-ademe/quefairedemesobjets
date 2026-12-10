"""Tests for the SINOE × OSM pairing suggestions write task."""

import pandas as pd
import pytest
from cluster.tasks.business_logic.cluster_acteurs_parents_choose_new import (
    parent_id_generate,
)
from django.contrib.gis.geos import Point
from unit_tests.qfdmo.acteur_factory import ActeurFactory, RevisionActeurFactory

from osm_sinoe.tasks.write_suggestions import (
    ACTEUR_TYPE_DECHETERIE,
    CHANGE_CREATE_AS_PARENT,
    CHANGE_KEEP_AS_PARENT,
    CHANGE_UPDATE_PARENT_ID,
    CHANGE_VERIFY_REVISION,
    MODELE_PARENT_REVISION_ACTEUR,
    MODELE_REVISION_ACTEUR,
    OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT,
    RAISON_PARENT_MAJ,
    READ_COLUMNS,
    _json_ready,
    _parent_data_new,
    _prepare_groupe,
    _prepare_groupes,
    _with_db,
    _write_groupes,
)

pytestmark = pytest.mark.django_db

SINOE_IU = "ademesinoedecheteries_1001"
OSM_IU = "osm_123456"


def _pair_row(**overrides):
    """A single enriched int_osm_sinoe row.

    The dbt model provides the 4 id columns only (``READ_COLUMNS``) ;
    ``_with_db`` then reads the values and the parents from the webapp
    database. This helper exposes the full enriched shape, as produced by
    ``_with_db``.
    """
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
        "parent_children": 0,
    }
    row.update(overrides)
    return row


def _raw_pair_df(**overrides) -> pd.DataFrame:
    """A raw int_osm_sinoe dataframe (ids only, as read from the warehouse)."""
    return pd.DataFrame([{col: _pair_row(**overrides)[col] for col in READ_COLUMNS}])


def _pair_df(**overrides) -> pd.DataFrame:
    """An enriched pair dataframe (ids + values/parents from the webapp)."""
    return pd.DataFrame([_pair_row(**overrides)])


def _groupe_df() -> pd.DataFrame:
    """Two raw pairs: one new, one already linked (linked in the DB)."""
    already_linked = _pair_row(
        cluster_id="osm_sinoe_1002_654321",
        osm_identifiant_externe=654321,
        osm_identifiant_unique="osm_654321",
        sinoe_identifiant_unique="ademesinoedecheteries_1002",
        osm_parent_id="ademesinoedecheteries_1002",
        is_already_linked=True,
    )
    return pd.DataFrame(
        [
            {col: _pair_row()[col] for col in READ_COLUMNS},
            {col: already_linked[col] for col in READ_COLUMNS},
        ]
    )


def _seed_full_pair_values():
    """Seed SINOE/OSM acteurs with the :func:`_pair_row` values in the DB.

    The preparation reads the values from the webapp database (not from the
    dbt rows) : seeding them reproduces the :func:`_pair_row` merged data.
    """
    RevisionActeurFactory(
        pk=SINOE_IU,
        nom="Déchèterie de la Ville (SINOE)",
        adresse="1 rue du Triage",
        code_postal="69001",
        ville="Lyon",
        telephone="04 00 00 00 00",
        siret="12345678901234",
        public_accueilli="Particuliers",
    )
    RevisionActeurFactory(
        pk=OSM_IU,
        nom="Déchèterie de la Ville",
        adresse="1 rue du Triage",
        code_postal="69001",
        ville="Lyon",
        email="contact@example.org",
        url="https://example.org",
        horaires_osm="Mo-Fr 09:00-12:00",
        location=Point(4.8357, 45.764),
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

    def test_existing_parent_propagates_osm_attributes_as_keep(self):
        row = _pair_row(sinoe_parent_id="parent_sinoe_42")
        groupe = _prepare_groupe(
            pd.DataFrame([row]).iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT
        )
        parents = [
            u
            for u in groupe["unitaires"]
            if u["modele"] == MODELE_PARENT_REVISION_ACTEUR
        ]
        assert parents
        assert all(u["ordre"] == 1 for u in parents)
        assert all(u["identifiant_unique"] == "parent_sinoe_42" for u in parents)
        assert all(
            u["parametres"] == {"change_model_name": CHANGE_KEEP_AS_PARENT}
            for u in parents
        )
        assert all(u["raison"] == RAISON_PARENT_MAJ for u in parents)

        by_champs = {tuple(u["champs"]): u for u in parents}
        # Seuls les champs listés avec une valeur OSM non vide sont propagés :
        # acteur_type, et les champs OSM vides (telephone, siret,
        # nom_commercial), ne sont pas touchés.
        assert set(by_champs) == {
            ("nom",),
            ("adresse",),
            ("code_postal",),
            ("ville",),
            ("email",),
            ("url",),
            ("horaires_osm",),
            ("latitude", "longitude"),
        }
        assert by_champs[("nom",)]["valeurs"] == ["Déchèterie de la Ville"]
        assert by_champs[("latitude", "longitude")]["valeurs"] == ["45.764", "4.8357"]
        assert all("source" not in champ for champ in by_champs)

    def test_existing_parent_respects_attributes_subset(self):
        row = _pair_row(sinoe_parent_id="parent_sinoe_42")
        groupe = _prepare_groupe(pd.DataFrame([row]).iloc[0], ["nom"])
        parents = [
            u
            for u in groupe["unitaires"]
            if u["modele"] == MODELE_PARENT_REVISION_ACTEUR
        ]
        assert len(parents) == 1
        assert parents[0]["champs"] == ["nom"]
        assert parents[0]["valeurs"] == ["Déchèterie de la Ville"]
        assert parents[0]["parametres"] == {"change_model_name": CHANGE_KEEP_AS_PARENT}

    def test_existing_parent_without_propagatable_value_writes_single_empty_unitaire(
        self,
    ):
        row = _pair_row(
            sinoe_parent_id="parent_sinoe_42",
            osm_nom="",
            osm_nom_commercial=None,
            osm_adresse="",
            osm_code_postal="",
            osm_ville="",
            osm_latitude=None,
            osm_longitude=None,
            osm_telephone=None,
            osm_email="",
            osm_url="",
            osm_siret=None,
            osm_horaires_osm="",
        )
        groupe = _prepare_groupe(
            pd.DataFrame([row]).iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT
        )
        parents = [
            u
            for u in groupe["unitaires"]
            if u["modele"] == MODELE_PARENT_REVISION_ACTEUR
        ]
        # 1 unitaire sans champ pour que le changement existe
        assert len(parents) == 1
        assert parents[0]["champs"] == []
        assert parents[0]["valeurs"] == []
        assert parents[0]["parametres"] == {"change_model_name": CHANGE_KEEP_AS_PARENT}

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

    def test_metadata_new_parent_counts_both_acteurs(self):
        groupe = _prepare_groupe(
            _pair_df().iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT
        )
        assert groupe["metadata"] == {
            "nombre_acteurs": 2,
            "nombre_parents_a_creer": 1,
            "nombre_enfants_a_rattacher": 2,
        }

    def test_metadata_attach_counts_the_parents_other_children(self):
        row = _pair_row(sinoe_parent_id="parent_sinoe_42", parent_children=3)
        groupe = _prepare_groupe(
            pd.DataFrame([row]).iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT
        )
        # 3 enfants déjà rattachés au parent (dont le SINOE) + 1 acteur OSM
        assert groupe["metadata"] == {
            "nombre_acteurs": 4,
            "nombre_parents_a_creer": 0,
            "nombre_enfants_a_rattacher": 1,
        }

    def test_metadata_attach_without_children_column_defaults_to_osm_only(self):
        row = _pair_row(sinoe_parent_id="parent_sinoe_42")
        row.pop("parent_children")
        groupe = _prepare_groupe(
            pd.DataFrame([row]).iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT
        )
        assert groupe["metadata"]["nombre_acteurs"] == 1

    def test_existing_parent_contexte_includes_parent_acteur(self):
        row = _pair_row(sinoe_parent_id="parent_sinoe_42")
        groupe = _prepare_groupe(
            pd.DataFrame([row]).iloc[0], OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT
        )
        acteurs = groupe["contexte"]["acteurs"]
        assert [a["identifiant_unique"] for a in acteurs] == [
            "parent_sinoe_42",
            SINOE_IU,
            OSM_IU,
        ]
        parent, sinoe, osm = acteurs
        assert parent["change_model_name"] == CHANGE_KEEP_AS_PARENT
        assert parent["source_code"] is None
        assert sinoe["change_model_name"] == CHANGE_VERIFY_REVISION
        assert osm["change_model_name"] == CHANGE_UPDATE_PARENT_ID


class TestPrepareGroupes:
    def test_prepares_groups_and_cohorte_metadata(self):
        # L'acteur OSM de la 2e paire a déjà un parent en base webapp :
        # la paire est résolue comme déjà liée depuis la base, pas le dbt.
        osm_parent = RevisionActeurFactory(pk="parent_osm_654321")
        RevisionActeurFactory(pk="osm_654321", parent=osm_parent)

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
        # Le SINOE de la 2e paire a un parent en base webapp → rattachement.
        RevisionActeurFactory(
            pk="ademesinoedecheteries_1003",
            parent=RevisionActeurFactory(pk="parent_sinoe_42"),
        )
        row_attach = _pair_row(
            cluster_id="osm_sinoe_1003_111222",
            osm_identifiant_externe=111222,
            osm_identifiant_unique="osm_111222",
            sinoe_identifiant_unique="ademesinoedecheteries_1003",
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


class TestWithDb:
    """Le parent et les valeurs des acteurs sont lus dans la base webapp."""

    def test_parent_of_sinoe_is_read_from_db(self):
        parent = RevisionActeurFactory(pk="parent_sinoe_42")
        RevisionActeurFactory(pk=SINOE_IU, parent=parent)
        # Le dbt ne fournit que les identifiants : le parent vient de la base.
        enriched = _with_db(_raw_pair_df())

        assert enriched.iloc[0]["sinoe_parent_id"] == "parent_sinoe_42"
        assert enriched.iloc[0]["osm_parent_id"] is None
        assert not enriched.iloc[0]["is_already_linked"]

    def test_osm_value_is_read_from_db_when_absent_from_dbt(self):
        RevisionActeurFactory(pk=OSM_IU, nom="Déchèterie de la Ville")
        enriched = _with_db(_raw_pair_df())

        assert enriched.iloc[0]["osm_nom"] == "Déchèterie de la Ville"

    def test_osm_value_read_from_acteur_when_no_revision(self):
        # Les acteurs OSM sont importés comme Acteur, sans RevisionActeur :
        # les valeurs sont lues sur la table Acteur en repli.
        ActeurFactory(
            pk=OSM_IU,
            nom="Déchèterie du Malzieu",
            adresse="931 Route de St Alban",
            code_postal="48140",
            ville="Le Malzieu-Ville",
            location=Point(3.3495527, 44.8509713),
        )
        enriched = _with_db(_raw_pair_df())

        assert enriched.iloc[0]["osm_nom"] == "Déchèterie du Malzieu"
        assert enriched.iloc[0]["osm_adresse"] == "931 Route de St Alban"
        assert enriched.iloc[0]["osm_ville"] == "Le Malzieu-Ville"
        assert enriched.iloc[0]["osm_latitude"] == pytest.approx(44.8509713)
        assert enriched.iloc[0]["osm_longitude"] == pytest.approx(3.3495527)

    def test_already_linked_is_read_from_db(self):
        parent = RevisionActeurFactory(pk="parent_osm")
        RevisionActeurFactory(pk=OSM_IU, parent=parent)
        enriched = _with_db(_raw_pair_df())

        assert enriched.iloc[0]["osm_parent_id"] == "parent_osm"
        assert enriched.iloc[0]["is_already_linked"]

    def test_values_are_read_from_db(self):
        RevisionActeurFactory(
            pk=SINOE_IU,
            nom="Déchèterie de la Ville (SINOE)",
            telephone="04 00 00 00 00",
            siret="12345678901234",
            public_accueilli="Particuliers",
        )
        enriched = _with_db(_raw_pair_df())

        assert enriched.iloc[0]["sinoe_nom"] == "Déchèterie de la Ville (SINOE)"
        assert enriched.iloc[0]["sinoe_telephone"] == "04 00 00 00 00"
        assert enriched.iloc[0]["sinoe_public_accueilli"] == "Particuliers"
        # L'acteur OSM n'est pas en base : aucune valeur à lire
        assert enriched.iloc[0]["osm_nom"] is None

    def test_parent_children_counts_the_other_children(self):
        parent = RevisionActeurFactory(pk="parent_sinoe_42")
        RevisionActeurFactory(pk=SINOE_IU, parent=parent)
        RevisionActeurFactory(pk="child_a", parent=parent)
        RevisionActeurFactory(pk="child_b", parent=parent)
        enriched = _with_db(_raw_pair_df())

        # 3 enfants déjà rattachés (dont le SINOE), l'OSM pas encore
        assert enriched.iloc[0]["parent_children"] == 3

    def test_parent_children_zero_when_no_existing_child(self):
        enriched = _with_db(_raw_pair_df(sinoe_parent_id=None))
        assert enriched.iloc[0]["parent_children"] == 0


class TestPrepareGroupesDbDriven:
    """Les décisions de préparation sont prises depuis la base webapp."""

    def test_parent_infered_from_db_and_not_from_dbt(self):
        parent = RevisionActeurFactory(pk="parent_sinoe_42")
        RevisionActeurFactory(pk=SINOE_IU, parent=parent)
        RevisionActeurFactory(pk="child_a", parent=parent)
        row = _pair_row(sinoe_parent_id=None)
        df = pd.DataFrame([{col: row[col] for col in READ_COLUMNS}])

        groupes, metadata = _prepare_groupes(df, OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT)
        assert len(groupes) == 1
        groupe = groupes[0]
        assert groupe["fks"] == {"parent_revision_acteur_id": "parent_sinoe_42"}
        assert groupe["metadata"] == {
            # 2 enfants du parent en base (dont le SINOE) + 1 OSM rattaché
            "nombre_acteurs": 3,
            "nombre_parents_a_creer": 0,
            "nombre_enfants_a_rattacher": 1,
        }
        assert metadata["4) 🔀 Nombre de rattachements à un parent SINOE existant"] == 1

    def test_existing_parent_propagates_db_values(self):
        parent = RevisionActeurFactory(pk="parent_sinoe_42")
        RevisionActeurFactory(
            pk=SINOE_IU,
            parent=parent,
            nom="Déchèterie SINOE",
            adresse="1 rue du Triage",
        )
        # L'OSM n'est pas encore rattaché au parent : paire à traiter.
        RevisionActeurFactory(
            pk=OSM_IU,
            nom="Déchèterie OSM",
            adresse="99 avenue de la Gare",
        )
        row = _pair_row(sinoe_parent_id=None)
        df = pd.DataFrame([{col: row[col] for col in READ_COLUMNS}])

        groupes, _ = _prepare_groupes(df, ["nom", "adresse"])
        groupe = groupes[0]
        assert groupe["fks"] == {"parent_revision_acteur_id": "parent_sinoe_42"}
        parents = [
            u
            for u in groupe["unitaires"]
            if u["modele"] == MODELE_PARENT_REVISION_ACTEUR
        ]
        assert all(
            u["parametres"] == {"change_model_name": CHANGE_KEEP_AS_PARENT}
            for u in parents
        )
        by_champs = {tuple(u["champs"]): u for u in parents}
        assert set(by_champs) == {("nom",), ("adresse",)}
        assert by_champs[("nom",)]["valeurs"] == ["Déchèterie OSM"]
        assert by_champs[("adresse",)]["valeurs"] == ["99 avenue de la Gare"]

    def test_osm_with_db_parent_is_skipped(self):
        parent = RevisionActeurFactory(pk="parent_osm")
        RevisionActeurFactory(pk=OSM_IU, parent=parent)
        # Le dbt ne fournit que les identifiants : le lien vient de la base.
        row = _pair_row(osm_parent_id=None, is_already_linked=False)
        df = pd.DataFrame([{col: row[col] for col in READ_COLUMNS}])

        groupes, metadata = _prepare_groupes(df, OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT)
        assert groupes == []
        assert metadata["2) 🔗 Nombre de paires déjà liées (ignorées)"] == 1


class TestWriteGroupes:
    def test_writes_cohorte_groupe_and_unitaires(self):
        _seed_full_pair_values()
        groupes, _ = _prepare_groupes(
            _raw_pair_df(), OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT
        )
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
