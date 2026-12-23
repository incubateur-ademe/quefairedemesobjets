# CI/CD Documentation

This documentation describes the different CI/CD workflows of the project and what happens in each use case.

## Python / uv in CI

Python jobs use a **single workspace virtual environment** at the repo root, synced with semantic dependency groups:

- **`--group lint`**: Black + Ruff for CI linter.
- **`--group dev`**: lint + test (pytest, factory-boy) + djade + pre-commit for CI tests / checks.
- **`--group dev --group webapp-dev`**: Full local dev (adds Django runserver tooling, debug toolbar, etc.).

`uv sync` always runs from the repo root (the workspace root). The reusable job [`.github/workflows/_pytest-job.yml`](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/.github/workflows/_pytest-job.yml) syncs `--group dev` from root, then runs `make -C <webapp|data-platform> <target>`.

## Creating or updating a Pull Request

When a Pull Request is created, updated or marked as ready for review (events `opened`, `synchronize`, `ready_for_review` or `converted_to_draft`), the **💣 Pull request** workflow ([review.yml](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/.github/workflows/review.yml)) is triggered.

One reusable workflow runs per app: **🌐 Webapp** ([ci-webapp.yml](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/.github/workflows/ci-webapp.yml)), **📊 Data platform** ([ci-data-platform.yml](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/.github/workflows/ci-data-platform.yml)), **🧐 Revue** ([ci-revue.yml](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/.github/workflows/ci-revue.yml)) and **🏗️ Infrastructure** ([ci-infrastructure.yml](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/.github/workflows/ci-infrastructure.yml)). They run in parallel and always to the end, so a pull request shows all its failures at once, and `✅ CI` fails if one of them fails.

**🏗️ Infrastructure** also covers the nginx configuration: `make nginx-check` renders `servers.conf.erb` in each mode it serves (local, gateway) and runs `nginx -t` on each rendering. `make nginx-gateway-test` builds the gateway image and tests it serving the webapp against a fake Scaleway edge (`nginx/tests/compose.yml`).

A Pull Request does not deploy to `preprod`. The optional preview ([preview-up.yml](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/.github/workflows/preview-up.yml)) is triggered by the `preview` label. It is a separate workflow: it does not wait for CI, and a CI failure does not stop it.

