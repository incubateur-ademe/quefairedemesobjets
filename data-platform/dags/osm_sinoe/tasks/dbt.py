"""Tâches Airflow DBT de normalisation (run + test) pour le DAG SINOE × OSM.

Les commandes DBT complètes sont exposées comme paramètres éditable dans
l'UI Airflow (run + test). Les tâches se mettent en skip si la normalisation
est désactivée, si le dry_run est actif, ou si la commande est vide.
"""

import logging
from dataclasses import dataclass

from airflow.sdk import ParamsDict, get_current_context, task
from airflow.sdk.exceptions import AirflowSkipException
from shared.config.dbt_commands import DBT_RUN, DBT_TEST

logger = logging.getLogger(__name__)

# Param keys exposed in the Airflow UI for the DBT part of the DAG.
PARAM_RUN_DBT = "run_dbt"
PARAM_DBT_RUN_COMMAND = "dbt_run_command"
PARAM_DBT_TEST_COMMAND = "dbt_test_command"

# Sélecteur DBT : la chaîne intermédiaire OSM (dont le nouveau modèle
# int_osm_sinoe) et tous les modèles en aval. Les bases amont (base_acteur,
# int_acteur, ...) sont déjà présentes / rafraîchies par les DAGs d'ingestion.
OSM_SINOE_DBT_SELECT = "intermediate.osm+"


def task_info_get(label: str, command: str) -> str:
    """Provide the markdown description of the DBT task for the UI.

    Parameters
    ----------
    label : str
        Human-readable label of the DBT action ("Normalisation" or "Tests").
    command : str
        The DBT command that will be executed.

    Returns
    -------
    str
        Markdown text describing the DBT task.
    """
    return f"""
    ============================================================
    {label} DBT des données SINOE × OSM
    ============================================================
    💡 quoi: {label.lower()} DBT de l'appairage SINOE × OSM.

    🎯 pourquoi: disposer de paires fraîches (int_osm_sinoe) entre les
        déchèteries OSM et les déchèteries SINOE.

    🏗️ comment: via commande: {command}
    """


@dataclass(frozen=True)
class OsmSinoeDbtAction:
    task_id: str
    command_param: str
    label: str
    log_emoji: str


OSM_SINOE_RUN_ACTION = OsmSinoeDbtAction(
    task_id="osm_sinoe_dbt_run",
    command_param=PARAM_DBT_RUN_COMMAND,
    label="Normalisation",
    log_emoji="🔄",
)

OSM_SINOE_TEST_ACTION = OsmSinoeDbtAction(
    task_id="osm_sinoe_dbt_test",
    command_param=PARAM_DBT_TEST_COMMAND,
    label="Tests",
    log_emoji="🧪",
)


def generate_dbt_command(action: OsmSinoeDbtAction, params: ParamsDict) -> str:
    """Generate the dbt command to run for the given SINOE × OSM action.

    Skips the run when no command is configured, when the dbt run is disabled
    through the UI, or when the ``dry_run`` parameter is active.

    Parameters
    ----------
    action : OsmSinoeDbtAction
        The dbt action to run (run or test): task id, command parameter key,
        label and log emoji.
    params : ParamsDict
        Parameters provided in the Airflow UI.

    Returns
    -------
    str
        The dbt command to execute.

    Raises
    ------
    AirflowSkipException
        If the command parameter is empty, if ``run_dbt`` is False, or if
        ``dry_run`` is active.
    """
    command = params.get(action.command_param)
    if not command:
        raise AirflowSkipException(
            f"🚫 Aucune commande DBT configurée ({action.command_param})"
        )

    logger.info(task_info_get(action.label, command))

    if not params.get(PARAM_RUN_DBT, True):
        raise AirflowSkipException(
            f"🚫 Normalisation DBT désactivée ({PARAM_RUN_DBT}=False)"
        )

    if params.get("dry_run"):
        raise AirflowSkipException("🚱 dry_run: normalisation DBT non exécutée")

    logger.info(f"{action.log_emoji} {action.label} DBT: {command}")

    return command


@task.bash(doc_md=task_info_get("Normalisation", f"{DBT_RUN} {OSM_SINOE_DBT_SELECT}"))
def osm_sinoe_dbt_run_task() -> str:
    """Airflow task running the dbt normalization of the SINOE × OSM pairing.

    Returns
    -------
    str
        The dbt command executed for the normalization.
    """
    params = get_current_context()["params"]
    return generate_dbt_command(OSM_SINOE_RUN_ACTION, params=params)


@task.bash(doc_md=task_info_get("Tests", f"{DBT_TEST} {OSM_SINOE_DBT_SELECT}"))
def osm_sinoe_dbt_test_task() -> str:
    """Airflow task running the dbt tests on the SINOE × OSM pairing.

    Returns
    -------
    str
        The dbt command executed for the tests.
    """
    params = get_current_context()["params"]
    return generate_dbt_command(OSM_SINOE_TEST_ACTION, params=params)
