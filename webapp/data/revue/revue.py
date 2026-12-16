"""Screen 2: review of a cohorte, views « Groupes » and « Lignes ».

Both views share the same filters, with the same labels. A field targets either
the groupe (and its acteur) or the ligne de suggestion:
- in the Groupes view, a condition on the ligne keeps the groupes having at least
  one ligne matching it (two ET conditions may match two different lignes);
- in the Lignes view, a condition on the groupe applies to the groupe of the ligne.
Lignes are rows of SuggestionUnitaire grouped by (groupe, champs), and by acteur
(`TARGET`) when the groupe gathers several acteurs (ReviewPolicy.lignes_by_acteur).
"""

from typing import Literal

from data.models.suggestion import (
    SuggestionCohorte,
    SuggestionGroupe,
    SuggestionStatut,
    SuggestionUnitaire,
)
from data.revue.errors import RevueApiError
from data.revue.filters import (
    FieldRegistry,
    FieldSpec,
    FilterContext,
    JsonFieldSpec,
    _Compiler,
    apply_filter,
    filter_error,
    registry_metadata,
)
from data.revue.lignes import ACTEUR, ORDERED_FIELDS, ordered_champs
from data.revue.policies import PARENT, REVISION, get_policy
from django.db.models import (
    BooleanField,
    Case,
    CharField,
    Count,
    Exists,
    Expression,
    ExpressionWrapper,
    F,
    Func,
    IntegerField,
    Max,
    Min,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    TextField,
    Value,
    When,
)
from django.db.models.functions import Cast, Coalesce, Concat

Vue = Literal["groupes", "lignes"]
Afficher = Literal["avalider", "tout"]

PAGE_SIZE_MAX = {"groupes": 200, "lignes": 1000}

STATUT_CHOICES = tuple(SuggestionStatut.choices)
COLONNES = {"correction": REVISION, "parent": PARENT}


# --- Lignes par acteur ---

AVALIDER = SuggestionStatut.AVALIDER
ATRAITER = SuggestionStatut.ATRAITER
REJETEE = SuggestionStatut.REJETEE
# Acteur targeted by a SU (same order as `lignes.target_of`)
TARGET = Coalesce(
    F("acteur_id"),
    F("revision_acteur_id"),
    F("parent_revision_acteur_id"),
    Value(""),
    output_field=CharField(),
)
OUTER_TARGET = Coalesce(
    OuterRef("acteur_id"),
    OuterRef("revision_acteur_id"),
    OuterRef("parent_revision_acteur_id"),
    Value(""),
    output_field=CharField(),
)


def is_by_acteur(cohorte: SuggestionCohorte) -> bool:
    return get_policy(cohorte.type_action).lignes_by_acteur


def same_ligne_sus(by_acteur: bool) -> QuerySet[SuggestionUnitaire]:
    """SuggestionUnitaire of the ligne of the outer SU row."""
    sus = SuggestionUnitaire.objects.filter(
        suggestion_groupe_id=OuterRef("suggestion_groupe_id"),
        champs=OuterRef("champs"),
    )
    if by_acteur:
        sus = sus.alias(_target=TARGET).filter(_target=OUTER_TARGET)
    return sus


# --- Contexts of the two views ---


def _sus_of(context_view: Vue, by_acteur: bool = False) -> QuerySet:
    """SuggestionUnitaire of the outer row: of the groupe, or of the ligne."""
    if context_view == "groupes":
        return SuggestionUnitaire.objects.filter(suggestion_groupe_id=OuterRef("pk"))
    return same_ligne_sus(by_acteur)


def filter_context(vue: Vue, by_acteur: bool = False) -> FilterContext:
    def ligne(q: Q, annotations: dict) -> Q:
        return Q(Exists(_sus_of(vue, by_acteur).alias(**annotations).filter(q)))

    if vue == "groupes":
        return FilterContext(
            prefix="", groupe_ref="pk", related={"ligne": ligne}, by_acteur=by_acteur
        )
    return FilterContext(
        prefix="suggestion_groupe__",
        groupe_ref="suggestion_groupe_id",
        related={"ligne": ligne},
        by_acteur=by_acteur,
    )


