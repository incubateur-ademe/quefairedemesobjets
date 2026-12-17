import pytest
from django.contrib.gis.geos import Point
from unit_tests.qfdmo.acteur_factory import (
    ActeurTypeFactory,
    SourceFactory,
    VueActeurFactory,
)
from utils.django import django_setup_full

from dags.cluster.tasks.business_logic.cluster_acteurs_read.for_clustering import (
    _cluster_acteurs_read_base,
)

django_setup_full()


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def acteur_type():
    return ActeurTypeFactory(code="t1")


@pytest.fixture
def sources():
    return [SourceFactory() for _ in range(2)]


@pytest.fixture
def vue_acteurs_orphans(acteur_type, sources):
    """Acteurs orphelins (parent=None, est_parent=False) de 2 sources différentes."""
    return [
        VueActeurFactory(
            identifiant_unique="a1",
            nom="acteur source 1",
            siret="11111111111111",
            source=sources[0],
            location=Point(0, 0),
            acteur_type=acteur_type,
            parent=None,
            est_parent=False,
        ),
        VueActeurFactory(
            identifiant_unique="a2",
            nom="acteur source 2",
            siret="22222222222222",
            source=sources[1],
            location=Point(1, 1),
            acteur_type=acteur_type,
            parent=None,
            est_parent=False,
        ),
    ]


# ---------------------------------------------------------------------------
# Tests : _cluster_acteurs_read_base - include_inactive_source_ids
# ---------------------------------------------------------------------------
class TestClusterActeursReadBaseIncludeInactiveSourceIds:
    """Tests for the ``include_inactive_source_ids`` parameter on
    ``_cluster_acteurs_read_base``.

    When ``only_active`` is True, the pool normally contains ACTIF acteurs
    only. ``include_inactive_source_ids`` relaxes this for the given sources:
    their INACTIF acteurs join the pool (e.g. OSM acteurs kept INACTIF to stay
    unpublished but deduplicated). SUPPRIME acteurs are never included.
    """

    FIELDS = [
        "nom",
        "identifiant_unique",
        "source_id",
        "acteur_type_id",
    ]

    @pytest.fixture
    def acteurs_mixte_statuts(self, acteur_type, sources):
        """One acteur per (source, statut) combination we care about."""
        return {
            # ACTIF acteurs: always in the pool
            "actif_s0": VueActeurFactory(
                identifiant_unique="actif_s0",
                nom="actif source 0",
                source=sources[0],
                acteur_type=acteur_type,
                statut="ACTIF",
                parent=None,
                est_parent=False,
            ),
            "actif_s1": VueActeurFactory(
                identifiant_unique="actif_s1",
                nom="actif source 1",
                source=sources[1],
                acteur_type=acteur_type,
                statut="ACTIF",
                parent=None,
                est_parent=False,
            ),
            # INACTIF acteurs: only source 0 joins the pool when relaxed
            "inactif_s0": VueActeurFactory(
                identifiant_unique="inactif_s0",
                nom="inactif source 0",
                source=sources[0],
                acteur_type=acteur_type,
                statut="INACTIF",
                parent=None,
                est_parent=False,
            ),
            "inactif_s1": VueActeurFactory(
                identifiant_unique="inactif_s1",
                nom="inactif source 1",
                source=sources[1],
                acteur_type=acteur_type,
                statut="INACTIF",
                parent=None,
                est_parent=False,
            ),
            # SUPPRIME acteur: never in the pool, even when relaxed
            "supprime_s0": VueActeurFactory(
                identifiant_unique="supprime_s0",
                nom="supprimé source 0",
                source=sources[0],
                acteur_type=acteur_type,
                statut="SUPPRIME",
                parent=None,
                est_parent=False,
            ),
        }

    def _read(self, **kwargs):
        return _cluster_acteurs_read_base(
            fields=self.FIELDS,
            include_source_ids=[],
            exclude_source_ids=[],
            include_acteur_type_ids=[],
            include_only_if_regex_matches_nom=None,
            include_if_all_fields_filled=[],
            est_parent=False,
            **kwargs,
        )[0]

    @pytest.mark.django_db
    def test_without_relaxation_inactive_and_deleted_are_excluded(
        self, acteurs_mixte_statuts
    ):
        """Default behavior (no ``include_inactive_source_ids``): only ACTIF
        acteurs are returned."""
        df = self._read(only_active=True)
        assert set(df["identifiant_unique"]) == {"actif_s0", "actif_s1"}

    @pytest.mark.django_db
    def test_inactive_of_included_source_joins_the_pool(
        self, acteurs_mixte_statuts, sources
    ):
        """With ``include_inactive_source_ids``, INACTIF acteurs of the given
        sources join the pool alongside the ACTIF ones."""
        df = self._read(
            only_active=True,
            include_inactive_source_ids=[sources[0].id],
        )
        assert set(df["identifiant_unique"]) == {
            "actif_s0",
            "actif_s1",
            "inactif_s0",
        }

    @pytest.mark.django_db
    def test_inactive_of_other_sources_stays_excluded(
        self, acteurs_mixte_statuts, sources
    ):
        """INACTIF acteurs from sources not listed in
        ``include_inactive_source_ids`` remain excluded."""
        df = self._read(
            only_active=True,
            include_inactive_source_ids=[sources[0].id],
        )
        assert "inactif_s1" not in set(df["identifiant_unique"])

    @pytest.mark.django_db
    def test_supprime_never_included(self, acteurs_mixte_statuts, sources):
        """SUPPRIME acteurs stay excluded even when their source is relaxed."""
        df = self._read(
            only_active=True,
            include_inactive_source_ids=[sources[0].id],
        )
        assert "supprime_s0" not in set(df["identifiant_unique"])

    @pytest.mark.django_db
    def test_no_relaxation_when_list_is_empty(self, acteurs_mixte_statuts, sources):
        """An empty list means no relaxation (same as ``None``)."""
        df = self._read(
            only_active=True,
            include_inactive_source_ids=[],
        )
        assert set(df["identifiant_unique"]) == {"actif_s0", "actif_s1"}


