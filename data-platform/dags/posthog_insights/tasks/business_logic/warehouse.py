"""Reads / writes of the posthog_* tables in the warehouse"""

import json
from datetime import date, datetime
from typing import Any

from posthog_insights.config.models import SQL_TABLES_FILE_PATH
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def ensure_tables(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(SQL_TABLES_FILE_PATH.read_text(encoding="utf-8"))


def upsert_catalog(conn: Connection, rows: list[dict], seen_at: datetime) -> None:
    """Update the catalog; the insights no longer selected become inactive"""
    for row in rows:
        conn.execute(
            text("""
                INSERT INTO posthog_insight (
                    insight_id, short_id, name, description, tags, query_kind,
                    query, query_hash, last_modified_at,
                    first_seen_at, last_seen_at, is_active
                ) VALUES (
                    :insight_id, :short_id, :name, :description,
                    CAST(:tags AS jsonb), :query_kind, CAST(:query AS jsonb),
                    :query_hash, :last_modified_at, :seen_at, :seen_at, TRUE
                )
                ON CONFLICT (insight_id) DO UPDATE SET
                    short_id = EXCLUDED.short_id,
                    name = EXCLUDED.name,
                    description = EXCLUDED.description,
                    tags = EXCLUDED.tags,
                    query_kind = EXCLUDED.query_kind,
                    query = EXCLUDED.query,
                    query_hash = EXCLUDED.query_hash,
                    last_modified_at = EXCLUDED.last_modified_at,
                    last_seen_at = EXCLUDED.last_seen_at,
                    is_active = TRUE
            """),
            {
                **row,
                "tags": _json(row["tags"]),
                "query": _json(row["query"]),
                "seen_at": seen_at,
            },
        )
    conn.execute(
        text("""
            UPDATE posthog_insight SET is_active = FALSE
            WHERE is_active AND NOT (insight_id = ANY(:ids))
        """),
        {"ids": [row["insight_id"] for row in rows]},
    )


def get_active_insights(conn: Connection, short_ids: list[str]) -> list[dict]:
    result = conn.execute(
        text("""
            SELECT short_id, name, query
            FROM posthog_insight
            WHERE is_active AND short_id = ANY(:short_ids)
            ORDER BY short_id
        """),
        {"short_ids": short_ids},
    )
    return [dict(row) for row in result.mappings()]


def get_sync_state(
    conn: Connection, short_id: str, interval: str, variant: str
) -> dict | None:
    row = (
        conn.execute(
            text("""
                SELECT last_complete_date, query_hash
                FROM posthog_insight_sync_state
                WHERE short_id = :short_id
                  AND interval = :interval
                  AND variant = :variant
            """),
            {"short_id": short_id, "interval": interval, "variant": variant},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def upsert_sync_state(
    conn: Connection,
    *,
    short_id: str,
    interval: str,
    variant: str,
    last_complete_date: date,
    query_hash: str,
    updated_at: datetime,
) -> None:
    conn.execute(
        text("""
            INSERT INTO posthog_insight_sync_state (
                short_id, interval, variant, last_complete_date, query_hash, updated_at
            ) VALUES (
                :short_id, :interval, :variant, :last_complete_date, :query_hash,
                :updated_at
            )
            ON CONFLICT (short_id, interval, variant) DO UPDATE SET
                last_complete_date = EXCLUDED.last_complete_date,
                query_hash = EXCLUDED.query_hash,
                updated_at = EXCLUDED.updated_at
        """),
        {
            "short_id": short_id,
            "interval": interval,
            "variant": variant,
            "last_complete_date": last_complete_date,
            "query_hash": query_hash,
            "updated_at": updated_at,
        },
    )


def insert_raw_result(
    conn: Connection,
    *,
    source_type: str,
    source_key: str,
    mode: str,
    interval: str | None,
    variant: str,
    date_from: date | None,
    date_to: date | None,
    query_sent: dict,
    response: dict,
    query_hash: str | None,
    fetched_at: datetime,
    dag_run_id: str | None,
) -> None:
    conn.execute(
        text("""
            INSERT INTO posthog_insight_result_raw (
                source_type, source_key, mode, interval, variant, date_from, date_to,
                query_sent, response, timezone, query_hash, fetched_at, dag_run_id
            ) VALUES (
                :source_type, :source_key, :mode, :interval, :variant, :date_from,
                :date_to, CAST(:query_sent AS jsonb), CAST(:response AS jsonb),
                :timezone, :query_hash, :fetched_at, :dag_run_id
            )
        """),
        {
            "source_type": source_type,
            "source_key": source_key,
            "mode": mode,
            "interval": interval,
            "variant": variant,
            "date_from": date_from,
            "date_to": date_to,
            "query_sent": _json(query_sent),
            "response": _json(response),
            "timezone": response.get("timezone"),
            "query_hash": query_hash,
            "fetched_at": fetched_at,
            "dag_run_id": dag_run_id,
        },
    )
