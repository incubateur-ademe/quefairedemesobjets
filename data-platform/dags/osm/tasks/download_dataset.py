"""Airflow task that downloads the OSM dataset into a temporary folder."""

import math
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlretrieve

from airflow.sdk import task

from osm.config.models import OSMExtractLoadConfig
from shared.config.airflow import TMP_FOLDER
from utils import logging_utils as log


def task_info_get():
    """Provide the markdown description of the download task for the UI.

    Returns
    -------
    str
        Markdown text describing the dataset download task.
    """
    return "#### Téléchargement du dataset OSM France depuis Geofrabrik.de"


@task(doc_md=task_info_get())
def osm_download_dataset_task(
    config: OSMExtractLoadConfig,
) -> str:
    """Download the OSM dataset into a temporary directory.

    Downloads the dataset from the configured Geofabrik URL and logs the
    download progress every 10 percent. The directory lives under
    ``TMP_FOLDER`` (disk-backed): Scaleway sandbox v2 keeps ``/tmp`` in RAM,
    using the default /tmp dir can cause OOM.

    Parameters
    ----------
    config : OSMExtractLoadConfig
        Extract & load configuration, holding the dataset URL.

    Returns
    -------
    str
        Path of the downloaded ``dataset.osm.pbf`` file inside a temporary
        directory (``delete=False``, kept after the function returns).
    """
    logger = log.logger_get()
    start_time = time.time()
    url = str(config.osm_dataset_url)

    last_pct = None

    def reporthook(block_num: int, block_size: int, total_size: int) -> None:
        """Log the download progress every 10 percent.

        Parameters
        ----------
        block_num : int
            Number of blocks transferred so far.
        block_size : int
            Size of a block, in bytes.
        total_size : int
            Total size of the file to download, in bytes (0 when unknown).

        Returns
        -------
        None
        """
        nonlocal last_pct
        downloaded = (
            min(block_num * block_size, total_size)
            if total_size > 0
            else block_num * block_size
        )
        if total_size > 0:
            pct = math.floor(100 * downloaded / total_size)
            if pct != last_pct and pct % 10 == 0:
                last_pct = pct
                logger.info(log.progress_string(downloaded, total_size))

    logger.info(f"⬇️ Downloading OSM dataset from {url}")
    with TemporaryDirectory(prefix="osm_dag", dir=TMP_FOLDER, delete=False) as tmp_dir:
        dataset_tmp_path, _ = urlretrieve(
            url, filename=Path(tmp_dir) / "dataset.osm.pbf", reporthook=reporthook
        )

    elapsed = time.time() - start_time
    logger.info(
        log.banner_string(
            f"✅ Dataset downloaded: {url}\n"
            f"📁 Path: {dataset_tmp_path} ({math.ceil(elapsed)}s)"
        )
    )

    return str(dataset_tmp_path)
