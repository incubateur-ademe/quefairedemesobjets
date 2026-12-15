terraform {
  required_providers {
    sentry = {
      source  = "jianyuan/sentry"
      version = "~> 0.19"
    }
  }
}

provider "sentry" {
  base_url = var.base_url
  token    = var.sentry_token
}
