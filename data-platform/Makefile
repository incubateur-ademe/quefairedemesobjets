SHELL := /bin/bash

include ../versions.mk

# Locally the commands run in the Compose webapp service (env vars, DB on the
# Compose network). They run directly in CI and inside a container;
# `make DOCKER= dags-test` forces the host (requires `uv sync --all-packages --group dev`).
ifeq ($(CI)$(wildcard /.dockerenv),)
export HOST_UID := $(shell id -u)
DOCKER ?= docker compose run --rm -w /app/data-platform webapp
endif

# Aliases
BLACK := $(DOCKER) uv run black
PYTEST := $(DOCKER) uv run pytest
RUFF := $(DOCKER) uv run ruff
SQLFLUFF := $(DOCKER) uv run sqlfluff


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