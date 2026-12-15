# Deployment environments of the repository and the repository secrets that
# come from other stacks. The secrets the deployments read are in Scaleway
# Secret Manager, not here.

resource "github_repository_environment" "this" {
  for_each = var.environments

  repository        = var.repository
  environment       = each.key
  can_admins_bypass = each.value.can_admins_bypass

  dynamic "deployment_branch_policy" {
    for_each = length(each.value.deployment_refs) > 0 ? [1] : []
    content {
      protected_branches     = false
      custom_branch_policies = true
    }
  }
}

resource "github_repository_environment_deployment_policy" "this" {
  for_each = merge([
    for env, conf in var.environments : {
      for ref in conf.deployment_refs : "${env}:${ref.type}:${ref.pattern}" => {
        environment = env
        type        = ref.type
        pattern     = ref.pattern
      }
    }
  ]...)

  repository     = var.repository
  environment    = github_repository_environment.this[each.value.environment].environment
  branch_pattern = each.value.type == "branch" ? each.value.pattern : null
  tag_pattern    = each.value.type == "tag" ? each.value.pattern : null
}

# Read by .github/workflows/sync_databases.yml (prod → preprod restore):
# follows the preprod webapp password, see rotate_db_passwords.md.
resource "github_actions_secret" "preprod_db_webapp_dsn" {
  repository  = var.repository
  secret_name = "PREPROD_DB_WEBAPP_DSN"
  value       = var.preprod_db_webapp_dsn
}
