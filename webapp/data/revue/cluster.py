"""CLUSTERING cohortes in the review screen: 1 groupe per cluster, the chosen
parent being its `parent_revision_acteur`, 1 ligne per acteur and champs (see the
DAG `cluster_acteurs_suggestions` and `SuggestionGroupeTypeCluster`):
- parent to create or keep: its fields (ParentRevisionActeur);
- acteur to attach, or already child: its `parent_id` (RevisionActeur), emptied to
  take the acteur out of the cluster (« détacher »);
- parent to delete: no champ (ParentRevisionActeur).

The rules of the admin are reused, not copied: edits and map points come from
`SuggestionGroupeTypeCluster`."""

from collections.abc import Iterable
from typing import Any

from data.models.suggestion import SuggestionGroupe, SuggestionUnitaire
from data.models.suggestions.cluster import (
    DELETE_AS_PARENT,
    MAP_COLORS,
    PARENT_CHANGES,
    ROLES,
    UPDATE_PARENT_ID,
    VERIFY_REVISION,
    SuggestionGroupeTypeCluster,
)
from data.revue.errors import RevueApiError
from django.core.exceptions import FieldDoesNotExist
from django.db import models
from qfdmo.models.acteur import RevisionActeur
from qfdmo.models.utils import django_model_to_wire

PARENT_ID = "parent_id"

# Sections of the lignes of a cluster, in their order: the fields of the parent,
# the acteurs of the cluster (their parent_id), the parents to delete
SECTIONS = ["parent", "enfants", "suppression"]
# Tags of the acteurs, in their order within their section
TAGS = ["kept", "changing", "added", "removed"]


def contexte_of(groupe: SuggestionGroupe) -> dict:
    return groupe.contexte if isinstance(groupe.contexte, dict) else {}


def snapshots(groupe: SuggestionGroupe) -> dict[str, dict]:
    """Acteurs of the cluster as read by the DAG, by identifiant_unique."""
    return {
        acteur["identifiant_unique"]: acteur
        for acteur in contexte_of(groupe).get("acteurs") or []
        if isinstance(acteur, dict) and acteur.get("identifiant_unique")
    }


def cluster_libelle(groupe: SuggestionGroupe) -> str:
    contexte = contexte_of(groupe)
    title = contexte.get("title") or "Cluster"
    cluster_id = contexte.get("cluster_id")
    return f"{title} · {cluster_id}" if cluster_id else title


def cluster_resume(groupe: SuggestionGroupe) -> dict:
    """Context of the cluster, shown in the header of the groupe."""
    contexte = contexte_of(groupe)
    exact_match = contexte.get("exact_match")
    return {
        "title": contexte.get("title"),
        "cluster_id": _str_or_none(contexte.get("cluster_id")),
        "parent_id": groupe.parent_revision_acteur_id,
        "exact_match": exact_match if isinstance(exact_match, dict) else {},
        "champs_exact": list(contexte.get("cluster_fields_exact") or []),
        "champs_fuzzy": list(contexte.get("cluster_fields_fuzzy") or []),
        "metadata": _sorted(groupe.metadata) or None,
        "fuzzy_details": contexte.get("fuzzy_details"),
        # Distance (in meters) used by the DAG to group the acteurs, None when
        # not used (0) or written before it was stored
        "distance": contexte.get("distance_in_cluster") or None,
    }


def _sorted(metadata):
    """Stats by key: jsonb does not keep the order of the keys, numbered by the
    DAG ("1) …", "2) …")."""
    if isinstance(metadata, dict):
        return dict(sorted(metadata.items()))
    return metadata


def _str_or_none(value) -> str | None:
    return None if value is None else str(value)


def section_of(code: str) -> str:
    if code in PARENT_CHANGES:
        return "parent"
    if code == DELETE_AS_PARENT:
        return "suppression"
    return "enfants"


def tag_of(code: str, current_parent: str, cluster_parent: str) -> str | None:
    """Tag of an acteur: kept in the cluster (already child of its parent),
    changing cluster (child of another parent), added in the cluster (no parent
    yet), removed parent."""
    if code == DELETE_AS_PARENT:
        return "removed"
    if code == VERIFY_REVISION or (
        code == UPDATE_PARENT_ID and current_parent == cluster_parent
    ):
        return "kept"
    if code == UPDATE_PARENT_ID:
        return "changing" if current_parent else "added"
    return None


