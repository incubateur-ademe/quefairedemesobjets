"""Mass actions of the review screen, on a selection like in the Django admin:
- `ids`: the elements checked on the page (groupe ids, or ligne keys);
- `filtre`: every element matching the filter (same filter, tuples and « afficher »
  as the list, re-applied by the server), except the `exclus`.

Decisions are bulk SQL updates. Reports copy suggestions (or restore the value of
the acteur) groupe by groupe. Every action is synchronous up to
SUGGESTION_TASK_ASYNC_THRESHOLD elements (groupes or lignes, as in the view),
otherwise run by a django-tasks task, followed in the « Tâches » panel
(data.revue.taches).
"""

from dataclasses import dataclass

from data.models.suggestion import (
    SuggestionCohorte,
    SuggestionGroupe,
    SuggestionStatut,
    SuggestionUnitaire,
)
from data.revue.errors import RevueApiError
from data.revue.filters import parse_filter
from data.revue.lignes import (
    ACTEUR,
    NOT_REPORTABLE,
    groupes_queryset,
    parse_ligne_key,
    serialize_groupe,
)
from data.revue.policies import PARENT, REVISION, get_policy
from data.revue.revue import (
    TARGET,
    filtered_groupes,
    filtered_ligne_rows,
    ligne_key_expression,
    parse_tuples,
    same_ligne_sus,
)
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q, QuerySet
from django.tasks import TaskResultStatus, task
from django.utils import timezone
from django_tasks import TaskResultStatus, task
from qfdmo.models.acteur import Acteur

SUGGESTION_TASK_ASYNC_THRESHOLD = 100
BATCH = 5000

AVALIDER = SuggestionStatut.AVALIDER
ATRAITER = SuggestionStatut.ATRAITER
REJETEE = SuggestionStatut.REJETEE
REOPENABLE = [ATRAITER, REJETEE]

ACTIONS = [
    "validate",
    "reject",
    "resubmit",
    "report_correction",
    "report_parent",
    "restore_correction",
]
REPORT_TARGETS = {"report_correction": REVISION, "report_parent": PARENT}
RESTORE = "restore_correction"


@dataclass
class Selection:
    cohorte: SuggestionCohorte
    vue: str
    # Groupes view: the selected groupes. Lignes view: the SU rows of the
    # selected lignes (every SU of a selected ligne).
    groupes: QuerySet[SuggestionGroupe] | None = None
    rows: QuerySet[SuggestionUnitaire] | None = None

    @property
    def policy(self):
        return get_policy(self.cohorte.type_action)

    @property
    def by_acteur(self) -> bool:
        return self.policy.lignes_by_acteur


def resolve(cohorte: SuggestionCohorte, payload: dict) -> Selection:
    vue = payload["vue"]
    selection = payload["selection"]
    by_acteur = get_policy(cohorte.type_action).lignes_by_acteur
    if selection["mode"] == "ids":
        ids = selection["ids"]
        if vue == "groupes":
            groupes = cohorte.suggestion_groupes.filter(id__in=[int(i) for i in ids])
            return Selection(cohorte, vue, groupes=groupes)
        q = Q(pk__in=[])
        for key in ids:
            groupe_id, target, champs = parse_ligne_key(str(key))
            ligne = Q(suggestion_groupe_id=groupe_id, champs=champs)
            if by_acteur:
                ligne &= Q(_target=target or "")
            q |= ligne
        rows = SuggestionUnitaire.objects.alias(_target=TARGET).filter(
            q, suggestion_groupe__suggestion_cohorte=cohorte
        )
        rows = SuggestionUnitaire.objects.filter(pk__in=rows.values("pk"))
        return Selection(cohorte, vue, rows=rows)

    filtre = parse_filter(selection.get("filtre"))
    tuples = parse_tuples(selection.get("tuples") or [])
    afficher = selection.get("afficher")
    exclus = selection.get("exclus") or []
    if vue == "groupes":
        groupes = filtered_groupes(cohorte, filtre, tuples, afficher).exclude(
            id__in=[int(i) for i in exclus]
        )
        return Selection(cohorte, vue, groupes=groupes)
    rows = filtered_ligne_rows(cohorte, filtre, tuples, afficher)
    if exclus:
        rows = rows.alias(_key=ligne_key_expression(by_acteur)).exclude(
            _key__in=[str(k) for k in exclus]
        )
    # Plain queryset on the ids: updatable, and reusable in subqueries
    rows = SuggestionUnitaire.objects.filter(pk__in=rows.values("pk"))
    return Selection(cohorte, vue, rows=rows)


