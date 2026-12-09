from collections.abc import Callable
from datetime import date

import pytest
from posthog_insights.config.models import (
    CONFIG_FILE_PATH,
    HogQLTableConfig,
    Interval,
    PostHogInsightsConfig,
    load_config,
)
from posthog_insights.tasks.business_logic.posthog_insights import (
    check_snapshot_complete,
    compute_sync_window,
    hogql_table_query,
    insight_mode,
    period_start,
    rewrite_trends_query,
    select_insights,
    split_window,
    trends_query_hash,
)
from pydantic import ValidationError

TRENDS_SOURCE = {
    "kind": "TrendsQuery",
    "interval": "month",
    "dateRange": {"date_from": "-180d", "date_to": None, "explicitDate": False},
    "series": [{"kind": "EventsNode", "event": "$set", "math": "dau"}],
    "trendsFilter": {
        "display": "BoldNumber",
        "formulaNodes": [{"formula": "79167/A", "custom_name": "Coût"}],
    },
    "compareFilter": {"compare": True},
    "filterTestAccounts": True,
}


def make_insight(short_id, tags=None, kind="TrendsQuery", deleted=False):
    if kind == "TrendsQuery":
        query = {"kind": "InsightVizNode", "source": dict(TRENDS_SOURCE)}
    else:
        query = {
            "kind": "DataVisualizationNode",
            "source": {"kind": "HogQLQuery", "query": "SELECT 1"},
        }
    return {
        "id": hash(short_id),
        "short_id": short_id,
        "name": f"[OKR] {short_id}",
        "tags": tags if tags is not None else ["okr"],
        "deleted": deleted,
        "query": query,
    }


@pytest.fixture
def config():
    return PostHogInsightsConfig.model_validate(
        {
            "discovery": {"tags": ["OKR"]},
            "defaults": {"backfill_from": "2025-01-01"},
            "overrides": {
                "disabled": {"enabled": False},
                "weekly": {"intervals": ["day", "week"], "lookback_days": 14},
            },
            "extra_insights": ["extra"],
        }
    )


class TestConfig:
    def test_repository_config_is_valid(self):
        config = load_config(CONFIG_FILE_PATH)
        assert config.discovery.tags == ["okr"]
        assert config.defaults.intervals == ["day"]

    def test_override_merges_with_defaults(self, config):
        settings = config.settings_for("weekly")
        assert settings.intervals == ["day", "week"]
        assert settings.lookback_days == 14
        assert settings.backfill_from == date(2025, 1, 1)
        assert config.settings_for("unknown") == config.defaults

    def test_unknown_keys_are_rejected(self):
        with pytest.raises(ValidationError):
            PostHogInsightsConfig.model_validate(
                {
                    "discovery": {"tags": ["okr"], "name_prefixes": ["[OKR]"]},
                    "defaults": {"backfill_from": "2025-01-01"},
                }
            )

    def test_hogql_table_name_is_validated(self):
        assert HogQLTableConfig(name="OKR_Scores").name == "OKR_Scores"
        with pytest.raises(ValidationError):
            HogQLTableConfig(name="OKR_Scores; DROP TABLE x")


class TestSelectInsights:
    def test_tag_is_case_insensitive_and_name_is_ignored(self, config):
        insights = [
            make_insight("tagged", tags=["visiteurs orientés", "okr"]),
            make_insight("upper", tags=["OKR"]),
            make_insight("untagged_okr_name", tags=[]),
            make_insight("other", tags=["parcours"]),
        ]
        selected = [i["short_id"] for i in select_insights(insights, config)]
        assert selected == ["tagged", "upper"]

    def test_deleted_disabled_and_extra(self, config):
        insights = [
            make_insight("deleted", deleted=True),
            make_insight("disabled"),
            make_insight("extra", tags=[]),
            {"short_id": "no_query", "tags": ["okr"], "query": None},
        ]
        selected = [i["short_id"] for i in select_insights(insights, config)]
        assert selected == ["extra"]

    def test_mode_by_kind(self):
        assert insight_mode(make_insight("t")) == "trends_incremental"
        assert insight_mode(make_insight("h", kind="HogQLQuery")) == "snapshot"


class TestRewriteTrendsQuery:
    def test_raw_variant(self):
        query = rewrite_trends_query(
            TRENDS_SOURCE, "day", "raw", date(2026, 11, 1), date(2026, 11, 30)
        )
        assert query["interval"] == "day"
        assert query["dateRange"] == {
            "date_from": "2026-11-01",
            "date_to": "2026-11-30",
            "explicitDate": True,
        }
        assert query["trendsFilter"]["display"] == "ActionsLineGraph"
        assert query["trendsFilter"]["formulaNodes"] == []
        assert query["compareFilter"] == {"compare": False}
        assert query["series"] == TRENDS_SOURCE["series"]
        # The source is not modified
        assert TRENDS_SOURCE["trendsFilter"]["display"] == "BoldNumber"

    def test_displayed_variant_keeps_formulas(self):
        query = rewrite_trends_query(TRENDS_SOURCE, "day", "displayed")
        assert query["trendsFilter"]["formulaNodes"] == (
            TRENDS_SOURCE["trendsFilter"]["formulaNodes"]
        )
        assert query["trendsFilter"]["display"] == "ActionsLineGraph"

    def test_hash_ignores_date_range_but_not_series(self):
        base = trends_query_hash(TRENDS_SOURCE, "day", "raw")
        other_range = {**TRENDS_SOURCE, "dateRange": {"date_from": "-7d"}}
        other_display = {
            **TRENDS_SOURCE,
            "trendsFilter": {**TRENDS_SOURCE["trendsFilter"], "display": "ActionsBar"},
        }
        other_series = {**TRENDS_SOURCE, "series": [{"event": "$pageview"}]}
        assert trends_query_hash(other_range, "day", "raw") == base
        assert trends_query_hash(other_display, "day", "raw") == base
        assert trends_query_hash(other_series, "day", "raw") != base
        assert trends_query_hash(TRENDS_SOURCE, "week", "raw") != base
        assert trends_query_hash(TRENDS_SOURCE, "day", "displayed") != base


