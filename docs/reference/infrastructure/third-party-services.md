# Third-party services as code

Inventory of the third-party services the project uses, and whether each one is
managed with OpenTofu. Scaleway is managed in full; see
[provisioning](provisioning.md).

## Managed with OpenTofu

| Service                            | Stack                           | Provider              | What the stack manages                                                                                                                                               |
| ---------------------------------- | ------------------------------- | --------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Sentry** (beta.gouv.fr instance) | `preprod/sentry`, `prod/sentry` | `jianyuan/sentry`     | One client key (DSN) per environment with a rate limit. In prod, the settings shared by the project: inbound filters and a new issue alert.                          |
| **PostHog EU**                     | `prod/posthog`                  | `posthog/posthog`     | The feature flags of the A/B tests ([A/B testing](../webapp/ab-testing.md)).                                                                                         |
| **GitHub**                         | `prod/github`                   | `integrations/github` | The `preprod`, `preview` and `prod` deployment environments, the deployment rule of `prod`, and the `PREPROD_DB_WEBAPP_DSN` secret, built from the preprod database. |

Each stack reads its token from Scaleway Secret Manager (`secrets.example.json`)
and is applied by hand: no workflow applies it. Bootstrap and imports:
[third-party stacks](../../how-to/infrastructure/third_party_stacks.md).

Sentry and the organization belong to beta.gouv.fr: the stacks only manage what
sits inside our project. The project, its members and the organization are out
of reach (they need organization admin rights).

`sentry_issue_alert` is deprecated by the provider in favor of `sentry_alert`,
which uses the newer monitors API of sentry.io. The beta.gouv.fr instance is
self-hosted: the stack keeps the issue alert API until the instance offers the
newer one.

## Not managed with OpenTofu

| Service                                                                                                             | Why                                                                                                                                         | What to do instead                                                                                                                                                                                                                                          |
| ------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Cloudflare** (zones `ademe.fr` and `quefairedemesobjets.ademe.fr`)                                                | Held by ADEME's IT department.                                                                                                              | Ask IT for the DNS changes (for instance the switch of the public domains to the WAF), or for an API token scoped to `quefairedemesobjets.ademe.fr`, with `Zone:DNS:Edit`. With such a token, `cloudflare/cloudflare` could manage the zone's records here. |
| **OVH** (zone `incubateur.ademe.dev`, preprod)                                                                      | Held by the incubator.                                                                                                                      | Same as Cloudflare, with `ovh/ovh`.                                                                                                                                                                                                                         |
| **Matomo** (`stats.beta.gouv.fr`)                                                                                   | Shared instance; the only provider (`nicole-ashley/matomo`, 0.0.x) covers the tag manager alone.                                            | Site IDs stay in the settings.                                                                                                                                                                                                                              |
| **Metabase** (our instance)                                                                                         | Possible with `flovouin/metabase`: database connections, collections, permissions. Not needed while the team edits Metabase by hand.        | To reconsider if permissions drift.                                                                                                                                                                                                                         |
| **Vaultwarden**                                                                                                     | Possible with `maxlaverse/bitwarden`, which would write the generated passwords to the vault. It would give a CI token access to the vault. | Passwords copied by hand ([password rotation](../../how-to/infrastructure/rotate_db_passwords.md)).                                                                                                                                                         |
| **Mattermost**                                                                                                      | Immature providers; the project only uses an incoming webhook.                                                                              | Nothing reads the webhook today (see below).                                                                                                                                                                                                                |
| **Notion**, **Tally**                                                                                               | No usable provider; the project only uses IDs and form URLs.                                                                                | Settings.                                                                                                                                                                                                                                                   |
| **WAF** (Coolify of the incubator)                                                                                  | Not ours.                                                                                                                                   | [WAF](../../how-to/waf/README.md).                                                                                                                                                                                                                          |
| BAN, geo.api.gouv.fr, data.gouv.fr, INSEE / Sirene, annuaire-entreprises, Google Maps, Google Search Console, cdnjs | Public APIs or static files: nothing to manage.                                                                                             | —                                                                                                                                                                                                                                                           |
| Dashlord                                                                                                            | Configured by pull request in its own repository.                                                                                           | —                                                                                                                                                                                                                                                           |

## Leftovers found during the inventory

Not removed by the stacks; to clean up by hand once checked:

- Repository secrets that no workflow reads: `SCALINGO_PREPROD_APP`,
  `SSH_PRIVATE_KEY`, `DUPLICATE_API_TOKEN`, `PREPROD_DATABASE_URL` (left from
  Scalingo) and `MATTERMOST_WEBHOOK_URL` (deployment notifications, no longer
  sent).
- The `preprod` and `prod` environments still hold `AWS_ACCESS_KEY_ID`,
  `AWS_SECRET_ACCESS_KEY`, `DATABASE_URL`, `NOTION_TOKEN`,
  `POSTHOG_PERSONAL_API_KEY`, `SECRET_KEY` and `SENTRY_DSN`: the containers read
  them from Secret Manager since the move to Scaleway.
