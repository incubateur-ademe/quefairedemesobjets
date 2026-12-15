-- Latest snapshot of each HogQL insight / PostHog table
SELECT DISTINCT ON (r.source_type, r.source_key)
    r.source_type,
    r.source_key,
    r.response,
    r.fetched_at                   AS recupere_le,
    COALESCE(i.name, r.source_key) AS nom
FROM {{ ref('base_posthog_insight_result_raw') }} AS r
LEFT JOIN {{ ref('base_posthog_insight') }} AS i
    ON r.source_type = 'insight' AND r.source_key = i.short_id
WHERE
    r.mode = 'snapshot'
    -- insights no longer tagged are left out, the tables are kept
    AND (r.source_type = 'table' OR i.short_id IS NOT NULL)
ORDER BY r.source_type ASC, r.source_key ASC, r.fetched_at DESC