# --- Querysets of what each action really concerns ---


def _all_rows(selection: Selection) -> QuerySet[SuggestionUnitaire]:
    """SU of the selected elements (all the SU of a selected groupe)."""
    if selection.vue == "groupes":
        return SuggestionUnitaire.objects.filter(
            suggestion_groupe__in=selection.groupes.values("id")
        )
    return selection.rows


def _reportable_acteur_rows(selection: Selection, modele: str):
    """SU Acteur of the lignes that may be reported to `modele`: groupe and ligne
    to validate, no field not reportable on the target."""
    policy = get_policy(selection.cohorte.type_action)
    if modele not in policy.editable_models:
        return SuggestionUnitaire.objects.none()
    rows = _all_rows(selection).filter(
        suggestion_modele=ACTEUR,
        statut=AVALIDER,
        suggestion_groupe__statut=AVALIDER,
    )
    forbidden = sorted(NOT_REPORTABLE[modele])
    rows = rows.exclude(champs__overlap=forbidden)
    if modele == PARENT:
        rows = rows.filter(suggestion_groupe__parent_revision_acteur__isnull=False)
    return rows


def _restorable_acteur_rows(selection: Selection):
    """SU Acteur of the lignes whose correction may take the value of the acteur:
    reportable to the correction, and the acteur exists (not an AJOUT)."""
    if not get_policy(selection.cohorte.type_action).can_restore:
        return SuggestionUnitaire.objects.none()
    acteur = Acteur.objects.filter(
        identifiant_unique=OuterRef("suggestion_groupe__acteur_id")
    )
    return _reportable_acteur_rows(selection, REVISION).filter(Exists(acteur))


def _plan_rows(selection: Selection, action: str):
    if action == RESTORE:
        return _restorable_acteur_rows(selection)
    return _reportable_acteur_rows(selection, REPORT_TARGETS[action])


def _count_lignes(rows: QuerySet[SuggestionUnitaire], by_acteur: bool) -> int:
    return rows.order_by().aggregate(
        n=Count(ligne_key_expression(by_acteur), distinct=True)
    )["n"]


def preview(selection: Selection) -> dict[str, int]:
    """Number of elements (groupes or lignes) each action would really change."""
    policy = get_policy(selection.cohorte.type_action)
    if selection.vue == "groupes":
        groupes = selection.groupes
        counts = {
            "validate": groupes.filter(statut=AVALIDER).count(),
            "reject": (
                groupes.filter(statut=AVALIDER).count()
                if policy.can_reject_group
                else 0
            ),
            "resubmit": _groupes_to_resubmit(groupes).count(),
        }
        for action in [*REPORT_TARGETS, RESTORE]:
            counts[action] = (
                _plan_rows(selection, action)
                .values("suggestion_groupe_id")
                .distinct()
                .count()
            )
        return counts

    rows = selection.rows
    by_acteur = selection.by_acteur
    to_validate = _count_lignes(_lignes_to_validate(rows, by_acteur), by_acteur)
    return {
        "validate": to_validate,
        "reject": to_validate if policy.can_reject_line else 0,
        "resubmit": _count_lignes(
            _lignes_to_resubmit(rows, policy.can_reject_line, by_acteur), by_acteur
        ),
        **{
            action: _count_lignes(_plan_rows(selection, action), by_acteur)
            for action in [*REPORT_TARGETS, RESTORE]
        },
    }


def _lignes_to_validate(rows, by_acteur: bool):
    """Rows of the lignes to decide: groupe to validate, ligne neither validated
    nor refused."""
    open_sus = same_ligne_sus(by_acteur).exclude(statut__in=[ATRAITER, REJETEE])
    return rows.filter(suggestion_groupe__statut=AVALIDER).filter(Exists(open_sus))


