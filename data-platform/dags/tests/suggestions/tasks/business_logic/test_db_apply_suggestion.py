import pytest

from data.models.suggestion import (
    SuggestionAction,
    SuggestionGroupe,
    SuggestionStatut,
)
from suggestions.tasks.business_logic import (
    db_apply_suggestion as db_apply_suggestion_module,
)
from suggestions.tasks.business_logic.db_apply_suggestion import db_apply_suggestion
from suggestions.tasks.business_logic.db_check_suggestion_to_process import (
    db_check_suggestion_to_process,
)
from unit_tests.data.models.suggestion_factory import (
    SuggestionCohorteFactory,
    SuggestionFactory,
    SuggestionGroupeFactory,
    SuggestionUnitaireFactory,
)
from unit_tests.qfdmo.acteur_factory import ActeurFactory


def _groupe_modification(nom: str):
    """Create an ATRAITER SOURCE_MODIFICATION groupe updating the acteur nom"""
    acteur = ActeurFactory(nom="Ancien nom")
    suggestion_groupe = SuggestionGroupeFactory(
        suggestion_cohorte=SuggestionCohorteFactory(
            type_action=SuggestionAction.SOURCE_MODIFICATION,
        ),
        acteur=acteur,
        statut=SuggestionStatut.ATRAITER,
    )
    SuggestionUnitaireFactory(
        suggestion_groupe=suggestion_groupe,
        suggestion_modele="Acteur",
        champs=["nom"],
        valeurs=[nom],
        acteur=acteur,
    )
    return suggestion_groupe, acteur, nom


@pytest.mark.django_db()
def test_db_apply_suggestion_applies_and_marks_succes():
    suggestion_groupe, acteur, nouveau_nom = _groupe_modification("Nouveau nom")

    db_apply_suggestion(use_suggestion_groupe=True)

    acteur.refresh_from_db()
    suggestion_groupe.refresh_from_db()
    assert acteur.nom == nouveau_nom
    assert suggestion_groupe.statut == SuggestionStatut.SUCCES


@pytest.mark.django_db()
def test_db_apply_suggestion_marks_erreur_on_failure():
    # no acteur: apply() raises "acteur is required for non-SOURCE_AJOUT suggestions"
    suggestion_groupe = SuggestionGroupeFactory(
        suggestion_cohorte=SuggestionCohorteFactory(
            type_action=SuggestionAction.SOURCE_MODIFICATION,
        ),
        statut=SuggestionStatut.ATRAITER,
    )

    db_apply_suggestion(use_suggestion_groupe=True)

    suggestion_groupe.refresh_from_db()
    assert suggestion_groupe.statut == SuggestionStatut.ERREUR
    assert "acteur is required" in suggestion_groupe.metadata["error"]


@pytest.mark.django_db()
def test_db_apply_suggestion_processes_chunks(monkeypatch):
    # CHUNK_SIZE=2 with 3 suggestions: the last one goes through the
    # post-loop flush of the partial chunk
    monkeypatch.setattr(db_apply_suggestion_module, "CHUNK_SIZE", 2)
    groupe_1, acteur_1, nom_1 = _groupe_modification("Nouveau nom 1")
    groupe_2, acteur_2, nom_2 = _groupe_modification("Nouveau nom 2")
    groupe_3, acteur_3, nom_3 = _groupe_modification("Nouveau nom 3")

    db_apply_suggestion(use_suggestion_groupe=True)

    for groupe, acteur, nom in [
        (groupe_1, acteur_1, nom_1),
        (groupe_2, acteur_2, nom_2),
        (groupe_3, acteur_3, nom_3),
    ]:
        groupe.refresh_from_db()
        acteur.refresh_from_db()
        assert groupe.statut == SuggestionStatut.SUCCES
        assert acteur.nom == nom


