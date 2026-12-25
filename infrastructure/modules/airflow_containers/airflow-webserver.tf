locals {
  custom_domain_enabled = var.custom_domain != null && var.custom_domain != ""

  # UI login through the webapp, the OpenID provider
  # (data-platform/config/webserver_config.py): on once the client is in the
  # secret of the stack, the login stays on passwords without it. Only the
  # variables that are set: with one of them, the webserver logs an error.
  # nonsensitive() only reveals whether a value is empty
  oidc_secret_environment_variables = {
    for name, value in {
      AIRFLOW_OIDC_CLIENT_ID     = var.AIRFLOW_OIDC_CLIENT_ID
      AIRFLOW_OIDC_CLIENT_SECRET = var.AIRFLOW_OIDC_CLIENT_SECRET
    } : name => value if nonsensitive(value != "")
  }
  oidc_environment_variables = length(local.oidc_secret_environment_variables) > 0 ? {
    AIRFLOW_OIDC_DISCOVERY_URL = "${trimsuffix(var.WEBAPP_URL, "/")}/oidc/.well-known/openid-configuration"
  } : {}
}

resource "scaleway_container" "airflow_webserver" {
  name           = "${var.prefix}-airflow-webserver"
  tags           = [var.environment, var.prefix, "airflow", "webserver"]
  namespace_id   = scaleway_container_namespace.main.id
  registry_image = var.airflow_webserver_registry_image
  port           = 8080
  cpu_limit      = var.airflow_webserver_cpu_limit
  memory_limit   = var.airflow_webserver_memory_limit
  min_scale      = var.airflow_webserver_min_scale
  max_scale      = var.airflow_webserver_max_scale
  timeout        = var.airflow_webserver_timeout
  deploy         = true
  privacy        = "public"
  protocol       = "http1"

  health_check {
    http {
      path = "/api/v2/version"
    }
    failure_threshold = 5
    interval          = "30s"
  }

  startup_probe {
    http {
      path = "/api/v2/version"
    }
    failure_threshold = 30
    interval          = "10s"
    timeout           = "1s"
  }

  environment_variables = merge(
    {
      _AIRFLOW_DB_MIGRATE                                   = "true"
      _AIRFLOW_WWW_USER_CREATE                              = "true"
      _PIP_ADDITIONAL_REQUIREMENTS                          = ""
      AIRFLOW__API__AUTH_BACKENDS                           = "airflow.api.auth.backend.basic_auth,airflow.api.auth.backend.session"
      AIRFLOW__API__THEME                                   = jsonencode({ "globalCss" : { "[data-scope=\"dialog\"][data-part=\"content\"]" : { "max-width" : "95vw !important" } } })
      AIRFLOW__API__WORKERS                                 = "1"
      AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION            = "true"
      AIRFLOW__CORE__DAGS_FOLDER                            = "/opt/airflow/dags"
      AIRFLOW__CORE__ENABLE_XCOM_PICKLING                   = "true"
      AIRFLOW__CORE__EXECUTOR                               = "LocalExecutor"
      AIRFLOW__CORE__FERNET_KEY                             = ""
      AIRFLOW__CORE__LOAD_EXAMPLES                          = "false"
      AIRFLOW__CORE__AUTH_MANAGER                           = "airflow.providers.fab.auth_manager.fab_auth_manager.FabAuthManager"
      AIRFLOW__CORE__ALLOWED_DESERIALIZATION_CLASSES_REGEXP = var.AIRFLOW__CORE__ALLOWED_DESERIALIZATION_CLASSES_REGEXP
      AIRFLOW__LOGGING__ENCRYPT_S3_LOGS                     = "false"
      AIRFLOW__LOGGING__REMOTE_BASE_LOG_FOLDER              = "s3://${var.prefix}-${var.environment}-airflow"
      AIRFLOW__LOGGING__REMOTE_LOG_CONN_ID                  = "scalewaylogs"
      AIRFLOW__LOGGING__REMOTE_LOGGING                      = "true"
      AIRFLOW__SCHEDULER__ENABLE_HEALTH_CHECK               = "true"
      AIRFLOW__WEBSERVER__EXPOSE_CONFIG                     = "true"
      AIRFLOW__WEBSERVER__INSTANCE_NAME                     = var.AIRFLOW__WEBSERVER__INSTANCE_NAME
      AIRFLOW_WEBSERVER_WARN_DEPLOYMENT_EXPOSURE            = "false"
      ENVIRONMENT                                           = var.environment
    },
    local.custom_domain_enabled ? {
      AIRFLOW__API__BASE_URL               = "https://${var.custom_domain}"
      AIRFLOW__WEBSERVER__BASE_URL         = "https://${var.custom_domain}"
      AIRFLOW__FAB__ENABLE_PROXY_FIX       = "True"
      AIRFLOW__WEBSERVER__ENABLE_PROXY_FIX = "True"
    } : {},
    local.oidc_environment_variables,
  )
  secret_environment_variables = merge({
    _AIRFLOW_WWW_USER_USERNAME          = var._AIRFLOW_WWW_USER_USERNAME
    _AIRFLOW_WWW_USER_PASSWORD          = var._AIRFLOW_WWW_USER_PASSWORD
    AIRFLOW__API_AUTH__JWT_SECRET       = random_password.jwt_secret.result
    AIRFLOW__DATABASE__SQL_ALCHEMY_CONN = var.AIRFLOW__DATABASE__SQL_ALCHEMY_CONN
    AIRFLOW_METADATA_DB_URL             = var.AIRFLOW_METADATA_DB_URL
    DATABASE_URL                        = var.DATABASE_URL
    DB_WAREHOUSE                        = var.DB_WAREHOUSE
    AIRFLOW_CONN_WEBAPP_DB              = var.AIRFLOW_CONN_WEBAPP_DB
    AIRFLOW_CONN_SCALEWAYLOGS           = var.AIRFLOW_CONN_SCALEWAYLOGS
    AIRFLOW_CONN_S3DATA                 = var.AIRFLOW_CONN_S3DATA
  }, local.oidc_secret_environment_variables)
}