def _lignes_to_resubmit(rows, per_ligne: bool, by_acteur: bool):
    """Rows of validated lignes (groupe not processed yet), and of lignes of
    refused groupes (which reopen their whole groupe). When lignes are refused one
    by one (`per_ligne`), refused lignes go back to validate on their own."""
    if per_ligne:
        return rows.filter(
            suggestion_groupe__statut__in=[AVALIDER, ATRAITER, REJETEE],
            statut__in=[ATRAITER, REJETEE],
        )
    open_not_validated = same_ligne_sus(by_acteur).exclude(statut=ATRAITER)
    validated = rows.filter(suggestion_groupe__statut=ATRAITER) | rows.filter(
        suggestion_groupe__statut=AVALIDER
    ).exclude(Exists(open_not_validated))
    return validated | rows.filter(suggestion_groupe__statut=REJETEE)


# --- Execution ---


def _batches(ids: list[int]):
    for start in range(0, len(ids), BATCH):
        yield ids[start : start + BATCH]


def run(selection: Selection, action: str, user) -> dict:
    if action not in ACTIONS:
        raise RevueApiError(422, "invalid", f"Action inconnue : « {action} »")
    policy = get_policy(selection.cohorte.type_action)
    if action == "reject" and selection.vue == "lignes" and not policy.can_reject_line:
        raise RevueApiError(
            422, "invalid", "Une ligne ne peut pas être refusée : refuser le groupe"
        )
    if (
        action == "reject"
        and selection.vue == "groupes"
        and not policy.can_reject_group
    ):
        raise RevueApiError(422, "invalid", "Refus impossible pour ce type")
    total = preview(selection)[action]
    if action in REPORT_TARGETS or action == RESTORE:
        return _report(selection, action, total, user)
    if total > SUGGESTION_TASK_ASYNC_THRESHOLD:
        return _decide_in_task(selection, action, total, user)
    affected = decide(selection, action, user)
    return {"affected": affected, "skipped": max(total - affected, 0)}


def decide(selection: Selection, action: str, user) -> int:
    """Validates, refuses or puts back to validate the selection."""
    with transaction.atomic():
        if selection.vue == "groupes":
            affected = _decide_groupes(selection, action, user)
        else:
            affected = _decide_lignes(selection, action, user)
        selection.cohorte.recompute_cohorte_statut()
    return affected


def _groupes_to_resubmit(groupes: QuerySet[SuggestionGroupe]):
    """Decided groupes (validated or refused, not processed yet), and groupes to
    validate having decided lignes: all their lignes go back to validate."""
    with_validated_lignes = Exists(
        SuggestionUnitaire.objects.filter(
            suggestion_groupe_id=OuterRef("pk"), statut__in=[ATRAITER, REJETEE]
        )
    )
    return groupes.filter(
        Q(statut__in=REOPENABLE) | (Q(statut=AVALIDER) & Q(with_validated_lignes))
    )


def _decide_groupes(selection: Selection, action: str, user) -> int:
    if action == "resubmit":
        targets, target = _groupes_to_resubmit(selection.groupes), AVALIDER
    else:
        target = ATRAITER if action == "validate" else REJETEE
        targets = selection.groupes.filter(statut=AVALIDER)
    ids = list(
        SuggestionGroupe.objects.select_for_update()
        .filter(id__in=list(targets.values_list("id", flat=True)))
        .values_list("id", flat=True)
    )
    for batch in _batches(ids):
        selection.cohorte.set_groupes_statut(
            batch, target, user if target != AVALIDER else None
        )
    return len(ids)


def close_decided_groupes(groupe_ids: list[int], user, now) -> None:
    """A groupe to validate is decided with its last ligne: validated when one of
    its lignes is validated, refused when all its lignes are refused."""
    decided = SuggestionGroupe.objects.filter(
        id__in=groupe_ids, statut=AVALIDER
    ).exclude(
        Exists(
            SuggestionUnitaire.objects.filter(
                suggestion_groupe_id=OuterRef("pk")
            ).exclude(statut__in=[ATRAITER, REJETEE])
        )
    )
    with_validated = Exists(
        SuggestionUnitaire.objects.filter(
            suggestion_groupe_id=OuterRef("pk"), statut=ATRAITER
        )
    )
    fields = {"decision_par": user, "decision_le": now, "modifie_le": now}
    decided.filter(with_validated).update(statut=ATRAITER, **fields)
    decided.exclude(with_validated).update(statut=REJETEE, **fields)


