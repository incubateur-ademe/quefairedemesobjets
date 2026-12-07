import json
import logging
from datetime import datetime

import pandas as pd
from shared.tasks.database_logic.db_manager import PostgresConnectionManager
from sources.tasks.transform.sequence_utils import df_convert_numpy_to_jsonify
from sqlalchemy import TEXT, VARCHAR, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

logger = logging.getLogger(__name__)


def _build_suggestion_logs(
    *,
    df_log_error: pd.DataFrame,
    df_log_warning: pd.DataFrame,
    df_acteur_to_create: pd.DataFrame,
    df_acteur_to_update: pd.DataFrame,
    df_acteur_to_delete: pd.DataFrame,
    metadata_to_create: dict,
    metadata_to_update: dict,
    metadata_to_delete: dict,
):
    # get df_log_error and df_log_warning intersection with df_acteur_to_create
    df_log_error_to_create = df_log_error[
        df_log_error["identifiant_unique"].isin(
            df_acteur_to_create["identifiant_unique"]
        )
    ]
    df_log_warning_to_create = df_log_warning[
        df_log_warning["identifiant_unique"].isin(
            df_acteur_to_create["identifiant_unique"]
        )
    ]

    # get df_log_error and df_log_warning intersection with df_acteur_to_update
    df_log_error_to_update = df_log_error[
        df_log_error["identifiant_unique"].isin(
            df_acteur_to_update["identifiant_unique"]
        )
    ]
    df_log_warning_to_update = df_log_warning[
        df_log_warning["identifiant_unique"].isin(
            df_acteur_to_update["identifiant_unique"]
        )
    ]

    # get df_log_error and df_log_warning without intersection with df_acteur_to_create
    # and df_acteur_to_update
    df_log_error_left_over = df_log_error[
        ~df_log_error["identifiant_unique"].isin(
            df_acteur_to_create["identifiant_unique"]
        )
        & ~df_log_error["identifiant_unique"].isin(
            df_acteur_to_update["identifiant_unique"]
        )
        & ~df_log_error["identifiant_unique"].isin(
            df_acteur_to_delete["identifiant_unique"]
        )
    ]
    df_log_warning_left_over = df_log_warning[
        ~df_log_warning["identifiant_unique"].isin(
            df_acteur_to_create["identifiant_unique"]
        )
        & ~df_log_warning["identifiant_unique"].isin(
            df_acteur_to_update["identifiant_unique"]
        )
        & ~df_log_warning["identifiant_unique"].isin(
            df_acteur_to_delete["identifiant_unique"]
        )
    ]

    if nb_lines_ignorees := len(df_log_error_left_over):
        metadata_to_create["nombre de lignes non-traitees à cause d'erreurs"] = (
            nb_lines_ignorees
        )
        df_log_error_to_create = pd.concat(
            [df_log_error_to_create, df_log_error_left_over]
        )
    if not df_log_error_to_create.empty:
        metadata_to_create["nombre de lignes non-traitees à cause d'erreurs"] = len(
            df_log_error_to_create
        )
    if not df_log_warning_to_create.empty:
        metadata_to_create["nombre de valeurs de champs ignorées"] = len(
            df_log_warning_to_create
        )

    if nb_lines_data_ignorees := len(df_log_warning_to_update):
        metadata_to_update[
            "nombre de modifications de champs ignorées parmis les acteurs à mettre à"
            " jour"
        ] = nb_lines_data_ignorees
    if nb_lines_log_warning_left_over := len(df_log_warning_left_over):
        metadata_to_update[
            "nombre de modifications de champs ignorées parmis les acteurs non modifiés"
        ] = nb_lines_log_warning_left_over
    df_log_warning_to_update = pd.concat(
        [df_log_warning_to_update, df_log_warning_left_over]
    )

    return (
        df_log_error_to_create,
        df_log_warning_to_create,
        df_log_error_to_update,
        df_log_warning_to_update,
        metadata_to_create,
        metadata_to_update,
        metadata_to_delete,
    )