def _vue_of(context: FilterContext) -> Vue:
    return "groupes" if context.groupe_ref == "pk" else "lignes"


# --- Ligne statut (derived) ---


def ligne_statut_q(vue: Vue, statut: str, prefix: str, by_acteur: bool = False) -> Q:
    """Rows (groupes: having at least one ligne / lignes) whose ligne statut is…

    A ligne is refused when all its SU are refused (or its groupe is); the SU of
    a ligne share their statut, so in the Groupes view a refused SU is a refused
    ligne."""
    groupe_statut = f"{prefix}statut"
    sus = _sus_of(vue, by_acteur)
    not_refused = Q(Exists(sus.exclude(statut=REJETEE)))
    if statut == REJETEE:
        if vue == "groupes":
            return Q(**{groupe_statut: REJETEE}) | Q(Exists(sus.filter(statut=REJETEE)))
        return Q(**{groupe_statut: REJETEE}) | ~not_refused
    if statut == AVALIDER:
        return Q(**{groupe_statut: AVALIDER}) & Q(
            Exists(sus.exclude(statut__in=[ATRAITER, REJETEE]))
        )
    if statut == ATRAITER:
        if vue == "groupes":
            # A ligne all of whose SU are validated
            fully_validated = SuggestionUnitaire.objects.filter(
                suggestion_groupe_id=OuterRef("pk"), statut=ATRAITER
            ).exclude(Exists(same_ligne_sus(by_acteur).exclude(statut=ATRAITER)))
            validated_ligne = Q(Exists(fully_validated))
        else:
            validated_ligne = ~Q(Exists(sus.exclude(statut=ATRAITER)))
        return (Q(**{groupe_statut: ATRAITER}) & not_refused) | (
            Q(**{groupe_statut: AVALIDER}) & validated_ligne
        )
    return Q(**{groupe_statut: statut}) & not_refused


def _ligne_statut_builder(context: FilterContext, spec, operator, value) -> Q:
    allowed = [choice for choice, _ in STATUT_CHOICES]
    values = value if operator == "in" else [value]
    if (
        not isinstance(values, list)
        or not values
        or any(item not in allowed for item in values)
    ):
        raise filter_error(f"Valeur inconnue pour « {spec.label} » : {value}")
    if operator == "neq":
        values = [item for item in allowed if item != value]
    vue = _vue_of(context)
    q = Q(pk__in=[])
    for item in values:
        q |= ligne_statut_q(vue, item, context.prefix, context.by_acteur)
    return q


def _colonne_builder(context: FilterContext, spec, operator, value) -> Q:
    values = value if operator == "in" else [value]
    if not isinstance(values, list) or any(item not in COLONNES for item in values):
        raise filter_error(f"Valeur inconnue pour « {spec.label} » : {value}")
    has = Q(pk__in=[])
    for item in values:
        has |= Q(suggestion_modele=COLONNES[item])
    q = context.related["ligne"](has, {})
    return ~q if operator == "neq" else q


# --- Expressions ---


def _valeurs_text():
    return Func(
        F("valeurs"), Value(" | "), function="array_to_string", output_field=TextField()
    )


def _acteur_field(champ: str):
    """Field of the acteur, or value suggested by the source when the acteur does
    not exist yet (AJOUT)."""

    def expression(context: FilterContext):
        suggested = SuggestionUnitaire.objects.filter(
            suggestion_groupe_id=OuterRef(context.groupe_ref),
            suggestion_modele=ACTEUR,
            champs=[champ],
        ).values("valeurs__0")[:1]
        return Coalesce(
            Cast(F(f"{context.prefix}acteur__{champ}"), CharField()),
            Subquery(suggested, output_field=CharField()),
        )

    return expression


def _is_set(path: str):
    return ExpressionWrapper(
        Q(**{f"{path}__isnull": False}), output_field=BooleanField()
    )


