-- Rows of the latest snapshot of each HogQL insight / PostHog table.
-- ligne = JSON array of the values, in the order of
-- int_posthog_snapshot_colonne.
SELECT
    snap.source_type,
    snap.source_key,
    snap.nom,
    l.ord::int AS ligne_index,
    l.ligne,
    snap.recupere_le
FROM {{ ref('int_posthog_snapshot_dernier') }} AS snap
CROSS JOIN
    LATERAL jsonb_array_elements(snap.response -> 'results')
    WITH ORDINALITY AS l (ligne, ord)