def db_write_type_action_suggestions(
    dag_name: str,
    run_id: str,
    df_acteur_to_create: pd.DataFrame,
    df_acteur_to_delete: pd.DataFrame,
    df_acteur_to_update: pd.DataFrame,
    metadata_to_create: dict,
    metadata_to_update: dict,
    metadata_to_delete: dict,
    df_log_error: pd.DataFrame,
    df_log_warning: pd.DataFrame,
    use_legacy_suggestions: bool,
) -> None:
    """Write the acteur changes as backoffice suggestions in the webapp database.

    Create, delete and update changes between the source data and the current
    webapp acteurs are persisted as "to validate" suggestions (SuggestionCohorte
    \\+ SuggestionUnitaire rows). One cohorte is written per action type, named
    ``{dag_name} - AJOUT`` / ``{dag_name} - SUP`` / ``{dag_name} - MODIF``.

    Error and warning logs are split by the action each affected
    ``identifiant_unique`` belongs to. The ``metadata_*`` dicts are updated in
    place with the counts of ignored lines and fields.

    Requires a Django setup: app-level models (``data.models.suggestion``,
    ``qfdmo.models.acteur``) are used when ``use_legacy_suggestions`` is False.

    Parameters
    ----------
    dag_name : str
        Name of the DAG that produced the changes. Used as the cohorte
        ``identifiant_action``, suffixed with the action type.
    run_id : str
        Airflow run_id of the DAG run. ``__`` is replaced by `` - `` and used as
        the cohorte ``identifiant_execution``.
    df_acteur_to_create : pd.DataFrame
        Rows representing acteurs to create, enriched with a ``suggestion`` and
        a ``contexte`` column holding the suggested field values.
    df_acteur_to_delete : pd.DataFrame
        Rows representing acteurs to delete (source no longer provides them).
    df_acteur_to_update : pd.DataFrame
        Rows representing existing acteurs whose fields changed.
    metadata_to_create : dict
        Metadata for the creation cohorte. Updated in place with the numbers of
        ignored rows/fields.
    metadata_to_update : dict
        Metadata for the update cohorte. Updated in place with the numbers of
        ignored field modifications.
    metadata_to_delete : dict
        Metadata for the deletion cohorte.
    df_log_error : pd.DataFrame
        Transformation error log, at least with an ``identifiant_unique``
        column. Rows are routed to the cohorte of the acteur they concern.
    df_log_warning : pd.DataFrame
        Transformation warning log, at least with an ``identifiant_unique``
        column. Rows are routed to the cohorte of the acteur they concern.
    use_legacy_suggestions : bool
        If True, use the legacy raw-SQL insertion (``insert_suggestion_legacy``)
        writing directly into ``data_suggestioncohorte`` / ``data_suggestion``;
        if False, use the ORM-based insertion (``insert_suggestion``).

    Returns
    -------
    None
        Suggestions are persisted to the database; nothing is returned. Empty
        DataFrames for an action type simply result in no cohorte being written.
    """
    from utils.django import django_setup_full

    django_setup_full()

    from data.models.suggestion import SuggestionAction

    (
        df_log_error_to_create,
        df_log_warning_to_create,
        df_log_error_to_update,
        df_log_warning_to_update,
        metadata_to_create,
        metadata_to_update,
        metadata_to_delete,
    ) = _build_suggestion_logs(
        df_log_error=df_log_error,
        df_log_warning=df_log_warning,
        df_acteur_to_create=df_acteur_to_create,
        df_acteur_to_update=df_acteur_to_update,
        df_acteur_to_delete=df_acteur_to_delete,
        metadata_to_create=metadata_to_create,
        metadata_to_update=metadata_to_update,
        metadata_to_delete=metadata_to_delete,
    )

    run_name = run_id.replace("__", " - ")

    if use_legacy_suggestions:
        function_to_use = insert_suggestion_legacy
    else:
        function_to_use = insert_suggestion

    function_to_use(
        df=df_acteur_to_create,
        metadata=metadata_to_create,
        dag_name=f"{dag_name} - AJOUT",
        run_name=run_name,
        type_action=SuggestionAction.SOURCE_AJOUT,
        df_log_error=df_log_error_to_create,
        df_log_warning=df_log_warning_to_create,
    )
    function_to_use(
        df=df_acteur_to_delete,
        metadata=metadata_to_delete,
        dag_name=f"{dag_name} - SUP",
        run_name=run_name,
        type_action=SuggestionAction.SOURCE_SUPPRESSION,
    )
    function_to_use(
        df=df_acteur_to_update,
        metadata=metadata_to_update,
        dag_name=f"{dag_name} - MODIF",
        run_name=run_name,
        type_action=SuggestionAction.SOURCE_MODIFICATION,
        df_log_error=df_log_error_to_update,
        df_log_warning=df_log_warning_to_update,
    )


