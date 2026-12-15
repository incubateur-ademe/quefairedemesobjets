-- Insights currently selected (tagged okr in PostHog)
SELECT *
FROM {{ source('posthog', 'posthog_insight') }}
WHERE is_active
