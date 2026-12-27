"""`compute_sample_acteur` must run after `compute_acteurs`, never alongside it."""

from acteurs.dags.compute_acteur import dag as compute_acteurs_dag
from acteurs.dags.compute_sample_acteur import dag as compute_sample_acteur_dag

TRIGGER_TASK_ID = "launch_compute_sample_acteur"


def test_sample_dag_has_no_schedule_of_its_own():
    assert compute_sample_acteur_dag.schedule is None


def test_compute_acteurs_triggers_the_sample_dag():
    trigger = compute_acteurs_dag.get_task(TRIGGER_TASK_ID)

    assert trigger.trigger_dag_id == compute_sample_acteur_dag.dag_id


def test_the_trigger_waits_for_every_other_task():
    trigger = compute_acteurs_dag.get_task(TRIGGER_TASK_ID)

    assert trigger.get_flat_relative_ids(upstream=True) == (
        set(compute_acteurs_dag.task_ids) - {TRIGGER_TASK_ID}
    )
