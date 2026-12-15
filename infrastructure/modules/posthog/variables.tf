variable "environment" {
  description = "Deployment environment"
  type        = string
}

variable "posthog_api_key" {
  description = "PostHog personal API key with the feature_flag:write scope (Secret Manager)"
  type        = string
  sensitive   = true
}

variable "posthog_host" {
  description = "PostHog API host (EU cloud)"
  type        = string
  default     = "https://eu.posthog.com"
}

variable "posthog_project_id" {
  description = "ID of the PostHog project (POSTHOG_STATS_PROJECT_ID of the webapp)"
  type        = string
}

variable "feature_flags" {
  description = "Feature flags by key. filters is the flag's filters object, as the PostHog API returns it."
  type = map(object({
    name                         = string
    active                       = optional(bool, true)
    filters                      = any
    ensure_experience_continuity = optional(bool, false)
    tags                         = optional(set(string), [])
  }))
  default = {}
}
