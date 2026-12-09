"""Import of the PostHog insights tagged `okr` into the warehouse.

- Selection: insights tagged in PostHog + overrides in
  posthog_insights/config/posthog_insights.yml.
- Trends: incremental fetch at day granularity, catch-up from the state stored in
  posthog_insight_sync_state (no Airflow catchup), the last `lookback_days` days
  fetched again on each run to fix the incomplete data.
- HogQL insights and PostHog tables: full daily snapshot.
- Raw storage (PostHog JSON responses, append-only), then dbt (`tag:posthog`):
  one table per insight with the data per day (exposure_stats_posthog_*).

dbt runs even if an insight failed (the others are up to date), but the
`syncs_ok` task then fails, which marks the run as failed.
"""

from airflow.providers.standard.operators.bash import BashOperator
from airflow.providers.standard.operators.empty import EmptyOperator
from airflow.sdk import dag, get_current_context, task
from airflow.task.trigger_rule import TriggerRule
from shared.config.airflow import DEFAULT_ARGS
from shared.config.dbt_commands import DBT_RUN, DBT_TEST
from shared.config.schedules import SCHEDULES
from shared.config.start_dates import START_DATES
from shared.config.tags import TAGS


def _dag_run_id() -> str | None:
    dag_run = get_current_context().get("dag_run")
    return dag_run.run_id if dag_run else None


@dag(
    dag_id="posthog_okr_insights_sync",
    dag_display_name="Stats - PostHog - Import des insights OKR",
    default_args=DEFAULT_ARGS,
    schedule=SCHEDULES.EVERY_DAY_AT_01_00,
    start_date=START_DATES.DEFAULT,
    catchup=False,
    max_active_runs=1,
    is_paused_upon_creation=False,
    tags=[TAGS.STATS, TAGS.POSTHOG],
    doc_md=__doc__,
)
def posthog_okr_insights_sync():
    @task
    def ensure_tables():
        from posthog_insights.tasks.airflow_logic.tasks import ensure_tables_task

        ensure_tables_task()

    @task
    def discover_insights() -> list[str]:
        from posthog_insights.tasks.airflow_logic.tasks import discover_insights_task

        return discover_insights_task()

    @task
    def sync_insights(short_ids: list[str]):
        from posthog_insights.tasks.airflow_logic.tasks import sync_insights_task

        sync_insights_task(short_ids, _dag_run_id())

    @task
    def sync_hogql_tables():
        from posthog_insights.tasks.airflow_logic.tasks import sync_hogql_tables_task

        sync_hogql_tables_task(_dag_run_id())

    dbt_run = BashOperator(
        task_id="dbt_run_posthog",
        bash_command=f"{DBT_RUN} tag:posthog",
        trigger_rule=TriggerRule.ALL_DONE,
    )
    dbt_test = BashOperator(
        task_id="dbt_test_posthog",
        bash_command=f"{DBT_TEST} tag:posthog",
    )
    # Leaf task: upstream_failed (so run failed) if a sync failed
    syncs_ok = EmptyOperator(task_id="syncs_ok")

    tables = ensure_tables()
    short_ids = discover_insights()
    tables >> short_ids
    syncs = [sync_insights(short_ids), sync_hogql_tables()]
    tables >> syncs[1]
    syncs >> dbt_run >> dbt_test
    syncs >> syncs_ok


posthog_okr_insights_sync()
