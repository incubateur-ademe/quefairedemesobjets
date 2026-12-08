"""Tâche Airflow de création des suggestions d'appairage SINOE × OSM.

Les paires ``int_osm_sinoe`` (dbt) relient chaque déchèterie OSM déjà
présente en base à la déchèterie SINOE correspondante (tag ref:FR:SINOE).
Chaque paire est écrite comme 1 SuggestionGroupe de type action
CLUSTERING, avec 2 SuggestionUnitaires :

- parent conservé : ``ParentRevisionActeur`` sans champ ni valeur, pour que
  le changement existe (change ``ChangeActeurKeepAsParent``) ;
- enfant rattaché : ``RevisionActeur`` avec ``parent_id`` = identifiant
  unique de la déchèterie SINOE (change ``ChangeActeurUpdateParentId``).

Les paires déjà liées (``is_already_linked``) sont ignorées : le DAG reste
idempotent d'une exécution à l'autre.
"""

import logging
import os

import numpy as np
import pandas as pd
from airflow.sdk import get_current_context, task
from airflow.sdk.exceptions import AirflowSkipException
from sqlalchemy import create_engine, make_url
from utils import logging_utils as log

logger = logging.getLogger(__name__)

MODELE_REVISION_ACTEUR = "RevisionActeur"
MODELE_PARENT_REVISION_ACTEUR = "ParentRevisionActeur"

CHANGE_KEEP_AS_PARENT = "acteur_keep_as_parent"
CHANGE_UPDATE_PARENT_ID = "acteur_update_parent_id"

SOURCE_CODE_OSM = "osm"
SOURCE_CODE_SINOE = "ademesinoedecheteries"

# Ordre des SuggestionUnitaires au sein du groupe (celui de l'application :
# le parent est traité avant les enfants).
ORDRE_PARENT = 1
ORDRE_ENFANT = 2

RAISON_PARENT = "Déchèterie SINOE conservée comme parent de la déchèterie OSM"
RAISON_ENFANT = "Déchèterie OSM à rattacher à la déchèterie SINOE (même ref:FR:SINOE)"

# Colonnes du dataframe de paires utilisées par la préparation des groupes.
READ_COLUMNS = [
    "cluster_id",
    "osm_identifiant_externe",
    "osm_identifiant_unique",
    "osm_nom",
    "osm_nom_commercial",
    "osm_adresse",
    "osm_code_postal",
    "osm_ville",
    "osm_latitude",
    "osm_longitude",
    "sinoe_identifiant_unique",
    "sinoe_identifiant_externe",
    "sinoe_nom",
    "sinoe_adresse",
    "sinoe_code_postal",
    "sinoe_ville",
    "sinoe_siret",
    "osm_parent_id",
    "is_already_linked",
]


def task_info_get() -> str:
    """Provide the markdown description of the suggestions task for the UI.

    Returns
    -------
    str
        Markdown text describing the SINOE × OSM suggestions creation task.
    """
    return """
    #### Création des suggestions d'appairage SINOE × OSM
    à valider dans le backoffice (Data Admin).

    Chaque déchèterie OSM déjà présente en base (tag `ref:FR:SINOE`) est
    proposée comme enfant de la déchèterie SINOE correspondante, via un
    regroupement (CLUSTERING) : parent conservé + rattachement de l'enfant.
    Les paires déjà liées sont ignorées (idempotence).
    """


def _json_ready(value):
    """Make a dataframe value storable in a JSONField.

    Parameters
    ----------
    value : Any
        Value extracted from a dataframe row.

    Returns
    -------
    Any
        A JSON-serializable value (none / scalar / list / dict).
    """
    if isinstance(value, (list, tuple)):
        return [_json_ready(v) for v in value]
    if isinstance(value, dict):
        return {k: _json_ready(v) for k, v in value.items()}
    # numpy scalars
    if hasattr(value, "item"):
        value = value.item()
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _read_int_osm_sinoe() -> pd.DataFrame:
    """Read the ``int_osm_sinoe`` pairs from the datawarehouse.

    Missing columns of ``READ_COLUMNS`` are filled with ``None`` so the
    returned dataframe always exposes the expected pair columns.

    Returns
    -------
    pd.DataFrame
        The ``int_osm_sinoe`` table restricted to ``READ_COLUMNS``.
    """
    warehouse_con_url = make_url(os.environ["DB_WAREHOUSE"]).set(
        drivername="postgresql+psycopg2"
    )
    engine = create_engine(warehouse_con_url)
    df = pd.read_sql_table(table_name="int_osm_sinoe", con=engine).replace(
        {np.nan: None}
    )
    for col in READ_COLUMNS:
        if col not in df.columns:
            df[col] = None

    log.preview("df_int_osm_sinoe", df)
    return df[READ_COLUMNS]