class TestWindows:
    TODAY = date(2026, 12, 8)  # a Tuesday

    def window(
        self, state, interval: Interval = "day", query_hash="h", lookback_days=7
    ):
        return compute_sync_window(
            today=self.TODAY,
            interval=interval,
            backfill_from=date(2025, 1, 1),
            lookback_days=lookback_days,
            query_hash=query_hash,
            state=state,
        )

    def test_first_run_is_full_backfill(self):
        window = self.window(None)
        assert window.full_refresh
        assert (window.date_from, window.date_to) == (date(2025, 1, 1), self.TODAY)

    def test_daily_run_refetches_lookback(self):
        state = {"last_complete_date": date(2026, 12, 7), "query_hash": "h"}
        window = self.window(state)
        assert not window.full_refresh
        assert window.date_from == date(2026, 11, 30)

    def test_catch_up_after_a_week_without_run(self):
        state = {"last_complete_date": date(2026, 11, 30), "query_hash": "h"}
        window = self.window(state)
        assert window.date_from == date(2026, 11, 23)
        assert window.date_to == self.TODAY

    def test_query_change_triggers_full_refresh(self):
        state = {"last_complete_date": date(2026, 12, 7), "query_hash": "old"}
        window = self.window(state, query_hash="new")
        assert window.full_refresh
        assert window.date_from == date(2025, 1, 1)

    def test_window_aligned_on_period_start(self):
        state = {"last_complete_date": date(2026, 12, 7), "query_hash": "h"}
        # 2026-12-07 - 7 days = Monday 2026-11-30: already aligned
        assert self.window(state, interval="week").date_from == date(2026, 11, 30)
        # - 8 days = Sunday 2026-11-29 → Monday 2026-11-23
        week = self.window(state, interval="week", lookback_days=8)
        assert week.date_from == date(2026, 11, 23)
        assert self.window(state, interval="month").date_from == date(2026, 11, 1)

    def test_period_start(self):
        assert period_start(date(2026, 11, 1), "week") == date(2026, 10, 26)
        assert period_start(date(2026, 11, 17), "month") == date(2026, 11, 1)
        assert period_start(date(2026, 11, 17), "day") == date(2026, 11, 17)


class TestSplitWindow:
    def test_single_chunk(self):
        chunks = split_window(date(2026, 11, 30), date(2026, 12, 8), "day", 180)
        assert chunks == [(date(2026, 11, 30), date(2026, 12, 8))]

    def test_day_chunks_are_contiguous(self):
        chunks = split_window(date(2025, 1, 1), date(2026, 12, 8), "day", 180)
        assert chunks[0] == (date(2025, 1, 1), date(2025, 6, 29))
        assert chunks[-1][1] == date(2026, 12, 8)
        for (_, end), (start, _) in zip(chunks, chunks[1:]):
            assert (start - end).days == 1
        assert all((end - start).days < 180 for start, end in chunks)

    def test_week_and_month_chunks_start_on_period_start(self):
        cases: list[tuple[Interval, Callable[[date], bool]]] = [
            ("week", lambda d: d.weekday() == 0),
            ("month", lambda d: d.day == 1),
        ]
        for interval, check in cases:
            chunks = split_window(date(2025, 1, 1), date(2026, 12, 8), interval, 40)
            assert all(check(start) for start, _ in chunks[1:])
            assert chunks[-1][1] == date(2026, 12, 8)

    def test_chunk_smaller_than_period(self):
        chunks = split_window(date(2026, 10, 1), date(2026, 12, 8), "month", 5)
        assert chunks == [
            (date(2026, 10, 1), date(2026, 10, 31)),
            (date(2026, 11, 1), date(2026, 11, 30)),
            (date(2026, 12, 1), date(2026, 12, 8)),
        ]


class TestSnapshots:
    def test_table_query_has_explicit_limit(self):
        assert hogql_table_query("OKR_Scores") == {
            "kind": "HogQLQuery",
            "query": "SELECT * FROM OKR_Scores LIMIT 50000",
        }

    def test_truncated_snapshot_fails(self):
        check_snapshot_complete("OKR_Scores", {"results": [], "hasMore": False})
        with pytest.raises(ValueError, match="tronqué"):
            check_snapshot_complete("OKR_Scores", {"results": [], "hasMore": True})
