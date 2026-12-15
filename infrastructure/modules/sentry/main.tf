# Sentry project of the webapp on the beta.gouv.fr instance. The project and
# the organization belong to beta.gouv.fr: this module only manages what sits
# inside our project.

# One client key (DSN) per environment, with a rate limit so that an error
# burst cannot flood the shared instance.
resource "sentry_key" "webapp" {
  organization = var.organization
  project      = var.project
  name         = "${var.prefix}-${var.environment}"

  rate_limit_window = var.rate_limit_window
  rate_limit_count  = var.rate_limit_count
}

# Project-wide settings: managed by a single environment (prod).
resource "sentry_project_inbound_data_filter" "this" {
  for_each = var.manage_project_settings ? var.inbound_filters : toset([])

  organization = var.organization
  project      = var.project
  filter_id    = each.value
  active       = true
}

resource "sentry_issue_alert" "new_issue" {
  count = var.manage_project_settings ? 1 : 0

  organization = var.organization
  project      = var.project
  name         = "New issue in ${var.alert_environment}"
  environment  = var.alert_environment

  action_match = "any"
  filter_match = "all"
  frequency    = 30

  conditions_v2 = [
    { first_seen_event = {} },
    { regression_event = {} },
  ]

  filters_v2 = [
    { level = { match = "GREATER_OR_EQUAL", level = "error" } },
  ]

  actions_v2 = [
    { notify_email = { target_type = "IssueOwners" } },
  ]
}
