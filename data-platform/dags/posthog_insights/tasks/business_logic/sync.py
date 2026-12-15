"""Orchestration of the import: PostHog → posthog_* tables of the warehouse.

Each (insight, interval, variant) is written in a single transaction (raw results
+ state): an insight that fails does not move its state forward and is fetched
again on the next run, the others go through."""

import logging
from datetime import date, datetime

from posthog_insights.config.models import PostHogInsightsConfig
from posthog_insights.tasks.business_logic.posthog_client import PostHogClient
from posthog_insights.tasks.business_logic.posthog_insights import (
    check_snapshot_complete,
    compute_sync_window,
    hash_query,
    hogql_table_query,
    insight_mode,
    insight_query_kind,
    insight_query_source,
    last_complete_date,
    rewrite_trends_query,
    select_insights,
    split_window,
    strip_response,
    trends_query_hash,
)
from posthog_insights.tasks.business_logic.warehouse import (
    get_active_insights,
    get_sync_state,
    insert_raw_result,
    upsert_catalog,
    upsert_sync_state,
)
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)


class PostHogSyncError(Exception):
    pass


def discover_insights(
    client: PostHogClient,
    engine: Engine,
    config: PostHogInsightsConfig,
    now: datetime,
) -> list[str]:
    """List the insights to import, update the catalog, return their short_ids"""
    insights = client.list_insights()
    selected = select_insights(insights, config)
    logger.info(
        "PostHog : %s insights sauvegardés, %s sélectionnés : %s",
        len(insights),
        len(selected),
        ", ".join(f"{i['short_id']} ({i.get('name')})" for i in selected),
    )
    missing = set(config.extra_insights) - {i["short_id"] for i in selected}
    if missing:
        logger.warning("extra_insights introuvables ou désactivés : %s", missing)

    rows = [
        {
            "insight_id": insight["id"],
            "short_id": insight["short_id"],
            "name": insight.get("name") or insight.get("derived_name"),
            "description": insight.get("description"),
            "tags": insight.get("tags") or [],
            "query_kind": insight_query_kind(insight),
            "query": insight.get("query"),
            "query_hash": hash_query(insight.get("query") or {}),
            "last_modified_at": insight.get("last_modified_at"),
        }
        for insight in selected
    ]
    with engine.begin() as conn:
        upsert_catalog(conn, rows, seen_at=now)
    return [row["short_id"] for row in rows]


def sync_trends_insight(
    client: PostHogClient,
    engine: Engine,
    config: PostHogInsightsConfig,
    insight: dict,
    *,
    today: date,
    now: datetime,
    dag_run_id: str | None,
) -> None:
    short_id = insight["short_id"]
    source = insight_query_source(insight)
    assert source is not None
    settings = config.settings_for(short_id)
    variants = ["raw", "displayed"] if settings.fetch_displayed else ["raw"]

    for interval in settings.intervals:
        for variant in variants:
            query_hash = trends_query_hash(source, interval, variant)
            with engine.connect() as conn:
                state = get_sync_state(conn, short_id, interval, variant)
            window = compute_sync_window(
                today=today,
                interval=interval,
                backfill_from=settings.backfill_from,
                lookback_days=settings.lookback_days,
                query_hash=query_hash,
                state=state,
            )
            chunks = split_window(
                window.date_from, window.date_to, interval, settings.chunk_days
            )
            logger.info(
                "%s [%s/%s] : %s → %s%s, %s requête(s)",
                short_id,
                interval,
                variant,
                window.date_from,
                window.date_to,
                " (full refresh)" if window.full_refresh else "",
                len(chunks),
            )

            # PostHog calls first, then a short transaction for the writes
            results = []
            for date_from, date_to in chunks:
                query = rewrite_trends_query(
                    source, interval, variant, date_from, date_to
                )
                results.append((date_from, date_to, query, client.query(query)))

            with engine.begin() as conn:
                for date_from, date_to, query, response in results:
                    insert_raw_result(
                        conn,
                        source_type="insight",
                        source_key=short_id,
                        mode="trends_incremental",
                        interval=interval,
                        variant=variant,
                        date_from=date_from,
                        date_to=date_to,
                        query_sent=query,
                        response=strip_response(response),
                        query_hash=query_hash,
                        fetched_at=now,
                        dag_run_id=dag_run_id,
                    )
                upsert_sync_state(
                    conn,
                    short_id=short_id,
                    interval=interval,
                    variant=variant,
                    last_complete_date=last_complete_date(today),
                    query_hash=query_hash,
                    updated_at=now,
                )


def sync_snapshot(
    client: PostHogClient,
    engine: Engine,
    *,
    source_type: str,
    source_key: str,
    query: dict,
    now: datetime,
    dag_run_id: str | None,
) -> None:
    response = client.query(query)
    if source_type == "table":
        check_snapshot_complete(source_key, response)
    elif response.get("hasMore"):
        logger.warning("%s : résultat tronqué par PostHog (hasMore)", source_key)
    logger.info("%s : snapshot de %s lignes", source_key, len(response["results"]))
    with engine.begin() as conn:
        insert_raw_result(
            conn,
            source_type=source_type,
            source_key=source_key,
            mode="snapshot",
            interval=None,
            variant="raw",
            date_from=None,
            date_to=None,
            query_sent=query,
            response=strip_response(response),
            query_hash=hash_query(query),
            fetched_at=now,
            dag_run_id=dag_run_id,
        )


def sync_insights(
    client: PostHogClient,
    engine: Engine,
    config: PostHogInsightsConfig,
    short_ids: list[str],
    *,
    today: date,
    now: datetime,
    dag_run_id: str | None,
) -> None:
    with engine.connect() as conn:
        insights = get_active_insights(conn, short_ids)

    failures: dict[str, str] = {}
    for insight in insights:
        short_id = insight["short_id"]
        try:
            if insight_mode(insight) == "trends_incremental":
                sync_trends_insight(
                    client,
                    engine,
                    config,
                    insight,
                    today=today,
                    now=now,
                    dag_run_id=dag_run_id,
                )
            else:
                source = insight_query_source(insight)
                assert source is not None
                sync_snapshot(
                    client,
                    engine,
                    source_type="insight",
                    source_key=short_id,
                    query=source,
                    now=now,
                    dag_run_id=dag_run_id,
                )
        except Exception as exc:  # noqa: BLE001 - we continue with the others
            logger.exception("%s (%s) : échec", short_id, insight.get("name"))
            failures[short_id] = str(exc)

    _raise_on_failures(failures, total=len(insights))


def sync_hogql_tables(
    client: PostHogClient,
    engine: Engine,
    config: PostHogInsightsConfig,
    *,
    now: datetime,
    dag_run_id: str | None,
) -> None:
    failures: dict[str, str] = {}
    for table in config.hogql_tables:
        try:
            sync_snapshot(
                client,
                engine,
                source_type="table",
                source_key=table.name,
                query=hogql_table_query(table.name),
                now=now,
                dag_run_id=dag_run_id,
            )
        except Exception as exc:  # noqa: BLE001 - we continue with the others
            logger.exception("Table %s : échec", table.name)
            failures[table.name] = str(exc)

    _raise_on_failures(failures, total=len(config.hogql_tables))


def _raise_on_failures(failures: dict[str, str], total: int) -> None:
    if failures:
        details = "\n".join(f"- {key} : {error}" for key, error in failures.items())
        raise PostHogSyncError(f"{len(failures)}/{total} en échec :\n{details}")