def _decide_lignes(selection: Selection, action: str, user) -> int:
    now = timezone.now()
    rows = selection.rows
    by_acteur = selection.by_acteur
    per_ligne = selection.policy.can_reject_line
    if action in ("validate", "reject"):
        lignes = _lignes_to_validate(rows, by_acteur)
        affected = _count_lignes(lignes, by_acteur)
        groupe_ids = list(
            lignes.values_list("suggestion_groupe_id", flat=True).distinct()
        )
        SuggestionUnitaire.objects.filter(
            pk__in=list(lignes.values_list("pk", flat=True))
        ).update(
            statut=ATRAITER if action == "validate" else REJETEE,
            decision_par=user,
            decision_le=now,
            modifie_le=now,
        )
        close_decided_groupes(groupe_ids, user, now)
        SuggestionGroupe.objects.filter(id__in=groupe_ids).update(modifie_le=now)
        return affected

    # resubmit
    lignes = _lignes_to_resubmit(rows, per_ligne, by_acteur)
    affected = _count_lignes(lignes, by_acteur)
    if per_ligne:
        # Each ligne goes back to validate on its own, its groupe with it
        groupe_ids = list(
            lignes.values_list("suggestion_groupe_id", flat=True).distinct()
        )
        SuggestionUnitaire.objects.filter(
            pk__in=list(lignes.values_list("pk", flat=True))
        ).update(statut=AVALIDER, decision_par=None, decision_le=None, modifie_le=now)
        SuggestionGroupe.objects.filter(id__in=groupe_ids).exclude(
            statut=AVALIDER
        ).update(statut=AVALIDER, decision_par=None, decision_le=None)
        SuggestionGroupe.objects.filter(id__in=groupe_ids).update(modifie_le=now)
        return affected
    # Refusal is a decision on the groupe: its lignes reopen the whole groupe
    refused = list(
        lignes.filter(suggestion_groupe__statut=REJETEE)
        .values_list("suggestion_groupe_id", flat=True)
        .distinct()
    )
    for batch in _batches(refused):
        selection.cohorte.set_groupes_statut(batch, AVALIDER)
    validated = lignes.exclude(suggestion_groupe__statut=REJETEE)
    groupe_ids = list(
        validated.values_list("suggestion_groupe_id", flat=True).distinct()
    )
    SuggestionUnitaire.objects.filter(
        pk__in=list(validated.values_list("pk", flat=True))
    ).update(statut=AVALIDER, decision_par=None, decision_le=None, modifie_le=now)
    SuggestionGroupe.objects.filter(id__in=groupe_ids, statut=ATRAITER).update(
        statut=AVALIDER, decision_par=None, decision_le=None
    )
    SuggestionGroupe.objects.filter(id__in=groupe_ids).update(modifie_le=now)
    return affected


# --- Reports ---


def _report_plan(selection: Selection, action: str) -> dict[int, list[list[str]]]:
    """Lignes to report (or to restore), by groupe."""
    plan: dict[int, list[list[str]]] = {}
    for groupe_id, champs in (
        _plan_rows(selection, action)
        .order_by("suggestion_groupe_id")
        .values_list("suggestion_groupe_id", "champs")
    ):
        plan.setdefault(groupe_id, []).append(champs)
    return plan


