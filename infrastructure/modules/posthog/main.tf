# Feature flags of the PostHog EU project (A/B tests). They already exist in
# PostHog: import each one before its first apply, see
# docs/how-to/infrastructure/third_party_stacks.md.
resource "posthog_feature_flag" "this" {
  for_each = var.feature_flags

  key                          = each.key
  name                         = each.value.name
  active                       = each.value.active
  filters                      = jsonencode(each.value.filters)
  ensure_experience_continuity = each.value.ensure_experience_continuity
  tags                         = each.value.tags
}
