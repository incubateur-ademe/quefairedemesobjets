variable "environment" {
  description = "Deployment environment"
  type        = string
}

variable "prefix" {
  description = "Prefix of the resource names"
  type        = string
}

variable "sentry_token" {
  description = "Sentry auth token with the project:admin scope on our project (Secret Manager)"
  type        = string
  sensitive   = true
}

variable "base_url" {
  description = "API of the beta.gouv.fr Sentry instance"
  type        = string
  default     = "https://sentry.incubateur.net/api/"
}

variable "organization" {
  description = "Slug of the Sentry organization"
  type        = string
  default     = "betagouv"
}

variable "project" {
  description = "Slug of the Sentry project"
  type        = string
  default     = "que-faire-de-mes-objets"
}

variable "rate_limit_window" {
  description = "Rate limit window of the client key, in seconds"
  type        = number
  default     = 60
}

variable "rate_limit_count" {
  description = "Events accepted per window by the client key"
  type        = number
  default     = 300
}

variable "manage_project_settings" {
  description = "Manage the settings shared by every environment (filters, alerts): true in a single environment"
  type        = bool
  default     = false
}

variable "inbound_filters" {
  description = "Inbound data filters to turn on"
  type        = set(string)
  default     = ["browser-extensions", "legacy-browsers", "web-crawlers", "localhost"]
}

variable "alert_environment" {
  description = "Sentry environment of the new issue alert (ENVIRONMENT of the webapp)"
  type        = string
  default     = "production"
}
