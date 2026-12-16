"""Writes of the review screen.

Each write locks the groupe (`select_for_update`), checks that it did not change
since the reviewer loaded it (`modifie_le`, otherwise 409 with its current state),
checks the capabilities of the review policy, touches the groupe and recomputes
the statut of the cohorte. Validating only sets the statut to ATRAITER: the
suggestions are applied later by the existing tasks.
"""

from collections.abc import Callable
from datetime import datetime

from core.models.constants import EMPTY_ACTEUR_FIELD
from data.models.suggestion import (
    SuggestionGroupe,
    SuggestionStatut,
    SuggestionUnitaire,
)
from data.revue.choix import normalize_codes
from data.revue.cluster import update_cluster_proposition
from data.revue.errors import RevueApiError
from data.revue.lignes import (
    ACTEUR,
    field_values,
    groupes_queryset,
    ligne_key,
    parse_ligne_key,
    serialize_groupe,
    sus_by_key,
)
from data.revue.policies import PARENT, REVISION, ReviewPolicy, get_policy
from data.views import update_suggestion_groupe
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

AVALIDER = SuggestionStatut.AVALIDER
ATRAITER = SuggestionStatut.ATRAITER
REJETEE = SuggestionStatut.REJETEE


def _same_instant(a: datetime, b: datetime) -> bool:
    """`modifie_le` is sent to the client with a millisecond precision (JSON)."""
    return abs((a - b).total_seconds()) < 0.001


def _conflict(groupe: SuggestionGroupe, policy: ReviewPolicy, detail: str):
    return RevueApiError(
        409, "conflict", detail, current=serialize_groupe(groupe, policy)
    )


def write_groupe(
    groupe_id: int,
    expected_modifie_le: datetime | None,
    write: Callable[[SuggestionGroupe, ReviewPolicy, dict], None],
) -> dict:
    """Runs `write(groupe, policy, lignes)` on the locked groupe and returns the
    serialized groupe after the write."""
    with transaction.atomic():
        groupe = (
            SuggestionGroupe.objects.select_for_update(of=("self",))
            .select_related("suggestion_cohorte")
            .filter(id=groupe_id)
            .first()
        )
        if groupe is None:
            raise RevueApiError(404, "not_found", "Groupe introuvable")
        policy = get_policy(groupe.suggestion_cohorte.type_action)
        groupe = groupes_queryset().get(id=groupe_id)
        if expected_modifie_le is not None and not _same_instant(
            groupe.modifie_le, expected_modifie_le
        ):
            raise _conflict(
                groupe, policy, "Ce groupe a été modifié entre-temps, il a été rechargé"
            )
        current = serialize_groupe(groupe, policy)
        lignes = {tuple(ligne["champs"]): ligne for ligne in current["lignes"]}
        by_key = {ligne["key"]: ligne for ligne in current["lignes"]}
        write(groupe, policy, {"groupe": current, "lignes": lignes, "by_key": by_key})
        SuggestionGroupe.objects.filter(id=groupe_id).update(modifie_le=timezone.now())
        groupe.suggestion_cohorte.recompute_cohorte_statut()
    return serialize_groupe(groupes_queryset().get(id=groupe_id), policy)


def _refuse(groupe, policy, detail: str):
    raise _conflict(groupe, policy, detail)


def _lignes(state: dict, champs_list: list[list[str]], groupe, policy) -> list[dict]:
    lignes = []
    for champs in champs_list:
        ligne = state["lignes"].get(tuple(champs))
        if ligne is None:
            raise RevueApiError(
                404, "not_found", f"Ligne « {', '.join(champs)} » introuvable"
            )
        lignes.append(ligne)
    return lignes


# --- Decisions ---


def decide_groupe(groupe_id, action: str, user, expected_modifie_le) -> dict:
    def write(groupe, policy, state):
        capacites = state["groupe"]["capacites"]
        if action == "validate":
            if not capacites["valider"]:
                _refuse(groupe, policy, "Ce groupe n'est plus à valider")
            groupe.suggestion_cohorte.set_groupes_statut([groupe.id], ATRAITER, user)
        elif action == "reject":
            if not capacites["refuser"]:
                _refuse(groupe, policy, "Ce groupe ne peut plus être refusé")
            groupe.suggestion_cohorte.set_groupes_statut([groupe.id], REJETEE, user)
        elif action == "resubmit":
            if not capacites["remettre_a_valider"]:
                _refuse(groupe, policy, "Ce groupe ne peut pas être remis à valider")
            groupe.suggestion_cohorte.set_groupes_statut([groupe.id], AVALIDER)

    return write_groupe(groupe_id, expected_modifie_le, write)


