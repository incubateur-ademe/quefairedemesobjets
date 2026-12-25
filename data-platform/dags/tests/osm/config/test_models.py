"""Tests for the OSM Extract and Load DAG configuration model."""

import pytest
from pydantic import ValidationError

from osm.config.models import OSMExtractLoadConfig, OSMSourceConfig

DATASET_URL = "https://download.geofabrik.de/europe/france/france-latest.osm.pbf"


class TestOSMExtractLoadConfig:

    def test_valid_config_builds(self):
        config = OSMExtractLoadConfig(
            dry_run=False,
            osm_dataset_url=DATASET_URL,
        )
        assert config.dry_run is False
        assert str(config.osm_dataset_url) == DATASET_URL

    def test_dry_run_false_is_accepted(self):
        config = OSMExtractLoadConfig(
            dry_run=False,
            osm_dataset_url=DATASET_URL,
        )
        assert config.dry_run is False

    def test_dry_run_none_raises(self):
        # On veut forcer l'init du dry_run pour limiter
        # les risques de faux positifs (ex: valeur None
        # qui fait échouer if config.dry_run et entraine
        # des modifications)
        with pytest.raises(ValueError, match="dry_run à fournir"):
            OSMExtractLoadConfig(
                dry_run=None,
                osm_dataset_url=DATASET_URL,
            )

    def test_invalid_url_raises(self):
        with pytest.raises(ValidationError):
            OSMExtractLoadConfig(
                dry_run=True,
                osm_dataset_url="pas une url",
            )


class TestOSMSourceConfig:

    def test_source_code_is_osm(self):
        assert OSMSourceConfig().source_code == "osm"

    def test_expected_columns_cover_v1_scope(self):
        config = OSMSourceConfig()
        expected = config.get_expected_columns()
        assert {
            "identifiant_unique",
            "identifiant_externe",
            "source_code",
            "nom",
            "statut",
            "adresse",
            "code_postal",
            "ville",
            "latitude",
            "longitude",
            "horaires_osm",
            "telephone",
            "email",
            "url",
        } <= expected

    def test_expected_columns_exclude_mapping_codes(self):
        # En v1, pas de mapping OSM → gestes / sous-catégories : le candidat
        # reste INACTIF et les codes ne doivent pas être attendus en entrée.
        expected = OSMSourceConfig().get_expected_columns()
        assert "proposition_service_codes" not in expected
        assert "acteur_type_code" not in expected
