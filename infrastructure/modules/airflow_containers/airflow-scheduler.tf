resource "scaleway_container" "airflow_scheduler" {
  name                = "${var.prefix}-airflow-scheduler"
  tags                = [var.environment, var.prefix, "airflow", "scheduler"]
  namespace_id        = scaleway_container_namespace.main.id
  registry_image      = var.airflow_scheduler_registry_image
  port                = 8974
  cpu_limit           = var.airflow_scheduler_cpu_limit
  memory_limit        = var.airflow_scheduler_memory_limit
  min_scale           = var.airflow_scheduler_min_scale
  max_scale           = var.airflow_scheduler_max_scale
  timeout             = var.airflow_scheduler_timeout
  deploy              = true
  privacy             = "public"
  protocol            = "http1"
  local_storage_limit = 20480 # 20 GB
  sandbox             = var.airflow_scheduler_sandbox
  health_check {
    http {
      path = "/health"
    }
    failure_threshold = 5
    interval          = "30s"
  }

  startup_probe {
    http {
      path = "/health"
    }
    failure_threshold = 30
    interval          = "10s"
    timeout           = "1s"
  }

  # Scaleway gives up on a deployment after about 20 minutes. The provider's
  # default (12m30s) fails the apply before that, so the CI step that waits for
  # the container and redeploys it never runs.
  timeouts {
    create = "30m"
    update = "30m"
  }

  environment_variables = {
    AIRFLOW__API__AUTH_BACKENDS                           = "airflow.api.auth.backend.basic_auth,airflow.api.auth.backend.session"
    AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION            = "true"
    AIRFLOW__CORE__DAGS_FOLDER                            = "/opt/airflow/dags"
    AIRFLOW__CORE__ENABLE_XCOM_PICKLING                   = "true"
    AIRFLOW__CORE__EXECUTOR                               = "LocalExecutor"
    AIRFLOW__CORE__FERNET_KEY                             = ""
    AIRFLOW__CORE__LOAD_EXAMPLES                          = "false"
    AIRFLOW__CORE__ALLOWED_DESERIALIZATION_CLASSES_REGEXP = var.AIRFLOW__CORE__ALLOWED_DESERIALIZATION_CLASSES_REGEXP
    AIRFLOW__LOGGING__ENCRYPT_S3_LOGS                     = "false"
    AIRFLOW__LOGGING__REMOTE_BASE_LOG_FOLDER              = "s3://${var.prefix}-${var.environment}-airflow"
    AIRFLOW__LOGGING__REMOTE_LOG_CONN_ID                  = "scalewaylogs"
    AIRFLOW__LOGGING__REMOTE_LOGGING                      = "true"
    AIRFLOW__SCHEDULER__ENABLE_HEALTH_CHECK               = "true"
    AIRFLOW__WEBSERVER__EXPOSE_CONFIG                     = "true"
    AIRFLOW__WEBSERVER__WARN_DEPLOYMENT_EXPOSURE          = "false"
    ENVIRONMENT                                           = var.environment
    WEBAPP_URL                                            = var.WEBAPP_URL
    ML_DEDUPLICATION_SSH_PUB_KEY                          = trimspace(tls_private_key.ml_deduplication.public_key_openssh)
  }
  secret_environment_variables = {
    AIRFLOW__API_AUTH__JWT_SECRET           = random_password.jwt_secret.result
    AIRFLOW__CORE__EXECUTION_API_SERVER_URL = "https://${scaleway_container.airflow_webserver.domain_name}/execution/"
    AIRFLOW__DATABASE__SQL_ALCHEMY_CONN     = var.AIRFLOW__DATABASE__SQL_ALCHEMY_CONN
    AIRFLOW_CONN_SCALEWAYLOGS               = var.AIRFLOW_CONN_SCALEWAYLOGS
    AIRFLOW_CONN_S3DATA                     = var.AIRFLOW_CONN_S3DATA
    AIRFLOW_CONN_WEBAPP_DB                  = var.AIRFLOW_CONN_WEBAPP_DB
    AIRFLOW_METADATA_DB_URL                 = var.AIRFLOW_METADATA_DB_URL
    DATABASE_URL                            = var.DATABASE_URL
    DB_WAREHOUSE                            = var.DB_WAREHOUSE
    DB_WEBAPP_SAMPLE                        = var.DB_WEBAPP_SAMPLE
    ML_DEDUPLICATION_SSH_KEY_B64            = base64encode(tls_private_key.ml_deduplication.private_key_openssh)
    POSTGRES_DB                             = var.POSTGRES_DB
    POSTGRES_HOST                           = var.POSTGRES_HOST
    POSTGRES_PASSWORD                       = var.POSTGRES_PASSWORD
    POSTGRES_PORT                           = var.POSTGRES_PORT
    POSTGRES_SCHEMA                         = var.POSTGRES_SCHEMA
    POSTGRES_USER                           = var.POSTGRES_USER
    POSTHOG_PERSONAL_API_KEY                = var.POSTHOG_PERSONAL_API_KEY
    SCW_ACCESS_KEY                          = var.SCW_ACCESS_KEY
    SCW_DEFAULT_ORGANIZATION_ID             = var.organization_id
    SCW_DEFAULT_PROJECT_ID                  = var.project_id
    SCW_SECRET_KEY                          = var.SCW_SECRET_KEY
    SCW_SECRET_KEY_INFRA                    = var.SCW_SECRET_KEY_INFRA
    SECRET_KEY                              = random_password.django_secret_key.result
    SCW_ACCESS_KEY_INFRA                    = var.SCW_ACCESS_KEY_INFRA
  }
}
