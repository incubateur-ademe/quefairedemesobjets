# django-tasks worker: the webapp image with CONTAINER_ROLE=worker (see
# webapp/bin/entrypoint.sh). It polls the task queue, so it never scales to
# zero.
resource "scaleway_container" "worker" {
  count = var.worker_enabled ? 1 : 0

  name = "${var.prefix}-${var.environment}-worker"
  tags = concat(
    [
      var.environment,
      var.prefix,
      "worker",
    ],
    var.extra_tags,
  )
  namespace_id   = local.namespace_id
  registry_image = var.registry_image
  port           = 8000
  cpu_limit      = 1000
  memory_limit   = 2048
  min_scale      = 1
  max_scale      = 1
  privacy        = "private"
  protocol       = "http1"

  # db_worker runs in the foreground: if it dies the container exits and
  # Scaleway restarts it. The probe only covers the stub listener: TCP, so the
  # listener logs nothing every 30 s.
  liveness_probe {
    tcp               = true
    failure_threshold = 5
    interval          = "30s"
    timeout           = "10s"
  }

  environment_variables = merge(
    local.environment_variables,
    { CONTAINER_ROLE = "worker" },
  )
  secret_environment_variables = local.secret_environment_variables
}
