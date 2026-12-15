-- Points (series × day) of all the fetches of the trends insights.
-- Only the fetches done with the current query definition are kept
-- (query_hash of the state): after a change in PostHog, the old series
-- are left out. One point can come from several fetches: the dedup is
-- done in the marts.
SELECT
    r.source_key                                       AS short_id,
    r.interval,
    r.variant                                          AS variante,
    d.jour::date                                       AS jour,
    r.fetched_at                                       AS recupere_le,
    -- with breakdowns, PostHog returns one result per series × value:
    -- action.order (0-based) gives the series. The formulas ("displayed")
    -- follow the order of the formulaNodes.
    CASE
        WHEN r.variant = 'displayed' THEN s.ord::int
        ELSE COALESCE((s.resultat -> 'action' ->> 'order')::int + 1, s.ord::int)
    END                                                AS serie_index,
    s.resultat ->> 'breakdown_value'                   AS breakdown_valeur,
    (s.resultat -> 'data' ->> (d.i::int - 1))::numeric AS valeur,
    COALESCE(r.timezone, 'Europe/Paris')               AS fuseau_horaire
FROM {{ ref('base_posthog_insight_result_raw') }} AS r
INNER JOIN {{ ref('base_posthog_insight_sync_state') }} AS st
    ON
        r.source_key = st.short_id
        AND r.interval = st.interval
        AND r.variant = st.variant
        AND r.query_hash = st.query_hash
CROSS JOIN
    LATERAL JSONB_ARRAY_ELEMENTS(r.response -> 'results')
    WITH ORDINALITY AS s (resultat, ord)
CROSS JOIN
    LATERAL JSONB_ARRAY_ELEMENTS_TEXT(s.resultat -> 'days')
    WITH ORDINALITY AS d (jour, i)
WHERE
    r.source_type = 'insight'
    AND r.mode = 'trends_incremental'
