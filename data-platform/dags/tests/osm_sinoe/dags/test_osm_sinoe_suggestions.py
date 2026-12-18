"""Tests for the SINOE × OSM suggestions DAG structure."""

import os

# Le DAG lit os.environ["DB_WAREHOUSE"] au moment de l'exécution des tâches
# (dans osm_sinoe/tasks/write_suggestions.py), et le job pytest de la CI
# ne définit pas cette variable : on la fournit par défaut avant l'import.
os.environ.setdefault(
    "DB_WAREHOUSE",
    "postgres://user:password@localhost:5432/warehouse",  # pragma: allowlist secret
)

from osm_sinoe.dags.osm_sinoe_suggestions import (  # noqa: E402 - l'env doit être posée avant l'import
    DAG_ID,
    osm_sinoe_suggestions_dag,
)

EXPECTED_TASK_IDS = {
    "osm_sinoe_dbt_run_task",
    "osm_sinoe_dbt_test_task",
    "osm_sinoe_write_suggestions_task",
}

DEFAULT_PARAMS = set(osm_sinoe_suggestions_dag.params.keys())


class TestOsmSinoeSuggestionsDag:
    def test_dag_id(self):
        assert DAG_ID == "osm_sinoe_suggestions"
        assert osm_sinoe_suggestions_dag.dag_id == DAG_ID

    def test_dag_display_name(self):
        assert (
            osm_sinoe_suggestions_dag.dag_display_name
            == "Clustering - Déchèteries SINOE × Déchèteries OSM"
        )

    def test_manual_schedule(self):
        # À déclencher après le DAG d'ingestion OSM (osm_extract_load) :
        # pas de planification automatique.
        assert osm_sinoe_suggestions_dag.schedule is None

    def test_no_catchup(self):
        assert osm_sinoe_suggestions_dag.catchup is False

    def test_single_active_run(self):
        assert osm_sinoe_suggestions_dag.max_active_runs == 1

    def test_all_tasks_present(self):
        assert set(osm_sinoe_suggestions_dag.task_dict) == EXPECTED_TASK_IDS

    def test_dbt_run_before_dbt_test(self):
        dbt_run_task = osm_sinoe_suggestions_dag.get_task("osm_sinoe_dbt_run_task")
        assert "osm_sinoe_dbt_test_task" in dbt_run_task.downstream_task_ids

    def test_dbt_test_before_write(self):
        dbt_test_task = osm_sinoe_suggestions_dag.get_task("osm_sinoe_dbt_test_task")
        assert "osm_sinoe_write_suggestions_task" in dbt_test_task.downstream_task_ids

    def test_write_is_terminal(self):
        write_task = osm_sinoe_suggestions_dag.get_task(
            "osm_sinoe_write_suggestions_task"
        )
        assert write_task.downstream_task_ids == set()

    def test_params_include_dry_run(self):
        assert "dry_run" in DEFAULT_PARAMS

    def test_params_include_run_dbt(self):
        assert "run_dbt" in DEFAULT_PARAMS

    def test_params_include_dbt_commands(self):
        assert "dbt_run_command" in DEFAULT_PARAMS
        assert "dbt_test_command" in DEFAULT_PARAMS

    def test_params_include_generate_suggestions(self):
        assert "generate_suggestions" in DEFAULT_PARAMS
