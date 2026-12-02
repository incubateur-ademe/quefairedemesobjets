"""Tâches Airflow DBT de normalisation (run + test) pour le DAG OSM.

Les commandes DBT complètes sont exposées comme paramètres éditable dans
l'UI Airflow (run + test). Les tâches se mettent en skip si la normalisation
est désactivée, si le dry_run est actif, ou si la commande est vide.
"""

import logging
from dataclasses import dataclass

from airflow.sdk import ParamsDict, task
from airflow.sdk.exceptions import AirflowSkipException
from shared.config.dbt_commands import DBT_RUN, DBT_TEST

logger = logging.getLogger(__name__)

# Param keys exposed in the Airflow UI for the DBT part of the DAG.
PARAM_RUN_DBT = "run_dbt"
PARAM_DBT_RUN_COMMAND = "dbt_run_command"
PARAM_DBT_TEST_COMMAND = "dbt_test_command"

# Selector DBT : base_osm, BAN et modèles intermédiaires OSM.
OSM_DBT_SELECT = "+tag:osm"


def task_info_get(label: str, command: str) -> str:
    return f"""
    ============================================================
    {label} DBT des données OSM
    ============================================================
    💡 quoi: {label.lower()} DBT de la normalisation OSM.

    🎯 pourquoi: disposer de candidats frais (base_osm, int_osm, int_osm_ban).

    🏗️ comment: via commande: {command}
    """


@dataclass(frozen=True)
class OsmDbtAction:
    task_id: str
    command_param: str
    label: str
    log_emoji: str


OSM_RUN_ACTION = OsmDbtAction(
    task_id="osm_dbt_run",
    command_param=PARAM_DBT_RUN_COMMAND,
    label="Normalisation",
    log_emoji="🔄",
)

OSM_TEST_ACTION = OsmDbtAction(
    task_id="osm_dbt_test",
    command_param=PARAM_DBT_TEST_COMMAND,
    label="Tests",
    log_emoji="🧪",
)


def generate_dbt_command(action: OsmDbtAction, params: ParamsDict) -> str:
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


@task.bash(doc_md=task_info_get("Normalisation", f"{DBT_RUN} {OSM_DBT_SELECT}"))
def osm_dbt_run_task(params: ParamsDict = None) -> str:
    return generate_dbt_command(OSM_RUN_ACTION, params=params)


@task.bash(doc_md=task_info_get("Tests", f"{DBT_TEST} {OSM_DBT_SELECT}"))
def osm_dbt_test_task(
    params: ParamsDict = None,
) -> str:
    return generate_dbt_command(OSM_TEST_ACTION, params=params)
