"""Tests for the OSM acteur suggestions write task."""

import pandas as pd
import pytest

from osm.tasks.write_suggestions import (
    CANDIDATE_COLUMNS,
    CANDIDATE_EXTRA_COLUMNS,
    CANDIDATE_TEXT_COLUMNS,
    _build_candidate_df,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def fake_compute_identifiant(monkeypatch):
    """Replace compute_identifiant_unique (Django-side) with a deterministic stub."""

    def compute(identifiant_externe, source_code):
        return f"{source_code}::{identifiant_externe}"

    monkeypatch.setattr(
        "osm.tasks.write_suggestions.compute_identifiant_unique", compute
    )


def _candidate_row_df(**overrides):
    """A single int_osm row exposing every CANDIDATE_COLUMNS column."""
    columns = set(CANDIDATE_COLUMNS) | set(CANDIDATE_TEXT_COLUMNS)
    row = {
        # CANDIDATE_TEXT_COLUMNS
        "nom": "La Bicyclette",
        "adresse": "1 rue du Reparateur",
        "code_postal": "69001",
        "ville": "Lyon",
        "telephone": "0400000000",
        "email": "contact@example.org",
        "url": "https://example.org",
        "horaires_osm": "Mo-Fr 09:00-18:00",
        "siret": None,
        # other candidate columns
        "identifiant_unique": None,
        "identifiant_externe": 123456,
        "source_code": "osm",
        "acteur_type_code": "commerce",
        "statut": None,
        "latitude": 45.7640,
        "longitude": 4.8357,
        # métier columns are filled by _build_candidate_df
        **CANDIDATE_EXTRA_COLUMNS,
    }
    row.update(overrides)
    return pd.DataFrame([{col: row[col] for col in columns}])


class TestBuildCandidateDf:
    def test_keeps_acteur_type_code(self, fake_compute_identifiant):
        df_out = _build_candidate_df(_candidate_row_df())

        assert "acteur_type_code" in df_out.columns
        assert df_out.iloc[0]["acteur_type_code"] == "commerce"

    def test_candidate_columns_include_acteur_type_code(self):
        # The webapp only understands `acteur_type_code` (FK code), never a
        # numeric `acteur_type` PK id: the candidate column must use the code
        # name so the suggestion carries the type.
        assert "acteur_type_code" in CANDIDATE_COLUMNS
        assert "acteur_type" not in CANDIDATE_COLUMNS

    def test_sets_inactif_status(self, fake_compute_identifiant):
        df_out = _build_candidate_df(_candidate_row_df())

        assert df_out.iloc[0]["statut"] == "INACTIF"

    def test_computes_identifiant_unique(self, fake_compute_identifiant):
        df_out = _build_candidate_df(_candidate_row_df(identifiant_externe=123456))

        assert df_out.iloc[0]["identifiant_unique"] == "osm::123456"

    def test_identifiant_externe_normalized_to_str(self, fake_compute_identifiant):
        """l'entrepôt stocke l'identifiant en bigint, la base webapp en varchar :
        le candidat doit être normalisé en str pour éviter des MODIF fortuits
        dans keep_acteur_changed (int != str)."""
        df_out = _build_candidate_df(_candidate_row_df(identifiant_externe=123456))

        assert df_out.iloc[0]["identifiant_externe"] == "123456"
        assert isinstance(df_out.iloc[0]["identifiant_externe"], str)

    def test_identifiant_externe_none_becomes_empty_string(
        self, fake_compute_identifiant
    ):
        df_out = _build_candidate_df(_candidate_row_df(identifiant_externe=None))

        assert df_out.iloc[0]["identifiant_externe"] == ""

    def test_fills_empty_business_columns(self, fake_compute_identifiant):
        df_out = _build_candidate_df(_candidate_row_df())

        for column in CANDIDATE_EXTRA_COLUMNS:
            assert df_out.iloc[0][column] == []

    def test_fills_text_nan_with_empty_string(self, fake_compute_identifiant):
        df_out = _build_candidate_df(
            _candidate_row_df(horaires_osm=None, telephone=None)
        )

        assert df_out.iloc[0]["horaires_osm"] == ""
        assert df_out.iloc[0]["telephone"] == ""

    def test_cleans_whitespace_before_comma(self, fake_compute_identifiant):
        """A space before a comma is invalid OSM syntax: it is removed so the
        written suggestion passes the webapp validator."""
        df_out = _build_candidate_df(
            _candidate_row_df(horaires_osm="Mo-Fr 10:00-12:30 ,14:00-19:30")
        )

        assert df_out.iloc[0]["horaires_osm"] == "Mo-Fr 10:00-12:30,14:00-19:30"

    def test_converts_hhmm_horaires_osm(self, fake_compute_identifiant):
        df_out = _build_candidate_df(
            _candidate_row_df(horaires_osm="Mo-Fr 10h00-12h30 ,14h00-19h30")
        )

        assert df_out.iloc[0]["horaires_osm"] == "Mo-Fr 10:00-12:30,14:00-19:30"

    def test_keeps_valid_horaires_osm(self, fake_compute_identifiant):
        df_out = _build_candidate_df(
            _candidate_row_df(horaires_osm="Mo-Fr 09:00-12:00,14:00-18:00")
        )

        assert df_out.iloc[0]["horaires_osm"] == "Mo-Fr 09:00-12:00,14:00-18:00"

    def test_drops_unparseable_horaires_osm(self, fake_compute_identifiant):
        """Values the opening_hours parser cannot read are dropped so the
        rest of the acteur suggestion stays applicable."""
        df_out = _build_candidate_df(_candidate_row_df(horaires_osm="fake"))

        assert df_out.iloc[0]["horaires_osm"] == ""
