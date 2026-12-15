SELECT *
FROM {{ source('posthog', 'posthog_insight_sync_state') }}
