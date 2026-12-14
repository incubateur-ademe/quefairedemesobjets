"""DAG of the SINOE × OSM suggestions.

Clusters the OSM waste facilities already present in the database (OSM
objects with the ``ref:FR:SINOE`` tag) with the corresponding SINOE waste
facility acteurs, via the dbt model ``int_osm_sinoe`` (joined on the SINOE
identifier; the model only provides the identifiers of the pairs), then
writes 1 CLUSTERING SuggestionGroupe per pair to be validated in the
backoffice. The acteurs values and their parents are read from the webapp
database at write time. Three cases per pair:
- the OSM acteur already has a parent in the database: the pair is ignored,
  the DAG stays idempotent from one run to the other;
- the SINOE has a parent: the chosen OSM attributes (param
  ``osm_attributes_to_propagate``) are propagated to this parent, then the
  OSM acteur is attached to it;
- otherwise: a new parent is created (SINOE values by default), then the
  chosen OSM attributes are propagated to it.
To be triggered after the OSM ingestion DAG (``osm_extract_load``) to have
up-to-date candidates.
"""

from airflow.sdk import Param, dag

from osm_sinoe.tasks.dbt import (
    OSM_SINOE_DBT_SELECT,
    osm_sinoe_dbt_run_task,
    osm_sinoe_dbt_test_task,
)
from osm_sinoe.tasks.write_suggestions import (
    OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT,
    osm_sinoe_write_suggestions_task,
)
from shared.config.dbt_commands import DBT_RUN, DBT_TEST
from shared.config.start_dates import START_DATES
from shared.config.tags import TAGS

DAG_ID = "osm_sinoe_suggestions"

PARAMS = {
    "dry_run": Param(
        False,
        type="boolean",
        description_md="""🚱 Si coché, aucune écriture ne sera effectuée
                (ni normalisation DBT, ni suggestions).""",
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
        description_md="""🎯 Si coché, crée les suggestions d'association des
                données acteurs SINOE × OSM (SuggestionGroupe CLUSTERING) à
                valider dans le backoffice (Data Admin).""",
    ),
    "osm_attributes_to_propagate": Param(
        OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT,
        type=["array"],
        examples=OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT,
        description_md="""📡 Champs dont la valeur OSM est propagée au parent
            (existant ou à créer), s'il y en a une. Pour un nouveau parent :
            les valeurs SINOE sont utilisées par défaut, puis la valeur OSM
            est propagée pour chaque champ listé (non vide). Pour un parent
            SINOE existant : seuls les champs listés avec une valeur OSM sont
            modifiés. Un champ non listé est toujours repris de SINOE (l'OSM
            est ignoré sur ce champ).""",
    ),
}


@dag(
    dag_id=DAG_ID,
    dag_display_name="Clustering - Déchèteries SINOE × Déchèteries OSM",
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
    run then test, ids of the pairs only) and the creation of the CLUSTERING
    suggestion groups (propagation des attributs OSM au parent SINOE existant
    ou création d'un parent + rattachement de l'OSM) to validate in Data
    Admin.
    """

    (
        osm_sinoe_dbt_run_task()
        >> osm_sinoe_dbt_test_task()
        >> osm_sinoe_write_suggestions_task()
    )


osm_sinoe_suggestions_dag = osm_sinoe_suggestions()


if __name__ == "__main__":
    osm_sinoe_suggestions_dag.test(
        run_conf={
            "dry_run": False,
            "run_dbt": True,
            "dbt_run_command": "dbt run --select intermediate.osm+",
            "dbt_test_command": "dbt test --select intermediate.osm+",
            "generate_suggestions": True,
            "osm_attributes_to_propagate": [
                "nom",
                "nom_commercial",
                "adresse",
                "code_postal",
                "ville",
                "telephone",
                "siret",
                "email",
                "url",
                "horaires_osm",
                "latitude",
                "longitude",
            ],
        }
    )
