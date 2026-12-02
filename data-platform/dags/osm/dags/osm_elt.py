"""DAG that extract OSM data from https://download.geofabrik.de/europe/france/
and load a subset of the dataset into the datawarehouse, then normalize it with
dbt (int_osm / int_osm_ban) and create the candidates as suggestions.
"""

from airflow.sdk import Param, dag
from decouple import config
from osm.tasks.cleanup import osm_dataset_cleanup_task
from osm.tasks.config_create import (
    osm_extract_load_config_create_task,
)
from osm.tasks.dbt import (
    OSM_DBT_SELECT,
    osm_dbt_run_task,
    osm_dbt_test_task,
)
from osm.tasks.download_dataset import download_osm_dataset_task
from osm.tasks.load_dataset_to_db import load_dataset_to_db_task
from osm.tasks.write_suggestions import osm_write_acteurs_task
from shared.config.dbt_commands import DBT_RUN, DBT_TEST
from shared.config.schedules import SCHEDULES
from shared.config.start_dates import START_DATES
from shared.config.tags import TAGS

DAG_ID = "osm_extract_load"
ENVIRONMENT = config("ENVIRONMENT", default="development")

PARAMS = {
    "dry_run": Param(
        False,
        type="boolean",
        description_md="""Si coché, aucune tâche d'écriture ne sera effectuée.
                Ceci permet de tester le DAG rapidement sans peur de
                casser quoi que ce soit (itérer plus vite)
                (ex: pas d'écriture des suggestions en DB,
                donc pas visible dans Django Admin).""",
    ),
    "osm_dataset_url": Param(
        "https://download.geofabrik.de/europe/france/france-latest.osm.pbf",
        type="string",
        description_md="""URL du dataset sur le site [Geofabrik](https://download.geofabrik.de/europe/france/)""",
    ),
    "run_dbt": Param(
        True,
        type="boolean",
        description_md=(
            "🔄 Si coché, exécute la normalisation DBT (run + test)"
            " après le chargement OSM.\n🔴 Désactiver uniquement pour des tests."
        ),
    ),
    "dbt_run_command": Param(
        f"{DBT_RUN} {OSM_DBT_SELECT}",
        type="string",
        description_md="🔄 Commande DBT exécutée pour normaliser les données OSM",
    ),
    "dbt_test_command": Param(
        f"{DBT_TEST} {OSM_DBT_SELECT}",
        type="string",
        description_md="🧪 Commande DBT exécutée pour tester la normalisation",
    ),
    "generate_acteurs": Param(
        True,
        type="boolean",
        description_md="""Si coché, crée les candidats OSM (statut INACTIF)
                en suggestions à valider dans le backoffice (Data Admin).""",
    ),
}


@dag(
    dag_id=DAG_ID,
    dag_display_name="Cloner - OSM",
    schedule=SCHEDULES.EVERY_FIRST_DAY_OF_MONTH_AT_02_00,
    start_date=START_DATES.DEFAULT,
    is_paused_upon_creation=False,
    max_active_runs=1,
    catchup=False,
    tags=[TAGS.OSM, TAGS.ACTEURS],
    params=PARAMS,
)
def osm_extract_load():
    """Define the OSM extract & load DAG instance.

    Orchestrates the download of the OSM dataset, its loading into the
    datawarehouse, the dbt normalization (``int_osm`` / ``int_osm_ban``) and
    the creation of the candidate acteurs as suggestions. The cleanup task
    only depends on the loading (ALL_DONE) so that the temporary file is
    always removed, even when a downstream task fails.
    """
    config = osm_extract_load_config_create_task()

    osm_dataset_filepath = download_osm_dataset_task(config)  # type: ignore

    load = load_dataset_to_db_task(osm_dataset_filepath)  # type: ignore

    # La normalisation DBT et la création des suggestions attendent le
    # chargement ; le cleanup ne dépend que du chargement (ALL_DONE) pour
    # toujours supprimer le fichier temporaire, même en cas d'échec en aval.
    (load >> osm_dbt_run_task() >> osm_dbt_test_task() >> osm_write_acteurs_task())
    load >> osm_dataset_cleanup_task(osm_dataset_filepath)


osm_extract_load_dag = osm_extract_load()

if __name__ == "__main__":
    osm_extract_load_dag.test(
        run_conf={
            "dry_run": False,
            "osm_dataset_url": "https://download.geofabrik.de/europe/france/languedoc-roussillon/languedoc-roussillon-latest.osm.pbf",
        }
    )