def _metadata_get(df: pd.DataFrame) -> dict:
    """Compute lightweight statistics on the pairs dataframe.

    Parameters
    ----------
    df : pd.DataFrame
        Pairs read by :func:`_read_int_osm_sinoe`.

    Returns
    -------
    dict
        The metadata generated (counts of proposed / already linked / new
        pairs).
    """
    total = len(df)
    already_linked = bool(total) and df["is_already_linked"].sum()
    return {
        "1) 🏷 Nombre de paires SINOE × OSM": total,
        "2) 🔗 Nombre de paires déjà liées (ignorées)": int(already_linked or 0),
        "3) 🎯 Nombre de nouvelles paires (suggestions)": max(
            total - int(already_linked or 0), 0
        ),
    }


def _prepare_groupe(row: pd.Series) -> dict | None:
    """Prepare 1 groupe (without writing it) for 1 pair SINOE × OSM.

    Skips the pairs whose OSM acteur is already a child of the SINOE parent
    (``is_already_linked``).

    Parameters
    ----------
    row : pd.Series
        One row of the pairs dataframe.

    Returns
    -------
    dict | None
        The prepared groupe (``contexte``, ``metadata``, ``fks``,
        ``unitaires``) or ``None`` when the pair is skipped.
    """
    if row["is_already_linked"]:
        logger.info(
            f"🟰 {row['cluster_id']}: déjà lié "
            f"({row['osm_identifiant_unique']} → {row['sinoe_identifiant_unique']})"
        )
        return None

    cluster_id = str(row["cluster_id"])
    sinoe_iu = str(row["sinoe_identifiant_unique"])
    osm_iu = str(row["osm_identifiant_unique"])

    unitaires = [
        {
            "modele": MODELE_PARENT_REVISION_ACTEUR,
            "identifiant_unique": sinoe_iu,
            "champs": [],
            "valeurs": [],
            "ordre": ORDRE_PARENT,
            "raison": RAISON_PARENT,
            "parametres": {"change_model_name": CHANGE_KEEP_AS_PARENT},
        },
        {
            "modele": MODELE_REVISION_ACTEUR,
            "identifiant_unique": osm_iu,
            "champs": ["parent_id"],
            "valeurs": [sinoe_iu],
            "ordre": ORDRE_ENFANT,
            "raison": RAISON_ENFANT,
            "parametres": {"change_model_name": CHANGE_UPDATE_PARENT_ID},
        },
    ]

    contexte = _json_ready(
        {
            "cluster_id": cluster_id,
            "title": f"SINOE × OSM : {row['sinoe_nom']} / {row['osm_nom']}",
            "parent_id": sinoe_iu,
            "cluster_fields_exact": [],
            "cluster_fields_fuzzy": [],
            "acteurs": [
                {
                    "identifiant_unique": sinoe_iu,
                    "source_code": SOURCE_CODE_SINOE,
                    "nom": row["sinoe_nom"],
                    "adresse": row["sinoe_adresse"],
                    "code_postal": row["sinoe_code_postal"],
                    "ville": row["sinoe_ville"],
                    "siret": row["sinoe_siret"],
                    "change_model_name": CHANGE_KEEP_AS_PARENT,
                    "change_reason": RAISON_PARENT,
                    "change_order": ORDRE_PARENT,
                },
                {
                    "identifiant_unique": osm_iu,
                    "source_code": SOURCE_CODE_OSM,
                    "nom": row["osm_nom"],
                    "nom_commercial": row["osm_nom_commercial"],
                    "adresse": row["osm_adresse"],
                    "code_postal": row["osm_code_postal"],
                    "ville": row["osm_ville"],
                    "latitude": row["osm_latitude"],
                    "longitude": row["osm_longitude"],
                    "change_model_name": CHANGE_UPDATE_PARENT_ID,
                    "change_reason": RAISON_ENFANT,
                    "change_order": ORDRE_ENFANT,
                },
            ],
        }
    )

    return {
        "cluster_id": cluster_id,
        "contexte": contexte,
        "metadata": _json_ready(
            {
                "nombre_acteurs": 2,
                "nombre_parents_conserves": 1,
                "nombre_enfants_a_rattacher": 1,
            }
        ),
        "fks": {"parent_revision_acteur_id": sinoe_iu},
        "unitaires": unitaires,
    }


def _prepare_groupes(df: pd.DataFrame) -> tuple[list[dict], dict]:
    """Prepare the groups for all the pairs (without writing them).

    Parameters
    ----------
    df : pd.DataFrame
        Pairs read by :func:`_read_int_osm_sinoe`.

    Returns
    -------
    tuple[list[dict], dict]
        The prepared groups (one per new pair, in dataframe order) and the
        cohorte metadata.
    """
    groupes = []
    for _, row in df.iterrows():
        groupe = _prepare_groupe(row)
        if groupe is not None:
            groupes.append(groupe)
    return groupes, _metadata_get(df)