def _nb_lignes(context: FilterContext):
    lignes = (
        SuggestionUnitaire.objects.filter(
            suggestion_groupe_id=OuterRef(context.groupe_ref)
        )
        .order_by()
        .values("suggestion_groupe_id")
        .annotate(
            n=(
                Count(ligne_key_expression(context.by_acteur), distinct=True)
                if context.by_acteur
                else Count("champs", distinct=True)
            )
        )
        .values("n")
    )
    return Coalesce(Subquery(lignes), 0)


class ActeurValueMatches(Expression):
    """Whether the current value of the acteur, for one of the champs of the ligne,
    matches a text comparison (case and accent insensitive).

    The acteur row is read as JSON (`to_jsonb`), its fields being named like the
    champs of the suggestions. Only usable on SuggestionUnitaire rows."""

    output_field = BooleanField()
    conditional = True
    COMPARISONS = {
        "eq": "= unaccent(lower(%s))",
        "icontains": "LIKE '%%' || unaccent(lower(%s)) || '%%'",
        "startswith": "LIKE unaccent(lower(%s)) || '%%'",
    }

    def __init__(self, comparison: str, value: str = "", champs=None, acteur=None):
        super().__init__()
        self.comparison = comparison
        self.value = value
        self.champs = champs if champs is not None else F("champs")
        self.acteur = (
            acteur if acteur is not None else F("suggestion_groupe__acteur_id")
        )

    def get_source_expressions(self):
        return [self.champs, self.acteur]

    def set_source_expressions(self, expressions):
        self.champs, self.acteur = expressions

    def as_sql(self, compiler, connection):
        champs_sql, champs_params = compiler.compile(self.champs)
        acteur_sql, acteur_params = compiler.compile(self.acteur)
        current = "unaccent(lower(_acteur_json ->> _champ))"
        if self.comparison == "is_empty":
            condition, params = f"coalesce({current}, '') = ''", []
        else:
            comparison = self.COMPARISONS[self.comparison]
            condition = f"{current} {comparison}"
            params = [_escape_like(self.value) if "LIKE" in comparison else self.value]
        sql = (
            "EXISTS (SELECT 1 FROM qfdmo_acteur _acteur"
            " CROSS JOIN LATERAL to_jsonb(_acteur) AS _acteur_json"
            f" CROSS JOIN LATERAL unnest({champs_sql}) AS _champ"
            f" WHERE _acteur.identifiant_unique = {acteur_sql} AND {condition})"
        )
        return sql, (*champs_params, *acteur_params, *params)


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _acteur_value_builder(context: FilterContext, spec, operator, value) -> Q:
    """Current value of the acteur (Acteur importé, before the suggestion): the
    acteur of the groupe, or the acteur of the ligne (lignes par acteur)."""
    acteur = TARGET if context.by_acteur else None
    if operator in ("is_empty", "is_not_empty"):
        q = context.related["ligne"](
            Q(ActeurValueMatches("is_empty", acteur=acteur)), {}
        )
        return q if operator == "is_empty" else ~q
    values = value if operator == "in" else [value]
    if (
        not isinstance(values, list)
        or not values
        or not all(isinstance(item, str) for item in values)
    ):
        raise filter_error(f"Valeur texte attendue pour « {spec.label} »")
    comparison = "eq" if operator in ("eq", "neq", "in") else operator
    q = Q(pk__in=[])
    for item in values:
        q |= context.related["ligne"](
            Q(ActeurValueMatches(comparison, item, acteur=acteur)), {}
        )
    return ~q if operator == "neq" else q


# --- Registry ---


def cohorte_sus(cohorte: SuggestionCohorte) -> QuerySet[SuggestionUnitaire]:
    """SuggestionUnitaire of the cohorte.

    The groupes of a cohorte are created together, so their ids are (almost)
    contiguous: bounding `suggestion_groupe_id` by them changes nothing to the
    rows but lets PostgreSQL scan only that range of the index on the SU, instead
    of the whole table (or of the index from the first groupe of all cohortes)."""
    bounds = _groupe_id_bounds(cohorte)
    if bounds is None:
        return SuggestionUnitaire.objects.none()
    low, high = bounds
    return SuggestionUnitaire.objects.filter(
        suggestion_groupe_id__gte=low,
        suggestion_groupe_id__lte=high,
        suggestion_groupe__suggestion_cohorte=cohorte,
    )


