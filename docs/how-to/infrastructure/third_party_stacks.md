# Bootstrap the third-party stacks (Sentry, PostHog, GitHub)

The stacks `preprod/sentry`, `prod/sentry`, `prod/posthog` and `prod/github`
manage services outside Scaleway ([inventory](../../reference/infrastructure/third-party-services.md)).
No workflow applies them: apply them by hand, after reading the plan.

Prerequisites: the Scaleway access of [provisioning](../../reference/infrastructure/provisioning.md)
(Secret Manager, state bucket and passphrase).

## 1. Tokens

Each stack reads one token from Scaleway Secret Manager: secret `<stack>` at
path `/terraform/<env>`, with the keys of its `secrets.example.json`.

| Stack                    | Key               | Token                                                                                                   | Scopes                                                                                      |
| ------------------------ | ----------------- | ------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| `sentry` (preprod, prod) | `sentry_token`    | sentry.incubateur.net → User settings → Auth Tokens                                                     | `project:admin` on `que-faire-de-mes-objets`. The beta.gouv.fr admins may have to grant it. |
| `posthog` (prod)         | `posthog_api_key` | PostHog EU → Personal API keys                                                                          | `feature_flag:read`, `feature_flag:write`, project 23277 only                               |
| `github` (prod)          | `github_token`    | GitHub → fine-grained personal access token, owner `incubateur-ademe`, repository `quefairedemesobjets` | Administration, Environments, Secrets: read and write                                       |

Write each one to a `secrets.json` next to the `secrets.example.json` (ignored
by git), then push it:

```sh
make -C infrastructure secrets-push ENV=preprod STACK=sentry
make -C infrastructure secrets-push ENV=prod STACK=sentry
make -C infrastructure secrets-push ENV=prod STACK=posthog
make -C infrastructure secrets-push ENV=prod STACK=github
```

Delete the `secrets.json` files afterwards.

## 2. Import what exists

A stack must not recreate what was made by hand: import it first, then check
that the plan changes nothing it should not.

### Sentry

The client keys are new (`lvao-preprod`, `lvao-prod`): nothing to import. The
webapp keeps its current DSN until step 4.

The inbound filters overwrite the project's current settings: read the plan.

Before applying `prod/sentry`, look at the project's alert rules (Alerts →
Alert rules): if a rule already alerts on new issues in production, import it
instead of creating a second one:

```sh
cd infrastructure/environments/prod/sentry
terragrunt import 'sentry_issue_alert.new_issue[0]' betagouv/que-faire-de-mes-objets/<rule id>
```

### PostHog

The flags already exist. For each flag to manage, for instance
`produit-carte-default-view-mobile`:

1. Read it, with the token of step 1:

   ```sh
   curl -s -H "Authorization: Bearer $POSTHOG_API_KEY" \
     "https://eu.posthog.com/api/projects/23277/feature_flags/?key=produit-carte-default-view-mobile" \
     | jq '.results[0] | {id, name, active, filters, ensure_experience_continuity, tags}'
   ```

2. Copy `name`, `filters` and the other fields into `feature_flags` in
   `prod/posthog/terragrunt.hcl`.
3. Import it, then plan: no change expected.

   ```sh
   cd infrastructure/environments/prod/posthog
   terragrunt import 'posthog_feature_flag.this["produit-carte-default-view-mobile"]' <id>
   terragrunt plan
   ```

### GitHub

Import the three environments, their two deployment rules and the secret:

```sh
cd infrastructure/environments/prod/github
terragrunt import 'github_repository_environment.this["preprod"]' quefairedemesobjets:preprod
terragrunt import 'github_repository_environment.this["preview"]' quefairedemesobjets:preview
terragrunt import 'github_repository_environment.this["prod"]' quefairedemesobjets:prod
gh api repos/incubateur-ademe/quefairedemesobjets/environments/prod/deployment-branch-policies \
  --jq '.branch_policies[] | "\(.type):\(.name) \(.id)"'
terragrunt import 'github_repository_environment_deployment_policy.this["prod:branch:main"]' quefairedemesobjets:prod:<id of main>
terragrunt import 'github_repository_environment_deployment_policy.this["prod:tag:v*"]' quefairedemesobjets:prod:<id of v*>
terragrunt import github_actions_secret.preprod_db_webapp_dsn quefairedemesobjets/PREPROD_DB_WEBAPP_DSN
```

GitHub never returns a secret's value: the first apply rewrites
`PREPROD_DB_WEBAPP_DSN` with the DSN built from `preprod/database`, which is the
value it should hold.

## 3. Apply

```sh
cd infrastructure/environments/<env>/<stack>
terragrunt plan
terragrunt apply
```

The plans and states hold the DSNs and the token values: they are encrypted
like the other stacks'. Never paste a plan's output.

## 4. Follow-ups

- **Sentry DSN**: once `<env>/sentry` is applied, `webapp_container` can read
  `dependency.sentry.outputs.dsn` instead of `SENTRY_DSN` in its Secret Manager
  secret. Then revoke the old key in Sentry.
- **Password rotation**: after a preprod rotation, applying `prod/github`
  replaces the manual update of `PREPROD_DB_WEBAPP_DSN` in
  [password rotation](rotate_db_passwords.md).
- **Leftover secrets**: see the list in the
  [inventory](../../reference/infrastructure/third-party-services.md).