def _write_groupes(
    groupes: list[dict],
    identifiant_action: str,
    identifiant_execution: str,
    metadata: dict,
) -> None:
    """Write the groups to the webapp database (cohorte + groupes + unitaires).

    Parameters
    ----------
    groupes : list[dict]
        Groups prepared by :func:`_prepare_groupes`.
    identifiant_action : str
        Identifier of the action (e.g. the DAG name), stored on the cohorte.
    identifiant_execution : str
        Identifier of the execution (e.g. the DAG run id), stored on the
        cohorte.
    metadata : dict
        Cohort-level metadata (counts of proposed / new pairs).

    Returns
    -------
    None
        The suggestions are written to the webapp database.
    """
    from data.models.suggestion import (
        SuggestionAction,
        SuggestionCohorte,
        SuggestionGroupe,
        SuggestionStatut,
        SuggestionUnitaire,
    )
    from django.db import transaction
    from utils.django import django_setup_full

    django_setup_full()

    logger.info(f"{identifiant_action=}")
    logger.info(f"{identifiant_execution=}")

    cohorte = SuggestionCohorte(
        identifiant_action=identifiant_action,
        identifiant_execution=identifiant_execution,
        type_action=SuggestionAction.CLUSTERING,
        statut=SuggestionStatut.AVALIDER,
        metadata=_json_ready(metadata),
    )
    cohorte.save()

    for groupe in groupes:
        cluster_id = groupe["cluster_id"]
        log.preview(f"{cluster_id=} unitaires", groupe["unitaires"])
        with transaction.atomic():
            suggestion_groupe = SuggestionGroupe.objects.create(
                suggestion_cohorte=cohorte,
                statut=SuggestionStatut.AVALIDER,
                contexte=groupe["contexte"],
                metadata=groupe["metadata"],
                **groupe["fks"],
            )
            for unitaire in groupe["unitaires"]:
                modele = unitaire["modele"]
                identifiant_unique = unitaire["identifiant_unique"]
                is_revision = modele == MODELE_REVISION_ACTEUR
                SuggestionUnitaire.objects.create(
                    suggestion_groupe=suggestion_groupe,
                    statut=SuggestionStatut.AVALIDER,
                    acteur_id=identifiant_unique if is_revision else None,
                    revision_acteur_id=identifiant_unique if is_revision else None,
                    parent_revision_acteur_id=(
                        None if is_revision else identifiant_unique
                    ),
                    suggestion_modele=modele,
                    ordre=unitaire["ordre"],
                    raison=unitaire["raison"],
                    parametres=unitaire["parametres"],
                    champs=unitaire["champs"],
                    valeurs=unitaire["valeurs"],
                )

    logger.info(
        "💾 Écriture de %d groupe(s) CLUSTERING (cohorte %s)",
        len(groupes),
        cohorte.id,
    )


@task(doc_md=task_info_get())
def osm_sinoe_write_suggestions_task() -> None:
    """Create the SINOE × OSM pairing suggestions as SuggestionGroupe.

    Reads ``int_osm_sinoe``, prepares one CLUSTERING groupe per new pair
    (parent SINOE conservé, enfant OSM rattaché) and writes them as
    ``SuggestionGroupe`` / ``SuggestionUnitaire`` to be validated in Data
    Admin.

    The task is skipped when ``generate_suggestions`` is False, when
    ``dry_run`` is active, when ``int_osm_sinoe`` is empty, or when no new
    pair has to be written.

    Returns
    -------
    None
        The suggestions are written to the webapp database.
    """
    ctx = get_current_context()

    params = ctx["params"]  # type: ignore

    if not params.get("generate_suggestions"):
        raise AirflowSkipException(
            "🚫 Génération des suggestions désactivée (generate_suggestions=False)"
        )
    if params.get("dry_run"):
        raise AirflowSkipException(
            "🚱 dry_run: écriture des suggestions SINOE × OSM non effectuée"
        )

    df = _read_int_osm_sinoe()
    if df.empty:
        raise AirflowSkipException("🚫 Aucune paire SINOE × OSM (int_osm_sinoe vide)")

    groupes, metadata = _prepare_groupes(df)
    if not groupes:
        raise AirflowSkipException("🚫 Aucune nouvelle paire SINOE × OSM à écrire")

    dag_name = ctx["dag"].dag_display_name or ctx["dag"].dag_id  # type: ignore
    run_id = ctx["ti"].run_id  # type: ignore

    _write_groupes(
        groupes=groupes,
        identifiant_action=dag_name,
        identifiant_execution=run_id,
        metadata=metadata,
    )
