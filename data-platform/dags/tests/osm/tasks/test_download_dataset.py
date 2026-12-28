"""Tests for the OSM dataset download task."""

import logging
from pathlib import Path

import pytest

from osm.config.models import OSMExtractLoadConfig
from osm.tasks.download_dataset import osm_download_dataset_task


@pytest.fixture
def logger(monkeypatch):
    # log.logger_get() inspects the call stack and assumes the Airflow
    # runtime depth, so in tests we replace it with a plain logger.
    test_logger = logging.getLogger("test.osm.download")
    monkeypatch.setattr(
        "osm.tasks.download_dataset.log.logger_get", lambda: test_logger
    )


class TestOsmDownloadDatasetTask:
    def test_download_lands_under_tmp_folder(self, logger, monkeypatch, tmp_path):
        # tmp dir should not be put in /tmp inside a scaleway container
        # so we use a directory that is created on disk.
        monkeypatch.setattr("osm.tasks.download_dataset.TMP_FOLDER", str(tmp_path))

        def fake_urlretrieve(url, filename, reporthook):
            Path(filename).write_text("data")
            return str(filename), None

        monkeypatch.setattr("osm.tasks.download_dataset.urlretrieve", fake_urlretrieve)

        config = OSMExtractLoadConfig(
            dry_run=False,
            osm_dataset_url="https://example.com/france-latest.osm.pbf",
        )

        result = osm_download_dataset_task.function(config)

        assert Path(result).name == "dataset.osm.pbf"
        assert Path(result).parent.parent == tmp_path
