terraform {
  source = "../../../modules/posthog"
}

include {
  path = find_in_parent_folders("root.hcl")
}

# The module declares the posthog provider: no Scaleway provider here.
generate "provider" {
  path     = "provider.tf"
  contents = ""
  disable  = true
}

inputs = {
  # One PostHog project for preprod and prod: this stack lives in prod only.
  posthog_project_id = "23277"

  # Import a flag before adding it here (docs/how-to/infrastructure/third_party_stacks.md),
  # e.g. the A/B test of docs/reference/webapp/ab-testing.md:
  #
  # "produit-carte-default-view-mobile" = {
  #   name    = "…"
  #   filters = { … }  # copied from the PostHog API
  # }
  feature_flags = {}
}
