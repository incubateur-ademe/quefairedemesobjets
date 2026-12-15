-- Columns of the latest snapshot, with the Postgres type matching the
-- ClickHouse type returned by PostHog (response.types = [[name, type], ...])
WITH colonne AS (
    SELECT
        snap.source_type,
        snap.source_key,
        c.ord::int      AS colonne_index,
        c.colonne ->> 0 AS colonne_nom,
        c.colonne ->> 1 AS colonne_type_posthog,
        -- Nullable(X) / LowCardinality(X) → X
        regexp_replace(
            regexp_replace(c.colonne ->> 1, '^Nullable\((.*)\)$', '\1'),
            '^LowCardinality\((.*)\)$', '\1'
        )               AS type_base
    FROM {{ ref('int_posthog_snapshot_dernier') }} AS snap
    CROSS JOIN
        LATERAL jsonb_array_elements(snap.response -> 'types')
        WITH ORDINALITY AS c (colonne, ord)
),

slug AS (
    SELECT
        *,
        {{ posthog_slug('colonne_nom') }} AS slug
    FROM colonne
)

SELECT
    source_type,
    source_key,
    colonne_index,
    colonne_nom,
    colonne_type_posthog,
    CASE
        WHEN type_base ~ '^(UInt64|U?Int128|U?Int256)$' THEN 'numeric'
        WHEN type_base ~ '^U?Int(8|16|32|64)$' THEN 'bigint'
        WHEN type_base ~ '^(Float|Decimal)' THEN 'double precision'
        WHEN type_base ~ '^Date(32)?$' THEN 'date'
        WHEN type_base ~ '^DateTime' THEN 'timestamptz'
        WHEN type_base ~ '^Bool' THEN 'boolean'
        ELSE 'text'
    END AS colonne_type_pg,
    CASE
        WHEN slug = '' THEN 'colonne_' || colonne_index
        WHEN
            slug IN ('ligne_index', 'recupere_le')
            THEN slug || '_' || colonne_index
        WHEN count(*) OVER (PARTITION BY source_type, source_key, slug) > 1
            THEN slug || '_' || colonne_index
        ELSE slug
    END AS colonne_slug
FROM slug
