# Preview environments

Ephemeral, per-PR deployments of the webapp on Scaleway, provisioned with
OpenTofu/Terragrunt from CI.

## How to use

1. Add the `preview` label to a pull request.
2. `preview-up.yml` builds the webapp Docker image, applies the terragrunt
   stack and posts a sticky comment on the PR with the environment URL.
3. Every push to the PR rebuilds the image and redeploys the same
   environment (same URL).
4. The environment is destroyed when the PR is closed or the `preview`
   label is removed. A nightly garbage collector also destroys any preview
   whose PR has been closed for more than 24 hours, or is open without the
   `preview` label.

Two optional labels change how the environment is built:

| Label             | Effect                                                                                                                                     |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| `preview:cleardb` | Re-seeds the database on every push instead of keeping it.                                                                                 |
| `preview:isoprod` | Replicates production, for beta tests: database seeded from the latest production backup, container always on (`min_scale=1`) with 2 vCPU. |

`preview:isoprod` can be added with `preview` or later: the database is
re-seeded from the other source whenever the label is added or removed
(on the next push when removed).

## Decisions

| Topic               | Decision                                             | Rationale                                                                                                                                                                                                                                                                                                                                               |
| ------------------- | ---------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Env keying          | **PR number** (`pr-<n>`)                             | Stable URL across pushes, one env per PR, destroyed on close.                                                                                                                                                                                                                                                                                           |
| Trigger             | **Label-gated** (`preview` label), 5 at most         | Each up run builds a Docker image and seeds a DB: real cost, several minutes. Labeling opts a PR in. A 6th preview is refused (`capacity` job of `preview-up.yml`); existing ones are always updated.                                                                                                                                                   |
| Hostname            | **Scaleway generated domain**                        | No DNS to manage. The hostname derives from the PR number and is the only `ALLOWED_HOSTS` entry; the probes are answered before the host check.                                                                                                                                                                                                         |
| Custom hostname     | **`pr-<n>.<preview_domain>` on the preprod gateway** | `pr-<n>.incubateur.ademe.dev`, on once `webapp_enabled` is set in `preprod/env.hcl`. One server block of the preprod gateway serves every PR (no gateway redeploy per PR); each PR only attaches its domain to the gateway container, for its certificate (50 per container at most: beyond, the preview stays on its Scaleway address with a warning). |
| Container namespace | **Dedicated `qfdmod-preview` namespace**             | Isolation from preprod; the cleanup cron can list it exhaustively.                                                                                                                                                                                                                                                                                      |
| DB seeding          | **`pg_dump` sample DB → `pg_restore`**               | Realistic data on the carte from the preprod sample database.                                                                                                                                                                                                                                                                                           |
| Isoprod seeding     | **Latest Scaleway backup of prod**                   | With `preview:isoprod`, the seed downloads the most recent ready backup of the `webapp` database of `lvao-prod-webapp` (one is taken every 24 h) instead of creating one: no extra load on production, data at most a day old.                                                                                                                          |
| Teardown            | **Scaleway CLI by naming convention**                | No terraform state needed to destroy, so a failed or partial apply can always be cleaned up. `preview_destroy.sh` is shared by destroy-on-close and the nightly GC.                                                                                                                                                                                     |
| GC rule             | **PR state, not resource age**                       | A preview is wanted iff its PR is open and labeled `preview`. Closed PRs get a 24h grace so a reopened PR keeps its environment.                                                                                                                                                                                                                        |

## Architecture

```
PR #123 labeled "preview"
        │
        ▼
┌─ preview-up.yml ─────────────────────────────────────────────┐
│ 1. build webapp image  → rg.fr-par.scw.cloud/ns-qfdmo/       │
│                          webapp:pr-123-<shortsha>            │
│ 2. terragrunt apply of                                       │
│      infrastructure/environments/preview/pr-123/             │
│      (materialised from _template at runtime):               │
│      database and bucket, bin/post_deploy from the new       │
│      image, then the container                               │
│ 3. sticky PR comment with the URL                            │
└──────────────────────────────────────────────────────────────┘

Per-PR resources (state: lvao-terraform-state/preview/pr-<n>/…):
├── database        DB + user + privilege on the EXISTING preprod
│                   RDB instance, PostGIS extensions, seeded from
│                   the sample DB
├── object_storage  throwaway media bucket, force_destroy,
│                   1-day object expiry; container reuses the
│                   project-wide SCW key (no bucket-scoped IAM key,
│                   see Limitations)
├── container       serverless container in the shared
│                   qfdmod-preview namespace, described by
│                   _envcommon/webapp_container.hcl like preprod
│                   and prod, min_scale=0,
│                   tagged preview / preview-pr-<n>
│                   (isoprod: min_scale=1, 2 vCPU, extra tag
│                   preview-isoprod)
└── gateway_domain  pr-<n>.<preview_domain> attached to the preprod
                    gateway container, applied apart: a failure
                    leaves a warning, not a failed deploy (nothing
                    while preview_domain is empty)

Shared (one-time):
└── qfdmod-preview container namespace
    (infrastructure/environments/preview/namespace)
```

The image tag embeds the PR head SHA (`pr-<n>-<shortsha>`) so each push
changes the container's `registry_image`, which is what forces Scaleway to
redeploy.

