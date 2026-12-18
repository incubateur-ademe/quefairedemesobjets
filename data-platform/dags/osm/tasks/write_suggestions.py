"""Tâche Airflow de création des acteurs OSM en suggestions.

Les candidats ``int_osm`` (dbt) sont transformés en acteurs candidats
(sans mapping gestes / sous-catégories, donc ``INACTIF``) puis écrits comme
suggestions SOURCE_AJOUT à valider dans le backoffice (Data Admin).

Les adresses ne sont volontairement pas complétées par le reverse-geocoding
BAN (``int_osm_ban``) : seules les adresses portées par les tags OSM sont
conservées.

On réutilise le pipeline métier des sources (``db_read_acteur``,
``keep_acteur_changed``, ``db_data_prepare``, ``db_write_type_action_suggestions``).
"""

import logging
import os

import numpy as np
import pandas as pd
from airflow.sdk import get_current_context, task
from airflow.sdk.exceptions import AirflowSkipException
from osm.config.models import OSMSourceConfig
from sources.tasks.business_logic.db_data_prepare import db_data_prepare
from sources.tasks.business_logic.db_read_acteur import db_read_acteur
from sources.tasks.business_logic.db_write_type_action_suggestions import (
    db_write_type_action_suggestions,
)
from sources.tasks.business_logic.keep_acteur_changed import keep_acteur_changed
from sources.tasks.transform.exceptions import OpeningHoursWarning
from sources.tasks.transform.transform_column import clean_horaires_osm
from sources.tasks.transform.transform_df import compute_identifiant_unique
from sqlalchemy import create_engine, make_url
from utils import logging_utils as log

logger = logging.getLogger(__name__)

# Colonnes "métier" requises par la data prep des sources. Toujours vides en
# v1 OSM (pas de gestes / sous-catégories ni de labels / services associés).
CANDIDATE_EXTRA_COLUMNS = {
    "proposition_service_codes": [],
    "label_codes": [],
    "acteur_service_codes": [],
    "perimetre_adomicile_codes": [],
}

# Colonnes texte du scope v1 : les valeurs OSM manquantes (None) sont ramenées
# à "" pour correspondre aux défauts Django (CharField default="") et éviter
# des différences MODIF/SUP fortuites lors de la comparaison avec les acteurs
# déjà en base (db_read_acteur).
CANDIDATE_TEXT_COLUMNS = [
    "nom",
    "adresse",
    "code_postal",
    "ville",
    "telephone",
    "email",
    "url",
    "horaires_osm",
    "siret",
]

# Ordre des colonnes du dataframe candidat (source + colonnes métier).
CANDIDATE_COLUMNS = [
    "identifiant_unique",
    "identifiant_externe",
    "source_code",
    "acteur_type_code",
    "nom",
    "statut",
    "adresse",
    "code_postal",
    "ville",
    "latitude",
    "longitude",
    "horaires_osm",
    "telephone",
    "email",
    "url",
    "siret",
] + list(CANDIDATE_EXTRA_COLUMNS)


def task_info_get() -> str:
    """Provide the markdown description of the suggestions task for the UI.

    Returns
    -------
    str
        Markdown text describing the acteurs suggestions creation task.
    """
    return """
    #### Création des candidats OSM (statut INACTIF) en suggestions
    à valider dans le backoffice (Data Admin).

    Les candidats n'ont pas encore de mapping gestes / sous-catégories :
    ils sont créés ``INACTIF`` pour être complétés puis activés via l'admin.
    """


def _read_int_osm() -> pd.DataFrame:
    """Read the ``int_osm`` candidates from the datawarehouse.

    Missing columns of ``CANDIDATE_COLUMNS`` are filled with ``None`` so the
    returned dataframe always exposes the expected candidate columns.

    Returns
    -------
    pd.DataFrame
        The ``int_osm`` table restricted to ``CANDIDATE_COLUMNS``.
    """
    warehouse_con_url = make_url(os.environ["DB_WAREHOUSE"]).set(
        drivername="postgresql+psycopg2"
    )
    engine = create_engine(warehouse_con_url)
    df = pd.read_sql_table(table_name="int_osm", con=engine).replace({np.nan: None})
    for col in CANDIDATE_COLUMNS:
        if col not in df.columns:
            df[col] = None

    log.preview("df_int_osm", df)
    return df[CANDIDATE_COLUMNS]


def _clean_osm_horaires(row: pd.Series) -> str:
    """Clean an OSM ``opening_hours`` value for the webapp validator.

    Reuses the sources ``clean_horaires_osm`` (HHhMM → HH:MM, whitespace
    before commas removed, final ``OpeningHours`` validation). Values that
    still cannot be interpreted are dropped (empty string) with a warning so a
    single bad tag cannot block the whole suggestion pipeline.
    """
    try:
        return clean_horaires_osm(row["horaires_osm"], None)
    except OpeningHoursWarning:
        logger.warning(
            "Horaires OSM non interprétables, valeur ignorée (osm %s): %r",
            row["identifiant_externe"],
            row["horaires_osm"],
        )
        return ""


