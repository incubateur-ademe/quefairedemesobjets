-- Raw PostHog insights imported by the DAG posthog_okr_insights_sync.
-- Idempotent: executed at the start of each run.

-- Catalog of the insights selected in PostHog (metadata + full query definition)
CREATE TABLE IF NOT EXISTS posthog_insight (
    insight_id BIGINT PRIMARY KEY,
    short_id TEXT NOT NULL UNIQUE,
    name TEXT,
    description TEXT,
    tags JSONB NOT NULL DEFAULT '[]'::jsonb,
    query_kind TEXT,
    query JSONB,
    query_hash TEXT,
    last_modified_at TIMESTAMPTZ,
    first_seen_at TIMESTAMPTZ NOT NULL,
    last_seen_at TIMESTAMPTZ NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE
);

-- Append-only log of the PostHog /query/ responses.
-- dbt keeps, for each point, the most recent fetched_at.
CREATE TABLE IF NOT EXISTS posthog_insight_result_raw (
    id BIGSERIAL PRIMARY KEY,
    source_type TEXT NOT NULL,      -- insight | table
    source_key TEXT NOT NULL,       -- insight short_id or PostHog table name
    mode TEXT NOT NULL,             -- trends_incremental | snapshot
    interval TEXT,                  -- day | week | month (trends only)
    variant TEXT NOT NULL,          -- raw | displayed
    date_from DATE,
    date_to DATE,
    query_sent JSONB NOT NULL,
    response JSONB NOT NULL,
    timezone TEXT,
    query_hash TEXT,
    fetched_at TIMESTAMPTZ NOT NULL,
    dag_run_id TEXT
);

CREATE INDEX IF NOT EXISTS posthog_insight_result_raw_source_idx
    ON posthog_insight_result_raw (source_type, source_key, interval, variant, fetched_at);

-- Incremental sync state, one row per (insight, interval, variant)
CREATE TABLE IF NOT EXISTS posthog_insight_sync_state (
    short_id TEXT NOT NULL,
    interval TEXT NOT NULL,
    variant TEXT NOT NULL,
    last_complete_date DATE NOT NULL,
    query_hash TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (short_id, interval, variant)
);
