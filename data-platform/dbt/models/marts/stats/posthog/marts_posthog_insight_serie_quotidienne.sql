-- Daily value of each series of each trends insight (long format).
-- One point is fetched again on several runs (lookback): the most recent fetch
-- wins, which fixes the incomplete days.
WITH point AS (
    SELECT DISTINCT ON (
        short_id, variante, serie_index, breakdown_valeur, jour
    ) *
    FROM {{ ref('int_posthog_trends_point') }}
    WHERE interval = 'day'
    ORDER BY
        short_id ASC,
        variante ASC,
        serie_index ASC,
        breakdown_valeur ASC,
        jour ASC,
        recupere_le DESC
)

SELECT
    point.short_id,
    insight.name
        AS insight_nom,
    point.variante,
    point.serie_index,
    point.breakdown_valeur,
    point.jour,
    point.valeur,
    point.recupere_le,
    COALESCE(serie.serie_nom, 'serie ' || point.serie_index)
        AS serie_nom,
    COALESCE(serie.serie_colonne, 'serie_' || point.serie_index)
        AS serie_colonne,
    -- the day of the fetch (and the ones after) may still be incomplete
    point.jour
    < (point.recupere_le AT TIME ZONE point.fuseau_horaire)::date AS est_complet
FROM point
INNER JOIN {{ ref('base_posthog_insight') }} AS insight
    ON point.short_id = insight.short_id
LEFT JOIN {{ ref('int_posthog_insight_serie') }} AS serie
    ON
        point.short_id = serie.short_id
        AND point.variante = serie.variante
        AND point.serie_index = serie.serie_index
