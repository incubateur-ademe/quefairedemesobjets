# What a preview (pr-<n>) is for the shared stack descriptions: the keys of
# preprod/env.hcl and prod/env.hcl that _envcommon/webapp_container.hcl reads.
locals {
  pr_number = get_env("PR_NUMBER")

  # Scaleway address of the container
  host = "qfdmodpreview6b0061c2-lvao-pr-${local.pr_number}-webapp.functions.fnc.fr-par.scw.cloud"

  webapp_environment = "pr-${local.pr_number}"
  warehouse_enabled  = false

  webapp_base_domain    = local.host
  webapp_gateway_domain = local.host
  webapp_alias_domains  = []
}