The `review` label asks for an automated pre-review ([pre-review.yml](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/.github/workflows/pre-review.yml)): [PR-Agent](https://github.com/The-PR-Agent/pr-agent) sends the diff to a model hosted by [Albert API](https://albert.api.etalab.gouv.fr) and posts its review as a comment. It works on draft pull requests too, and does not replace a human review. Remove the label and add it again to get a new review.

Draft pull requests run no CI or E2E: they start when the pull request is marked as ready for review, and converting a pull request to draft cancels what is running.

In a [stack of pull requests](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/optimizing-ci-for-stacked-pull-requests), only the top pull request runs CI and E2E, as it contains the changes of the whole stack. Lower pull requests report the required checks as skipped so they stay mergeable, which means a lower pull request can merge even if the top one fails: check the top pull request before merging.

The `🔎 Scope` job reads this from the API rather than from the event, as it is more recent than the payload. `gh stack submit` opens each pull request before linking the stack and no workflow event follows, so a pull request opened as ready for review usually does not know its stack yet and runs CI once.

To avoid this, open a stack as drafts, then mark its pull requests as ready: `gh stack submit --auto` creates drafts by default, unlike `--open` or the interactive editor. A push made before linking new pull requests into a stack has the same effect on the pull request that was the top one.

When the top pull request is closed without merging, the new top keeps its skipped checks until its next push.

On a Pull Request, only the apps matching the changed files run, the others being skipped by `review.yml`: [ci-areas.yml](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/.github/ci-areas.yml) maps files to areas for `dorny/paths-filter`, and an unrecognised file runs everything. In a stack, files are compared with the stack base, so the top pull request covers the whole stack. A webapp change also runs the data platform jobs, as the DAGs import the webapp, but not the other way round.
`ml_deduplication` has no CI job in `review.yml`: its image is built separately, on pushes touching `ml_deduplication/**` and on releases, by the `🐳 ML inference image` workflow (see [ML Deduplication](../data-platform/ml-deduplication.md)). Everything runs on `main`.

The required check is `✅ CI`: it fails if a CI job failed or was cancelled, and passes if they were skipped. Requiring the jobs themselves would let a pull request merge with a failed linter, as a skipped job counts as passed.

Trivy looks for `HIGH` and `CRITICAL` vulnerabilities that have a fix, in two places:

- **Lockfiles**, on a pull request that changes one (`🔍 Trivy lockfiles` in `review.yml`). The job fails when it finds one, but it is not part of `✅ CI`: the pull request shows it in red and can still be merged.
- **Docker images**, before their push, for Airflow and ML inference ([trivy-scan-and-push](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/.github/actions/trivy-scan-and-push/action.yml)). This one blocks: an image with a vulnerability is not pushed, so it is not deployed. The webapp image of previews is not scanned.

An accepted vulnerability goes in [.trivyignore](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/.trivyignore), with an expiry date.

Python tests run on 4 pytest-xdist workers, against PostgreSQL in memory. Migrations are the slowest part of a test run and each worker would replay them, so [prepare-test-databases](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/.github/actions/prepare-test-databases/action.yml) restores a dump cached on `uv.lock` and the migrations, then clones it per worker. A pull request that changes either migrates once per job, until `main` has saved the new dump.

### Review workflow flow

```mermaid
graph TD
    A[Pull request] --> B[Scope<br/>draft, stack, changed areas]
    B --> C[Webapp]
    B --> D[Data platform]
    B --> F[Revue]
    B --> H[Infrastructure]
    B --> E[E2E<br/>with the frontend label<br/>or a change in .github]
    B --> T[Trivy lockfiles<br/>not required]
    C --> G[CI, the required check]
    D --> G
    F --> G
    H --> G
```

## Merging a PR into main

When a Pull Request is merged into the `main` branch, the **🌚 Main to preprod** workflow ([cd.yml](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/.github/workflows/cd.yml)) is triggered.

Deployment to `preprod` does not wait for CI, and a CI failure does not stop it. CI runs in parallel, as on a pull request. The draft release is only updated when CI and the Airflow and nginx gateway deployments succeeded.

A new commit on `main` cancels only the checks of the previous one. Deployments are never cancelled: they queue per target, and a newer pending one replaces an older pending one, so the last commit gets deployed.

Airflow and the nginx gateway are deployed by applying their Terragrunt stack (`airflow_containers`, `nginx_containers`) with the new image tag, through [\_terragrunt-apply-stack.yml](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/.github/workflows/_terragrunt-apply-stack.yml): the stack is planned, the plan is applied, then the workflow waits for the containers to be `ready`. A deployment therefore also ships any change merged in the stack (environment variables, sizing, probes), and no container is updated outside of OpenTofu. The secrets of the stack are read from Scaleway Secret Manager, see [Provisioning](provisioning.md#configuration).

The Scaleway key of the `preprod` and `prod` GitHub environments needs, on the project: read and write on the `lvao-terraform-state` bucket, `SecretManagerReadOnly` and `SecretManagerSecretAccess`, and the rights to manage the containers. The Terraform state has no lock: the workflows queue the applies of a stack, and a manual apply must not run during a deployment.

### Webapp on Scaleway

The webapp and its django-tasks worker run as Scaleway containers (stack `webapp_container`). `cd.yml` (on `preprod`) and `deploy.yml` (on `prod`) deploy them through [\_deploy-webapp.yml](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/.github/workflows/_deploy-webapp.yml). The **🟣 Deploy webapp to Scaleway** workflow ([deploy-webapp-scaleway.yml](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/.github/workflows/deploy-webapp-scaleway.yml)) does the same by hand, on `preprod` or `prod`:

1. the webapp image is built and pushed;
2. `bin/post_deploy` (migrations) runs from the new image in the stack's private `manage` container, with the environment the webapp gets ([post_deploy.sh](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/scripts/infrastructure/post_deploy.sh)). Only that container is applied first, then `POST /run` runs `bin/post_deploy` ([manage_server.py](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/webapp/bin/manage_server.py)). If it fails, the webapp and worker are untouched. Its stdout is in the job log, its stderr in Cockpit (an error can quote a row). A private container and not a Serverless Job: Jobs cannot join a Private Network. To run it again by hand, with the image the stack last applied: `make -C infrastructure manage-run ENV=<env>`;
3. the stack is planned with the new image tag;
4. the plan is applied, which rolls the new image out;
5. the gateway stack is applied with the image it already runs. It carries the webapp image as `WEBAPP_RELEASE`, so its instances are recreated and their cache starts empty.

### CD workflow flow

```mermaid
graph TD
    A[Push on main] --> C[CI of each app]
    A --> W{Confirm deployment to preprod?}
    W -->|Yes| G[Build Airflow images and apply the airflow_containers stack]
    W -->|Yes| N[Build the gateway image and apply the nginx_containers stack]
    A --> E[E2E tests]
    C --> H[Update of the draft release]
    G --> H
    N --> H
```

### Hotfix

A pull request labeled `hotfix` gets its draft release as soon as it is merged: the **🔢 Release Hotfix** job of `cd.yml` does not wait for CI nor for the deployments to `preprod`, which go on in parallel. The release can then be published at once to deploy to production (see below).

- The label must be on the pull request when it is merged: it is read from the merged pull request of the pushed commit.
- The pull request still needs its required checks to be merged.
- Production then runs code that `preprod` may not have received yet, and that CI has not checked on `main`.

#### Releasing a hotfix

1. Label the pull request `hotfix` before merging it.
2. List what `main` holds since the last release: the current draft release, or the comparison of the last tag with `main`.
3. Revert on `main` every pull request that must not reach production yet.
4. Merge the hotfix, check the draft release, then publish it.

⚠️ The release holds every pull request merged since the previous one, not only the hotfix. What is on `main` should normally be fit for production: a pull request that is not must be reverted on `main` before the release is published, and reopened afterwards.

## Publishing a release

When a release is published on GitHub (event `published`), the **🌞 Release to production** workflow ([deploy.yml](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/.github/workflows/deploy.yml)) is triggered to deploy to production.

The tagged version of the code is deployed to the `prod` environment. Airflow images built for `preprod` on the same commit are tagged with the version number instead of being built again. If one is missing, for example because of the registry cleanup, all of them are built.

Each production deploy of the webapp (`_deploy-webapp.yml`, also run by `deploy-webapp-scaleway.yml`):

1. **Backs the database up** (`.github/scripts/scw-db-backup.sh`, database `webapp` of `lvao-prod-webapp`), before `bin/post_deploy` and its migrations. The automatic backups are daily: this one is the state just before the migrations. It takes about 3 minutes and expires after 14 days. If it fails, the deploy stops before touching the database.
2. Runs `bin/post_deploy`, then rolls the containers out and purges the gateway cache.
3. **Smoke-tests production** through its public hostname (`.github/security/smoke.sh`, checks in `.github/security.json`): `/healthz/`, the home page, a random page of `sitemap-pages.xml`, the Wagtail login form, a 404, and no Django error page. `make smoke` runs them from a laptop.
4. **Posts on Discord** (`SECURITY_WEBHOOK_URL`) when any of these steps fails.

### Deploy workflow flow

```mermaid
graph TD
    C[Deployment of the webapp release version to production]
    F{Images of this commit<br/>in the registry?}
    F -->|Yes| R[Tag them with the version number]
    F -->|No| B[Build and tag with the version number]
    R --> H[Apply of the airflow_containers stack in production]
    B --> H
```

## Scheduled workflows

### Database synchronization

The `sync_databases.yml` workflow synchronizes production data to preproduction.

**Schedule**: Every Sunday at midnight (cron: `0 0 * * SUN`)

**Actions performed**:

- Restore the production database to preproduction
- Run migrations, through [webapp_run.sh](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/scripts/infrastructure/webapp_run.sh) against preprod
- Reset the suggestions table
- Create the remote database server between webapp and warehouse
- Synchronize S3 buckets (copy from prod to preprod)

### Renovate

The `renovate.json` file configures automatic dependency updates, opened by the
[Renovate](https://github.com/apps/renovate) GitHub App, hosted by Mend.

**Schedule**: Every Tuesday before 09:00 UTC, for releases at least 3 days old (7 days for npm, where most supply-chain attacks land). Security updates (`vulnerabilityAlerts`) come at any time, without a minimum age, labelled `dépendances` and `sécurité`.

GitHub Actions are pinned by commit SHA, with the version in a comment (`helpers:pinGitHubActionDigests`).

**Managers**:

- **pep621**: Python dependencies of the uv workspace
- **npm**: JavaScript dependencies (grouped by categories: parcel, jest, eslint…)
- **GitHub Actions**: Actions used in the workflows
- **Terraform**: Terraform providers and modules in `/infrastructure`

Pending and ignored updates are listed in the "Dependency Dashboard" issue.

### Documentation publication

The `publish-docs.yml` workflow automatically publishes the documentation to GitHub Pages.

**Trigger**: On every push to the `main` branch

The documentation is available here: https://incubateur-ademe.github.io/quefairedemesobjets/README.html

## Environments

The project uses several GitHub environments to store environment variables specific to each of them: **preprod** and **prod**.

## Notifications

Production deployments trigger Mattermost notifications in the `lvao-tour-de-controle` channel:

- Deployment start notification
- Success notification with URL
- Failure notification with a link to the logs
- Notification if the site is down after deployment
