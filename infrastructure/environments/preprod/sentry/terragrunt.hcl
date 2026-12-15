terraform {
  source = "../../../modules/sentry"
}

include {
  path = find_in_parent_folders("root.hcl")
}

# The module declares the sentry provider: no Scaleway provider here.
generate "provider" {
  path     = "provider.tf"
  contents = ""
  disable  = true
}

locals {
  env = read_terragrunt_config(find_in_parent_folders("env.hcl")).locals
}

inputs = {
  # Filters and alerts are shared by the whole Sentry project: prod manages them.
  manage_project_settings = false
  alert_environment       = local.env.webapp_environment
}
