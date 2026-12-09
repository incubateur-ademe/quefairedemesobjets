from contextlib import contextmanager
from datetime import date, datetime, timezone
from unittest.mock import MagicMock

import pytest
import requests
from posthog_insights.config.models import PostHogInsightsConfig
from posthog_insights.tasks.business_logic import sync
from posthog_insights.tasks.business_logic.posthog_client import (
    PostHogClient,
    PostHogError,
)

NOW = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)
TODAY = date(2026, 12, 8)

TRENDS_QUERY = {
    "kind": "InsightVizNode",
    "source": {
        "kind": "TrendsQuery",
        "interval": "month",
        "series": [{"kind": "EventsNode", "event": "$set", "math": "dau"}],
        "trendsFilter": {"formulaNodes": [{"formula": "40/A"}]},
    },
}
HOGQL_QUERY = {
    "kind": "DataVisualizationNode",
    "source": {"kind": "HogQLQuery", "query": "SELECT 1"},
}
TRENDS_RESPONSE = {
    "results": [{"label": "$set", "days": ["2026-12-07"], "data": [3460]}],
    "timezone": "Europe/Paris",
    "hogql": "SELECT …",
    "timings": [],
}


class FakeEngine:
    """Records the transactions: the writes of a failed transaction are dropped"""

    def __init__(self):
        self.committed: list[tuple] = []

    @contextmanager
    def begin(self):
        pending: list[tuple] = []
        yield pending
        self.committed.extend(pending)

    @contextmanager
    def connect(self):
        yield None


@pytest.fixture
def fake_warehouse(monkeypatch):
    """Replace the warehouse functions with in-memory versions"""
    store = {"insights": [], "states": {}}

    def get_active_insights(conn, short_ids):
        return [i for i in store["insights"] if i["short_id"] in short_ids]

    def get_sync_state(conn, short_id, interval, variant):
        return store["states"].get((short_id, interval, variant))

    def insert_raw_result(conn, **row):
        conn.append(("raw", row))

    def upsert_sync_state(conn, **row):
        conn.append(("state", row))
        store["states"][(row["short_id"], row["interval"], row["variant"])] = {
            "last_complete_date": row["last_complete_date"],
            "query_hash": row["query_hash"],
        }

    def upsert_catalog(conn, rows, seen_at):
        conn.append(("catalog", rows))

    for name, func in {
        "get_active_insights": get_active_insights,
        "get_sync_state": get_sync_state,
        "insert_raw_result": insert_raw_result,
        "upsert_sync_state": upsert_sync_state,
        "upsert_catalog": upsert_catalog,
    }.items():
        monkeypatch.setattr(sync, name, func)
    return store


@pytest.fixture
def config():
    return PostHogInsightsConfig.model_validate(
        {
            "discovery": {"tags": ["okr"]},
            "defaults": {"backfill_from": "2026-11-01", "chunk_days": 20},
            "overrides": {"formulas": {"fetch_displayed": True}},
            "hogql_tables": [{"name": "OKR_Scores"}],
        }
    )


def run_sync(client, engine, config, short_ids):
    sync.sync_insights(
        client, engine, config, short_ids, today=TODAY, now=NOW, dag_run_id="run"
    )


def test_discover_updates_catalog_with_selected_insights(fake_warehouse, config):
    client = MagicMock()
    client.list_insights.return_value = [
        {"id": 1, "short_id": "a", "name": "A", "tags": ["OKR"], "query": HOGQL_QUERY},
        {"id": 2, "short_id": "b", "name": "B", "tags": [], "query": HOGQL_QUERY},
    ]
    engine = FakeEngine()

    assert sync.discover_insights(client, engine, config, NOW) == ["a"]
    [(kind, rows)] = engine.committed
    assert kind == "catalog"
    assert rows[0]["short_id"] == "a"
    assert rows[0]["query_kind"] == "HogQLQuery"


def test_trends_first_run_backfills_in_chunks(fake_warehouse, config):
    fake_warehouse["insights"] = [{"short_id": "t", "query": TRENDS_QUERY}]
    client = MagicMock()
    client.query.return_value = TRENDS_RESPONSE
    engine = FakeEngine()

    run_sync(client, engine, config, ["t"])

    raws = [row for kind, row in engine.committed if kind == "raw"]
    assert [(r["date_from"], r["date_to"]) for r in raws] == [
        (date(2026, 11, 1), date(2026, 11, 20)),
        (date(2026, 11, 21), date(2026, 12, 8)),
    ]
    assert all(r["interval"] == "day" and r["variant"] == "raw" for r in raws)
    assert "hogql" not in raws[0]["response"]
    assert raws[0]["query_sent"]["trendsFilter"]["formulaNodes"] == []
    state = fake_warehouse["states"][("t", "day", "raw")]
    assert state["last_complete_date"] == date(2026, 12, 7)

    # Next run: only the lookback window
    engine = FakeEngine()
    run_sync(client, engine, config, ["t"])
    raws = [row for kind, row in engine.committed if kind == "raw"]
    assert [(r["date_from"], r["date_to"]) for r in raws] == [
        (date(2026, 11, 30), date(2026, 12, 8))
    ]