def _groupe_id_bounds(cohorte: SuggestionCohorte) -> tuple[int, int] | None:
    """Lowest and highest groupe id of the cohorte, kept on the instance (once
    per request). Grouped by statut: an index-only scan of (cohorte, statut, id),
    where a plain MIN / MAX walks the primary key of every groupe."""
    if not hasattr(cohorte, "_groupe_id_bounds"):
        rows = list(
            cohorte.suggestion_groupes.order_by()
            .values("statut")
            .annotate(low=Min("id"), high=Max("id"))
        )
        cohorte._groupe_id_bounds = (
            (min(r["low"] for r in rows), max(r["high"] for r in rows))
            if rows
            else None
        )
    return cohorte._groupe_id_bounds


def review_registry(cohorte: SuggestionCohorte) -> FieldRegistry:
    tuples = ordered_champs(
        tuple(champs)
        for champs in cohorte_sus(cohorte).values_list("champs", flat=True).distinct()
    )
    champ_choices = tuple(
        (champ, champ) for champ in sorted({champ for t in tuples for champ in t})
    )

    return FieldRegistry(
        fields=(
            # Groupe et acteur
            FieldSpec("groupe.id", "Id du groupe", "number", "groupe", path="id"),
            FieldSpec(
                "groupe.statut",
                "Statut du groupe",
                "choice",
                "groupe",
                path="statut",
                choices=STATUT_CHOICES,
            ),
            FieldSpec(
                "groupe.a_parent",
                "Le groupe a un parent",
                "bool",
                "groupe",
                expression=lambda c: _is_set(f"{c.prefix}parent_revision_acteur_id"),
            ),
            FieldSpec(
                "groupe.a_correction",
                "Le groupe a une correction existante",
                "bool",
                "groupe",
                expression=lambda c: _is_set(f"{c.prefix}revision_acteur_id"),
            ),
            FieldSpec(
                "groupe.nb_lignes",
                "Nombre de lignes du groupe",
                "number",
                "groupe",
                expression=_nb_lignes,
            ),
            *(
                FieldSpec(
                    f"acteur.{champ}",
                    label,
                    "text",
                    "groupe",
                    expression=_acteur_field(champ),
                )
                for champ, label in (
                    ("nom", "Nom de l'acteur"),
                    ("identifiant_unique", "identifiant_unique de l'acteur"),
                    ("identifiant_externe", "identifiant_externe de l'acteur"),
                    ("ville", "Ville de l'acteur"),
                )
            ),
            # Ligne de suggestion
            FieldSpec(
                "ligne.champ",
                "Champ modifié par la ligne",
                "choice",
                "ligne",
                choices=champ_choices,
                builder=_champ_builder,
            ),
            FieldSpec(
                "ligne.statut",
                "Statut de la ligne",
                "choice",
                "ligne",
                choices=STATUT_CHOICES,
                builder=_ligne_statut_builder,
            ),
            *(
                FieldSpec(
                    key,
                    label,
                    "text",
                    "ligne",
                    builder=_valeurs_builder(modele),
                )
                for key, label, modele in (
                    (
                        "ligne.valeur_source",
                        "Valeur suggérée par la source (Acteur importé)",
                        ACTEUR,
                    ),
                    (
                        "ligne.valeur_correction",
                        "Valeur proposée en correction",
                        REVISION,
                    ),
                    ("ligne.valeur_parent", "Valeur proposée sur le parent", PARENT),
                )
            ),
            FieldSpec(
                "ligne.valeur_actuelle",
                "Valeur actuelle de l'acteur (avant la suggestion)",
                "text",
                "ligne",
                builder=_acteur_value_builder,
            ),
            FieldSpec(
                "ligne.colonne",
                "Colonne portant une proposition",
                "choice",
                "ligne",
                choices=(("correction", "Correction"), ("parent", "Parent")),
                builder=_colonne_builder,
            ),
        ),
        json_fields=(
            JsonFieldSpec("contexte", "Contexte du groupe", "groupe", path="contexte"),
        ),
    )


