"""Tests for the bulk source suggestion writing (``insert_suggestion``).

The rows must be written in bulk (prefetched foreign keys, bulk_create): the
previous row-by-row ORM inserts took hours for hundreds of thousands of rows.
"""

import json

import pandas as pd
import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

pytestmark = pytest.mark.django_db


def _acteur_type():
    """The commerce type loaded by the ``acteur_types`` fixture."""
    from qfdmo.models.acteur import ActeurType

    return ActeurType.objects.get(code="commerce")


def _row(identifiant_unique: str, suggestion: dict, contexte: dict | None = None):
    """One suggestion row, with JSON string columns like db_data_prepare."""
    return {
        "identifiant_unique": identifiant_unique,
        "contexte": json.dumps(contexte) if contexte is not None else None,
        "suggestion": json.dumps(suggestion),
    }


def test_ajout_writes_groupes_and_unitaires_in_bulk():
    from data.models.suggestion import (
        SuggestionAction,
        SuggestionCohorte,
        SuggestionGroupe,
    )
    from sources.tasks.business_logic.db_write_type_action_suggestions import (
        insert_suggestion,
    )

    df = pd.DataFrame(
        [
            _row(
                "osm::1",
                suggestion={
                    "identifiant_unique": "osm::1",
                    "source_code": "osm",
                    "nom": "La Bicyclette",
                    "statut": "INACTIF",
                    "latitude": "45.76",
                    "longitude": "4.83",
                    "email": "",  # empty value: no suggestion
                },
            )
        ]
    )

    insert_suggestion(
        df=df,
        metadata={"nombre": 1},
        dag_name="OSM - AJOUT",
        run_name="2026-01-01 - run",
        type_action=SuggestionAction.SOURCE_AJOUT,
    )

    cohorte = SuggestionCohorte.objects.get()
    assert cohorte.metadata == {"nombre": 1}

    groupe = SuggestionGroupe.objects.get()
    # Creation: no acteur exists yet, foreign keys stay null
    assert groupe.acteur_id is None
    assert groupe.revision_acteur_id is None
    assert groupe.parent_revision_acteur_id is None
    # bulk_create applies the auto timestamps like save() does
    assert groupe.cree_le is not None
    assert groupe.modifie_le is not None

    unitaires = {tuple(u.champs): u for u in groupe.suggestion_unitaires.all()}
    assert set(unitaires) == {
        ("identifiant_unique",),
        ("source_code",),
        ("nom",),
        ("statut",),
        ("latitude", "longitude"),  # grouped fields
    }
    assert unitaires[("latitude", "longitude")].valeurs == ["45.76", "4.83"]
    assert all(u.statut == "AVALIDER" for u in unitaires.values())
    assert all(u.acteur_id is None for u in unitaires.values())
    assert all(u.suggestion_modele == "Acteur" for u in unitaires.values())


def test_modif_links_existing_acteur_revision_and_parent():
    from data.models.suggestion import SuggestionAction, SuggestionGroupe
    from qfdmo.models.acteur import Acteur, RevisionActeur
    from sources.tasks.business_logic.db_write_type_action_suggestions import (
        insert_suggestion,
    )

    acteur_type = _acteur_type()
    # A correction (revision) already exists, deduplicated under a parent
    RevisionActeur.objects.bulk_create(
        [RevisionActeur(identifiant_unique="parent::1", acteur_type_id=acteur_type.pk)]
    )
    RevisionActeur.objects.bulk_create(
        [
            RevisionActeur(
                identifiant_unique="osm::1",
                acteur_type_id=acteur_type.pk,
                parent_id="parent::1",
            )
        ]
    )
    Acteur.objects.bulk_create(
        [
            Acteur(
                identifiant_unique="osm::1",
                nom="Ancien nom",
                acteur_type_id=acteur_type.pk,
            )
        ]
    )

    df = pd.DataFrame(
        [
            _row(
                "osm::1",
                suggestion={
                    "identifiant_unique": "osm::1",
                    "nom": "Nouveau nom",
                    "statut": "ACTIF",
                },
                contexte={
                    "identifiant_unique": "osm::1",
                    "nom": "Ancien nom",
                    "statut": "ACTIF",
                },
            )
        ]
    )

    insert_suggestion(
        df=df,
        metadata={},
        dag_name="OSM - MODIF",
        run_name="run",
        type_action=SuggestionAction.SOURCE_MODIFICATION,
    )

    groupe = SuggestionGroupe.objects.get()
    # Foreign keys resolved from the prefetched acteurs, without instance load
    assert groupe.acteur_id == "osm::1"
    assert groupe.revision_acteur_id == "osm::1"
    assert groupe.parent_revision_acteur_id == "parent::1"

    unitaires = {tuple(u.champs): u for u in groupe.suggestion_unitaires.all()}
    # Only the field which changed is suggested
    assert set(unitaires) == {("nom",)}
    assert unitaires[("nom",)].valeurs == ["Nouveau nom"]
    assert unitaires[("nom",)].acteur_id == "osm::1"


