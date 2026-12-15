SELECT *
FROM {{ source('posthog', 'posthog_insight_result_raw') }}