def _champ_builder(context: FilterContext, spec, operator, value) -> Q:
    values = value if operator == "in" else [value]
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        raise filter_error(f"Nom de champ attendu pour « {spec.label} »")
    q = Q(pk__in=[])
    for item in values:
        q |= Q(champs__contains=[item])
    wrapped = context.related["ligne"](q, {})
    return ~wrapped if operator == "neq" else wrapped


def _valeurs_builder(modele: str):
    """Value of the SU of a column (all champs of the ligne, joined with « | »)."""

    def builder(context: FilterContext, spec, operator, value) -> Q:
        if operator in ("is_empty", "is_not_empty"):
            has = context.related["ligne"](Q(suggestion_modele=modele), {})
            return ~has if operator == "is_empty" else has
        # Same (unaccent, case insensitive) text comparisons as the other fields
        q = _Compiler._text(spec, "valeurs_texte", operator, value)
        return context.related["ligne"](
            Q(suggestion_modele=modele) & q, {"valeurs_texte": _valeurs_text()}
        )

    return builder


# --- Querysets ---


def review_filter_metadata(cohorte: SuggestionCohorte) -> list[dict]:
    keys = (
        cohorte.suggestion_groupes.annotate(
            json_type=Func(
                "contexte", function="jsonb_typeof", output_field=TextField()
            )
        )
        .filter(json_type="object")
        .annotate(
            key=Func("contexte", function="jsonb_object_keys", output_field=TextField())
        )
        .values_list("key", flat=True)
        .distinct()
        .order_by("key")
    )
    return registry_metadata(review_registry(cohorte), {"contexte": list(keys)})


def _tuples_q(tuples: list[list[str]], vue: Vue) -> Q:
    if not tuples:
        return Q()
    if vue == "groupes":
        return Q(
            Exists(
                SuggestionUnitaire.objects.filter(
                    suggestion_groupe_id=OuterRef("pk"), champs__in=tuples
                )
            )
        )
    return Q(champs__in=tuples)


def filtered_groupes(
    cohorte: SuggestionCohorte,
    filtre: dict | None,
    tuples: list[list[str]],
    afficher: Afficher | None,
    registry: FieldRegistry | None = None,
) -> QuerySet[SuggestionGroupe]:
    if filtre and registry is None:
        registry = review_registry(cohorte)
    queryset = apply_filter(
        cohorte.suggestion_groupes.all(),
        filtre,
        registry,
        filter_context("groupes", is_by_acteur(cohorte)),
    ).filter(_tuples_q(tuples, "groupes"))
    if afficher == "avalider":
        queryset = queryset.filter(statut=SuggestionStatut.AVALIDER)
    return queryset


def filtered_ligne_rows(
    cohorte: SuggestionCohorte,
    filtre: dict | None,
    tuples: list[list[str]],
    afficher: Afficher | None,
    registry: FieldRegistry | None = None,
) -> QuerySet[SuggestionUnitaire]:
    """SuggestionUnitaire rows of the lignes matching the filter: every SU of a
    ligne matches or not, since conditions only depend on (groupe, [acteur,]
    champs)."""
    if filtre and registry is None:
        registry = review_registry(cohorte)
    by_acteur = is_by_acteur(cohorte)
    queryset = apply_filter(
        cohorte_sus(cohorte),
        filtre,
        registry,
        filter_context("lignes", by_acteur),
    ).filter(_tuples_q(tuples, "lignes"))
    if afficher == "avalider":
        queryset = queryset.filter(
            ligne_statut_q("lignes", AVALIDER, "suggestion_groupe__", by_acteur)
        )
    return queryset


