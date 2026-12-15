# bin/post_deploy (migrations), run by the CI from the image about to be rolled
# out, before the webapp and worker get it (scripts/infrastructure/post_deploy.sh).
# The webapp image started with webapp/bin/manage_server.py instead of gunicorn:
# POST /run runs bin/post_deploy. A private container rather than a Serverless
# Job: Jobs cannot join a Private Network, and the databases will only be on
# theirs. The image is pulled inside Scaleway, not on the GitHub runner.
#
# Private: every request needs a Scaleway secret key (X-Auth-Token), so it can
# be run by hand too: make -C infrastructure manage-run ENV=<env>.
resource "scaleway_container" "manage" {
  count = var.manage_enabled ? 1 : 0

  name = "${var.prefix}-${var.environment}-manage"
  tags = concat(
    [
      var.environment,
      var.prefix,
      "manage",
    ],
    var.extra_tags,
  )
  namespace_id   = local.namespace_id
  registry_image = var.registry_image
  command        = ["python", "/app/webapp/bin/manage_server.py"]
  port           = 8000
  cpu_limit      = 1000
  memory_limit   = 2048
  # Billed only while bin/post_deploy runs.
  min_scale = 0
  max_scale = 1
  # One request is a whole bin/post_deploy.
  timeout  = 1800
  privacy  = "private"
  protocol = "http1"

  liveness_probe {
    http {
      path = "/"
    }
    failure_threshold = 5
    interval          = "30s"
    timeout           = "10s"
  }

  # GET / answers it: the CI waits until the new revision serves.
  environment_variables = merge(
    local.environment_variables,
    { REGISTRY_IMAGE = var.registry_image },
  )
  secret_environment_variables = local.secret_environment_variables
}
