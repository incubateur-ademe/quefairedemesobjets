"""Tâche Airflow de création des suggestions d'appairage SINOE × OSM.

Les paires ``int_osm_sinoe`` (dbt) ne fournissent que les identifiants des
déchèteries OSM déjà présentes en base et des déchèteries SINOE
correspondantes (tag ref:FR:SINOE). Les valeurs des acteurs et l'état de
leurs parents sont lus dans la base webapp (source de vérité) au moment de
l'écriture. Chaque paire est écrite comme 1 SuggestionGroupe de type action
CLUSTERING :

- l'acteur OSM a déjà un parent en base (``osm_parent_id``) : la paire est
  ignorée (le DAG reste idempotent d'une exécution à l'autre) ;
- le parent du SINOE existe (``sinoe_parent_id``) : les attributs OSM listés
  dans ``osm_attributes_to_propagate`` sont propagés à ce parent
  (ChangeActeurKeepAsParent) et l'acteur OSM y est rattaché
  (ChangeActeurUpdateParentId) ;
- sinon : un nouveau parent (ChangeActeurCreateAsParent) est créé, avec par
  défaut les valeurs SINOE, puis les attributs OSM listés dans
  ``osm_attributes_to_propagate`` sont propagés ; les deux acteurs sont
  rattachés à ce nouveau parent.
"""

import json
import logging
import os

import numpy as np
import pandas as pd
from airflow.sdk import get_current_context, task
from airflow.sdk.exceptions import AirflowSkipException
from cluster.tasks.business_logic.cluster_acteurs_parents_choose_new import (
    parent_id_generate,
)
from sqlalchemy import create_engine, make_url
from utils import logging_utils as log

logger = logging.getLogger(__name__)

MODELE_REVISION_ACTEUR = "RevisionActeur"
MODELE_PARENT_REVISION_ACTEUR = "ParentRevisionActeur"

CHANGE_CREATE_AS_PARENT = "acteur_create_as_parent"
CHANGE_KEEP_AS_PARENT = "acteur_keep_as_parent"
CHANGE_UPDATE_PARENT_ID = "acteur_update_parent_id"
CHANGE_VERIFY_REVISION = "acteur_verify_presence_in_revision"

SOURCE_CODE_OSM = "osm"
SOURCE_CODE_SINOE = "ademesinoedecheteries"

# Ordre des SuggestionUnitaires au sein du groupe (celui de l'application :
# le parent est traité avant les enfants).
ORDRE_PARENT = 1
ORDRE_ENFANT = 2

RAISON_PARENT_NOUVEAU = "Parent réunissant les déchèteries SINOE et OSM"
RAISON_ENFANT_RATTACHE_NOUVEAU = "Déchèterie rattachée au nouveau parent"
RAISON_ENFANT_RATTACHE_EXISTANT = "Déchèterie OSM rattachée au parent SINOE existant"
RAISON_PARENT_MAJ = "Attributs OSM propagés au parent SINOE existant"
RAISON_ENFANT_DEJA_LIE = "🟰 Déjà enfant du parent (rattachement de la déchèterie OSM)"

# Champs dont la valeur OSM est propagée au parent par défaut (s'il y en a
# une), sinon la valeur SINOE est conservée. Configurable au lancement du DAG
# via le param ``osm_attributes_to_propagate``.
OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT = [
    "nom",
    "nom_commercial",
    "adresse",
    "code_postal",
    "ville",
    "telephone",
    "siret",
    "email",
    "url",
    "horaires_osm",
    "latitude",
    "longitude",
]

# Champs candidats du parent à créer, fusionnés depuis la paire SINOE × OSM.
# Pour chaque champ, la valeur OSM est propagée s'il est listé dans
# ``osm_attributes_to_propagate`` et que la valeur OSM est non vide ; sinon
# c'est la valeur SINOE qui est conservée (lorsqu'elle est non vide). Un
# champ non listé ne reprend donc jamais l'OSM. ``public_accueilli`` n'existe
# que côté SINOE (l'OSM ne le porte jamais).
PARENT_FIELDS = [
    "nom",
    "nom_commercial",
    "adresse",
    "code_postal",
    "ville",
    "telephone",
    "siret",
    "email",
    "url",
    "horaires_osm",
    "latitude",
    "longitude",
    "public_accueilli",
]