def lignes_page(
    cohorte: SuggestionCohorte,
    filtre: dict | None,
    tuples: list[list[str]],
    afficher: Afficher | None,
    page: int,
    page_size: int,
) -> tuple[list[tuple[int, str | None, list[str]]], int]:
    """(groupe id, target, champs) of the lignes of a page, ordered by groupe (then
    acteur) then as the admin orders the champs, and the total number of lignes.
    The target is None when the groupe is a single acteur."""
    order = Case(
        *(
            When(champs=list(fields), then=Value(i))
            for i, fields in enumerate(ORDERED_FIELDS)
        ),
        default=Value(len(ORDERED_FIELDS)),
        output_field=IntegerField(),
    )
    by_acteur = is_by_acteur(cohorte)
    distinct_lignes = (
        filtered_ligne_rows(cohorte, filtre, tuples, afficher)
        .order_by()
        .annotate(target=TARGET if by_acteur else Value("", output_field=CharField()))
        .values("suggestion_groupe_id", "target", "champs")
        .distinct()
    )
    # Counted without the rank of the champs, which only orders the page
    total = distinct_lignes.count()
    lignes = distinct_lignes.annotate(rang=order).order_by(
        "suggestion_groupe_id", "target", "rang", "champs"
    )
    offset = (page - 1) * page_size
    keys = [
        (
            row["suggestion_groupe_id"],
            row["target"] if by_acteur else None,
            row["champs"],
        )
        for row in lignes[offset : offset + page_size]
    ]
    return keys, total


def ligne_key_expression(by_acteur: bool = False):
    """`lignes.ligne_key` in SQL, on SuggestionUnitaire rows."""
    return Concat(
        Cast("suggestion_groupe_id", TextField()),
        Value(":"),
        *((TARGET, Value(":")) if by_acteur else ()),
        Func(
            F("champs"),
            Value(","),
            function="array_to_string",
            output_field=TextField(),
        ),
        output_field=TextField(),
    )


def _add_lignes(counts: dict[str, int], row: dict) -> None:
    """Adds to `counts` the lignes of a group of rows of a same groupe statut, by
    their (derived) statut: the SU of a ligne share their statut."""
    groupe_statut = row["suggestion_groupe__statut"]
    if groupe_statut == AVALIDER:
        counts[AVALIDER] += row["open"]
        counts[REJETEE] += row["refused"]
        counts[ATRAITER] += row["total"] - row["open"] - row["refused"]
    elif groupe_statut == REJETEE:
        counts[REJETEE] += row["total"]
    else:
        counts[REJETEE] += row["refused"]
        counts[groupe_statut] += row["total"] - row["refused"]


def _lignes_by_champs(
    cohorte: SuggestionCohorte, by_acteur: bool, avalider_only: bool = False
) -> list[dict]:
    """The SU of the cohorte in one pass, by (champs, statut of the groupe): its
    lignes (all, still open, refused) and its groupes. A ligne has one champs and a
    groupe one statut, so these counts add up across rows. Within a champs, a ligne
    is its groupe (and its acteur, lignes by acteur): no text key to build."""
    key = (
        Concat(
            Cast("suggestion_groupe_id", TextField()),
            Value(":"),
            TARGET,
            output_field=TextField(),
        )
        if by_acteur
        else F("suggestion_groupe_id")
    )
    rows = cohorte_sus(cohorte)
    if avalider_only:
        rows = rows.filter(suggestion_groupe__statut=AVALIDER)
    return list(
        rows.order_by()
        .values("champs", "suggestion_groupe__statut")
        .annotate(
            total=Count(key, distinct=True),
            open=Count(key, distinct=True, filter=~Q(statut__in=[ATRAITER, REJETEE])),
            refused=Count(key, distinct=True, filter=Q(statut=REJETEE)),
            groupes=Count("suggestion_groupe_id", distinct=True),
        )
    )


def _shown(row: dict, vue: Vue, afficher: Afficher | None) -> int:
    """Elements of the view in a row of `_lignes_by_champs`, for « afficher »."""
    if afficher == "avalider":
        if row["suggestion_groupe__statut"] != AVALIDER:
            return 0
        return row["groupes"] if vue == "groupes" else row["open"]
    return row["groupes"] if vue == "groupes" else row["total"]