def _lignes_by_key(state: dict, keys: list[str]) -> list[dict]:
    lignes = []
    for key in keys:
        ligne = state["by_key"].get(key)
        if ligne is None:
            raise RevueApiError(404, "not_found", f"Ligne « {key} » introuvable")
        lignes.append(ligne)
    return lignes


def _set_lignes_statut(
    groupe: SuggestionGroupe,
    policy: ReviewPolicy,
    lignes: list[dict],
    statut: str,
    user=None,
) -> None:
    """Statut of the SU of the given lignes, identified by their key: with the
    lignes by acteur, the same champs of another acteur is another ligne."""
    keys = {ligne["key"] for ligne in lignes}
    su_ids = [
        su.id
        for key, sus in sus_by_key(groupe, policy).items()
        if key in keys
        for su in sus
    ]
    SuggestionUnitaire.objects.filter(id__in=su_ids).update(
        **groupe._statut_fields(statut, user)
    )


def _sync_groupe_statut(groupe: SuggestionGroupe, user) -> None:
    """Statut of a groupe whose lignes are decided one by one: to validate while a
    ligne is to validate, then validated when one of its lignes is validated,
    refused when all of them are refused."""
    statuts = set(groupe.suggestion_unitaires.values_list("statut", flat=True))
    if statuts - {ATRAITER, REJETEE}:
        statut = AVALIDER
    elif ATRAITER in statuts:
        statut = ATRAITER
    else:
        statut = REJETEE
    current = SuggestionGroupe.objects.values_list("statut", flat=True).get(
        id=groupe.id
    )
    if statut != current:
        SuggestionGroupe.objects.filter(id=groupe.id).update(
            **groupe._statut_fields(statut, None if statut == AVALIDER else user)
        )


def _decide_lignes_one_by_one(groupe, policy, lignes, action: str, user) -> None:
    """Lignes validated or refused on their own (ReviewPolicy.can_reject_line)."""
    capacity, statut, detail = {
        "validate": ("valider", ATRAITER, "Cette ligne n'est plus à valider"),
        "reject": ("refuser", REJETEE, "Cette ligne ne peut plus être refusée"),
        "resubmit": (
            "remettre_a_valider",
            AVALIDER,
            "Cette ligne ne peut pas être remise à valider",
        ),
    }[action]
    if not all(ligne["capacites"][capacity] for ligne in lignes):
        _refuse(groupe, policy, detail)
    _set_lignes_statut(
        groupe, policy, lignes, statut, None if statut == AVALIDER else user
    )
    _sync_groupe_statut(groupe, user)


def decide_lignes(
    groupe_id,
    champs_list: list[list[str]] | None,
    action: str,
    user,
    expected_modifie_le,
    cles: list[str] | None = None,
) -> dict:
    """Decision on lignes, identified by their key (`cles`) or, for a groupe of a
    single acteur, by their champs."""

    def write(groupe, policy, state):
        if cles:
            lignes = _lignes_by_key(state, cles)
        elif policy.lignes_by_acteur:
            raise RevueApiError(
                422, "invalid", "Lignes par acteur : désigner les lignes par leur clé"
            )
        else:
            lignes = _lignes(state, champs_list or [], groupe, policy)
        if not lignes:
            raise RevueApiError(422, "invalid", "Aucune ligne désignée")
        if policy.can_reject_line:
            _decide_lignes_one_by_one(groupe, policy, lignes, action, user)
            return
        if action == "reject":
            raise RevueApiError(
                422, "invalid", "Une ligne ne peut pas être refusée : refuser le groupe"
            )
        if action == "validate":
            if not all(ligne["capacites"]["valider"] for ligne in lignes):
                _refuse(groupe, policy, "Cette ligne n'est plus à valider")
            _set_lignes_statut(groupe, policy, lignes, ATRAITER, user)
            # The groupe is validated with its last ligne
            if not groupe.suggestion_unitaires.exclude(statut=ATRAITER).exists():
                groupe.suggestion_cohorte.set_groupes_statut(
                    [groupe.id], ATRAITER, user
                )
        elif action == "resubmit":
            if groupe.statut == REJETEE:
                # Refusal is a decision on the whole groupe: reopen it
                groupe.suggestion_cohorte.set_groupes_statut([groupe.id], AVALIDER)
                return
            if not all(ligne["capacites"]["remettre_a_valider"] for ligne in lignes):
                _refuse(groupe, policy, "Cette ligne ne peut pas être remise à valider")
            _set_lignes_statut(groupe, policy, lignes, AVALIDER)
            if groupe.statut == ATRAITER:
                SuggestionGroupe.objects.filter(id=groupe.id).update(
                    statut=AVALIDER, decision_par=None, decision_le=None
                )

    return write_groupe(groupe_id, expected_modifie_le, write)


# --- Corrections ---

CAPACITY = {REVISION: "correction", PARENT: "parent"}
LATLONG = ("latitude", "longitude")


