"""
Null handling and string typing for source dataframes (download → warehouse
→ normalize).
"""

import pandas as pd

REPLACE_NULL_MAPPING = {
    key: ""
    for key in ["null", "none", "nan", "na", "n/a", "non applicable", "aucun", "-"]
}


def is_null_sentinel(value) -> bool:
    """Return whether `value` should be treated as null/missing.

    True for None, NaN, empty or whitespace-only strings, strings matching
    REPLACE_NULL_MAPPING (case-insensitive), and lists whose elements are
    all themselves null.

    Parameters
    ----------
    value : any
        Value to test.

    Returns
    -------
    bool
        True if `value` is missing (or only contains missing values).
    """
    if isinstance(value, list):
        return all((e is None) or pd.isna(e) for e in value)

    if (value is None) or pd.isna(value):
        return True
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return True
        if stripped.lower() in REPLACE_NULL_MAPPING:
            return True
    return False


def null_sentinel_to_none(value):
    """Return None if `value` is a null sentinel, else `value` unchanged.

    Delegates the null check to :func:`is_null_sentinel`.

    Parameters
    ----------
    value : any
        Value to clean.

    Returns
    -------
    any
        None if `value` is missing, otherwise `value`.
    """
    if is_null_sentinel(value):
        return None
    return value


def normalize_source_nulls(df: pd.DataFrame) -> pd.DataFrame:
    """
    Replace NaN and sentinel strings (e.g. \"None\") with None before persistence or
    use.
    """
    return df.map(null_sentinel_to_none)


def value_to_str_preserving_null(value):
    """Cast to str without turning missing values into \"None\" / \"nan\"."""
    if is_null_sentinel(value):
        return None
    return str(value)


def coerce_source_dataframe_to_str(df: pd.DataFrame) -> pd.DataFrame:
    from utils.db_tmp_tables import column_contains_lists

    for column in df.columns:
        if column_contains_lists(df[column]):
            continue
        if df[column].dtype == bool:
            continue
        df[column] = df[column].map(value_to_str_preserving_null)
    return df
