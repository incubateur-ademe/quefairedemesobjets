locals {
  # Public hostnames are <service>.<domain> (wildcard CNAME to the gateway)
  domain = "quefairedemesobjets.ademe.fr"

  metabase_enabled = true

  # The gateway serves the webapp from servers.conf.erb. Set this to true only
  # once webapp_container has been applied: the gateway stack reads its
  # outputs, and every release applies the gateway.
  webapp_enabled = false

  # Set it to "private" once the DNS of every host of the gateway (webapp,
  # airflow, metabase) points to the incubator WAF (docs/how-to/waf): the WAF
  # alone then calls it, with its IAM key. Before that, "private" cuts them.
  gateway_privacy = "public"

  # ENVIRONMENT of the webapp, the exact value templates/admin/base.html and
  # servers.conf.erb test.
  webapp_environment = "production"

  # The webapp reads the warehouse (DB_WAREHOUSE); a preview has none.
  warehouse_enabled = true

  # Host names of the webapp, the only ones Django accepts (ALLOWED_HOSTS).
  # base: canonical domain (BASE_URL). gateway: served by the gateway until
  # the DNS switch, under the existing wildcard CNAME. aliases: other domains
  # still pointing at the webapp.
  webapp_base_domain    = "quefairedemesdechets.ademe.fr"
  webapp_gateway_domain = "webapp.${local.domain}"
  webapp_alias_domains = [
    "lvao.ademe.fr",
    "quefairedemesobjets.ademe.fr",
    "longuevieauxobjets.ademe.fr",
    "quefairedemesobjets.fr",
    "quefairedemesdechets.fr",
  ]
}