def report_plan(
    cohorte_id: int, modele: str, plan: dict, restore: bool = False
) -> dict:
    """Copies the suggestion of the source to the target of each ligne of the
    plan, or restores the value of the acteur in the correction (`restore`),
    groupe by groupe (each groupe in its own transaction)."""
    from data.revue.services import report_lignes, restore_lignes

    cohorte = SuggestionCohorte.objects.get(id=cohorte_id)
    policy = get_policy(cohorte.type_action)
    affected = 0
    for groupe_id, champs_list in plan.items():
        with transaction.atomic():
            groupe = (
                groupes_queryset()
                .select_for_update(of=("self",))
                .filter(id=groupe_id)
                .first()
            )
            if groupe is None or groupe.statut != AVALIDER:
                continue
            wanted = {tuple(c) for c in champs_list}
            lignes = [
                ligne
                for ligne in serialize_groupe(groupe, policy)["lignes"]
                if tuple(ligne["champs"]) in wanted
            ]
            written = (
                restore_lignes(groupe, lignes)
                if restore
                else report_lignes(groupe, modele, lignes)
            )
            if written:
                affected += 1
                SuggestionGroupe.objects.filter(id=groupe_id).update(
                    modifie_le=timezone.now()
                )
    return {"affected": affected}


@task()
def report_task(
    cohorte_id: int, modele: str, plan: dict, by: str = "", restore: bool = False
) -> dict:
    """The cohorte comes first: the « Tâches » panel finds the tasks of a cohorte by
    this argument (data.revue.taches). `by` is the username shown in the panel."""
    # JSON keys are strings
    return report_plan(
        cohorte_id, modele, {int(k): v for k, v in plan.items()}, restore
    )


@task()
def decide_task(
    cohorte_id: int,
    action: str,
    ids: list[int],
    vue: str = "groupes",
    total: int = 0,
    by: str = "",
    user_id: int | None = None,
) -> dict:
    """Decision on a large selection. The cohorte comes first (see report_task);
    `ids` are the groupes (view Groupes) or the SU of the lignes (view Lignes)
    selected when the task was launched. `total` is shown in the panel."""
    cohorte = SuggestionCohorte.objects.get(id=cohorte_id)
    user = get_user_model().objects.filter(id=user_id).first() if user_id else None
    if vue == "groupes":
        selection = Selection(
            cohorte, vue, groupes=cohorte.suggestion_groupes.filter(id__in=ids)
        )
    else:
        rows = SuggestionUnitaire.objects.filter(
            pk__in=ids, suggestion_groupe__suggestion_cohorte=cohorte
        )
        selection = Selection(cohorte, vue, rows=rows)
    return {"affected": decide(selection, action, user)}


TASK_STATUTS = {
    TaskResultStatus.READY: "pending",
    TaskResultStatus.RUNNING: "running",
    TaskResultStatus.SUCCESSFUL: "done",
    TaskResultStatus.FAILED: "error",
}


def _task_response(task_result, total: int) -> dict:
    if task_result.status == TaskResultStatus.SUCCESSFUL:
        # Immediate backend (tests, local): already done
        affected = task_result.return_value["affected"]
        return {"affected": affected, "skipped": max(total - affected, 0)}
    return {"job_id": str(task_result.id), "total": total}


def _decide_in_task(selection: Selection, action: str, total: int, user) -> dict:
    # The selection is frozen now: a filter is not applied again by the worker
    if selection.vue == "groupes":
        ids = list(selection.groupes.values_list("id", flat=True))
    else:
        ids = list(selection.rows.values_list("pk", flat=True))
    task_result = decide_task.enqueue(
        selection.cohorte.id,
        action,
        ids,
        vue=selection.vue,
        total=total,
        by=user.get_username() if user else "",
        user_id=user.pk if user else None,
    )
    return _task_response(task_result, total)


def _report(selection: Selection, action: str, total: int, user) -> dict:
    restore = action == RESTORE
    modele = REVISION if restore else REPORT_TARGETS[action]
    plan = _report_plan(selection, action)
    if total <= SUGGESTION_TASK_ASYNC_THRESHOLD:
        result = report_plan(selection.cohorte.id, modele, plan, restore)
        affected = result["affected"]
        return {"affected": affected, "skipped": max(total - affected, 0)}
    task_result = report_task.enqueue(
        selection.cohorte.id,
        modele,
        {str(k): v for k, v in plan.items()},
        by=user.get_username() if user else "",
        restore=restore,
    )
    return _task_response(task_result, total)
