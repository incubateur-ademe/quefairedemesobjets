terraform {
  source = "../../../modules/metabase_containers"
}

dependency "database" {
  config_path = "../database"

  mock_outputs_allowed_terraform_commands = ["init", "validate", "plan"]
  mock_outputs = {
    metabase_instance_id   = "mock-metabase-id"
    metabase_database_name = "metabase"
    metabase_endpoint_ip   = "127.0.0.1"
    metabase_endpoint_port = 5432
    metabase_db_username   = "mock_metabase"
    metabase_db_password   = "mock_password" # pragma: allowlist secret
  }
}

dependencies {
  paths = ["../database"]
}

include {
  path = find_in_parent_folders("root.hcl")
}

locals {
  env = read_terragrunt_config(find_in_parent_folders("env.hcl")).locals
}

inputs = {
  # Override the project-wide "lvao" prefix for this stack only.
  prefix = "qfdmod"

  metabase_registry_image = "metabase/metabase"
  tag_docker              = "v0.64.7.x"
  metabase_cpu_limit      = 1000
  metabase_memory_limit   = 2048
  metabase_min_scale      = 1
  metabase_max_scale      = 1
  metabase_timeout        = 300

  MB_SITE_NAME         = "QFDMOD"
  MB_DB_CONNECTION_URI = "postgres://${dependency.database.outputs.metabase_db_username}:${dependency.database.outputs.metabase_db_password}@${dependency.database.outputs.metabase_endpoint_ip}:${dependency.database.outputs.metabase_endpoint_port}/${dependency.database.outputs.metabase_database_name}?sslmode=require"

  # Public hostname routed by nginx_containers (wildcard CNAME).
  custom_domain = "metabase.quefairedemesobjets.ademe.fr"

  # OIDC gate (oauth2-proxy in front of Metabase, the Django webapp as OIDC
  # provider), see docs/how-to/infrastructure/metabase-oidc-gate.md. Off: the
  # upstream image above, as before. On: the image built by
  # _metabase-build-and-push-docker.yml, with OIDC_CLIENT_ID and
  # OIDC_CLIENT_SECRET from the stack secret; only the members of the Django
  # groups oidc_allowed_groups (default: metabase) get through.
  oidc_gate_enabled   = true
  oidc_gate_image_tag = "v0.64.7.x-ad84a6c"
  oidc_issuer_url     = "https://${local.env.webapp_base_domain}/oidc"
  # Metabase public links open without a login, e.g. the dashboard in the iframe
  # of https://quefairedemesdechets.ademe.fr/qui-sommes-nous/suivi-usage-et-impact/.
  # Why each route: section "Public links" of metabase-oidc-gate.md.
  oidc_gate_skip_auth_routes = [
    "GET=^/public/",
    "GET=^/app/",
    "GET=^/api/public/",
    "GET=^/api/session/properties$",
    "GET=^/api/geojson/[^/]+$",
    "POST=^/api/public/dashboard/[^/]+/dashcard/[0-9]+/card/[0-9]+/(csv|json|xlsx)$",
  ]
}
