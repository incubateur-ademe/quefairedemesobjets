# What the `nginx_containers` stack is in every environment. An environment's
# terragrunt.hcl includes this file and adds what is its own.
locals {
  env              = read_terragrunt_config(find_in_parent_folders("env.hcl"))
  metabase_enabled = local.env.locals.metabase_enabled
  webapp_enabled   = local.env.locals.webapp_enabled
  webapp_domain    = local.env.locals.webapp_gateway_domain
}

terraform {
  source = "${get_terragrunt_dir()}/../../../modules/nginx_containers"
}

dependency "airflow_containers" {
  config_path = "${get_terragrunt_dir()}/../airflow_containers"

  mock_outputs_allowed_terraform_commands = ["init", "validate", "plan"]
  mock_outputs = {
    domain_name = "mock-airflow-webserver.functions.fnc.fr-par.scw.cloud"
  }
}

dependency "metabase_containers" {
  config_path = "${get_terragrunt_dir()}/../metabase_containers"
  enabled     = local.metabase_enabled

  mock_outputs_allowed_terraform_commands = ["init", "validate", "plan"]
  mock_outputs = {
    domain_name = "mock-metabase.functions.fnc.fr-par.scw.cloud"
  }
}

dependency "webapp_container" {
  config_path = "${get_terragrunt_dir()}/../webapp_container"
  enabled     = local.webapp_enabled

  # Not plan: the CI applies its plan, it must never carry mock outputs.
  mock_outputs_allowed_terraform_commands = ["validate"]
  mock_outputs = {
    public_endpoint = "https://mock-webapp.functions.fnc.fr-par.scw.cloud"
    registry_image  = "rg.fr-par.scw.cloud/ns-qfdmo/webapp:mock"
  }
}

dependencies {
  paths = concat(
    ["${get_terragrunt_dir()}/../airflow_containers"],
    local.metabase_enabled ? ["${get_terragrunt_dir()}/../metabase_containers"] : [],
    local.webapp_enabled ? ["${get_terragrunt_dir()}/../webapp_container"] : [],
  )
}

inputs = {
  nginx_registry_image = "rg.fr-par.scw.cloud/ns-qfdmo/nginx-gateway:${get_env("IMAGE_TAG", "")}"
  nginx_cpu_limit      = 500
  nginx_memory_limit   = 512
  nginx_min_scale      = 1
  nginx_max_scale      = 2
  nginx_timeout        = 300
  # Only prod sets it, see its env.hcl
  nginx_privacy = try(local.env.locals.gateway_privacy, "public")

  # CNAME *.<domain> -> terragrunt output domain_name
  # must already resolve before apply (ACME HTTP-01 challenge per hostname).
  routes = merge(
    {
      airflow = {
        hostname = "airflow.${local.env.locals.domain}"
        upstream = dependency.airflow_containers.outputs.domain_name
      }
    },
    local.metabase_enabled ? {
      metabase = {
        hostname = "metabase.${local.env.locals.domain}"
        upstream = dependency.metabase_containers.outputs.domain_name
      }
    } : {},
  )

  webapp = local.webapp_enabled ? {
    # The module wants https://<host>; the output may come without scheme
    upstream = (
      startswith(dependency.webapp_container.outputs.public_endpoint, "https://")
      ? dependency.webapp_container.outputs.public_endpoint
      : "https://${dependency.webapp_container.outputs.public_endpoint}"
    )
    release = dependency.webapp_container.outputs.registry_image
    # The public domain, which the Scalingo pass-through sends in
    # X-Forwarded-Host: any other host is redirected to it.
    base_domain = local.env.locals.webapp_base_domain
    environment = local.env.locals.webapp_environment
    # The pass-through reaches the gateway on its own Scaleway address
    # (*.functions.fnc.fr-par.scw.cloud), which needs no DNS record.
    server_names = distinct(concat(
      [local.env.locals.webapp_base_domain, local.webapp_domain],
      local.env.locals.webapp_alias_domains,
      ["*.functions.fnc.fr-par.scw.cloud"],
    ))
    domains = [local.webapp_domain]
  } : null
}
