"""Configuration of the PostHog insights import (validated by pydantic)"""

import re
from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

DIR_CURRENT = Path(__file__).resolve().parent
CONFIG_FILE_PATH = DIR_CURRENT / "posthog_insights.yml"
SQL_TABLES_FILE_PATH = DIR_CURRENT / "sql" / "posthog_tables.sql"

Interval = Literal["day", "week", "month"]

HOGQL_TABLE_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DiscoveryConfig(_StrictModel):
    tags: list[str] = Field(min_length=1)

    @field_validator("tags")
    @classmethod
    def lowercase_tags(cls, tags: list[str]) -> list[str]:
        return [tag.strip().lower() for tag in tags]


class InsightSettings(_StrictModel):
    """Effective settings of an insight (defaults + override)"""

    enabled: bool = True
    intervals: list[Interval] = Field(default=["day"], min_length=1)
    backfill_from: date
    lookback_days: int = Field(default=7, ge=0)
    chunk_days: int = Field(default=180, ge=1)
    fetch_displayed: bool = False


class InsightOverride(_StrictModel):
    enabled: bool | None = None
    intervals: list[Interval] | None = Field(default=None, min_length=1)
    backfill_from: date | None = None
    lookback_days: int | None = Field(default=None, ge=0)
    chunk_days: int | None = Field(default=None, ge=1)
    fetch_displayed: bool | None = None


class HogQLTableConfig(_StrictModel):
    name: str

    @field_validator("name")
    @classmethod
    def validate_name(cls, name: str) -> str:
        # The name is interpolated into a HogQL query
        if not HOGQL_TABLE_NAME_PATTERN.match(name):
            raise ValueError(f"Nom de table HogQL invalide : {name!r}")
        return name


class PostHogInsightsConfig(_StrictModel):
    discovery: DiscoveryConfig
    timezone: str = "Europe/Paris"
    defaults: InsightSettings
    overrides: dict[str, InsightOverride] = {}
    extra_insights: list[str] = []
    hogql_tables: list[HogQLTableConfig] = []

    def settings_for(self, short_id: str) -> InsightSettings:
        override = self.overrides.get(short_id)
        if override is None:
            return self.defaults
        return self.defaults.model_copy(update=override.model_dump(exclude_none=True))


def load_config(path: Path = CONFIG_FILE_PATH) -> PostHogInsightsConfig:
    with path.open(encoding="utf-8") as file:
        return PostHogInsightsConfig.model_validate(yaml.safe_load(file))