def test_fetch_displayed_adds_a_variant(fake_warehouse, config):
    fake_warehouse["insights"] = [{"short_id": "formulas", "query": TRENDS_QUERY}]
    client = MagicMock()
    client.query.return_value = TRENDS_RESPONSE

    run_sync(client, FakeEngine(), config, ["formulas"])

    assert set(fake_warehouse["states"]) == {
        ("formulas", "day", "raw"),
        ("formulas", "day", "displayed"),
    }


def test_failure_does_not_move_state_and_others_go_through(fake_warehouse, config):
    fake_warehouse["insights"] = [
        {"short_id": "ko", "query": TRENDS_QUERY},
        {"short_id": "ok", "query": HOGQL_QUERY},
    ]
    client = MagicMock()

    def query(q):
        if q["kind"] == "TrendsQuery" and q["dateRange"]["date_from"] > "2026-11-15":
            raise PostHogError("HTTP 500")  # fails on the 2nd chunk
        return {"results": [[1]], "columns": ["x"]}

    client.query.side_effect = query
    engine = FakeEngine()

    with pytest.raises(sync.PostHogSyncError, match="1/2 en échec"):
        run_sync(client, engine, config, ["ko", "ok"])

    assert ("ko", "day", "raw") not in fake_warehouse["states"]
    keys = [row["source_key"] for kind, row in engine.committed if kind == "raw"]
    assert keys == ["ok"]  # no partial write for "ko"


def test_truncated_table_snapshot_fails(fake_warehouse, config):
    client = MagicMock()
    client.query.return_value = {"results": [[1]], "hasMore": True}
    engine = FakeEngine()

    with pytest.raises(sync.PostHogSyncError, match="OKR_Scores"):
        sync.sync_hogql_tables(client, engine, config, now=NOW, dag_run_id=None)
    assert engine.committed == []


class TestPostHogClient:
    def make_client(self, responses):
        session = MagicMock()
        session.headers = {}
        session.request.side_effect = responses
        client = PostHogClient(
            "https://eu.posthog.com/", 1, "key", backoff_seconds=0, session=session
        )
        return client, session

    @staticmethod
    def response(status, body=None, headers=None):
        response = MagicMock()
        response.status_code = status
        response.ok = status < 400
        response.json.return_value = body or {}
        response.headers = headers or {}
        response.text = str(body)
        return response

    def test_list_insights_follows_pagination(self):
        client, session = self.make_client(
            [
                self.response(200, {"results": [{"id": 1}], "next": "https://n"}),
                self.response(200, {"results": [{"id": 2}], "next": None}),
            ]
        )
        assert client.list_insights() == [{"id": 1}, {"id": 2}]
        first, second = session.request.call_args_list
        assert first.args[1] == "https://eu.posthog.com/api/projects/1/insights/"
        assert first.kwargs["params"]["saved"] == "true"
        assert second.args[1] == "https://n"
        assert session.headers["Authorization"] == "Bearer key"

    def test_query_retries_on_429_and_network_errors(self):
        client, session = self.make_client(
            [
                self.response(429),
                requests.ConnectionError("boom"),
                self.response(200, {"results": [], "error": None}),
            ]
        )
        assert client.query({"kind": "HogQLQuery"}) == {"results": [], "error": None}
        assert session.request.call_count == 3
        assert session.request.call_args.kwargs["json"]["refresh"] == "force_blocking"

    def test_query_does_not_retry_client_errors(self):
        client, session = self.make_client([self.response(400, {"detail": "bad"})])
        with pytest.raises(PostHogError, match="HTTP 400"):
            client.query({})
        assert session.request.call_count == 1

    def test_query_raises_after_max_retries(self):
        client, _ = self.make_client([self.response(503)] * 5)
        with pytest.raises(PostHogError, match="HTTP 503"):
            client.query({})

    def test_query_error_in_body(self):
        client, _ = self.make_client([self.response(200, {"error": "syntax"})])
        with pytest.raises(PostHogError, match="syntax"):
            client.query({})
