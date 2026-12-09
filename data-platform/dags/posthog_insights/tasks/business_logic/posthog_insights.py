"""Pure logic of the PostHog insights import (no I/O)"""

import copy
import hashlib
import json
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Literal

from posthog_insights.config.models import Interval, PostHogInsightsConfig

Mode = Literal["trends_incremental", "snapshot"]
Variant = Literal["raw", "displayed"]

TRENDS_QUERY_KIND = "TrendsQuery"
# Response fields that are useless for the raw data and heavy
RESPONSE_KEYS_DROPPED = ("hogql", "timings")
# Maximum accepted by PostHog for a HogQL query (MAX_SELECT_RETURNED_ROWS)
HOGQL_MAX_ROWS = 50000


@dataclass(frozen=True)
class SyncWindow:
    date_from: date
    date_to: date
    full_refresh: bool


def insight_query_source(insight: dict) -> dict | None:
    """Data query of an insight: query.source for the *VizNode wrappers"""
    query = insight.get("query")
    if not isinstance(query, dict):
        return None
    source = query.get("source")
    return source if isinstance(source, dict) else query


def insight_query_kind(insight: dict) -> str | None:
    source = insight_query_source(insight)
    return source.get("kind") if source else None


def insight_mode(insight: dict) -> Mode:
    """Trends are fetched incrementally. For the other kinds (HogQL, funnels…),
    the date bounds belong to the query itself: we snapshot them as they are."""
    if insight_query_kind(insight) == TRENDS_QUERY_KIND:
        return "trends_incremental"
    return "snapshot"


def insight_has_tag(insight: dict, tags: list[str]) -> bool:
    insight_tags = {str(tag).strip().lower() for tag in insight.get("tags") or []}
    return bool(insight_tags & set(tags))


def select_insights(insights: list[dict], config: PostHogInsightsConfig) -> list[dict]:
    """Insights to import: tagged (or listed in extra_insights), not deleted,
    with a query, and not disabled in the config"""
    selected = []
    for insight in insights:
        short_id = insight.get("short_id")
        if not short_id or insight.get("deleted"):
            continue
        if not insight_query_source(insight):
            continue
        if not (
            insight_has_tag(insight, config.discovery.tags)
            or short_id in config.extra_insights
        ):
            continue
        if not config.settings_for(short_id).enabled:
            continue
        selected.append(insight)
    return selected


def hash_query(query: dict) -> str:
    payload = json.dumps(query, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def rewrite_trends_query(
    source: dict,
    interval: Interval,
    variant: Variant,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict:
    """Copy of a TrendsQuery that returns a raw time series:
    - date range and interval imposed;
    - display forced as a curve (BoldNumber/ActionsTable return an aggregate);
    - formulas removed in the "raw" variant (otherwise PostHog only returns
      their result);
    - no period comparison."""
    query = copy.deepcopy(source)
    query["interval"] = interval
    if date_from is not None and date_to is not None:
        query["dateRange"] = {
            "date_from": date_from.isoformat(),
            "date_to": date_to.isoformat(),
            "explicitDate": True,
        }
    else:
        query.pop("dateRange", None)
    trends_filter = dict(query.get("trendsFilter") or {})
    trends_filter["display"] = "ActionsLineGraph"
    if variant == "raw":
        trends_filter["formulaNodes"] = []
        trends_filter.pop("formula", None)
        trends_filter.pop("formulas", None)
    query["trendsFilter"] = trends_filter
    query["compareFilter"] = {"compare": False}
    return query


def trends_query_hash(source: dict, interval: Interval, variant: Variant) -> str:
    """Hash of the query semantics: independent of the date range displayed
    in PostHog, it changes when the series, filters or formulas change"""
    return hash_query(rewrite_trends_query(source, interval, variant))


def period_start(day: date, interval: Interval) -> date:
    if interval == "week":  # PostHog: week_start_day = 1 (Monday)
        return day - timedelta(days=day.weekday())
    if interval == "month":
        return day.replace(day=1)
    return day


def next_period_start(day: date, interval: Interval) -> date:
    if interval == "week":
        return period_start(day, interval) + timedelta(days=7)
    if interval == "month":
        start = day.replace(day=1)
        return (start + timedelta(days=32)).replace(day=1)
    return day + timedelta(days=1)


def compute_sync_window(
    *,
    today: date,
    interval: Interval,
    backfill_from: date,
    lookback_days: int,
    query_hash: str,
    state: dict | None,
) -> SyncWindow:
    """Window to fetch again: since the last complete date minus the lookback,
    aligned on the start of the period (otherwise PostHog returns a partial
    first bucket). Without state or after a query change: full backfill."""
    if state is None or state.get("query_hash") != query_hash:
        full_refresh = True
        start = backfill_from
    else:
        full_refresh = False
        start = max(
            backfill_from,
            state["last_complete_date"] - timedelta(days=lookback_days),
        )
    start = period_start(min(start, today), interval)
    return SyncWindow(date_from=start, date_to=today, full_refresh=full_refresh)


def split_window(
    date_from: date, date_to: date, interval: Interval, chunk_days: int
) -> list[tuple[date, date]]:
    """Slices of about chunk_days days, each starting on a period start"""
    chunks = []
    cursor = date_from
    while cursor <= date_to:
        next_start = period_start(cursor + timedelta(days=chunk_days), interval)
        if next_start <= cursor:
            next_start = next_period_start(cursor, interval)
        chunk_end = min(next_start - timedelta(days=1), date_to)
        chunks.append((cursor, chunk_end))
        cursor = chunk_end + timedelta(days=1)
    return chunks


def last_complete_date(today: date) -> date:
    """The current day is incomplete: it will be fetched again by the lookback"""
    return today - timedelta(days=1)


def strip_response(response: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in response.items() if k not in RESPONSE_KEYS_DROPPED}


def hogql_table_query(table_name: str) -> dict:
    # Without an explicit LIMIT, PostHog caps a HogQL query at 100 rows
    return {
        "kind": "HogQLQuery",
        "query": f"SELECT * FROM {table_name} LIMIT {HOGQL_MAX_ROWS}",
    }


def check_snapshot_complete(source_key: str, response: dict) -> None:
    """A truncated snapshot would be silently incomplete: we fail instead"""
    if response.get("hasMore"):
        raise ValueError(
            f"{source_key} : résultat tronqué par PostHog (hasMore=true), "
            "le snapshot serait incomplet"
        )
