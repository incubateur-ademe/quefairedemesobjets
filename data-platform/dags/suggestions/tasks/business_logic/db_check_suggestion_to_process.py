# Here we get only the suggestions with ATRAITER status. The apply task marks
# them ENCOURS inside its chunk transaction, so the mark is never committed: a
# cancel or a crash rolls the chunk back and the suggestions stay ATRAITER for
# an automatic retry. ENCOURS rows can only be left by the old apply task (one
# save per suggestion): inspect them before resetting them to ATRAITER.


def get_suggestions_to_process(use_suggestion_groupe: bool = False):
    from utils.django import django_setup_full

    django_setup_full()
    from data.models.suggestion import Suggestion, SuggestionGroupe, SuggestionStatut

    if use_suggestion_groupe:
        # select_related/prefetch_related the objects read by apply() to avoid
        # one query per group (cohorte, acteurs) and per group suggestion unitaires
        return (
            SuggestionGroupe.objects.select_related(
                "suggestion_cohorte",
                "acteur",
                "revision_acteur",
                "parent_revision_acteur",
            )
            .prefetch_related("suggestion_unitaires")
            .filter(statut=SuggestionStatut.ATRAITER)
        )

    return Suggestion.objects.select_related("suggestion_cohorte").filter(
        statut=SuggestionStatut.ATRAITER
    )


def db_check_suggestion_to_process(use_suggestion_groupe: bool = False, **kwargs):
    suggestions = get_suggestions_to_process(
        use_suggestion_groupe=use_suggestion_groupe
    )
    return suggestions.exists()