def stats(
    cohorte: SuggestionCohorte,
    vue: Vue,
    filtre: dict | None,
    tuples: list[list[str]],
    afficher: Afficher | None,
) -> dict:
    """Counters of the header (unit of the view, all statuts, on the whole
    cohorte: neither the filter, the tuples nor « afficher » change them), size of
    each view, and counts per tuple.

    Without filter, the lignes are counted in a single pass over the SU of the
    cohorte (`_lignes_by_champs`), the rest is derived from it."""
    by_acteur = is_by_acteur(cohorte)
    rows = []
    if vue == "lignes":
        # The counters of the header need every ligne
        rows = _lignes_by_champs(cohorte, by_acteur)
    elif not filtre:
        rows = _lignes_by_champs(cohorte, by_acteur, afficher == "avalider")
    counts = {statut: 0 for statut in SuggestionStatut.values}
    if vue == "groupes":
        for row in (
            cohorte.suggestion_groupes.order_by()
            .values("statut")
            .annotate(n=Count("id"))
        ):
            counts[row["statut"]] = row["n"]
    else:
        for row in rows:
            _add_lignes(counts, row)

    registry = review_registry(cohorte) if filtre else None
    nb_groupes = filtered_groupes(cohorte, filtre, tuples, afficher, registry).count()
    if filtre:
        nb_lignes, by_tuple = _filtered_counts(
            cohorte, vue, filtre, tuples, afficher, registry, by_acteur
        )
    else:
        by_tuple: dict[tuple[str, ...], int] = {}
        lignes_by_tuple: dict[tuple[str, ...], int] = {}
        for row in rows:
            champs = tuple(row["champs"])
            by_tuple[champs] = by_tuple.get(champs, 0) + _shown(row, vue, afficher)
            lignes_by_tuple[champs] = lignes_by_tuple.get(champs, 0) + _shown(
                row, "lignes", afficher
            )
        wanted = {tuple(champs) for champs in tuples}
        nb_lignes = sum(
            n for champs, n in lignes_by_tuple.items() if not wanted or champs in wanted
        )
        by_tuple = {champs: n for champs, n in by_tuple.items() if n}
    return {
        "compteurs": counts,
        "totaux_vues": {"groupes": nb_groupes, "lignes": nb_lignes},
        "tuples": [
            {"champs": list(champs), "count": by_tuple[champs]}
            for champs in ordered_champs(by_tuple)
        ],
    }


def _filtered_counts(
    cohorte: SuggestionCohorte,
    vue: Vue,
    filtre: dict,
    tuples: list[list[str]],
    afficher: Afficher | None,
    registry: FieldRegistry,
    by_acteur: bool,
) -> tuple[int, dict[tuple[str, ...], int]]:
    """Size of the Lignes view and counts per tuple, under an advanced filter."""
    key = ligne_key_expression(by_acteur)
    nb_lignes = (
        filtered_ligne_rows(cohorte, filtre, tuples, afficher, registry)
        .order_by()
        .aggregate(n=Count(key, distinct=True))["n"]
    )
    if vue == "groupes":
        tuple_counts = (
            SuggestionUnitaire.objects.filter(
                suggestion_groupe__in=filtered_groupes(
                    cohorte, filtre, [], afficher, registry
                )
            )
            .order_by()
            .values("champs")
            .annotate(n=Count("suggestion_groupe_id", distinct=True))
        )
    else:
        tuple_counts = (
            filtered_ligne_rows(cohorte, filtre, [], afficher, registry)
            .order_by()
            .values("champs")
            .annotate(n=Count(key, distinct=True))
        )
    return nb_lignes, {tuple(row["champs"]): row["n"] for row in tuple_counts}


# Tuple of the lignes without champ (cluster: parent to delete)
EMPTY_TUPLE = "-"


def parse_tuples(raw: list[str]) -> list[list[str]]:
    tuples = [[] if item == EMPTY_TUPLE else item.split(",") for item in raw if item]
    if any(not all(tuples_item) for tuples_item in tuples):
        raise RevueApiError(422, "invalid_tuples", "Tuple de champs invalide")
    return tuples