def role(
    sus: Iterable[SuggestionUnitaire],
    current_parent: str = "",
    cluster_parent: str = "",
) -> dict | None:
    """Role of an acteur in the cluster: the change applied to it, its section
    and its tag."""
    for su in sus:
        name = (su.parametres or {}).get("change_model_name")
        if name in ROLES:
            return {
                "code": name,
                "label": ROLES[name],
                "ordre": su.ordre,
                "raison": su.raison or "",
                "section": section_of(name),
                "tag": tag_of(name, current_parent, cluster_parent),
            }
    return None


def role_rank(role_: dict | None) -> tuple[int, int, int]:
    """Order of the lignes of an acteur: section, tag, order of the change."""
    if role_ is None:
        return (len(SECTIONS), len(TAGS), 0)
    tag = role_["tag"]
    return (
        SECTIONS.index(role_["section"]),
        TAGS.index(tag) if tag else -1,
        role_["ordre"],
    )


def as_str(value) -> str:
    """Value of a field as written in SuggestionUnitaire.valeurs: code (or pk) for
    a foreign key, like the DAG (django_model_to_wire)."""
    if value is None:
        return ""
    if isinstance(value, models.Model):
        return str(django_model_to_wire(value))
    return str(value)


def current_value(instance, champ: str) -> str:
    if instance is None:
        return ""
    try:
        field = RevisionActeur._meta.get_field(champ)
    except FieldDoesNotExist:
        return as_str(getattr(instance, champ, None))
    if field.many_to_many or field.one_to_many:
        return ""
    if champ == PARENT_ID:
        return as_str(getattr(instance, "parent_id", None))
    return as_str(getattr(instance, champ, None))


def current_values(instance, champs: Iterable[str]) -> dict[str, str] | None:
    """Current values of an acteur for the champs of a ligne, None when it does not
    exist (parent to create)."""
    if instance is None:
        return None
    return {champ: current_value(instance, champ) for champ in champs}


def target_value(instances: list, snapshot: dict, champ: str) -> str:
    """Current value of an acteur of the cluster: its correction, else the acteur,
    else as read by the DAG (same order as SuggestionGroupeTypeCluster._value)."""
    for instance in instances:
        value = current_value(instance, champ)
        if value:
            return value
    value = snapshot.get(champ)
    return "" if value is None else as_str(value)


# --- Map ---

KIND_OF_COLOR = {
    MAP_COLORS[UPDATE_PARENT_ID]: "rattache",
    MAP_COLORS[VERIFY_REVISION]: "enfant",
    MAP_COLORS[DELETE_AS_PARENT]: "supprime",
}


def cluster_points(groupe: SuggestionGroupe) -> list[dict]:
    """Points of the map of the cluster (same as the admin): the parent after the
    cluster (draggable to edit its suggested localisation), its current
    localisation when it moves, and the acteurs by role."""
    cluster = SuggestionGroupeTypeCluster.from_suggestion_groupe(groupe)
    parent_id = groupe.parent_revision_acteur_id or ""
    points = []
    for point in cluster.map_points():
        key = point["key"]
        if key == "ParentRevisionActeur":
            identifiant, kind = parent_id, "parent"
        elif key == "cluster-parent-current":
            identifiant, kind = parent_id, "parent_actuel"
        else:
            identifiant = key.removeprefix("cluster-")
            kind = KIND_OF_COLOR.get(point["color"], "enfant")
        points.append(
            {
                "identifiant_unique": identifiant,
                "nom": as_str(cluster._value(identifiant, "nom")),
                "kind": kind,
                "latitude": float(point["latitude"]),
                "longitude": float(point["longitude"]),
                "draggable": bool(point["draggable"]),
            }
        )
    return points


# --- Writes ---


def update_cluster_proposition(
    groupe: SuggestionGroupe, modele: str, target: str, valeurs: dict[str, Any]
) -> None:
    """Edits the SuggestionUnitaire of an acteur like the admin does (existing
    parent, valid codes and values), or raises a 422 with the error."""
    errors = SuggestionGroupeTypeCluster.from_suggestion_groupe(
        groupe
    ).update_suggestion_unitaire(modele, target, valeurs)
    if errors:
        raise RevueApiError(
            422,
            "validation",
            "Valeur refusée",
            errors={champ: [str(message)] for champ, message in errors.items()},
        )