@pytest.mark.django_db()
def test_db_apply_suggestion_validation_error_marks_erreur_and_continues():
    # Regression: full_clean raises a ValidationError whose args hold
    # ValidationError instances (not JSON serializable). The suggestion must
    # still be marked ERREUR and the rest of the chunk must be applied.
    acteur_1 = ActeurFactory(nom="Ancien nom 1")
    groupe_1 = SuggestionGroupeFactory(
        suggestion_cohorte=SuggestionCohorteFactory(
            type_action=SuggestionAction.SOURCE_MODIFICATION,
        ),
        acteur=acteur_1,
        statut=SuggestionStatut.ATRAITER,
    )
    SuggestionUnitaireFactory(
        suggestion_groupe=groupe_1,
        suggestion_modele="Acteur",
        champs=["code_postal"],
        # 11 characters: the code_postal max_length validation fails
        valeurs=["12345678901"],
        acteur=acteur_1,
    )
    groupe_2, acteur_2, nouveau_nom = _groupe_modification("Nouveau nom 2")

    db_apply_suggestion(use_suggestion_groupe=True)

    groupe_1.refresh_from_db()
    groupe_2.refresh_from_db()
    assert groupe_1.statut == SuggestionStatut.ERREUR
    assert "error" in groupe_1.metadata
    # The chunk continued: the second suggestion was applied
    assert groupe_2.statut == SuggestionStatut.SUCCES
    acteur_2.refresh_from_db()
    assert acteur_2.nom == nouveau_nom


@pytest.mark.django_db()
def test_db_apply_suggestion_crash_rolls_back_the_whole_chunk(monkeypatch):
    # A BaseException (signal-like KeyboardInterrupt) is not caught by the
    # per-suggestion handler: it propagates out of the task and the chunk
    # transaction rolls back, including the suggestions already applied
    groupe_1, acteur_1, _ = _groupe_modification("Nouveau nom 1")
    groupe_2, acteur_2, _ = _groupe_modification("Nouveau nom 2")

    real_apply = SuggestionGroupe.apply
    calls = []

    def flaky_apply(self):
        calls.append(self.pk)
        if len(calls) == 2:
            raise KeyboardInterrupt
        return real_apply(self)

    monkeypatch.setattr(SuggestionGroupe, "apply", flaky_apply)

    with pytest.raises(KeyboardInterrupt):
        db_apply_suggestion(use_suggestion_groupe=True)

    for groupe, acteur in [(groupe_1, acteur_1), (groupe_2, acteur_2)]:
        groupe.refresh_from_db()
        acteur.refresh_from_db()
        assert groupe.statut == SuggestionStatut.ATRAITER
        assert acteur.nom == "Ancien nom"


@pytest.mark.django_db()
def test_db_apply_suggestion_legacy_path_marks_succes():
    # The apply_suggestions DAG (use_suggestion_groupe=False) still exists:
    # SOURCE_SUPPRESSION on a missing acteur updates nothing and succeeds
    suggestion = SuggestionFactory(
        suggestion_cohorte=SuggestionCohorteFactory(
            type_action=SuggestionAction.SOURCE_SUPPRESSION,
        ),
        suggestion={"identifiant_unique": "inexistant"},
        statut=SuggestionStatut.ATRAITER,
    )

    db_apply_suggestion(use_suggestion_groupe=False)

    suggestion.refresh_from_db()
    assert suggestion.statut == SuggestionStatut.SUCCES


@pytest.mark.django_db()
def test_db_check_suggestion_to_process_detects_atraiter():
    assert db_check_suggestion_to_process(use_suggestion_groupe=True) is False

    _groupe_modification("Nouveau nom")

    assert db_check_suggestion_to_process(use_suggestion_groupe=True) is True


@pytest.mark.django_db()
def test_db_apply_suggestion_skips_non_traitable_statuts():
    suggestion_groupe, acteur, _ = _groupe_modification("Nouveau nom")
    suggestion_groupe.statut = SuggestionStatut.AVALIDER
    suggestion_groupe.save()

    db_apply_suggestion(use_suggestion_groupe=True)

    acteur.refresh_from_db()
    suggestion_groupe.refresh_from_db()
    assert acteur.nom == "Ancien nom"
    assert suggestion_groupe.statut == SuggestionStatut.AVALIDER
