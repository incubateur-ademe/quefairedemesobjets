{#
    One table per PostHog insight, built from the generic marts.

    The columns (one per series, one per HogQL column) are read in the warehouse
    when the model is compiled: the upstream models are already built at that
    point in `dbt run`. Adding a series in PostHog therefore adds a column on the
    next run, without changing the code.
#}

{% macro posthog_trends_daily_table(short_id, variante='raw') %}
    {%- set serie_relation = ref('int_posthog_insight_serie') -%}
    {%- set daily_relation = ref('marts_posthog_insight_serie_quotidienne') -%}
    {%- set series = [] -%}
    {%- set has_breakdown = false -%}

    {%- if execute and load_relation(serie_relation) is not none -%}
        {%- set series = run_query(
            "SELECT serie_index, serie_colonne FROM " ~ serie_relation
            ~ " WHERE short_id = '" ~ short_id ~ "' AND variante = '" ~ variante ~ "'"
            ~ " ORDER BY serie_index"
        ).rows -%}
        {%- if load_relation(daily_relation) is not none -%}
            {%- set has_breakdown = run_query(
                "SELECT EXISTS (SELECT 1 FROM " ~ daily_relation
                ~ " WHERE short_id = '" ~ short_id ~ "' AND breakdown_valeur IS NOT NULL)"
            ).columns[0].values()[0] -%}
        {%- endif -%}
    {%- endif %}

SELECT
    jour,
    {%- if has_breakdown %}
    breakdown_valeur,
    {%- endif %}
    {%- for serie in series %}
    MAX(valeur) FILTER (WHERE serie_index = {{ serie[0] }}) AS {{ adapter.quote(serie[1]) }},
    {%- endfor %}
    BOOL_AND(est_complet) AS est_complet,
    MAX(recupere_le) AS recupere_le
FROM {{ daily_relation }}
WHERE short_id = '{{ short_id }}' AND variante = '{{ variante }}'
GROUP BY jour{% if has_breakdown %}, breakdown_valeur{% endif %}
{% endmacro %}


{% macro posthog_snapshot_table(source_key) %}
    {%- set colonne_relation = ref('int_posthog_snapshot_colonne') -%}
    {%- set ligne_relation = ref('marts_posthog_snapshot_ligne') -%}
    {%- set colonnes = [] -%}

    {%- if execute and load_relation(colonne_relation) is not none -%}
        {%- set colonnes = run_query(
            "SELECT colonne_index, colonne_slug, colonne_type_pg FROM " ~ colonne_relation
            ~ " WHERE source_key = '" ~ source_key ~ "' ORDER BY colonne_index"
        ).rows -%}
    {%- endif %}

SELECT
    ligne_index,
    {%- for colonne in colonnes %}
    (ligne ->> {{ colonne[0] - 1 }})::{{ colonne[2] }} AS {{ adapter.quote(colonne[1]) }},
    {%- endfor %}
    recupere_le
FROM {{ ligne_relation }}
WHERE source_key = '{{ source_key }}'
{% endmacro %}