def _build_candidate_df(df_int_osm: pd.DataFrame) -> pd.DataFrame:
    """Transform the ``int_osm`` rows into a candidate acteur dataframe.

    Computes the ``identifiant_unique``, sets the status to ``INACTIF`` and
    fills the empty business / text columns with their defaults.

    Parameters
    ----------
    df_int_osm : pd.DataFrame
        Candidates read by :func:`_read_int_osm`.

    Returns
    -------
    pd.DataFrame
        The candidate acteurs dataframe, restricted to ``CANDIDATE_COLUMNS``.
    """
    df = df_int_osm.copy()

    # L'identifiant externe est ``bigint`` dans l'entrepôt mais ``varchar``
    # dans la base webapp : normalisé en str pour que la comparaison
    # ``keep_acteur_changed`` avec les acteurs en base ne produise pas de
    # fausses différences MODIF (int != str) sur tous les candidats.
    df["identifiant_externe"] = df["identifiant_externe"].fillna("").astype(str)

    df["identifiant_unique"] = df.apply(
        lambda row: compute_identifiant_unique(
            row["identifiant_externe"], row["source_code"]
        ),
        axis=1,
    )
    df["statut"] = "INACTIF"
    for column, default in CANDIDATE_EXTRA_COLUMNS.items():
        df[column] = [list(default) for _ in range(len(df))]
    for column in CANDIDATE_TEXT_COLUMNS:
        df[column] = df[column].fillna("")

    # OSM tags are written by hand and often carry syntax the opening_hours
    # parser rejects (e.g. spaces before commas). Clean + validate now so the
    # written suggestions are guaranteed to pass the webapp validation.
    df["horaires_osm"] = df.apply(_clean_osm_horaires, axis=1)

    log.preview("df_acteur candidat", df)
    return df[CANDIDATE_COLUMNS]


@task(doc_md=task_info_get())
def osm_write_acteurs_task() -> None:
    """Create the OSM candidate acteurs as backoffice suggestions.

    Reads ``int_osm``, builds the candidate acteurs (``INACTIF``) and
    reuses the sources business pipeline (``db_read_acteur``,
    ``keep_acteur_changed``, ``db_data_prepare``,
    ``db_write_type_action_suggestions``) so that the OSM acteurs are created
    through SOURCE_AJOUT suggestions validated in Data Admin.

    The task is skipped when ``generate_acteurs`` is False, when ``dry_run``
    is active, when ``int_osm`` is empty, or when no suggestion has to be
    written.

    Returns
    -------
    None
        The suggestions are written to the webapp database.
    """
    ctx = get_current_context()

    params = ctx["params"]  # type: ignore

    if not params.get("generate_acteurs"):
        raise AirflowSkipException(
            "🚫 Création des acteurs OSM désactivée (generate_acteurs=False)"
        )
    if params.get("dry_run"):
        raise AirflowSkipException(
            "🚱 dry_run: écriture des suggestions OSM non effectuée"
        )

    config = OSMSourceConfig()

    df_int_osm = _read_int_osm()
    if df_int_osm.empty:
        raise AirflowSkipException("🚫 Aucun candidat OSM (int_osm vide)")

    df_acteur = _build_candidate_df(df_int_osm)

    df_acteur_from_db = db_read_acteur(df_acteur, config)
    df_acteur, df_acteur_from_db, metadata = keep_acteur_changed(
        df_acteur, df_acteur_from_db, config
    )
    prepared = db_data_prepare(df_acteur, df_acteur_from_db)

    df_to_create = prepared["df_acteur_to_create"]
    df_to_update = prepared["df_acteur_to_update"]
    df_to_delete = prepared["df_acteur_to_delete"]

    if df_to_create.empty and df_to_update.empty and df_to_delete.empty:
        raise AirflowSkipException("🚫 Aucune suggestion OSM à écrire")

    dag_name = ctx["dag"].dag_display_name or ctx["dag"].dag_id  # type: ignore
    run_id = ctx["ti"].run_id  # type: ignore

    # Aucune erreur / valeur ignorée en v1 : dataframes vides mais avec la
    # colonne exigée par _build_suggestion_logs.
    df_log_error = pd.DataFrame(columns=["identifiant_unique"])
    df_log_warning = pd.DataFrame(columns=["identifiant_unique"])

    logger.info("💾 Écriture des suggestions OSM (%s, %s)", dag_name, run_id)
    db_write_type_action_suggestions(
        dag_name=dag_name,
        run_id=run_id,
        df_acteur_to_create=df_to_create,
        df_acteur_to_delete=df_to_delete,
        df_acteur_to_update=df_to_update,
        metadata_to_create=prepared["metadata_to_create"],
        metadata_to_update=prepared["metadata_to_update"],
        metadata_to_delete=prepared["metadata_to_delete"],
        df_log_error=df_log_error,
        df_log_warning=df_log_warning,
        use_legacy_suggestions=config.use_legacy_suggestions,
    )
