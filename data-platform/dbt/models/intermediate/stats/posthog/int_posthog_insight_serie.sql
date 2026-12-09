-- Series of each trends insight, named from the definition in the catalog:
-- - "raw" variant: the series of the query (custom_name, else name/event);
-- - "displayed" variant: the formulas (formulaNodes), in the order PostHog
--   returns them.
WITH insight AS (
    SELECT
        short_id,
        query -> 'source' AS source
    FROM {{ ref('base_posthog_insight') }}
    WHERE query_kind = 'TrendsQuery'
),

serie AS (
    SELECT
        insight.short_id,
        'raw'      AS variante,
        s.ord::int AS serie_index,
        COALESCE(
            NULLIF(s.serie ->> 'custom_name', ''),
            NULLIF(s.serie ->> 'name', ''),
            NULLIF(s.serie ->> 'event', ''),
            'serie ' || s.ord
        )          AS serie_nom
    FROM insight
    CROSS JOIN
        LATERAL JSONB_ARRAY_ELEMENTS(
            COALESCE(insight.source -> 'series', '[]'::jsonb)
        ) WITH ORDINALITY AS s (serie, ord)

    UNION ALL

    SELECT
        insight.short_id,
        'displayed' AS variante,
        f.ord::int  AS serie_index,
        COALESCE(
            NULLIF(f.formule ->> 'custom_name', ''),
            NULLIF(f.formule ->> 'formula', ''),
            'formule ' || f.ord
        )           AS serie_nom
    FROM insight
    CROSS JOIN LATERAL JSONB_ARRAY_ELEMENTS(
        COALESCE(
            insight.source -> 'trendsFilter' -> 'formulaNodes', '[]'::jsonb
        )
    ) WITH ORDINALITY AS f (formule, ord)
),

slug AS (
    SELECT
        *,
        {{ posthog_slug('serie_nom') }} AS slug
    FROM serie
)

SELECT
    short_id,
    variante,
    serie_index,
    serie_nom,
    -- column name in the per-insight tables: unique within the insight,
    -- never empty, never equal to a technical column
    CASE
        WHEN slug = '' THEN 'serie_' || serie_index
        WHEN slug IN ('jour', 'breakdown_valeur', 'est_complet', 'recupere_le')
            THEN slug || '_' || serie_index
        WHEN COUNT(*) OVER (PARTITION BY short_id, variante, slug) > 1
            THEN slug || '_' || serie_index
        ELSE slug
    END AS serie_colonne
FROM slug
