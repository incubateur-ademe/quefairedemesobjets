locals {
  custom_domain_enabled = var.custom_domain != null && var.custom_domain != ""

  # OIDC gate: our image, where oauth2-proxy listens on 8080 in front of
  # Metabase (127.0.0.1:3000) and lets in the members of the allowed Django
  # groups. Off: the upstream image, as before.
  registry_image = (
    var.oidc_gate_enabled
    ? "${var.oidc_gate_registry_image}:${var.oidc_gate_image_tag}"
    : "${var.metabase_registry_image}:${var.tag_docker}"
  )
  port = var.oidc_gate_enabled ? 8080 : 3000

  oidc_gate_environment = var.oidc_gate_enabled ? {
    OAUTH2_PROXY_OIDC_ISSUER_URL = var.oidc_issuer_url
    OAUTH2_PROXY_CLIENT_ID       = var.OIDC_CLIENT_ID
    OAUTH2_PROXY_REDIRECT_URL    = "https://${var.custom_domain}/oauth2/callback"
    OAUTH2_PROXY_ALLOWED_GROUPS  = join(",", var.oidc_allowed_groups)
    # /oauth2/sign_out?rd=<Django end_session_endpoint> also logs out of Django
    OAUTH2_PROXY_WHITELIST_DOMAINS = split("/", var.oidc_issuer_url)[2]
    # Replaces the image's value: the Scaleway probes come first
    OAUTH2_PROXY_SKIP_AUTH_ROUTES = join(",", concat(["GET=^/api/health$"], var.oidc_gate_skip_auth_routes))
  } : {}

  oidc_gate_secrets = var.oidc_gate_enabled ? {
    OAUTH2_PROXY_CLIENT_SECRET = var.OIDC_CLIENT_SECRET
    OAUTH2_PROXY_COOKIE_SECRET = random_password.oidc_gate_cookie_secret[0].result
  } : {}
}

resource "scaleway_container" "metabase" {
  name           = "${var.prefix}-metabase"
  tags           = [var.environment, var.prefix, "metabase"]
  namespace_id   = scaleway_container_namespace.main.id
  registry_image = local.registry_image
  port           = local.port
  cpu_limit      = var.metabase_cpu_limit
  memory_limit   = var.metabase_memory_limit
  min_scale      = var.metabase_min_scale
  max_scale      = var.metabase_max_scale
  timeout        = var.metabase_timeout
  deploy         = true
  privacy        = "public"
  protocol       = "http1"

  # Metabase (JVM) met souvent plus d'une minute à démarrer.
  # Behind the OIDC gate, the probes reach Metabase through oauth2-proxy, which
  # leaves /api/health open.
  startup_probe {
    http {
      path = "/api/health"
    }
    failure_threshold = 30
    interval          = "30s"
    timeout           = "10s"
  }

  liveness_probe {
    http {
      path = "/api/health"
    }
    failure_threshold = 5
    interval          = "30s"
    timeout           = "10s"
  }

  environment_variables = merge(
    {
      ENVIRONMENT            = var.environment
      MB_DB_TYPE             = "postgres"
      MB_JETTY_PORT          = "3000"
      MB_SITE_NAME           = var.MB_SITE_NAME
      MB_LOAD_SAMPLE_CONTENT = var.MB_LOAD_SAMPLE_CONTENT
      JAVA_TOOL_OPTIONS      = "-XX:MaxRAMPercentage=75.0"
    },
    local.custom_domain_enabled ? {
      MB_SITE_URL = "https://${var.custom_domain}"
    } : {},
    local.oidc_gate_environment,
  )

  secret_environment_variables = merge(
    {
      MB_DB_CONNECTION_URI     = var.MB_DB_CONNECTION_URI
      MB_ENCRYPTION_SECRET_KEY = random_password.encryption_key.result
    },
    local.oidc_gate_secrets,
  )

  lifecycle {
    precondition {
      condition = !var.oidc_gate_enabled || alltrue([
        local.custom_domain_enabled,
        var.oidc_gate_image_tag != "",
        var.oidc_issuer_url != "",
        length([for g in var.oidc_allowed_groups : g if trimspace(g) != ""]) > 0,
        var.OIDC_CLIENT_ID != "",
        var.OIDC_CLIENT_SECRET != "",
      ])
      error_message = "oidc_gate_enabled needs custom_domain, oidc_gate_image_tag, oidc_issuer_url, oidc_allowed_groups, OIDC_CLIENT_ID and OIDC_CLIENT_SECRET."
    }
  }
}

# oauth2-proxy encrypts its session cookie with it. Replacing it only logs
# everyone out.
resource "random_password" "oidc_gate_cookie_secret" {
  count   = var.oidc_gate_enabled ? 1 : 0
  length  = 32
  special = false
}

# Metabase encrypts what it stores (database credentials) with this key: it is
# generated once and must never be replaced without re-encrypting.
resource "random_password" "encryption_key" {
  length  = 44
  special = false

  # A key adopted from before keeps its own shape
  lifecycle {
    ignore_changes  = all
    prevent_destroy = true
  }
}

# The key typed before it was generated here: while the stack secret still
# holds it, it is imported so that nothing changes. OpenTofu shows an import
# id in the plan: it appears once, in the output of that apply.
# To delete, with the variable, once prod is applied.
import {
  for_each = nonsensitive(var.MB_ENCRYPTION_SECRET_KEY != null) ? toset(["adopted"]) : toset([])
  to       = random_password.encryption_key
  id       = nonsensitive(var.MB_ENCRYPTION_SECRET_KEY)
}
