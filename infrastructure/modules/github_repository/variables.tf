variable "environment" {
  description = "Deployment environment of the stack"
  type        = string
}

variable "github_token" {
  description = "Fine-grained token on the repository: Administration, Environments and Secrets, read and write (Secret Manager)"
  type        = string
  sensitive   = true
}

variable "owner" {
  description = "Owner of the repository"
  type        = string
  default     = "incubateur-ademe"
}

variable "repository" {
  description = "Name of the repository"
  type        = string
  default     = "quefairedemesobjets"
}

variable "environments" {
  description = "Deployment environments. deployment_refs restricts the branches or tags that may deploy (none: any)."
  type = map(object({
    can_admins_bypass = optional(bool, true)
    deployment_refs = optional(list(object({
      type    = string # branch or tag
      pattern = string
    })), [])
  }))
}

variable "preprod_db_webapp_dsn" {
  description = "DSN of the preprod webapp database, for PREPROD_DB_WEBAPP_DSN"
  type        = string
  sensitive   = true
}
