-- All the series of all the OKR insights, per day (long format, for Metabase)
SELECT *
FROM {{ ref('marts_posthog_insight_serie_quotidienne') }}