ACTEUR_TYPE_DECHETERIE = "decheterie"

# Colonnes du dataframe de paires utilisées par la préparation des groupes.
# Le modèle dbt ne fournit que les identifiants : les valeurs des acteurs et
# l'état de leurs parents sont lus dans la base webapp par :func:`_with_db`.
READ_COLUMNS = [
    "cluster_id",
    "osm_identifiant_externe",
    "osm_identifiant_unique",
    "sinoe_identifiant_unique",
]

# Champs d'acteur relus depuis la base webapp pour reconstituer les colonnes
# ``osm_*`` / ``sinoe_*`` utilisées par la préparation des groupes (fusion
# des attributs du parent et snapshots du contexte). ``latitude`` /
# ``longitude`` sont des propriétés de l'acteur (PointField ``location``).
SINOE_VALUE_FIELDS = [
    "nom",
    "adresse",
    "code_postal",
    "ville",
    "telephone",
    "siret",
    "public_accueilli",
]
OSM_VALUE_FIELDS = [
    "nom",
    "nom_commercial",
    "adresse",
    "code_postal",
    "ville",
    "telephone",
    "email",
    "url",
    "siret",
    "horaires_osm",
    "latitude",
    "longitude",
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
    à valider dans le backoffice.

    Chaque déchèterie OSM déjà présente en base est
    proposée en suggestion CLUSTERING avec la déchèterie SINOE correspondante
    :
    - si le parent du SINOE existe : ses attributs OSM choisis (param
      `osm_attributes_to_propagate`) sont propagés à ce parent et l'OSM y est
      rattaché ;
    - sinon : un nouveau parent est créé (valeurs SINOE par défaut), puis les
      attributs OSM choisis y sont propagés.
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


def _value_is_empty(value) -> bool:
    """True quand une valeur ne peut pas être propagée (None, vide ou NaN)."""
    if value is None:
        return True
    if isinstance(value, float) and pd.isna(value):
        return True
    if isinstance(value, str):
        return value.strip() == ""
    return False


def _valeur_to_str(value) -> str:
    """SuggestionUnitaire.valeurs are strings."""
    if value is None:
        return ""
    if isinstance(value, (list, dict)):
        return json.dumps(value)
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


def _acteurs_parents_get(identifiant_uniques: set[str]) -> dict[str, str | None]:
    """Actuel parent de chaque acteur, depuis la base webapp (source de vérité).

    ``int_osm_sinoe`` déduit les parents depuis la copie warehouse des
    acteurs, qui peut être en retard sur les liens faits dans le backoffice ;
    la base webapp est interrogée au moment de l'écriture.

    Parameters
    ----------
    identifiant_uniques : set[str]
        Identifiants des acteurs à résoudre.

    Returns
    -------
    dict[str, str | None]
        ``identifiant_unique`` -> identifiant du parent (None si l'acteur
        n'est pas trouvé ou n'a pas de parent).
    """
    from qfdmo.models import RevisionActeur

    if not identifiant_uniques:
        return {}
    rows = RevisionActeur.objects.filter(
        identifiant_unique__in=identifiant_uniques
    ).values_list("identifiant_unique", "parent")
    return {iu: (str(parent) if parent else None) for iu, parent in rows}


def _parents_children_counts_get(parent_ids: set[str]) -> dict[str, int]:
    """Nombre d'enfants actuellement rattachés à chaque parent (base webapp).

    Parameters
    ----------
    parent_ids : set[str]
        Identifiants des parents à compter.

    Returns
    -------
    dict[str, int]
        ``parent_id`` -> nombre d'enfants qui lui sont rattachés.
    """
    from django.db.models import Count
    from qfdmo.models import RevisionActeur

    if not parent_ids:
        return {}
    rows = (
        RevisionActeur.objects.filter(parent__in=parent_ids)
        .values("parent")
        .annotate(count=Count("identifiant_unique"))
    )
    return {str(row["parent"]): int(row["count"]) for row in rows}


def _acteurs_values_get(identifiant_uniques: set[str]) -> dict[str, dict]:
    """Valeurs (champs SINOE/OSM) de chaque acteur, depuis la base webapp.

    Les acteurs OSM sont majoritairement présents en base en tant que
    ``Acteur`` (table des acteurs importés) sans ``RevisionActeur`` associée :
    les valeurs sont lues sur la ``RevisionActeur`` lorsqu'elle existe, sinon
    sur l'``Acteur`` (même priorité que la résolution de l'application, la
    révision étant la source de vérité une fois créée).

    Le modèle dbt ne fournissant plus que les identifiants des paires, les
    valeurs des acteurs (SINOE et OSM) sont relues dans la base webapp
    (source de vérité) au moment de l'écriture.

    Parameters
    ----------
    identifiant_uniques : set[str]
        Identifiants des acteurs à lire.

    Returns
    -------
    dict[str, dict]
        ``identifiant_unique`` -> ``{champ: valeur}`` pour les champs de
        ``SINOE_VALUE_FIELDS`` / ``OSM_VALUE_FIELDS`` (dict vide si l'acteur
        n'est pas trouvé).
    """
    from qfdmo.models import Acteur, RevisionActeur

    if not identifiant_uniques:
        return {}
    fields = set(SINOE_VALUE_FIELDS) | set(OSM_VALUE_FIELDS)

    def _values_of(rows):
        return {
            acteur.identifiant_unique: {
                field: getattr(acteur, field) for field in fields
            }
            for acteur in rows
        }

    values = _values_of(
        RevisionActeur.objects.filter(
            identifiant_unique__in=identifiant_uniques
        ).iterator()
    )
    missing = identifiant_uniques - set(values)
    if missing:
        values.update(
            _values_of(Acteur.objects.filter(identifiant_unique__in=missing).iterator())
        )
    return values


def _with_db(df: pd.DataFrame) -> pd.DataFrame:
    """Enrichit les paires depuis la base webapp (parents et valeurs acteurs).

    ``int_osm_sinoe`` ne fournit que les identifiants des paires : la base
    webapp est la source de vérité au moment de l'écriture (les liens faits
    dans le backoffice depuis la dernière ingestion sont pris en compte).
    Les colonnes parent (``sinoe_parent_id`` / ``osm_parent_id`` /
    ``is_already_linked``), la colonne ``parent_children`` (enfants
    actuellement rattachés au parent ciblé par la paire) et les colonnes de
    valeurs ``osm_*`` / ``sinoe_*`` sont résolues depuis la base.

    Parameters
    ----------
    df : pd.DataFrame
        Paires lues par :func:`_read_int_osm_sinoe`.

    Returns
    -------
    pd.DataFrame
        Une copie de ``df`` avec les colonnes parent et valeurs lues depuis
        la base et la colonne supplémentaire ``parent_children``.
    """
    from utils.django import django_setup_full

    django_setup_full()

    df = df.copy()
    df["sinoe_identifiant_unique"] = df["sinoe_identifiant_unique"].astype(str)
    df["osm_identifiant_unique"] = df["osm_identifiant_unique"].astype(str)

    identifiant_uniques = set(df["sinoe_identifiant_unique"]) | set(
        df["osm_identifiant_unique"]
    )
    parents = _acteurs_parents_get(identifiant_uniques)

    df["sinoe_parent_id"] = [parents.get(iu) for iu in df["sinoe_identifiant_unique"]]
    df["osm_parent_id"] = [parents.get(iu) for iu in df["osm_identifiant_unique"]]
    df["is_already_linked"] = df["osm_parent_id"].notna()

    # Seuls les parents déjà existants (cas « parent SINOE existant ») sont
    # concernés : les nouveaux parents n'existent pas encore en base à cet
    # instant.
    target_parents = set(df.loc[~df["is_already_linked"], "sinoe_parent_id"].dropna())
    children_counts = _parents_children_counts_get(target_parents)
    df["parent_children"] = [
        children_counts.get(parent_id, 0) for parent_id in df["sinoe_parent_id"]
    ]

    values = _acteurs_values_get(identifiant_uniques)
    for field in SINOE_VALUE_FIELDS:
        df[f"sinoe_{field}"] = [
            values.get(iu, {}).get(field) for iu in df["sinoe_identifiant_unique"]
        ]
    for field in OSM_VALUE_FIELDS:
        df[f"osm_{field}"] = [
            values.get(iu, {}).get(field) for iu in df["osm_identifiant_unique"]
        ]
    return df


def _metadata_get(df: pd.DataFrame) -> dict:
    """Compute lightweight statistics on the pairs dataframe.

    Les colonnes de parent (``is_already_linked``, ``sinoe_parent_id``) sont
    celles résolues par :func:`_with_db` depuis la base webapp.

    Parameters
    ----------
    df : pd.DataFrame
        Pairs read by :func:`_read_int_osm_sinoe` and enriched by
        :func:`_with_db`.

    Returns
    -------
    dict
        The metadata generated (counts of proposed / already linked pairs,
        of rattachements to an existing SINOE parent and of new parents to
        create).
    """
    total = len(df)
    already_linked = int(df["is_already_linked"].fillna(False).sum()) if total else 0
    if total:
        df_new = df[~df["is_already_linked"].fillna(False)]
        n_rattachement_existant = int(df_new["sinoe_parent_id"].notna().sum())
        n_nouvelles = len(df_new)
        n_nouveau_parent = n_nouvelles - n_rattachement_existant
    else:
        n_rattachement_existant = 0
        n_nouveau_parent = 0
        n_nouvelles = 0
    return {
        "1) 🏷 Nombre de paires SINOE × OSM": total,
        "2) 🔗 Nombre de paires déjà liées (ignorées)": already_linked,
        "3) ➕ Nombre de nouveaux parents à créer": n_nouveau_parent,
        "4) 🔀 Nombre de rattachements à un parent SINOE existant": (
            n_rattachement_existant
        ),
        "5) 🎯 Nombre de nouvelles paires (suggestions)": n_nouvelles,
    }


def _parent_data_new(row: pd.Series, attributes_to_propagate: list[str]) -> dict:
    """Attributs (sans ``source_id``) du parent à créer, fusionnés de la paire.

    Pour chaque champ de ``PARENT_FIELDS``, la valeur OSM n'est retenue que
    s'il figure dans ``attributes_to_propagate`` et que la valeur OSM est non
    vide ; sinon c'est la valeur SINOE qui est conservée (lorsqu'elle existe).
    Un champ non listé ne reprend donc jamais l'OSM. ``acteur_type`` est fixé
    à ``decheterie`` et les valeurs vides ne sont pas transmises.

    Parameters
    ----------
    row : pd.Series
        One row of the pairs dataframe.
    attributes_to_propagate : list[str]
        Attributes (without the ``osm_``/``sinoe_`` prefix) whose OSM value
        is propagated to the parent when present.

    Returns
    -------
    dict
        The parent attributes ready to be written as the ``champs`` /
        ``valeurs`` of the parent unitaires.
    """
    data: dict = {"acteur_type": ACTEUR_TYPE_DECHETERIE}
    for field in PARENT_FIELDS:
        if field in attributes_to_propagate:
            osm_value = row.get(f"osm_{field}")
            if not _value_is_empty(osm_value):
                data[field] = osm_value
                continue
        sinoe_value = row.get(f"sinoe_{field}")
        if not _value_is_empty(sinoe_value):
            data[field] = sinoe_value
    return data


def _parent_data_propagated(row: pd.Series, attributes_to_propagate: list[str]) -> dict:
    """Attributs OSM à propager au parent déjà existant (cas « parent SINOE »).

    Le parent existant porte déjà les valeurs SINOE : seuls les champs listés
    dans ``attributes_to_propagate`` avec une valeur OSM non vide sont
    proposés à la mise à jour (ChangeActeurKeepAsParent). Un champ non listé
    ou sans valeur OSM n'est pas modifié. ``acteur_type`` n'est pas touché.

    Parameters
    ----------
    row : pd.Series
        One row of the pairs dataframe (enriched by :func:`_with_db`).
    attributes_to_propagate : list[str]
        Attributes (without the ``osm_`` prefix) whose OSM value is
        propagated to the existing parent when present.

    Returns
    -------
    dict
        The parent fields with their propagated OSM values, ready to be
        written as the ``champs`` / ``valeurs`` of the parent unitaires.
    """
    data: dict = {}
    for field in attributes_to_propagate:
        osm_value = row.get(f"osm_{field}")
        if not _value_is_empty(osm_value):
            data[field] = osm_value
    return data


def _unitaires_parent_data(
    parent_id: str,
    data: dict,
    raison: str,
    change_model_name: str = CHANGE_CREATE_AS_PARENT,
) -> list[dict]:
    """1 SuggestionUnitaire parent par champ des données du parent.

    ``latitude`` / ``longitude`` sont groupées dans le même unitaire (champ
    groupé de l'application). Chaque unitaire est de change
    ``change_model_name`` (CREATE_AS_PARENT pour un parent à créer,
    KEEP_AS_PARENT pour un parent existant à mettre à jour).

    Parameters
    ----------
    parent_id : str
        Identifiant unique du parent (à créer ou à mettre à jour).
    data : dict
        Attributs du parent (:func:`_parent_data_new` ou
        :func:`_parent_data_propagated`).
    raison : str
        Raison affichée du changement.
    change_model_name : str
        Change model used for the parent unitaires.

    Returns
    -------
    list[dict]
        The parent unitaires (one per field, coordinates grouped).
    """
    champs_groupes = []
    if "latitude" in data and "longitude" in data:
        champs_groupes.append(["latitude", "longitude"])
    champs_traites = {"latitude", "longitude"} if champs_groupes else set()
    champs_groupes += [[champ] for champ in data if champ not in champs_traites]
    if not champs_groupes:
        # No data: one unitaire without field so the change exists
        champs_groupes = [[]]
    return [
        {
            "modele": MODELE_PARENT_REVISION_ACTEUR,
            "identifiant_unique": parent_id,
            "champs": champs,
            "valeurs": [_valeur_to_str(data[champ]) for champ in champs],
            "ordre": ORDRE_PARENT,
            "raison": raison,
            "parametres": {"change_model_name": change_model_name},
        }
        for champs in champs_groupes
    ]


def _acteur_sinoe(row: pd.Series) -> dict:
    """Snapshot of the SINOE acteur for the groupe contexte."""
    return {
        "identifiant_unique": str(row["sinoe_identifiant_unique"]),
        "source_code": SOURCE_CODE_SINOE,
        "nom": row["sinoe_nom"],
        "adresse": row["sinoe_adresse"],
        "code_postal": row["sinoe_code_postal"],
        "ville": row["sinoe_ville"],
        "siret": row["sinoe_siret"],
        "telephone": row.get("sinoe_telephone"),
        "public_accueilli": row.get("sinoe_public_accueilli"),
    }


def _acteur_osm(row: pd.Series) -> dict:
    """Snapshot of the OSM acteur for the groupe contexte."""
    return {
        "identifiant_unique": str(row["osm_identifiant_unique"]),
        "source_code": SOURCE_CODE_OSM,
        "nom": row["osm_nom"],
        "nom_commercial": row["osm_nom_commercial"],
        "adresse": row["osm_adresse"],
        "code_postal": row["osm_code_postal"],
        "ville": row["osm_ville"],
        "telephone": row.get("osm_telephone"),
        "email": row.get("osm_email"),
        "url": row.get("osm_url"),
        "siret": row.get("osm_siret"),
        "horaires_osm": row.get("osm_horaires_osm"),
        "latitude": row["osm_latitude"],
        "longitude": row["osm_longitude"],
    }


def _prepare_groupe(row: pd.Series, attributes_to_propagate: list[str]) -> dict | None:
    """Prepare 1 groupe (without writing it) for 1 pair SINOE × OSM.

    Skips the pairs whose OSM acteur already has a parent in base
    (``is_already_linked``). Then:

    - the SINOE acteur already has a parent (``sinoe_parent_id``): the
      chosen OSM attributes are propagated to this existing parent
      (ChangeActeurKeepAsParent) and the OSM acteur is attached to it
      (ChangeActeurUpdateParentId); ``parent_children`` counts the children
      already attached to this parent (including the SINOE acteur);
    - otherwise: a new deterministic parent is created, by default with the
      SINOE values, then the chosen OSM attributes are propagated to it
      (source_id excluded) and both acteurs are attached to the new parent.

    Parameters
    ----------
    row : pd.Series
        One row of the pairs dataframe (enriched by :func:`_with_db`).
    attributes_to_propagate : list[str]
        Attributes whose OSM value is propagated to the parent (existing or
        new) when present.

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
    titre = f"SINOE × OSM : {row['sinoe_nom']} / {row['osm_nom']}"

    if not _value_is_empty(row.get("sinoe_parent_id")):
        # (a) Le SINOE a déjà un parent : les attributs OSM choisis sont
        # propagés à ce parent (KeepAsParent) et l'OSM y est rattaché.
        parent_id = str(row.get("sinoe_parent_id"))
        unitaires = _unitaires_parent_data(
            parent_id=parent_id,
            data=_parent_data_propagated(row, attributes_to_propagate),
            raison=RAISON_PARENT_MAJ,
            change_model_name=CHANGE_KEEP_AS_PARENT,
        )
        unitaires += [
            {
                "modele": MODELE_REVISION_ACTEUR,
                "identifiant_unique": sinoe_iu,
                "champs": ["parent_id"],
                "valeurs": [parent_id],
                "ordre": ORDRE_ENFANT,
                "raison": RAISON_ENFANT_DEJA_LIE,
                "parametres": {"change_model_name": CHANGE_VERIFY_REVISION},
            },
            {
                "modele": MODELE_REVISION_ACTEUR,
                "identifiant_unique": osm_iu,
                "champs": ["parent_id"],
                "valeurs": [parent_id],
                "ordre": ORDRE_ENFANT,
                "raison": RAISON_ENFANT_RATTACHE_EXISTANT,
                "parametres": {"change_model_name": CHANGE_UPDATE_PARENT_ID},
            },
        ]
        acteurs = [
            {
                "identifiant_unique": parent_id,
                "source_code": None,
                "change_model_name": CHANGE_KEEP_AS_PARENT,
                "change_reason": RAISON_PARENT_MAJ,
                "change_order": ORDRE_PARENT,
            },
            {
                **_acteur_sinoe(row),
                "change_model_name": CHANGE_VERIFY_REVISION,
                "change_reason": RAISON_ENFANT_DEJA_LIE,
                "change_order": ORDRE_ENFANT,
            },
            {
                **_acteur_osm(row),
                "change_model_name": CHANGE_UPDATE_PARENT_ID,
                "change_reason": RAISON_ENFANT_RATTACHE_EXISTANT,
                "change_order": ORDRE_ENFANT,
            },
        ]
        metadata_groupe = {
            # Enfants déjà rattachés au parent (le SINOE en fait partie) + l'OSM
            "nombre_acteurs": int(row.get("parent_children", 0)) + 1,
            "nombre_parents_a_creer": 0,
            "nombre_enfants_a_rattacher": 1,
        }
    else:
        # (b) Le SINOE n'a pas de parent : création d'un nouveau parent réunissant
        # les deux acteurs, par défaut avec les valeurs SINOE puis propagation des
        # attributs OSM choisis.
        parent_id = parent_id_generate([sinoe_iu, osm_iu])
        unitaires = _unitaires_parent_data(
            parent_id=parent_id,
            data=_parent_data_new(row, attributes_to_propagate),
            raison=RAISON_PARENT_NOUVEAU,
        )
        unitaires += [
            {
                "modele": MODELE_REVISION_ACTEUR,
                "identifiant_unique": identifiant_unique,
                "champs": ["parent_id"],
                "valeurs": [parent_id],
                "ordre": ORDRE_ENFANT,
                "raison": RAISON_ENFANT_RATTACHE_NOUVEAU,
                "parametres": {"change_model_name": CHANGE_UPDATE_PARENT_ID},
            }
            for identifiant_unique in [sinoe_iu, osm_iu]
        ]
        acteurs = [
            {
                "identifiant_unique": parent_id,
                "source_code": None,
                "change_model_name": CHANGE_CREATE_AS_PARENT,
                "change_reason": RAISON_PARENT_NOUVEAU,
                "change_order": ORDRE_PARENT,
            },
            {
                **_acteur_sinoe(row),
                "change_model_name": CHANGE_UPDATE_PARENT_ID,
                "change_reason": RAISON_ENFANT_RATTACHE_NOUVEAU,
                "change_order": ORDRE_ENFANT,
            },
            {
                **_acteur_osm(row),
                "change_model_name": CHANGE_UPDATE_PARENT_ID,
                "change_reason": RAISON_ENFANT_RATTACHE_NOUVEAU,
                "change_order": ORDRE_ENFANT,
            },
        ]
        metadata_groupe = {
            "nombre_acteurs": 2,
            "nombre_parents_a_creer": 1,
            "nombre_enfants_a_rattacher": 2,
        }

    contexte = _json_ready(
        {
            "cluster_id": cluster_id,
            "title": titre,
            "parent_id": parent_id,
            "cluster_fields_exact": [],
            "cluster_fields_fuzzy": [],
            "acteurs": acteurs,
        }
    )

    return {
        "cluster_id": cluster_id,
        "contexte": contexte,
        "metadata": _json_ready(metadata_groupe),
        "fks": {"parent_revision_acteur_id": parent_id},
        "unitaires": unitaires,
    }


def _prepare_groupes(
    df: pd.DataFrame, attributes_to_propagate: list[str]
) -> tuple[list[dict], dict]:
    """Prepare the groups for all the pairs (without writing them).

    Les paires ``int_osm_sinoe`` (ids seuls) sont d'abord enrichies depuis la
    base webapp par :func:`_with_db` : colonnes de parent (``sinoe_parent_id``
    / ``osm_parent_id`` / ``is_already_linked``), colonne ``parent_children``
    et colonnes de valeurs ``osm_*`` / ``sinoe_*``. Le modèle dbt ne sert
    qu'à définir les paires, l'état des acteurs est lu dans la base au moment
    de l'écriture.

    Parameters
    ----------
    df : pd.DataFrame
        Pairs read by :func:`_read_int_osm_sinoe`.
    attributes_to_propagate : list[str]
        Attributes whose OSM value is propagated to the parent (existing or
        new) when present.

    Returns
    -------
    tuple[list[dict], dict]
        The prepared groups (one per new pair, in dataframe order) and the
        cohorte metadata.
    """
    df = _with_db(df)
    groupes = []
    for _, row in df.iterrows():
        groupe = _prepare_groupe(row, attributes_to_propagate)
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

    Reads ``int_osm_sinoe`` (ids of the pairs only) and prepares one
    CLUSTERING groupe per new pair: values and parents are read from the
    webapp DB at write time. The chosen OSM attributes
    (``osm_attributes_to_propagate``) are propagated to the SINOE acteur's
    existing parent, or to the new parent created by default with the SINOE
    values. The groups are written as ``SuggestionGroupe`` /
    ``SuggestionUnitaire`` to be validated in Data Admin.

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

    attributes_to_propagate = params.get("osm_attributes_to_propagate")
    if attributes_to_propagate is None:
        attributes_to_propagate = OSM_ATTRIBUTES_TO_PROPAGATE_DEFAULT

    df = _read_int_osm_sinoe()
    if df.empty:
        raise AirflowSkipException("🚫 Aucune paire SINOE × OSM (int_osm_sinoe vide)")

    groupes, metadata = _prepare_groupes(df, attributes_to_propagate)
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
