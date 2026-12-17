"""Serialization of the groupes of a cohorte and of their « lignes de suggestion ».

A ligne is, for a groupe, the set of SuggestionUnitaire sharing the same tuple of
`champs`, whatever their `suggestion_modele` (Acteur, RevisionActeur,
ParentRevisionActeur). When the groupe gathers several acteurs
(`ReviewPolicy.lignes_by_acteur`), a ligne is also restricted to one acteur, its
« target »: the acteur of its SU (`target_of`).

Its statut (`ligne_statut`) is computed from the groupe and its SU, in order:
(1) REJETEE if the groupe is REJETEE or every SU in the ligne is REJETEE;
(2) else the groupe statut when it is no longer AVALIDER (e.g. ENCOURS, SUCCES);
(3) else, while the groupe is still AVALIDER: ATRAITER if every SU is ATRAITER,
    otherwise AVALIDER.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from core.models.constants import EMPTY_ACTEUR_FIELD
from data.models.suggestion import (
    SuggestionGroupe,
    SuggestionStatut,
    SuggestionUnitaire,
)
from data.models.suggestions.source import SuggestionSourceModel
from data.revue.choix import EDITABLE
from data.revue.cluster import (
    PARENT_ID,
    cluster_libelle,
    cluster_resume,
    current_values,
    role,
    role_rank,
    snapshots,
    target_value,
)
from data.revue.policies import PARENT, REVISION, ReviewPolicy
from django.contrib.admin.utils import quote
from django.core.exceptions import FieldDoesNotExist
from django.db.models import CharField, Count, Prefetch, QuerySet, TextField
from django.urls import reverse
from qfdmo.models.acteur import Acteur, RevisionActeur

ACTEUR = "Acteur"
NOT_REPORTABLE = {
    REVISION: set(SuggestionSourceModel.get_not_reportable_on_revision_fields()),
    PARENT: set(SuggestionSourceModel.get_not_reportable_on_parent_fields()),
}
# The codes and services are edited with selects in this screen
# (data.revue.choix), unlike in the admin
NOT_EDITABLE = set(SuggestionSourceModel.get_not_editable_fields()) - EDITABLE
ORDERED_FIELDS = SuggestionSourceModel.get_ordered_fields()
IDENTITY_FIELDS = ["identifiant_unique", "identifiant_externe", "nom", "ville"]


def is_text_field(champ: str) -> bool:
    """Free text field of the acteur (no choices), which may be emptied with
    « __empty__ »."""
    try:
        field = RevisionActeur._meta.get_field(champ)
    except FieldDoesNotExist:
        return False
    return (
        isinstance(field, CharField | TextField)
        and not field.choices
        and not field.primary_key
    )


def target_of(su: SuggestionUnitaire) -> str:
    """Acteur targeted by a SU (same order as `revue.TARGET` in SQL)."""
    return su.acteur_id or su.revision_acteur_id or su.parent_revision_acteur_id or ""


def ligne_target(su: SuggestionUnitaire, policy: ReviewPolicy) -> str | None:
    """target of the ligne of a SU: None when the groupe is a single acteur."""
    return target_of(su) if policy.lignes_by_acteur else None


def ligne_key(groupe_id: int, champs: Iterable[str], target: str | None = None) -> str:
    """`groupe:champs`, or `groupe:target:champs` for the lignes par acteur."""
    champs = ",".join(champs)
    return (
        f"{groupe_id}:{champs}" if target is None else f"{groupe_id}:{target}:{champs}"
    )


def parse_ligne_key(key: str) -> tuple[int, str | None, list[str]]:
    """(groupe id, target or None, champs). The champs never contain « : »."""
    groupe_id, _, rest = key.partition(":")
    target, separator, champs = rest.rpartition(":")
    return (
        int(groupe_id),
        target if separator else None,
        champs.split(",") if champs else [],
    )


def ordered_champs(champs_list: Iterable[tuple[str, ...]]) -> list[tuple[str, ...]]:
    """Lignes in the order of the admin (latitude/longitude grouped), unknown last."""
    order = {fields: index for index, fields in enumerate(ORDERED_FIELDS)}
    return sorted(set(champs_list), key=lambda c: (order.get(c, len(order)), c))


def groupes_queryset() -> QuerySet[SuggestionGroupe]:
    """Groupes with everything their serialization needs."""
    return SuggestionGroupe.objects.select_related(
        "decision_par",
        "suggestion_cohorte",
        # LEFT JOIN: a missing row (FK without constraint) gives None
        "acteur",
        "revision_acteur",
        "parent_revision_acteur",
    ).prefetch_related(
        Prefetch(
            "suggestion_unitaires",
            queryset=SuggestionUnitaire.objects.select_related("decision_par").order_by(
                "ordre", "id"
            ),
        )
    )


def _user(user) -> dict | None:
    return {"id": user.id, "username": user.get_username()} if user else None


def _admin_url(name: str, identifiant_unique: str | None) -> str | None:
    if not identifiant_unique:
        return None
    return reverse(f"admin:qfdmo_{name}_change", args=[quote(identifiant_unique)])


def field_values(instance, champs: list[str]) -> dict[str, str]:
    # from_acteur reads every field (and their relations) when given none
    if not champs:
        return {}
    model = SuggestionSourceModel.from_acteur(instance, fields_to_include=champs)
    return {champ: getattr(model, champ, None) or "" for champ in champs}


class _Objects:
    """Acteur, correction and parent of a ligne, with their current values."""

    def __init__(self, acteur, revision, parent, champs: list[str]):
        self.acteur = acteur
        self.revision = revision
        self.parent = parent
        self.acteur_values = field_values(acteur, champs) if acteur else None
        self.revision_values = field_values(revision, champs) if revision else None
        self.parent_values = field_values(parent, champs) if parent else None


@dataclass
class Targets:
    """Acteur and RevisionActeur targeted by the lignes (lignes by acteur), by
    identifiant_unique."""

    acteurs: dict[str, Acteur]
    revisions: dict[str, RevisionActeur]


def load_targets(groupes: Iterable[SuggestionGroupe]) -> Targets:
    """Targets of the lignes of the groupes, in two queries."""
    ids = list(
        {
            target_of(su)
            for groupe in groupes
            for su in groupe.suggestion_unitaires.all()
        }
        - {""}
    )
    # The source and the type are shown with the acteurs of a cluster
    return Targets(
        acteurs=Acteur.objects.select_related("source", "acteur_type").in_bulk(ids),
        revisions=RevisionActeur.objects.select_related(
            "source", "acteur_type"
        ).in_bulk(ids),
    )


class _GroupeContext:
    """Objects of a groupe, loaded once for all its lignes."""

    def __init__(
        self,
        groupe: SuggestionGroupe,
        nb_enfants: dict[str, int],
        policy: ReviewPolicy,
        targets: "Targets | None" = None,
    ):
        self.groupe = groupe
        self.policy = policy
        self.sus = list(groupe.suggestion_unitaires.all())
        # SU by ligne (champs, target), read for every ligne of the groupe
        self.sus_by_ligne: dict[tuple, list[SuggestionUnitaire]] = defaultdict(list)
        for su in self.sus:
            self.sus_by_ligne[(tuple(su.champs), ligne_target(su, policy))].append(su)
        self.acteur = groupe.get_acteur_or_none()
        self.revision = groupe.get_revision_acteur_or_none()
        self.parent = groupe.get_parent_revision_acteur_or_none()
        self.nb_enfants = nb_enfants
        # A cluster reads the current values itself (data.revue.cluster): its
        # champs (parent_id) are not all fields of SuggestionSourceModel
        champs = (
            []
            if policy.cluster
            else sorted({champ for su in self.sus for champ in su.champs})
        )
        self.objects = _Objects(self.acteur, self.revision, self.parent, champs)
        self.objects_by_target: dict[str, _Objects] = {}
        # Acteurs of the cluster as read by the DAG
        self.snapshots = snapshots(groupe) if policy.cluster else {}
        if policy.lignes_by_acteur:
            self._load_targets(champs, targets or load_targets([groupe]))

    def _load_targets(self, champs: list[str], loaded: "Targets"):
        """One acteur per ligne: its Acteur and RevisionActeur. A SU on the parent
        targets an acteur which is itself a parent."""
        targets = {target_of(su) for su in self.sus} - {""}
        parents = {target_of(su) for su in self.sus if su.suggestion_modele == PARENT}
        for target in targets:
            acteur = loaded.acteurs.get(target)
            revision = loaded.revisions.get(target)
            is_parent = target in parents
            self.objects_by_target[target] = _Objects(
                acteur,
                None if is_parent else revision,
                revision if is_parent else None,
                champs,
            )

    def objects_of(self, target: str | None) -> _Objects:
        if target is None:
            return self.objects
        return self.objects_by_target.get(target) or _Objects(None, None, None, [])

    def lignes(self) -> list[tuple[str | None, tuple[str, ...]]]:
        """(target, champs) of the lignes: by acteur, then in the admin order."""
        keys = {(ligne_target(su, self.policy), tuple(su.champs)) for su in self.sus}
        order = {fields: index for index, fields in enumerate(ORDERED_FIELDS)}
        # A cluster by section (parent, acteurs, parents to delete), the acteurs by
        # tag (kept, changing cluster, added), then in the order of the changes
        rank: dict[str, tuple] = {}
        if self.policy.cluster:
            rank = {
                target: role_rank(self.cluster_role(target))
                for target in {target_of(su) for su in self.sus}
            }
        return sorted(
            keys,
            key=lambda c: (
                rank.get(c[0] or "", ()),
                c[0] or "",
                order.get(c[1], len(order)),
                c[1],
            ),
        )

    def cluster_role(self, target: str) -> dict | None:
        """Role of an acteur of the cluster, tagged from its current parent."""
        revision = self.objects_of(target).revision
        return role(
            (su for su in self.sus if target_of(su) == target),
            current_parent=(revision.parent_id or "") if revision else "",
            cluster_parent=self.groupe.parent_revision_acteur_id or "",
        )

    def sus_of(
        self, champs: tuple[str, ...], target: str | None = None
    ) -> list[SuggestionUnitaire]:
        return list(self.sus_by_ligne.get((tuple(champs), target), []))

    def suggested(self, modele: str, champs: list[str]) -> str | None:
        """Value suggested by the source (SU Acteur) for a champ."""
        for su in self.sus:
            if su.suggestion_modele == modele and champs[0] in su.champs:
                return su.valeurs[su.champs.index(champs[0])]
        return None


def _cell(actuel: dict | None, su: SuggestionUnitaire | None, empty: str) -> dict:
    propose = dict(zip(su.champs, su.valeurs)) if su else None
    return {
        "actuel": actuel,
        "propose": propose,
        "etat": "valeur" if actuel is not None or propose is not None else empty,
    }


def ligne_statut(groupe_statut: str, sus: list[SuggestionUnitaire]) -> str:
    if groupe_statut == SuggestionStatut.REJETEE or (
        sus and all(su.statut == SuggestionStatut.REJETEE for su in sus)
    ):
        return SuggestionStatut.REJETEE
    if groupe_statut != SuggestionStatut.AVALIDER:
        return groupe_statut
    if sus and all(su.statut == SuggestionStatut.ATRAITER for su in sus):
        return SuggestionStatut.ATRAITER
    return SuggestionStatut.AVALIDER


def _decided(sus: list[SuggestionUnitaire]) -> SuggestionUnitaire | None:
    return max(
        (su for su in sus if su.decision_le),
        key=lambda su: su.decision_le,
        default=None,
    )


def _serialize_ligne(
    context: _GroupeContext,
    champs: tuple[str, ...],
    policy: ReviewPolicy,
    target: str | None = None,
) -> dict:
    if policy.cluster:
        return _serialize_cluster_ligne(context, champs, target or "")
    groupe = context.groupe
    sus = context.sus_of(champs, target)
    objects = context.objects_of(target)
    parent_id = (
        objects.parent.identifiant_unique
        if target is not None and objects.parent
        else groupe.parent_revision_acteur_id
    )
    by_modele = {su.suggestion_modele: su for su in sus}
    statut = ligne_statut(groupe.statut, sus)
    decided = _decided(sus)
    pick = lambda values: (  # noqa: E731
        {champ: values.get(champ, "") for champ in champs}
        if values is not None
        else None
    )

    actionable = groupe.statut == SuggestionStatut.AVALIDER
    ligne_open = actionable and statut == SuggestionStatut.AVALIDER

    def reportable(modele: str) -> bool:
        """The suggestion of the source may be copied to `modele`, like in the
        admin: only the fields not reportable on `modele` are refused."""
        if modele not in policy.editable_models or not ligne_open:
            return False
        if modele == PARENT and not parent_id:
            return False
        return not any(champ in NOT_REPORTABLE[modele] for champ in champs)

    def editable(modele: str) -> bool:
        """A value may also be typed: not for the fields with specific values."""
        return reportable(modele) and not any(champ in NOT_EDITABLE for champ in champs)

    has_parent = bool(parent_id) and policy.shows_parent
    # A refused ligne goes back to validate on its own when lignes are refused
    # one by one, otherwise with its whole groupe
    reopenable_lignes = (
        (SuggestionStatut.ATRAITER, SuggestionStatut.REJETEE)
        if policy.can_reject_line
        else (SuggestionStatut.ATRAITER,)
    )
    reopenable_groupe = (
        (SuggestionStatut.AVALIDER, SuggestionStatut.ATRAITER, SuggestionStatut.REJETEE)
        if policy.can_reject_line
        else (SuggestionStatut.AVALIDER, SuggestionStatut.ATRAITER)
    )
    return {
        "key": ligne_key(groupe.id, champs, target),
        "champs": list(champs),
        "target": (
            _target_identity(target, objects, sus, policy)
            if target is not None
            else None
        ),
        "statut": statut,
        "decision_par": _user(decided.decision_par) if decided else None,
        "decision_le": decided.decision_le if decided else None,
        "acteur": _cell(
            pick(objects.acteur_values) if policy.shows_acteur_diff else None,
            by_modele.get(ACTEUR),
            "vide",
        ),
        "correction": _cell(
            pick(objects.revision_values),
            by_modele.get(REVISION),
            "pas_de_correction",
        ),
        "parent": (
            _cell(pick(objects.parent_values), by_modele.get(PARENT), "vide")
            if has_parent
            else None
        ),
        "capacites": {
            "valider": ligne_open,
            "refuser": ligne_open and policy.can_reject_line,
            "remettre_a_valider": statut in reopenable_lignes
            and groupe.statut in reopenable_groupe,
            "remettre_groupe_a_valider": groupe.statut == SuggestionStatut.REJETEE
            and not policy.can_reject_line,
            "corriger_correction": editable(REVISION),
            "corriger_parent": has_parent and editable(PARENT),
            "reporter_correction": reportable(REVISION) and ACTEUR in by_modele,
            "reporter_parent": has_parent
            and reportable(PARENT)
            and ACTEUR in by_modele,
            # Correction with the value of the acteur, cancelling the suggestion
            "restore_correction": policy.can_restore
            and reportable(REVISION)
            and ACTEUR in by_modele
            and objects.acteur is not None,
            # Correction emptying the value (« __empty__ »), for text fields only
            "empty_correction": editable(REVISION)
            and all(is_text_field(champ) for champ in champs)
            and not (
                REVISION in by_modele
                and all(
                    valeur == EMPTY_ACTEUR_FIELD
                    for valeur in by_modele[REVISION].valeurs
                )
            ),
            # A reported value may be removed, even when it cannot be typed
            "supprimer_correction": reportable(REVISION) and REVISION in by_modele,
            "supprimer_parent": has_parent
            and reportable(PARENT)
            and PARENT in by_modele,
            "detacher": False,
        },
    }


def _serialize_cluster_ligne(
    context: _GroupeContext, champs: tuple[str, ...], target: str
) -> dict:
    """A ligne of a cluster: the fields of the parent (column Parent), the
    parent_id of an acteur (column Correction) or a parent to delete (no champ).
    The whole cluster is applied or refused: a ligne is only validated, and the
    suggested values are edited like in the admin."""
    groupe = context.groupe
    policy = context.policy
    sus = context.sus_of(champs, target)
    objects = context.objects_of(target)
    by_modele = {su.suggestion_modele: su for su in sus}
    statut = ligne_statut(groupe.statut, sus)
    decided = _decided(sus)
    ligne_open = (
        groupe.statut == SuggestionStatut.AVALIDER
        and statut == SuggestionStatut.AVALIDER
    )
    revision_su = by_modele.get(REVISION)
    parent_su = by_modele.get(PARENT)
    corriger_correction = (
        ligne_open
        and REVISION in policy.editable_models
        and revision_su is not None
        and bool(champs)
    )
    return {
        "key": ligne_key(groupe.id, champs, target),
        "champs": list(champs),
        "target": _cluster_target_identity(context, target, objects, sus),
        "statut": statut,
        "decision_par": _user(decided.decision_par) if decided else None,
        "decision_le": decided.decision_le if decided else None,
        "acteur": _cell(None, None, "vide"),
        "correction": (
            _cell(
                # No correction yet: no parent
                current_values(objects.revision, champs)
                or {champ: "" for champ in champs},
                revision_su,
                "pas_de_correction",
            )
            if revision_su
            else _cell(None, None, "pas_de_correction")
        ),
        "parent": (
            # None when the parent does not exist yet (parent to create)
            _cell(current_values(objects.parent, champs), parent_su, "vide")
            if parent_su
            else None
        ),
        "capacites": {
            "valider": ligne_open,
            "refuser": False,
            "remettre_a_valider": statut == SuggestionStatut.ATRAITER
            and groupe.statut in (SuggestionStatut.AVALIDER, SuggestionStatut.ATRAITER),
            "remettre_groupe_a_valider": groupe.statut == SuggestionStatut.REJETEE,
            "corriger_correction": corriger_correction,
            "corriger_parent": ligne_open
            and PARENT in policy.editable_models
            and parent_su is not None
            and bool(champs),
            "reporter_correction": False,
            "reporter_parent": False,
            "restore_correction": False,
            "empty_correction": False,
            "supprimer_correction": False,
            "supprimer_parent": False,
            # Take the acteur out of the cluster: empty parent_id
            "detacher": corriger_correction
            and champs == (PARENT_ID,)
            and any(revision_su.valeurs),
        },
    }


def _cluster_target_identity(
    context: _GroupeContext,
    target: str,
    objects: _Objects,
    sus: list[SuggestionUnitaire],
) -> dict:
    """Acteur of a ligne of a cluster: its role and tag (as read by the DAG when
    it does not exist yet)."""
    identity = _target_identity(target, objects, sus, context.policy)
    snapshot = context.snapshots.get(target, {})
    suggested = {
        champ: valeur
        for su in context.sus
        if target_of(su) == target and su.suggestion_modele == PARENT
        for champ, valeur in zip(su.champs, su.valeurs)
    }
    for champ in ("nom", "ville"):
        identity[champ] = (
            identity[champ]
            or target_value([], snapshot, champ)
            or suggested.get(champ, "")
        )
    return {
        **identity,
        "role": context.cluster_role(target),
        "identifiants": [],
    }


def _target_identity(
    target: str,
    objects: _Objects,
    sus: list[SuggestionUnitaire],
    policy: ReviewPolicy,
) -> dict:
    """Acteur of a ligne by acteur: its identity (current values, the correction
    taking precedence over the acteur) and its admin pages."""
    instance = objects.revision or objects.parent or objects.acteur
    modele = sus[0].suggestion_modele if sus else ""

    def current(champ: str) -> str:
        return str(
            getattr(instance, champ, None) or getattr(objects.acteur, champ, None) or ""
        )

    return {
        "identifiant_unique": target,
        "role": None,
        "nom": current("nom"),
        "ville": current("ville"),
        "identifiants": [
            {"champ": champ, "valeur": current(champ)}
            for champ in policy.identifiants_target
        ],
        "suggestion_modele": modele,
        "admin_urls": {
            "importe": _admin_url("acteur", objects.acteur and target),
            "affiche": _admin_url("displayedacteur", target),
            "corrige": _admin_url("revisionacteur", objects.revision and target),
            "parent": _admin_url("revisionacteur", objects.parent and target),
        },
    }


def _libelle(groupe: SuggestionGroupe) -> str:
    """Label of a groupe of several acteurs: its contexte (ex: suggested value)."""
    contexte = groupe.contexte if isinstance(groupe.contexte, dict) else {}
    return " · ".join(f"{key} : {value}" for key, value in contexte.items())


def _cluster_identity(context: _GroupeContext) -> dict:
    """Identity of a cluster: its parent (to create or kept)."""
    groupe = context.groupe
    parent_id = groupe.parent_revision_acteur_id or ""
    snapshot = context.snapshots.get(parent_id, {})
    instances = [context.parent]

    def value(champ: str) -> str:
        return target_value(instances, snapshot, champ) or (
            context.suggested(PARENT, [champ]) or ""
        )

    return {
        "identifiant_unique": parent_id,
        "identifiant_externe": value("identifiant_externe"),
        "nom": value("nom"),
        "ville": value("ville"),
        "admin_urls": {
            "importe": None,
            "affiche": _admin_url("displayedacteur", parent_id),
            "corrige": None,
            "parent": _admin_url("revisionacteur", context.parent and parent_id),
        },
    }


def _identity(context: _GroupeContext) -> dict:
    """Identity of the acteur: from the DB, or suggested by the source (AJOUT)."""
    groupe = context.groupe
    if context.policy.cluster:
        return _cluster_identity(context)
    values = {
        champ: (getattr(context.acteur, champ, None) if context.acteur else None)
        or context.suggested(ACTEUR, [champ])
        or ""
        for champ in IDENTITY_FIELDS
    }
    identifiant_unique = values["identifiant_unique"] or groupe.acteur_id or ""
    return {
        **values,
        "identifiant_unique": identifiant_unique,
        "admin_urls": {
            "importe": _admin_url("acteur", context.acteur and groupe.acteur_id),
            "affiche": _admin_url(
                "displayedacteur",
                groupe.parent_revision_acteur_id
                or groupe.revision_acteur_id
                or (context.acteur and groupe.acteur_id),
            ),
            "corrige": _admin_url(
                "revisionacteur", context.revision and groupe.revision_acteur_id
            ),
            "parent": _admin_url(
                "revisionacteur", context.parent and groupe.parent_revision_acteur_id
            ),
        },
    }


def serialize_groupe(
    groupe: SuggestionGroupe,
    policy: ReviewPolicy,
    nb_enfants: dict[str, int] | None = None,
    targets: Targets | None = None,
) -> dict:
    if nb_enfants is None:
        nb_enfants = count_enfants([groupe])
    context = _GroupeContext(groupe, nb_enfants, policy, targets)
    lignes = [
        _serialize_ligne(context, champs, policy, target)
        for target, champs in context.lignes()
    ]
    actionable = groupe.statut == SuggestionStatut.AVALIDER
    parent = None
    if context.parent and policy.shows_parent:
        parent = {
            "identifiant_unique": context.parent.identifiant_unique,
            "nom": context.parent.nom,
            "nb_enfants": nb_enfants.get(context.parent.identifiant_unique, 0),
        }
    return {
        "id": groupe.id,
        "statut": groupe.statut,
        "modifie_le": groupe.modifie_le,
        "decision_par": _user(groupe.decision_par),
        "decision_le": groupe.decision_le,
        "acteur": _identity(context),
        "libelle": (
            cluster_libelle(groupe)
            if policy.cluster
            else _libelle(groupe) if policy.lignes_by_acteur else None
        ),
        "cluster": cluster_resume(groupe) if policy.cluster else None,
        "is_new": policy.badge is not None and context.acteur is None,
        "has_correction": context.revision is not None,
        "parent": parent,
        "lignes": lignes,
        "lignes_validees": sum(
            ligne["statut"] == SuggestionStatut.ATRAITER for ligne in lignes
        ),
        "lignes_refusees": sum(
            ligne["statut"] == SuggestionStatut.REJETEE for ligne in lignes
        ),
        "lignes_total": len(lignes),
        "capacites": {
            "valider": actionable,
            "refuser": actionable and policy.can_reject_group,
            # A decided groupe, or a groupe to validate having decided lignes
            "remettre_a_valider": groupe.statut
            in (SuggestionStatut.ATRAITER, SuggestionStatut.REJETEE)
            or (
                actionable
                and any(
                    ligne["statut"]
                    in (SuggestionStatut.ATRAITER, SuggestionStatut.REJETEE)
                    for ligne in lignes
                )
            ),
            "reporter_correction": any(
                ligne["capacites"]["reporter_correction"] for ligne in lignes
            ),
            "reporter_parent": any(
                ligne["capacites"]["reporter_parent"] for ligne in lignes
            ),
        },
    }


def count_enfants(groupes: Iterable[SuggestionGroupe]) -> dict[str, int]:
    parent_ids = {g.parent_revision_acteur_id for g in groupes} - {None}
    if not parent_ids:
        return {}
    return dict(
        RevisionActeur.objects.filter(parent_id__in=parent_ids)
        .values("parent_id")
        .annotate(n=Count("pk"))
        .values_list("parent_id", "n")
    )


def serialize_groupes(groupes: list[SuggestionGroupe], policy: ReviewPolicy) -> list:
    """Groupes of a page: the counts of enfants and the acteurs of the lignes
    (lignes by acteur) are loaded once for the whole page."""
    nb_enfants = count_enfants(groupes)
    targets = load_targets(groupes) if policy.lignes_by_acteur else None
    return [serialize_groupe(groupe, policy, nb_enfants, targets) for groupe in groupes]


def lignes_of(groupe: SuggestionGroupe) -> dict[tuple[str, ...], list]:
    """SuggestionUnitaire of the groupe by ligne (tuple of champs)."""
    lignes = defaultdict(list)
    for su in groupe.suggestion_unitaires.all():
        lignes[tuple(su.champs)].append(su)
    return lignes


def sus_by_key(groupe: SuggestionGroupe, policy: ReviewPolicy) -> dict[str, list]:
    """SuggestionUnitaire of the groupe by ligne key."""
    lignes = defaultdict(list)
    for su in groupe.suggestion_unitaires.all():
        lignes[ligne_key(groupe.id, su.champs, ligne_target(su, policy))].append(su)
    return lignes