def can_create_localisation(
    groupe: SuggestionGroupe, policy: ReviewPolicy, modele
) -> bool:
    if groupe.statut != AVALIDER or modele not in policy.editable_models:
        return False
    return modele != PARENT or bool(groupe.parent_revision_acteur_id)


def _target_id(groupe: SuggestionGroupe, modele: str) -> str | None:
    if modele == PARENT:
        return groupe.parent_revision_acteur_id
    return (
        groupe.revision_acteur_id
        or groupe.acteur_id
        or groupe.get_identifiant_unique_from_suggestion_unitaires()
    )


def _validation_errors(errors: dict) -> dict[str, list[str]]:
    result = {}
    for field, messages in errors.items():
        if not isinstance(messages, list | tuple):
            messages = [messages]
        flat = []
        for message in messages:
            if isinstance(message, ValidationError):
                flat += message.messages
            else:
                flat.append(str(message))
        result[field] = flat
    return result


def _upsert_cluster_proposition(
    groupe: SuggestionGroupe,
    policy: ReviewPolicy,
    state: dict,
    modele: str,
    champs: list[str],
    valeurs: dict,
    cle: str | None,
) -> None:
    """Edit of a cluster: a ligne of an acteur, designated by its key, or the
    localisation of the parent dragged on the map (possibly a new ligne)."""
    parent_latlong = ligne_key(
        groupe.id, LATLONG, groupe.parent_revision_acteur_id or ""
    )
    if (
        modele == PARENT
        and tuple(champs) == LATLONG
        and (cle or parent_latlong) == parent_latlong
    ):
        cle = parent_latlong
        if cle not in state["by_key"]:
            if groupe.statut != AVALIDER:
                _refuse(groupe, policy, "La localisation n'est pas corrigeable")
            update_cluster_proposition(
                groupe, modele, groupe.parent_revision_acteur_id or "", valeurs
            )
            return
    if cle is None:
        raise RevueApiError(422, "invalid", "Désigner la ligne par sa clé")
    (ligne,) = _lignes_by_key(state, [cle])
    if ligne["champs"] != list(champs):
        raise RevueApiError(422, "invalid", "Champs différents de ceux de la ligne")
    if not ligne["capacites"][f"corriger_{CAPACITY[modele]}"]:
        _refuse(groupe, policy, "Cette ligne n'est pas corrigeable")
    _, target, _ = parse_ligne_key(cle)
    update_cluster_proposition(groupe, modele, target or "", valeurs)


def upsert_proposition(
    groupe_id,
    modele: str,
    champs: list[str],
    valeurs: dict,
    expected_modifie_le,
    cle: str | None = None,
) -> dict:
    def write(groupe, policy, state):
        if set(valeurs) - set(champs):
            raise RevueApiError(
                422,
                "invalid",
                f"Champs hors de la ligne : {sorted(set(valeurs) - set(champs))}",
            )
        if policy.cluster:
            _upsert_cluster_proposition(
                groupe, policy, state, modele, champs, valeurs, cle
            )
            return
        if tuple(champs) == LATLONG and LATLONG not in state["lignes"]:
            # A correction of the localisation may be created from the map, even
            # when the source suggests no localisation (new ligne)
            if not can_create_localisation(groupe, policy, modele):
                _refuse(groupe, policy, "La localisation n'est pas corrigeable")
        else:
            (ligne,) = _lignes(state, [champs], groupe, policy)
            if not ligne["capacites"][f"corriger_{CAPACITY[modele]}"]:
                _refuse(groupe, policy, "Cette ligne n'est pas corrigeable")
        ok, errors = update_suggestion_groupe(
            groupe,
            modele,
            normalize_codes(valeurs),
            [*state["lignes"], *([LATLONG] if LATLONG not in state["lignes"] else [])],
            identifiant_unique=_target_id(groupe, modele) or "",
        )
        if not ok:
            raise RevueApiError(
                422,
                "validation",
                "Valeur refusée",
                errors=_validation_errors(errors or {}),
            )

    return write_groupe(groupe_id, expected_modifie_le, write)


def delete_proposition(
    groupe_id, modele: str, champs: list[str], expected_modifie_le
) -> dict:
    def write(groupe, policy, state):
        (ligne,) = _lignes(state, [champs], groupe, policy)
        if not ligne["capacites"][f"supprimer_{CAPACITY[modele]}"]:
            _refuse(groupe, policy, "Cette proposition ne peut pas être supprimée")
        SuggestionUnitaire.objects.filter(
            suggestion_groupe=groupe, suggestion_modele=modele, champs=champs
        ).delete()

    return write_groupe(groupe_id, expected_modifie_le, write)


