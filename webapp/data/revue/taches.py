"""Background tasks (django-tasks) of a cohorte, for the « Tâches » panel.

The database backend keeps the arguments of each task (DBTaskResult.args_kwargs):
a task of the review screen is attached to its cohorte by its first argument, so
no extra model is needed."""

from django.db.models import F
from django.db.models.expressions import RawSQL
from django_tasks_db.models import DBTaskResult

from data.models.suggestion import SuggestionCohorte
from data.revue.masse import TASK_STATUTS, decide_task, report_task
from data.revue.policies import PARENT, REVISION

LIMIT = 100

# Number of groupes of the plan of a report (3rd argument, an object), counted by
# PostgreSQL so that the plans (one entry per groupe) are not loaded at each
# refresh. The 3rd argument of a decision is a list of ids: not counted here.
PLAN_SIZE = RawSQL(
    "(CASE WHEN jsonb_typeof(args_kwargs -> 'args' -> 2) = 'object' THEN"
    " (SELECT count(*) FROM jsonb_object_keys(args_kwargs -> 'args' -> 2)) END)",
    [],
)
REPORT_ACTIONS = {REVISION: "report_correction", PARENT: "report_parent"}


def _action(row: dict) -> str:
    if row["task_path"] == decide_task.module_path:
        return row["arg"]
    return "restore_correction" if row["restore"] else REPORT_ACTIONS[row["arg"]]


def cohorte_taches(cohorte: SuggestionCohorte) -> list[dict]:
    """The tasks (reports and decisions) of the cohorte, most recent first."""
    rows = (
        DBTaskResult.objects.filter(
            task_path__in=[report_task.module_path, decide_task.module_path],
            args_kwargs__args__0=cohorte.id,
        )
        .annotate(plan_size=PLAN_SIZE)
        .order_by("-enqueued_at")
        .values(
            "id",
            "task_path",
            "status",
            "enqueued_at",
            "started_at",
            "finished_at",
            "plan_size",
            "exception_class_path",
            arg=F("args_kwargs__args__1"),
            by=F("args_kwargs__kwargs__by"),
            restore=F("args_kwargs__kwargs__restore"),
            vue=F("args_kwargs__kwargs__vue"),
            total=F("args_kwargs__kwargs__total"),
            affected=F("return_value__affected"),
        )[:LIMIT]
    )
    taches = []
    for row in rows:
        is_decision = row["task_path"] == decide_task.module_path
        taches.append(
            {
                "id": str(row["id"]),
                "statut": TASK_STATUTS.get(row["status"], "pending"),
                "action": _action(row),
                # Reports count the groupes of their plan, decisions the
                # elements of the view they were launched from
                "elements": (row["total"] or 0) if is_decision else row["plan_size"],
                "unite": (row["vue"] or "groupes") if is_decision else "groupes",
                "affected": row["affected"],
                "by": row["by"] or "",
                "lancee_le": row["enqueued_at"],
                "debut": row["started_at"],
                "fin": row["finished_at"],
                "erreur": row["exception_class_path"].rsplit(".", 1)[-1],
            }
        )
    return taches
