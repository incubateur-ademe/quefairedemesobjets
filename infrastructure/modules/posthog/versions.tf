terraform {
  required_providers {
    posthog = {
      source  = "posthog/posthog"
      version = "~> 1.1"
    }
  }
}

provider "posthog" {
  host       = var.posthog_host
  api_key    = var.posthog_api_key
  project_id = var.posthog_project_id
}