def insert_suggestion(
    df: pd.DataFrame,
    metadata: dict,
    dag_name: str,
    run_name: str,
    type_action: str,
    df_log_error: pd.DataFrame = pd.DataFrame(),
    df_log_warning: pd.DataFrame = pd.DataFrame(),
):
    from utils.django import django_setup_full

    django_setup_full()
    from data.models.suggestion import (
        SuggestionAction,
        SuggestionCohorte,
        SuggestionCohorteStatut,
        SuggestionGroupe,
        SuggestionLog,
        SuggestionStatut,
        SuggestionUnitaire,
    )
    from data.models.suggestions.source import SuggestionSourceModel
    from qfdmo.models.acteur import Acteur, RevisionActeur

    if df.empty:
        return

    # Create a new cohorte
    suggestion_cohorte = SuggestionCohorte(
        identifiant_action=dag_name,
        identifiant_execution=run_name,
        type_action=type_action,
        statut=SuggestionCohorteStatut.AVALIDER,
        metadata=metadata,
    )
    suggestion_cohorte.save()

    if not df_log_error.empty:
        df_log_error = df_convert_numpy_to_jsonify(df_log_error)
        for index, row in df_log_error.iterrows():
            SuggestionLog(
                suggestion_cohorte=suggestion_cohorte,
                niveau_de_log=SuggestionLog.SuggestionLogLevel.ERROR,
                fonction_de_transformation=row["fonction_de_transformation"],
                origine_colonnes=row["origine_colonnes"],
                origine_valeurs=row["origine_valeurs"],
                destination_colonnes=row["destination_colonnes"],
                message=row["message"],
            ).save()
    if not df_log_warning.empty:
        df_log_warning = df_convert_numpy_to_jsonify(df_log_warning)
        for index, row in df_log_warning.iterrows():
            SuggestionLog(
                suggestion_cohorte=suggestion_cohorte,
                niveau_de_log=SuggestionLog.SuggestionLogLevel.WARNING,
                fonction_de_transformation=row["fonction_de_transformation"],
                origine_colonnes=row["origine_colonnes"],
                origine_valeurs=row["origine_valeurs"],
                destination_colonnes=row["destination_colonnes"],
                message=row["message"],
            ).save()

    for _, row in df.iterrows():
        acteur = None
        revision_acteur = None
        if identifiant_unique := row.get("identifiant_unique"):
            acteur = Acteur.objects.filter(
                identifiant_unique=identifiant_unique
            ).first()
            revision_acteur = RevisionActeur.objects.filter(
                identifiant_unique=identifiant_unique
            ).first()
        parent = (
            revision_acteur.parent
            if revision_acteur and revision_acteur.parent
            else None
        )
        suggestion_groupe = SuggestionGroupe(
            suggestion_cohorte=suggestion_cohorte,
            statut=SuggestionStatut.AVALIDER,
            acteur=acteur,
            revision_acteur=revision_acteur,
            parent_revision_acteur=parent,
            contexte=row["contexte"],
        )
        suggestion_groupe.save()
        suggestion: SuggestionSourceModel = SuggestionSourceModel.from_json(
            row["suggestion"]
        )
        if row.get("contexte") is not None:
            contexte: SuggestionSourceModel = SuggestionSourceModel.from_json(
                row["contexte"]
            )
        else:
            contexte: SuggestionSourceModel = SuggestionSourceModel()

        for keys in SuggestionSourceModel.get_ordered_fields():
            should_add_suggestion_unitaire = False
            for key in keys:
                if (
                    # The context value isn't defined and the suggestion is not empty
                    (getattr(contexte, key) is None and getattr(suggestion, key))
                    # The context value is defined and the suggestion value is different
                    or (
                        getattr(contexte, key) is not None
                        and getattr(suggestion, key) is not None
                        and getattr(contexte, key) != getattr(suggestion, key)
                    )
                ):
                    should_add_suggestion_unitaire = True
                    break
            if not should_add_suggestion_unitaire:
                continue
            values = []
            for key in keys:
                values.append(getattr(suggestion, key, ""))
            SuggestionUnitaire(
                suggestion_groupe=suggestion_groupe,
                statut=SuggestionStatut.AVALIDER,
                acteur=acteur,
                # Acteur will be updated when a source is updated
                suggestion_modele="Acteur",
                # fields should be grouped, ex : latitude and longitude
                champs=keys,
                valeurs=values,
            ).save()
            # Special case for SUPPRESSION which should be applied to its revision
            # if it exists
            if (
                suggestion_cohorte.type_action == SuggestionAction.SOURCE_SUPPRESSION
                and "statut" in keys
                and revision_acteur
            ):
                SuggestionUnitaire(
                    suggestion_groupe=suggestion_groupe,
                    statut=SuggestionStatut.AVALIDER,
                    revision_acteur=revision_acteur,
                    suggestion_modele="RevisionActeur",
                    champs=keys,
                    valeurs=values,
                ).save()


