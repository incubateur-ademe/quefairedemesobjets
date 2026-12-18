"""Tâche Airflow pour créer la configuration OSM Extract and load"""

from airflow.sdk import get_current_context, task
from osm.config.models import OSMExtractLoadConfig
from utils import logging_utils as log


def task_info_get() -> str:
    """Provide the markdown description of the config task for the UI.

    Returns
    -------
    str
        Markdown text describing the configuration validation task.
    """
    return "# Valide la configuration fournie par l'UI"


@task(doc_md=task_info_get())
def osm_extract_load_config_create_task() -> OSMExtractLoadConfig:
    """Build and validate the extract & load config from the UI parameters.

    Returns
    -------
    OSMExtractLoadConfig
        The validated extract & load configuration.
    """
    params = get_current_context()["params"]  # type: ignore
    config = OSMExtractLoadConfig(**params)

    log.preview("Config", config)

    return config
