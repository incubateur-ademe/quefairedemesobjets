terraform {
  source = "../../../modules/github_repository"
}

include {
  path = find_in_parent_folders("root.hcl")
}

# The module declares the github provider: no Scaleway provider here.
generate "provider" {
  path     = "provider.tf"
  contents = ""
  disable  = true
}

# The repository is shared by every environment: this stack lives in prod and
# reads the preprod database for PREPROD_DB_WEBAPP_DSN.
dependency "preprod_database" {
  config_path = "../../preprod/database"

  mock_outputs_allowed_terraform_commands = ["init", "validate", "plan"]
  mock_outputs = {
    webapp_endpoint_ip   = "127.0.0.1"
    webapp_endpoint_port = 5432
    webapp_database_name = "webapp"
    webapp_db_username   = "webapp"
    webapp_db_password   = "mock_password" # pragma: allowlist secret
  }
}

inputs = {
  # As configured today. The waf-* environments belong to the WAF deployment
  # and github-pages to the docs: not managed here.
  environments = {
    preprod = {}
    preview = {}
    prod = {
      # A rule protects prod: only main and the release tags deploy there.
      can_admins_bypass = false
      deployment_refs = [
        { type = "branch", pattern = "main" },
        { type = "tag", pattern = "v*" },
      ]
    }
  }

  preprod_db_webapp_dsn = format(
    "postgres://%s:%s@%s:%s/%s?sslmode=require",
    dependency.preprod_database.outputs.webapp_db_username,
    dependency.preprod_database.outputs.webapp_db_password,
    dependency.preprod_database.outputs.webapp_endpoint_ip,
    dependency.preprod_database.outputs.webapp_endpoint_port,
    dependency.preprod_database.outputs.webapp_database_name,
  )
}