def insert_suggestion_legacy(
    df: pd.DataFrame,
    metadata: dict,
    dag_name: str,
    run_name: str,
    type_action: str,
    df_log_error: pd.DataFrame = pd.DataFrame(),
    df_log_warning: pd.DataFrame = pd.DataFrame(),
):
    from utils.django import django_setup_full

    django_setup_full()

    from data.models.suggestion import SuggestionCohorteStatut, SuggestionLog

    if df.empty:
        return
    engine = PostgresConnectionManager().engine
    current_date = datetime.now()

    with engine.begin() as conn:
        # Insert a new suggestion
        result = conn.execute(
            text("""
            INSERT INTO data_suggestioncohorte
            (
                identifiant_action,
                identifiant_execution,
                type_action,
                statut,
                metadata,
                cree_le,
                modifie_le
            )
            VALUES (
                :identifiant_action,
                :identifiant_execution,
                :type_action,
                :statut,
                :metadata,
                :cree_le,
                :modifie_le
            )
            RETURNING ID;
        """),
            {
                "identifiant_action": dag_name,
                "identifiant_execution": run_name,
                "type_action": type_action,
                "statut": SuggestionCohorteStatut.AVALIDER.value,
                "metadata": json.dumps(metadata),
                "cree_le": current_date,
                "modifie_le": current_date,
            },
        )
        suggestion_cohorte_id = result.fetchone()[0]

    suggestion_log_dtype = {
        "origine_colonnes": ARRAY(VARCHAR),
        "origine_valeurs": ARRAY(TEXT),
        "destination_colonnes": ARRAY(VARCHAR),
    }
    if not df_log_error.empty:
        df_log_error = df_convert_numpy_to_jsonify(df_log_error)
        df_log_error["suggestion_cohorte_id"] = suggestion_cohorte_id
        df_log_error["niveau_de_log"] = SuggestionLog.SuggestionLogLevel.ERROR
        df_log_error.to_sql(
            "data_suggestionlog",
            engine,
            if_exists="append",
            index=False,
            method="multi",
            chunksize=1000,
            dtype=suggestion_log_dtype,
        )
    if not df_log_warning.empty:
        df_log_warning = df_convert_numpy_to_jsonify(df_log_warning)
        df_log_warning["suggestion_cohorte_id"] = suggestion_cohorte_id
        df_log_warning["niveau_de_log"] = SuggestionLog.SuggestionLogLevel.WARNING
        df_log_warning.to_sql(
            "data_suggestionlog",
            engine,
            if_exists="append",
            index=False,
            method="multi",
            chunksize=1000,
            dtype=suggestion_log_dtype,
        )

    # Insert dag_run_change
    df["suggestion_cohorte_id"] = suggestion_cohorte_id
    df["statut"] = SuggestionCohorteStatut.AVALIDER.value
    # contexte/suggestion are stored as JSON strings upstream; JSONB bind expects
    # dict/list, so we deserialize before writing to avoid double-encoding.
    df["contexte"] = df["contexte"].apply(
        lambda v: json.loads(v) if isinstance(v, str) else v
    )
    df["suggestion"] = df["suggestion"].apply(
        lambda v: json.loads(v) if isinstance(v, str) else v
    )
    # TODO: here the Suggestion model could be used instead of using pandas to insert
    # the data into the database
    df[["contexte", "suggestion", "suggestion_cohorte_id", "statut"]].to_sql(
        "data_suggestion",
        engine,
        if_exists="append",
        index=False,
        method="multi",
        chunksize=1000,
        dtype={"contexte": JSONB, "suggestion": JSONB},
    )