def report_lignes(
    groupe: SuggestionGroupe,
    modele: str,
    lignes: list[dict],
) -> int:
    """Copies the suggestion of the source (SU Acteur) to the target SU of each
    reportable ligne, creating it if needed. Does not validate the lignes."""
    target_field = (
        "parent_revision_acteur_id" if modele == PARENT else ("revision_acteur_id")
    )
    target_id = _target_id(groupe, modele)
    sus = {
        (su.suggestion_modele, tuple(su.champs)): su
        for su in groupe.suggestion_unitaires.all()
    }
    count = 0
    for ligne in lignes:
        if not ligne["capacites"][f"reporter_{CAPACITY[modele]}"] or not target_id:
            continue
        champs = tuple(ligne["champs"])
        source = sus[(ACTEUR, champs)]
        target = sus.get((modele, champs))
        if target is None:
            target = SuggestionUnitaire(
                suggestion_groupe=groupe,
                suggestion_modele=modele,
                champs=list(champs),
                ordre=source.ordre,
                statut=source.statut,
                **{target_field: target_id},
            )
        target.valeurs = list(source.valeurs)
        target.save()
        count += 1
    return count


def report(
    groupe_id, target: str, champs_list: list[list[str]] | None, expected_modifie_le
) -> dict:
    modele = REVISION if target == "correction" else PARENT

    def write(groupe, policy, state):
        lignes = (
            list(state["lignes"].values())
            if champs_list is None
            else _lignes(state, champs_list, groupe, policy)
        )
        if not report_lignes(groupe, modele, lignes):
            _refuse(groupe, policy, "Aucune ligne reportable")

    return write_groupe(groupe_id, expected_modifie_le, write)


def _write_corrections(
    groupe: SuggestionGroupe,
    lignes: list[dict],
    valeurs_of: Callable[[tuple[str, ...]], list],
) -> int:
    """Proposition of the correction (RevisionActeur) of each ligne set to
    `valeurs_of(champs)`, created like the other SU of the ligne if needed. Does
    not validate the lignes."""
    sus = {
        (su.suggestion_modele, tuple(su.champs)): su
        for su in groupe.suggestion_unitaires.all()
    }
    for ligne in lignes:
        champs = tuple(ligne["champs"])
        target = sus.get((REVISION, champs))
        if target is None:
            source = sus.get((ACTEUR, champs)) or sus.get((PARENT, champs))
            target = SuggestionUnitaire(
                suggestion_groupe=groupe,
                suggestion_modele=REVISION,
                champs=list(champs),
                ordre=source.ordre if source else 0,
                statut=source.statut if source else SuggestionStatut.AVALIDER,
                revision_acteur_id=_target_id(groupe, REVISION),
            )
        target.valeurs = valeurs_of(champs)
        target.save()
    return len(lignes)


def restore_lignes(groupe: SuggestionGroupe, lignes: list[dict]) -> int:
    """Correction with the current value of the acteur for each restorable ligne:
    cancels the suggestion of the source. An empty value is written « __empty__ »
    to empty the correction. Does not validate the lignes."""
    lignes = [ligne for ligne in lignes if ligne["capacites"]["restore_correction"]]
    if not lignes:
        return 0
    values = field_values(
        groupe.get_acteur_or_none(),
        sorted({champ for ligne in lignes for champ in ligne["champs"]}),
    )
    return _write_corrections(
        groupe,
        lignes,
        lambda champs: [values[champ] or EMPTY_ACTEUR_FIELD for champ in champs],
    )


def empty_lignes(groupe: SuggestionGroupe, lignes: list[dict]) -> int:
    """Correction emptying the value (« __empty__ ») of each ligne of text
    fields. Does not validate the lignes."""
    lignes = [ligne for ligne in lignes if ligne["capacites"]["empty_correction"]]
    return _write_corrections(
        groupe, lignes, lambda champs: [EMPTY_ACTEUR_FIELD] * len(champs)
    )


def empty(groupe_id, champs_list: list[list[str]] | None, expected_modifie_le) -> dict:
    def write(groupe, policy, state):
        lignes = (
            list(state["lignes"].values())
            if champs_list is None
            else _lignes(state, champs_list, groupe, policy)
        )
        if not empty_lignes(groupe, lignes):
            _refuse(groupe, policy, "Aucune correction à vider")

    return write_groupe(groupe_id, expected_modifie_le, write)


def restore(
    groupe_id, champs_list: list[list[str]] | None, expected_modifie_le
) -> dict:
    def write(groupe, policy, state):
        lignes = (
            list(state["lignes"].values())
            if champs_list is None
            else _lignes(state, champs_list, groupe, policy)
        )
        if not restore_lignes(groupe, lignes):
            _refuse(groupe, policy, "Aucune ligne à corriger avec la valeur initiale")

    return write_groupe(groupe_id, expected_modifie_le, write)
