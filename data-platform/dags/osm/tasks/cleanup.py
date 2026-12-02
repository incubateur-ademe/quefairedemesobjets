"""Tâche Airflow pour supprimer le fichier temporaire en fin de DAG"""

from pathlib import Path
from shutil import rmtree

from airflow.sdk import task
from airflow.task.trigger_rule import TriggerRule
from utils import logging_utils as log


def task_info_get() -> str:
    """Provide the markdown description of the cleanup task for the UI.

    Returns
    -------
    str
        Markdown text describing the temporary file cleanup task.
    """
    return "#### Nettoyage du fichier temporaire contenant les données OSM"


@task(
    doc_md=task_info_get(),
    # Run the cleanup even if the upstream tasks failed: the temporary
    # directory is created with delete=False and must not stay on disk.
    trigger_rule=TriggerRule.ALL_DONE,
)
def osm_dataset_cleanup_task(
    tmp_filepath: str | None,
) -> None:
    """Delete the temporary directory holding the OSM dataset.

    The trigger rule is ALL_DONE so the cleanup runs even when an upstream
    task failed: the temporary directory is created with ``delete=False`` and
    must not stay behind on disk.

    Parameters
    ----------
    tmp_filepath : str or None
        Path of the downloaded dataset file, or ``None`` when the download
        failed and no file was produced.
    """
    logger = log.logger_get()

    # If the download failed, no file path was produced.
    if tmp_filepath is None:
        logger.info("Nothing to clean: no dataset file was produced")
        return

    dataset_directory = Path(tmp_filepath).parent
    if not dataset_directory.exists():
        logger.info("Nothing to clean: %s already removed", tmp_filepath)
        return

    logger.info("Preparing to delete %s", tmp_filepath)
    rmtree(dataset_directory)
    logger.info("Successfuly deleted %s", tmp_filepath)
