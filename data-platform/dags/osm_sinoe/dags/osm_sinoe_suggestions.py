"""DAG of suggestions SINOE × OSM.

Appaire les déchèteries OSM déjà présentes en base (tag ``ref:FR:SINOE``)
aux déchèteries SINOE correspondantes, via le modèle dbt ``int_osm_sinoe``
(jointure sur l'identifiant SINOE), puis écrit 1 SuggestionGroupe
CLUSTERING par paire (parent SINOE conservé, enfant OSM rattaché) à
valider dans le backoffice (Data Admin).

DAG autonome et léger (uniquement dbt + écriture des suggestions). À
déclencher après le DAG d'ingestion OSM (``osm_extract_load``) pour
disposer de candidats frais. Les paires déjà liées sont ignorées :
le DAG reste idempotent d'une exécution à l'autre.
"""

from airflow.sdk import Param, dag

from osm_sinoe.tasks.dbt import (
    OSM_SINOE_DBT_SELECT,
    osm_sinoe_dbt_run_task,
    osm_sinoe_dbt_test_task,
)
from osm_sinoe.tasks.write_suggestions import osm_sinoe_write_suggestions_task
from shared.config.dbt_commands import DBT_RUN, DBT_TEST
from shared.config.start_dates import START_DATES
from shared.config.tags import TAGS

DAG_ID = "osm_sinoe_suggestions"

PARAMS = {
    "dry_run": Param(
        False,
        type="boolean",
        description_md="""🚱 Si coché, aucune écriture ne sera effectuée
                (ni normalisation DBT, ni suggestions). Ceci permet de
                tester le DAG rapidement sans rien casser.""",
    ),
    "run_dbt": Param(
        True,
        type="boolean",
        description_md=(
            "🔄 Si coché, exécute la normalisation DBT (run + test) "
            "de l'appairage SINOE × OSM.\n🔴 Désactiver uniquement pour des tests."
        ),
    ),
    "dbt_run_command": Param(
        f"{DBT_RUN} {OSM_SINOE_DBT_SELECT}",
        type="string",
        description_md=(
            "🔄 Commande DBT exécutée pour normaliser les données SINOE × OSM"
        ),
    ),
    "dbt_test_command": Param(
        f"{DBT_TEST} {OSM_SINOE_DBT_SELECT}",
        type="string",
        description_md=(
            "🧪 Commande DBT exécutée pour tester la normalisation SINOE × OSM"
        ),
    ),
    "generate_suggestions": Param(
        True,
        type="boolean",
        description_md="""🎯 Si coché, crée les suggestions d'appairage
                SINOE × OSM (SuggestionGroupe CLUSTERING) à valider dans
                le backoffice (Data Admin).""",
    ),
}


@dag(
    dag_id=DAG_ID,
    dag_display_name="Appairage - SINOE × OSM",
    schedule=None,
    start_date=START_DATES.DEFAULT,
    is_paused_upon_creation=False,
    max_active_runs=1,
    catchup=False,
    tags=[TAGS.OSM, TAGS.SINOE, TAGS.ACTEURS, TAGS.SUGGESTIONS, TAGS.CLUSTERING],
    params=PARAMS,
    description=(
        "Un DAG pour générer des suggestions d'appairage entre les "
        "déchèteries SINOE et les déchèteries OSM (tag ref:FR:SINOE)."
    ),
)
def osm_sinoe_suggestions():
    """Define the SINOE × OSM suggestions DAG instance.

    Orchestrates the dbt normalization of the pairing (``int_osm_sinoe``,
    run then test) and the creation of the CLUSTERING suggestion groups
    (parent SINOE conservé + enfant OSM rattaché) to validate in Data Admin.
    """

    (
        osm_sinoe_dbt_run_task()
        >> osm_sinoe_dbt_test_task()
        >> osm_sinoe_write_suggestions_task()
    )


osm_sinoe_suggestions_dag = osm_sinoe_suggestions()
