output "feature_flag_ids" {
  description = "PostHog IDs of the managed feature flags, by key"
  value       = { for key, flag in posthog_feature_flag.this : key => flag.id }
}
