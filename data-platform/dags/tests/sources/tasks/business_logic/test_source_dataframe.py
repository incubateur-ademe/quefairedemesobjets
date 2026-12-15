import numpy as np
import pandas as pd
import pytest
from sources.tasks.business_logic.source_dataframe import (
    coerce_source_dataframe_to_str,
    is_null_sentinel,
    normalize_source_nulls,
    null_sentinel_to_none,
)


class TestIsNullSentinel:
    @pytest.mark.parametrize(
        "value",
        [None, np.nan, "", "None", "null", "  NONE  ", "-"],
    )
    def test_sentinels(self, value):
        assert is_null_sentinel(value) is True

    def test_real_values(self):
        assert is_null_sentinel("2026-01-01") is False
        assert is_null_sentinel(42) is False

    @pytest.mark.parametrize(
        "value",
        [
            [None],
            [None, np.nan],
            [np.nan, pd.NA],
            ["None"],
            ["", None],
            ["  "],
            ["null", "-"],
            # Empty list is treated as null: all() is vacuously true, and an
            # empty collection matches the "null or empty field" semantics of
            # ignore_rows_with_null_or_empty_fields.
            [],
        ],
    )
    def test_all_null_lists_are_sentinels(self, value):
        assert is_null_sentinel(value) is True

    @pytest.mark.parametrize(
        "value",
        [
            ["a", "b"],
            [None, "x"],
            [1, 2],
            [["a"], [None]],
            ["2026-01-01"],
        ],
    )
    def test_lists_with_a_value_are_not_sentinels(self, value):
        # Regression test: passing a list used to raise ValueError because
        # pd.isna(list) returns an array whose truth value is ambiguous.
        assert is_null_sentinel(value) is False


class TestNullSentinelToNone:
    def test_all_null_list_becomes_none(self):
        assert null_sentinel_to_none([None, "None"]) is None

    def test_empty_list_becomes_none(self):
        assert null_sentinel_to_none([]) is None

    def test_list_with_values_is_unchanged(self):
        value = ["a", "b"]
        assert null_sentinel_to_none(value) == value


class TestNormalizeSourceNulls:
    def test_converts_string_none_to_python_none(self):
        df = pd.DataFrame({"d": ["None", "2026-01-01", None]})
        result = normalize_source_nulls(df)
        assert result["d"].tolist() == [None, "2026-01-01", None]

    def test_all_null_list_cells_become_none(self):
        df = pd.DataFrame({"tags": [[None], ["a"], None, []]})
        result = normalize_source_nulls(df)
        assert result["tags"].tolist() == [None, ["a"], None, None]


class TestCoerceSourceDataframeToStr:
    def test_null_stays_none_not_string_none(self):
        df = pd.DataFrame({"id": ["1", None], "label": ["a", np.nan]})
        result = coerce_source_dataframe_to_str(df)
        assert result["id"].tolist() == ["1", None]
        assert result["label"].tolist() == ["a", None]

    def test_string_none_becomes_none(self):
        df = pd.DataFrame({"d": ["None", "2020-01-01"]})
        result = coerce_source_dataframe_to_str(df)
        assert result["d"].tolist() == [None, "2020-01-01"]
