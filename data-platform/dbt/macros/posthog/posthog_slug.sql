{% macro posthog_slug(expression) %}
    {#- Readable column name from a PostHog label:
        'Assistant tri réparation réemploi' → 'assistant_tri_reparation_reemploi' -#}
    left(
        trim(
            BOTH '_' FROM regexp_replace(lower(unaccent({{ expression }})), '[^a-z0-9]+', '_', 'g')
        ),
        50
    )
{% endmacro %}
