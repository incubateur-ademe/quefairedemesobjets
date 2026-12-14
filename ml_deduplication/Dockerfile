############################################
# Single-stage: Python 3.13 GPU-capable inference image
############################################
FROM python:3.13.18-slim-bookworm

# Path (relative to the build context) of the directory containing the trained
# model artifacts (model.json, calibrator.pkl, training_results.json). These are
# baked into the image at /model.
ARG MODEL_DIR=models/xgboost

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# System deps: git for uv, libpq for psycopg2, build tools for wheels.
# Base slim-bookworm images lag Debian security; upgrade before Trivy (same as data-platform).
RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    git \
    libpq-dev \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# uv installs everything; pip only ships vulnerable vendored libs (msgpack, urllib3, setuptools)
RUN pip uninstall -y pip

# Install uv (official installer)
RUN curl -LsSf https://astral.sh/uv/install.sh | sh -s -- --no-modify-path

# Copy app code (package source lives in ./ml_deduplication/). Required before
# `uv sync` because the build backend (module-root = "") imports the package.
COPY ml_deduplication ./ml_deduplication

# Install python deps (cached as long as lockfiles unchanged)
COPY pyproject.toml README.md uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    /root/.local/bin/uv sync --frozen --no-dev

# Use the venv for subsequent RUN/CMD
ENV VIRTUAL_ENV="/app/.venv" \
    PATH="/app/.venv/bin:${PATH}"

# The image is GPU-capable via the torch cu13 wheels in the lock, which bundle
# all the CUDA runtime libraries (nvidia-cudnn-cu13, cublas, nvrtc, etc.). No
# CUDA base image is required; the NVIDIA *driver* is provided at runtime by the
# host via `docker run --gpus` (nvidia-container-toolkit). Without `--gpus`,
# torch falls back to the CPU.

# Bake the trained model artifacts into the image at /model.
COPY ${MODEL_DIR} /model

# Run as a non-root user. /app and /model are only read at runtime, so their
# root ownership + world-read permissions are enough; we avoid `chown -R`ing
# them because that would duplicate the whole venv into a new layer (+5.9GB).
RUN useradd --create-home --uid 1000 dedup

# Writable directory for duckdb spill-to-disk during the blocking step. The
# blocking code points duckdb's temp_directory here (DUCKDB_TEMP_DIR); without
# it duckdb tries to create a `.tmp` dir in the read-only /app CWD and fails
# with "Permission denied".
ENV DUCKDB_TEMP_DIR=/home/dedup/duckdb-tmp
RUN mkdir -p "${DUCKDB_TEMP_DIR}" \
    && chown dedup:dedup "${DUCKDB_TEMP_DIR}"

USER dedup

# Inputs are mounted at runtime; the model is baked in at /model.
CMD ["python", "-m", "ml_deduplication.inference.xgboost.run_inference", "--model-path", "/model"]
