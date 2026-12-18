variable "environment" {
  description = "Environnement de déploiement"
  type        = string
}

variable "prefix" {
  description = "Prefix for the resources"
  type        = string
}

variable "metabase_registry_image" {
  description = "Image Docker Metabase (sans tag)"
  type        = string
  default     = "metabase/metabase"
}

variable "tag_docker" {
  description = "Tag Docker de l'image Metabase"
  type        = string
  default     = "v0.64.4.x"
}

variable "metabase_cpu_limit" {
  description = "CPU du container Metabase (millicores)"
  type        = number
}

variable "metabase_memory_limit" {
  description = "Mémoire du container Metabase (Mo)"
  type        = number
}

variable "metabase_min_scale" {
  description = "Nombre minimum d'instances Metabase"
  type        = number
}

variable "metabase_max_scale" {
  description = "Nombre maximum d'instances Metabase"
  type        = number
}

variable "metabase_timeout" {
  description = "Timeout du container Metabase (secondes)"
  type        = number
}

variable "MB_DB_CONNECTION_URI" {
  description = "URI PostgreSQL de la base applicative Metabase"
  type        = string
  sensitive   = true
}

variable "MB_ENCRYPTION_SECRET_KEY" {
  description = "Clé de chiffrement des secrets stockés par Metabase"
  type        = string
  sensitive   = true
  default     = null
}

variable "MB_SITE_NAME" {
  description = "Nom affiché de l'instance Metabase"
  type        = string
  default     = "Que Faire de Mes Objets"
}

variable "MB_LOAD_SAMPLE_CONTENT" {
  description = "Chargement du contenu d'exemple de Metabase"
  type        = string
  default     = "false"
}

variable "custom_domain" {
  description = "Public hostname served by the nginx gateway (e.g. metabase.quefairedemesobjets.ademe.fr). Used for MB_SITE_URL. Null or empty keeps the Scaleway-generated domain in generated links."
  type        = string
  default     = null
  nullable    = true
}

# OIDC gate (oauth2-proxy in front of Metabase, same container, the Django
# webapp as OIDC provider), see docs/how-to/infrastructure/metabase-oidc-gate.md.
# Off: the upstream Metabase image, exactly as before.
variable "oidc_gate_enabled" {
  description = "Put Metabase behind oauth2-proxy and the Django OIDC provider (image metabase/metabase.Dockerfile)"
  type        = bool
  default     = false
}

variable "oidc_gate_registry_image" {
  description = "Image Metabase + oauth2-proxy (without tag), built by _metabase-build-and-push-docker.yml"
  type        = string
  default     = "rg.fr-par.scw.cloud/ns-qfdmo/metabase-oidc"
}

variable "oidc_gate_image_tag" {
  description = "Tag of oidc_gate_registry_image (<Metabase version>-<short sha>)"
  type        = string
  default     = ""
}

variable "oidc_issuer_url" {
  description = "OIDC issuer of the Django webapp: https://<webapp domain>/oidc"
  type        = string
  default     = ""
}

variable "oidc_allowed_groups" {
  description = "Django groups whose members get through the gate"
  type        = list(string)
  default     = ["metabase"]

  validation {
    # Passed to the container separated by commas
    condition     = alltrue([for g in var.oidc_allowed_groups : !strcontains(g, ",")])
    error_message = "A group name in oidc_allowed_groups cannot hold a comma."
  }
}

variable "oidc_gate_skip_auth_routes" {
  description = "Routes left open by oauth2-proxy besides GET /api/health, in the --skip-auth-route format ([METHOD=]path_regex, without a comma), e.g. for Metabase public links"
  type        = list(string)
  default     = []
}

variable "OIDC_CLIENT_ID" {
  description = "Client id of the Metabase OIDC client in the Django webapp"
  type        = string
  default     = ""
}

variable "OIDC_CLIENT_SECRET" {
  description = "Client secret of the Metabase OIDC client in the Django webapp"
  type        = string
  sensitive   = true
  default     = ""
}