# ---------------------------------------------------------------------------
# Tests : _cluster_acteurs_read_base - exclude_source_ids
# ---------------------------------------------------------------------------
class TestClusterActeursReadBaseExcludeSourceIds:
    """Tests for the ``exclude_source_ids`` parameter on
    ``_cluster_acteurs_read_base``."""

    @pytest.mark.django_db
    def test_exclude_source_ids_filters_orphans(self, vue_acteurs_orphans, sources):
        """When ``exclude_source_ids`` is provided, actors from those
        source IDs must be filtered out from the result."""
        # 'source_id' and 'acteur_type_id' are required: the base function
        # accesses them to build 'source_code' and 'auteur_type_code'.
        fields = [
            "nom",
            "siret",
            "identifiant_unique",
            "source_id",
            "acteur_type_id",
        ]

        # No exclusion → both actors are returned.
        df_all, _ = _cluster_acteurs_read_base(
            fields=fields,
            include_source_ids=[],
            exclude_source_ids=[],
            include_acteur_type_ids=[],
            include_only_if_regex_matches_nom=None,
            include_if_all_fields_filled=[],
            est_parent=False,
        )
        assert set(df_all["identifiant_unique"]) == {"a1", "a2"}

        # Exclude source 0 → only a2 (from source 1) should remain.
        df_excluded, _ = _cluster_acteurs_read_base(
            fields=fields,
            include_source_ids=[],
            exclude_source_ids=[sources[0].id],
            include_acteur_type_ids=[],
            include_only_if_regex_matches_nom=None,
            include_if_all_fields_filled=[],
            est_parent=False,
        )
        assert set(df_excluded["identifiant_unique"]) == {"a2"}

    @pytest.mark.django_db
    def test_exclude_source_ids_with_include_source_ids(self, vue_acteurs_orphans):
        """``exclude_source_ids`` works in tandem with ``include_source_ids``:
        actors from an included but also excluded source are filtered out."""
        fields = [
            "nom",
            "siret",
            "identifiant_unique",
            "source_id",
            "acteur_type_id",
        ]

        # Include source 0, exclude nothing → only a1.
        df_include_only, _ = _cluster_acteurs_read_base(
            fields=fields,
            include_source_ids=[vue_acteurs_orphans[0].source_id],
            exclude_source_ids=[],
            include_acteur_type_ids=[],
            include_only_if_regex_matches_nom=None,
            include_if_all_fields_filled=[],
            est_parent=False,
        )
        assert set(df_include_only["identifiant_unique"]) == {"a1"}

        # Include source 0, but exclude it → empty result.
        df_both, _ = _cluster_acteurs_read_base(
            fields=fields,
            include_source_ids=[vue_acteurs_orphans[0].source_id],
            exclude_source_ids=[vue_acteurs_orphans[0].source_id],
            include_acteur_type_ids=[],
            include_only_if_regex_matches_nom=None,
            include_if_all_fields_filled=[],
            est_parent=False,
        )
        assert df_both.empty
