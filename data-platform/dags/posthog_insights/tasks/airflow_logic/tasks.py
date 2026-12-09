"""Airflow wrappers: build the client, the warehouse engine and the dates"""

import logging
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from posthog_insights.config.models import PostHogInsightsConfig, load_config
from posthog_insights.tasks.business_logic import sync
from posthog_insights.tasks.business_logic.posthog_client import PostHogClient
from posthog_insights.tasks.business_logic.warehouse import ensure_tables
from utils.django import DJANGO_WH_CONNECTION_NAME, django_conn_to_sqlalchemy_engine

logger = logging.getLogger(__name__)


def _context() -> tuple[PostHogInsightsConfig, PostHogClient, datetime, date]:
    config = load_config()
    now = datetime.now(timezone.utc)
    today = now.astimezone(ZoneInfo(config.timezone)).date()
    return config, PostHogClient.from_django_settings(), now, today


def _engine():
    return django_conn_to_sqlalchemy_engine(using=DJANGO_WH_CONNECTION_NAME)


def ensure_tables_task() -> None:
    ensure_tables(_engine())


def discover_insights_task() -> list[str]:
    config, client, now, _ = _context()
    return sync.discover_insights(client, _engine(), config, now)


def sync_insights_task(short_ids: list[str], dag_run_id: str | None) -> None:
    config, client, now, today = _context()
    logger.info("Synchronisation de %s insights (jour = %s)", len(short_ids), today)
    sync.sync_insights(
        client,
        _engine(),
        config,
        short_ids,
        today=today,
        now=now,
        dag_run_id=dag_run_id,
    )


def sync_hogql_tables_task(dag_run_id: str | None) -> None:
    config, client, now, _ = _context()
    sync.sync_hogql_tables(client, _engine(), config, now=now, dag_run_id=dag_run_id)
