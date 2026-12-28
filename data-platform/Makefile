SHELL := /bin/bash

include ../versions.mk

# Locally the commands run in the Compose webapp service (env vars, DB on the
# Compose network). They run directly in CI and inside a container;
# `make DOCKER= SQLFLUFF_DOCKER= <target>` forces the host
# (requires `uv sync --all-packages --group dev`).
ifeq ($(CI)$(wildcard /.dockerenv),)
export HOST_UID := $(shell id -u)

# --project-directory ensures that we take the .env at the root of the repo
DOCKER ?= docker compose --project-directory .. run --rm -w /app/data-platform webapp
# The SqlFluff dbt templater connects to the warehouse (relations cache)
SQLFLUFF_DOCKER ?= docker compose --project-directory .. --profile airflow up -d --wait warehouse-db \
	&& docker compose --project-directory .. run --rm -w /app/data-platform \
	-e POSTGRES_HOST=warehouse-db -e POSTGRES_PORT=5432 webapp
endif

# Aliases
BLACK := $(DOCKER) uv run black
PYTEST := $(DOCKER) uv run pytest
RUFF := $(DOCKER) uv run ruff
SQLFLUFF := $(SQLFLUFF_DOCKER) uv run sqlfluff


.PHONY: check-format
check-format:
	$(RUFF) check dags
	$(BLACK) --check --diff dags
	$(SQLFLUFF) lint dbt/models dbt/macros

.PHONY: dags-test
dags-test:
	$(PYTEST) ./dags/tests

.PHONY: format
format:
	$(RUFF) check dags --fix
	$(BLACK) dags
	$(SQLFLUFF) fix dbt/models dbt/macros