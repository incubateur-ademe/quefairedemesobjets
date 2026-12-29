import json
import logging

from django.db import transaction
from django.db.models.functions import Now

from suggestions.tasks.business_logic.db_check_suggestion_to_process import (
    get_suggestions_to_process,
)

logger = logging.getLogger(__name__)

# Number of suggestions applied per transaction: the statut transitions are
# bulked and the chunk commits once instead of two saves and one commit per
# suggestion.
CHUNK_SIZE = 500


def suggestion_apply_atomic(suggestion):
    with transaction.atomic():
        suggestion.apply()


def db_apply_suggestion(use_suggestion_groupe: bool = False):
    from utils.django import django_setup_full

    django_setup_full()

    suggestions = get_suggestions_to_process(
        use_suggestion_groupe=use_suggestion_groupe
    )
    cls = suggestions.model

    chunk = []
    for suggestion in suggestions.iterator(chunk_size=CHUNK_SIZE):
        chunk.append(suggestion)
        if len(chunk) == CHUNK_SIZE:
            _apply_chunk(cls, chunk)
            chunk = []
    if chunk:
        _apply_chunk(cls, chunk)


def _apply_chunk(cls, suggestions: list) -> None:
    """Apply a chunk of suggestions in a single transaction.

    The chunk is marked ENCOURS inside the transaction: the mark is never
    committed, so a cancel or a crash rolls the whole chunk back and leaves
    the suggestions ATRAITER for an automatic retry. The statut transitions
    are bulked: one UPDATE to SUCCES for the successful suggestions and one
    UPDATE per failed suggestion. Each suggestion is applied in its own
    savepoint so a failure only rolls back its own changes.

    Parameters
    ----------
    cls : type
        The Suggestion or SuggestionGroupe model class.
    suggestions : list
        The suggestions of the chunk, in application order.
    """
    from data.models.suggestion import SuggestionStatut

    ids = [suggestion.pk for suggestion in suggestions]
    with transaction.atomic():
        cls.objects.filter(pk__in=ids).update(
            statut=SuggestionStatut.ENCOURS, modifie_le=Now()
        )

        successes = []
        for suggestion in suggestions:
            try:
                suggestion_apply_atomic(suggestion)
                successes.append(suggestion.pk)
            except Exception as e:
                logger.warning(
                    f"Error while applying suggestion {suggestion.pk} - {type(e)}: {e}",
                    exc_info=True,
                )
                _mark_as_error(cls, suggestion.pk, e)

        if successes:
            cls.objects.filter(pk__in=successes).update(
                statut=SuggestionStatut.SUCCES, modifie_le=Now()
            )


def _mark_as_error(cls, pk, error: Exception) -> None:
    """Mark a suggestion as ERREUR and store the error message in its metadata.

    Parameters
    ----------
    cls : type
        The Suggestion or SuggestionGroupe model class.
    pk : int
        Primary key of the suggestion to mark.
    error : Exception
        The error raised while applying the suggestion.
    """
    from data.models.suggestion import SuggestionStatut

    cls.objects.filter(pk=pk).update(
        statut=SuggestionStatut.ERREUR,
        metadata={"error": _error_message(error)},
        modifie_le=Now(),
    )


def _error_message(error: Exception):
    """Build a JSON-serializable error message for the metadata field.

    ``error.args[0]`` can hold non-serializable objects: a ValidationError
    raised by ``full_clean`` stores its field errors as ValidationError
    instances inside its args. A failed UPDATE would break the chunk
    transaction, so serializability is checked before writing.

    Parameters
    ----------
    error : Exception
        The error raised while applying the suggestion.
    """
    message = error.args[0] if error.args else str(error)
    try:
        json.dumps(message)
    except TypeError:
        # if the serialization fails, we use just the string representation
        return str(error)
    return message
