# Previews share a namespace and pass its namespace_id; preprod and prod get
# their own, apart from the Airflow one.
resource "scaleway_container_namespace" "webapp" {
  count = var.namespace_id == null ? 1 : 0

  name        = "${var.prefix}-${var.environment}-webapp"
  description = "Webapp Django et worker django-tasks (${var.environment})"
  tags        = [var.environment, var.prefix, "webapp"]
}

locals {
  namespace_id = coalesce(var.namespace_id, one(scaleway_container_namespace.webapp[*].id))
}