def test_suppression_duplicates_statut_unitaire_on_revision():
    from data.models.suggestion import SuggestionAction, SuggestionGroupe
    from qfdmo.models.acteur import Acteur, RevisionActeur
    from sources.tasks.business_logic.db_write_type_action_suggestions import (
        insert_suggestion,
    )

    acteur_type = _acteur_type()
    Acteur.objects.bulk_create(
        [
            Acteur(
                identifiant_unique="osm::1",
                nom="Acteur",
                acteur_type_id=acteur_type.pk,
            )
        ]
    )
    RevisionActeur.objects.bulk_create(
        [RevisionActeur(identifiant_unique="osm::1", acteur_type_id=acteur_type.pk)]
    )

    df = pd.DataFrame(
        [
            _row(
                "osm::1",
                suggestion={"identifiant_unique": "osm::1", "statut": "SUPPRIME"},
                contexte={"identifiant_unique": "osm::1", "statut": "ACTIF"},
            )
        ]
    )

    insert_suggestion(
        df=df,
        metadata={},
        dag_name="OSM - SUP",
        run_name="run",
        type_action=SuggestionAction.SOURCE_SUPPRESSION,
    )

    groupe = SuggestionGroupe.objects.get()
    unitaires = groupe.suggestion_unitaires.all()
    # The statut change is suggested on the acteur and on its revision
    assert {u.suggestion_modele for u in unitaires} == {"Acteur", "RevisionActeur"}
    for unitaire in unitaires:
        assert tuple(unitaire.champs) == ("statut",)
        assert unitaire.valeurs == ["SUPPRIME"]

    revision_unitaire = unitaires.get(suggestion_modele="RevisionActeur")
    assert revision_unitaire.revision_acteur_id == "osm::1"
    assert revision_unitaire.acteur_id is None


def test_error_and_warning_logs_are_attached_to_the_cohorte():
    from data.models.suggestion import SuggestionAction, SuggestionCohorte
    from sources.tasks.business_logic.db_write_type_action_suggestions import (
        insert_suggestion,
    )

    def log_row(message: str) -> dict:
        return {
            "identifiant_unique": "osm::1",
            "fonction_de_transformation": "transform_x",
            "origine_colonnes": ["colonne_x"],
            "origine_valeurs": ["valeur"],
            "destination_colonnes": ["colonne_y"],
            "message": message,
        }

    df = pd.DataFrame([_row("osm::1", suggestion={"nom": "x"})])

    insert_suggestion(
        df=df,
        metadata={},
        dag_name="OSM - AJOUT",
        run_name="run",
        type_action=SuggestionAction.SOURCE_AJOUT,
        df_log_error=pd.DataFrame([log_row("erreur")]),
        df_log_warning=pd.DataFrame([log_row("attention")]),
    )

    cohorte = SuggestionCohorte.objects.get()
    logs = {log.niveau_de_log: log for log in cohorte.suggestion_logs.all()}
    assert set(logs) == {"ERROR", "WARNING"}
    assert logs["ERROR"].message == "erreur"
    assert logs["WARNING"].message == "attention"
    assert logs["ERROR"].origine_colonnes == ["colonne_x"]
    assert logs["ERROR"].suggestion_cohorte_id == cohorte.pk


def test_empty_df_writes_nothing():
    from data.models.suggestion import SuggestionAction, SuggestionCohorte
    from sources.tasks.business_logic.db_write_type_action_suggestions import (
        insert_suggestion,
    )

    insert_suggestion(
        df=pd.DataFrame(),
        metadata={},
        dag_name="OSM - AJOUT",
        run_name="run",
        type_action=SuggestionAction.SOURCE_AJOUT,
    )

    assert SuggestionCohorte.objects.count() == 0


def test_rows_are_written_with_a_handful_of_queries():
    from data.models.suggestion import SuggestionAction
    from sources.tasks.business_logic.db_write_type_action_suggestions import (
        insert_suggestion,
    )

    df = pd.DataFrame(
        [
            _row(
                f"osm::{i}",
                suggestion={"identifiant_unique": f"osm::{i}", "nom": f"Acteur {i}"},
            )
            for i in range(50)
        ]
    )

    with CaptureQueriesContext(connection) as captured:
        insert_suggestion(
            df=df,
            metadata={},
            dag_name="OSM - AJOUT",
            run_name="run",
            type_action=SuggestionAction.SOURCE_AJOUT,
        )

    # 1 cohorte insert + 2 prefetch + 1 groupes insert + 1 unitaires insert
    # (+ 2 savepoints: pytest-django wraps tests in a transaction, so each
    # chunk's atomic() becomes a savepoint), whatever the number of rows
    # (single chunk): row-by-row inserts are gone
    assert len(captured.captured_queries) <= 8
