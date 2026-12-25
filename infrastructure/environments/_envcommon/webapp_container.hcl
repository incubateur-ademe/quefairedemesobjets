# What the `webapp_container` stack (Django webapp + django-tasks worker) is in
# every environment. An environment's terragrunt.hcl includes this file and
# adds what is its own.
locals {
  env = read_terragrunt_config(find_in_parent_folders("env.hcl")).locals
}

terraform {
  source = "${get_terragrunt_dir()}/../../../modules/webapp_container"
}

dependency "database" {
  config_path = "${get_terragrunt_dir()}/../database"

  mock_outputs = {
    webapp_db_username      = "webapp"
    webapp_db_password      = "mock" # pragma: allowlist secret
    webapp_endpoint_ip      = "10.0.0.1"
    webapp_endpoint_port    = 5432
    webapp_database_name    = "webapp"
    warehouse_db_username   = "warehouse"
    warehouse_db_password   = "mock" # pragma: allowlist secret
    warehouse_endpoint_ip   = "10.0.0.2"
    warehouse_endpoint_port = 5432
    warehouse_database_name = "warehouse"
  }
  # Not plan: the CI applies its plan, it must never carry mock outputs.
  mock_outputs_allowed_terraform_commands = ["validate"]
}

inputs = {
  registry_image = "rg.fr-par.scw.cloud/ns-qfdmo/webapp:${get_env("IMAGE_TAG", "")}"

  # An explicit list and not "*": anyone can call the container's generated
  # domain with the X-Forwarded-Host of their choice. The probes go through
  # HealthzMiddleware, whatever the host.
  ALLOWED_HOSTS = join(",", distinct(concat(
    [local.env.webapp_base_domain, local.env.webapp_gateway_domain],
    local.env.webapp_alias_domains,
    [".functions.fnc.fr-par.scw.cloud"],
  )))
  BASE_URL = "https://${local.env.webapp_base_domain}"

  # Runs bin/post_deploy before the rollout (scripts/infrastructure/post_deploy.sh).
  manage_enabled = true

  AWS_S3_REGION_NAME  = "fr-par"
  AWS_S3_ENDPOINT_URL = "https://s3.fr-par.scw.cloud"

  extra_environment_variables = merge(
    {
      # templates/admin/base.html and servers.conf.erb test this exact value.
      ENVIRONMENT                = local.env.webapp_environment
      BASE_DOMAIN                = local.env.webapp_base_domain
      DISTANCE_MAX               = "30000"
      DJANGO_IMPORT_EXPORT_LIMIT = "0"
      # Read by botocore, not by Django: since botocore 1.36 the CRC checksums
      # are sent by default and Scaleway Object Storage rejects them.
      AWS_REQUEST_CHECKSUM_CALCULATION = "WHEN_REQUIRED"
      AWS_RESPONSE_CHECKSUM_VALIDATION = "WHEN_REQUIRED"
    },
    # OIDC clients of this environment only (register_oidc_clients). A preview
    # has neither Airflow nor Metabase.
    can(local.env.domain) ? {
      OIDC_CLIENT_AIRFLOW_REDIRECT_URIS             = "https://airflow.${local.env.domain}/auth/oauth-authorized/django"
      OIDC_CLIENT_AIRFLOW_POST_LOGOUT_REDIRECT_URIS = "https://airflow.${local.env.domain}/"
    } : {},
    try(local.env.metabase_enabled, false) ? {
      OIDC_CLIENT_METABASE_REDIRECT_URIS             = "https://metabase.${local.env.domain}/oauth2/callback"
      OIDC_CLIENT_METABASE_POST_LOGOUT_REDIRECT_URIS = "https://metabase.${local.env.domain}/"
    } : {},
  )

  DATABASE_URL = format(
    "postgresql://%s:%s@%s:%s/%s?sslmode=require", # pragma: allowlist secret
    dependency.database.outputs.webapp_db_username,
    dependency.database.outputs.webapp_db_password,
    dependency.database.outputs.webapp_endpoint_ip,
    dependency.database.outputs.webapp_endpoint_port,
    dependency.database.outputs.webapp_database_name,
  )

  # A preview has no warehouse: without DB_WAREHOUSE, bin/post_deploy skips
  # the schemas dbt needs.
  extra_secret_environment_variables = local.env.warehouse_enabled ? {
    DB_WAREHOUSE = format(
      "postgresql://%s:%s@%s:%s/%s?sslmode=require", # pragma: allowlist secret
      dependency.database.outputs.warehouse_db_username,
      dependency.database.outputs.warehouse_db_password,
      dependency.database.outputs.warehouse_endpoint_ip,
      dependency.database.outputs.warehouse_endpoint_port,
      dependency.database.outputs.warehouse_database_name,
    )
  } : {}
}