State keys and the `environment` terragrunt input (`pr-<n>`) derive from
the materialised directory path through `root.hcl` — the per-PR stacks
carry no backend overrides.

Teardown does not use terragrunt: `scripts/infrastructure/preview_destroy.sh`
finds the gateway domain, container, database, user, bucket and state objects of a PR by
name and deletes them with the `scw`/`aws` CLIs. It is idempotent and takes
`--dry-run`. Three paths call it:

1. PR closed or `preview` label removed → `preview-down.yml`
2. Nightly GC (`preview-cleanup.yml`): lists every preview resource left in
   Scaleway, and destroys those whose PR is closed for more than 24h
   (`grace_hours` input) or open without the `preview` label. Supports
   `dry_run=true`.
3. Manual `workflow_dispatch` of `preview-down.yml` with a PR number

Old `pr-*` image tags are reaped by the existing weekly
`scaleway_container_registry_delete_old_tags.yml` job (keeps the 30 most
recent tags per image).

## Bootstrap (one-time setup)

Everything is automated by `infrastructure/Makefile`. With the Scaleway
credentials exported in your shell (or in the repo root `.env`):

```bash
export SCW_ACCESS_KEY=…              # able to manage RDB databases/users,
export SCW_SECRET_KEY=…              # object storage, IAM and containers
export SCW_DEFAULT_PROJECT_ID=…
export SCW_DEFAULT_ORGANIZATION_ID=…
export SCALEWAY_DOCKER_SECRET=…      # registry push credential

make -C infrastructure preview-bootstrap
```

The previews read their own secrets (Django `SECRET_KEY`, `NOTION_TOKEN`)
from Scaleway Secret Manager like the other stacks, one secret shared by
every preview:

```bash
make -C infrastructure secrets-push ENV=preview STACK=container FILE=path/to/secrets.json
```

The seed source is derived from the outputs of the preprod `database` and
`database_sample` stacks.

`preview-bootstrap` runs three idempotent steps, also callable individually:

1. `preview-github-env` — creates the GitHub `preview` environment and
   pushes the secrets above.
2. `preview-namespace` — `terragrunt apply` of the shared `qfdmod-preview`
   container namespace (interactive: review the plan before approving).
3. `preview-label` — creates the `preview` and `preview:isoprod` labels
   on the repository.

## Validation checklist

On a test PR:

- [ ] Labeling creates the env; the sticky comment links a working URL
- [ ] Migrations ran, sample data visible on the carte, `/healthz` green
- [ ] A second push updates the same env, same URL
- [ ] Removing the label (or closing the PR) destroys all three stacks
- [ ] State objects gone from `lvao-terraform-state/preview/pr-<n>/`
- [ ] GC dry-run (`preview-cleanup.yml` with `dry_run=true`) lists the
      previews of closed PRs and keeps open labeled ones
- [ ] With `preview:isoprod`: the seed log names a production backup and
      shows production-sized row counts, and the container reports
      `min_scale=1` and 2 vCPU

## Limitations / out of scope

- An isoprod preview holds a full copy of production, personal data
  included (accounts and sessions at least), behind a public URL. Nothing is scrubbed after the restore.
- Each isoprod database is a full production copy on the preprod RDB
  instance (20 GB volume, shared with the preprod and sample databases):
  check the free space before labeling a second one.

- Webapp only: no Airflow/data-platform previews, no warehouse database
  (`bin/post_deploy` skips `create_remote_db_server` when `DB_WAREHOUSE`
  is unset).
- The image runs gunicorn only, without nginx: no cache, no PostHog or IGN
  proxy. `BLOCK_ROBOTS=true` sets the noindex meta tag. No django-tasks
  worker.
- Production is still served by Scalingo; the same image runs the Scaleway
  containers of preprod and prod, see [CI/CD](ci-cd.md#webapp-on-scaleway).
- Custom URLs (`pr-<n>.<preview_domain>`) need the wildcard CNAME
  `*.<preview_domain>` pointing at the preprod gateway. Scaleway issues one
  certificate per custom domain (HTTP-01, no wildcard certificate), 50 per
  container at most.
- No bucket-scoped IAM key for the media bucket: the CI Terraform credentials
  (`SCW_ACCESS_KEY`/`SCW_SECRET_KEY`) lack IAM write permission, so the
  container reuses those project-wide credentials for S3 access instead of a
  bucket-scoped key. Any preview container can therefore reach every bucket
  in the project, not just its own. Revisit once IAM write access is granted
  (see TODO below) — re-add `scaleway_iam_application` /
  `scaleway_iam_policy` / `scaleway_iam_api_key` in `preview_object_storage`,
  scoped to the bucket.

## TODO

- **Separate Scaleway project for previews**: currently all preview resources
  (containers, databases, buckets) are created in the same Scaleway
  project as preprod. A dedicated preview project would provide billing
  isolation and quota isolation. To implement: create a `preview` Scaleway
  project, add `SCW_PREVIEW_PROJECT_ID` as a GitHub secret in the `preview`
  environment, and update `_terragrunt-apply.yml` to pass it as
  `TF_VAR_project_id`.
- **Grant IAM write permission to the CI Scaleway key**: needed to restore
  bucket-scoped IAM credentials per preview (see Limitations above). Without
  it, the IAM isolation between previews and prod/preprod buckets is weaker
  than intended.
