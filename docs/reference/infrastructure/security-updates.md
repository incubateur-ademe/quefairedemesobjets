# Security updates

Security fixes of **Django** and **Wagtail** ship to production without anyone, when the gate below finds them safe. Everything else opens a pull request, notifies on Discord and waits for a human. Scope: the site, through the uv workspace's lock (`uv.lock`, shared by `webapp` and `data-platform`: a fix also reaches the Airflow images, with the same release). npm, `ml_deduplication/`, `docs/` and the notebooks stay with human review.

The circuit comes from plusfraisautravail, where it runs in production; the code is the same, only `.github/security.json` and the hook into this repository's deployment differ, so that it can move to a shared repository.

Where things are:

| What | Where |
|---|---|
| Every value (lock, trusted packages, delays, smoke pages, labels, deployment) | `.github/security.json` |
| Every decision, with its tests | `.github/security/security.py`, `.github/security/tests/` |
| Smoke tests, Discord, the gate's comment, whether production runs main, a local check of a pull request | `.github/security/smoke.sh`, `notify.sh`, `pr-comment.sh`, `production.sh`, `check-pr.sh` |
| The watch, the poll loop, the gate | `.github/workflows/_security-{watch,poll,gate}.yml`, called by `security-{watch,poll,gate}.yml` |
| Backup and smoke tests of every production deploy | `_deploy-webapp.yml`, `_terragrunt-apply-stack.yml`, `.github/scripts/scw-db-backup.sh` ([CI/CD](ci-cd.md)) |

## The circuit

```
Wagtail notice (Discussions) ──► issue + Discord "be around at 14:00 UTC" ──► poll loop every 5 min
                                                                                     │
hourly watch, every 15 min Tue/Wed 11-17 UTC ◄───────────────────────────────────────┘
  │  advisories: the maintainers' own (Django release notes, Wagtail repository advisories) + OSV
  ├─► issue [ID] package — severity, per advisory affecting main; closed once main is fixed
  ├─► django/wagtail: fix pull request at once (uv lock --upgrade-package, commit via the API, signed)
  └─► any other package: Renovate's pull request, or ours after fallback_after_hours
                                   │
pull request by Renovate or the App ──► gate (pull_request_target, main's code, the PR read as data)
  ├─ not eligible ──► comment with the reasons, Discord if it is a security PR ──► human
  └─ eligible ──► Discord warning ──► ✅ CI green ──► production runs main ──► soak ──► re-check
                    ──► gate.auto_merge false: "ready", a human merges and releases
                    ──► gate.auto_merge true: the App merges, then publishes the release draft
                                   │
release published ──► deploy.yml ──► backup ──► bin/post_deploy (migrations) ──► rollout ──► smoke tests ──► Discord on failure
```

### Phases

- **Phase 0**: backup before `bin/post_deploy`, smoke tests of production, Discord, actions pinned by SHA, Renovate's `minimumReleaseAge`.
- **Phase 1** (now): watch and gate. `gate.auto_merge` is `false`: the gate says "ready" and a human merges, then publishes the release.
- **Phase 2**: `gate.auto_merge` `true`, once a real advisory went through phase 1. `gate.preview` stays `false`. Both settings are read from main, so a pull request cannot change them for itself.

## Measurements

Measured in December 2026 on 11 Django and 7 Wagtail security releases (raw data with the study of this circuit).

**Where advisories appear first**, delay after the upload to PyPI:

| Source | Django | Wagtail |
|---|---|---|
| Maintainers: Django's release notes and security archive, Wagtail's repository advisories | −4 min to +1 h | 0 to +45 min |
| NVD, GitHub advisory not yet reviewed (no package, no version: unusable) | +1 h to +5 h | +2 h to never |
| **Reviewed GitHub advisory, OSV, PyPI `vulnerabilities`** (what Renovate, `pip-audit` and `uv audit` read) | **median 9.5 days, 5.6 h to 72 days**, some never | 2 h to 66 days, 2 batches out of 7 still missing |

On plusfraisautravail, Renovate's PR for Django 6.0.11 came 9 days 16 h after the release: 5 h after GitHub reviewed the advisory. Renovate is not slow, its source is. Hence the watch reads the maintainers' own sources, and keeps OSV for every other package.

**When releases come out:**

- **Django** pre-announces every security release a week before ("Notice of upcoming Django security releases", django-announce mailing list), with the hour. 23 of 25 releases in 2024-2026 came out on a Tuesday or Wednesday, between the 1st and 7th of the month; in 2026 always between 12:53 and 15:21 UTC.
- **Wagtail** pre-announces in the *Security Announcements* category of its GitHub Discussions, 6 to 12 days before, with an hour (`around 1400 UTC`). Releases came out up to 4 h 49 after the announced hour.

So the watch runs hourly, every 15 min on Tuesdays and Wednesdays 11:00-17:00 UTC, and every 5 min from 1 h before to 6 h after a Wagtail announced hour. Django's notice is a mailing list without a feed: **subscribe the team's address to [django-announce](https://groups.google.com/g/django-announce)**; the Tuesday-Wednesday window covers its releases.

## The watch

`security-watch.yml`, hourly and in the Django window; `make security-watch` runs it now. Each run reads the whole state and does what is missing, so a late or skipped run loses nothing:

- **An issue per advisory affecting `main`**, titled `[ID] package — severity`, label `sécurité`. An ID that ever had an issue, open or closed, gets no new one; an OSV record that aliases an advisory already known from the maintainers gets none either. The watch closes its own issues once `main` is no longer affected, never one written by a person.
- **An issue per pre-announced Wagtail release** `[WAGTAIL-NOTICE-n] …` (only discussions opened by Wagtail's owners, members or collaborators) and a Discord message: someone should be around. Nothing automatic follows from it, besides the poll loop.
- **The fix pull request** of a trusted package as soon as its fixed release is on PyPI: branch `security/<package>-<version>`, `uv lock --upgrade-package <package>==<version>` on a runner without secrets, then one commit through the GraphQL API (`createCommitOnBranch`) with the App's token. GitHub signs it, as main's ruleset requires; a `git push` would not be signed. Not opened again if that branch exists (a human closed it) or if a bot's pull request of this repository already updates the package (Renovate's); a fork's or a person's pull request naming the package does not count. `uv lock` may run a package's build code (`dedupe` only ships sources): it runs in a job without any secret, in the uv image of the version of `.tool-versions`, on a copy of the repository, so that code can reach neither the runner's cache token nor anything the job runs next. Only the lock comes back, and goes, as an artifact, to the job holding the App's token.
- **Other packages**: Renovate opens their pull request (`vulnerabilityAlerts`). If it has not after `fallback_after_hours` (48 h), the watch opens one. The gate never lets those through: human review.
- If the fix cannot be prepared (the lock does not move to the fixed version), it says so once on the issue and on Discord, and tries again every hour.

## The gate

`security-gate.yml`, on `pull_request_target` of pull requests to `main`. It runs main's workflow and main's code, with write access and the secrets, on a **public** repository:

- it only looks at pull requests of `renovate[bot]` or of the App (`SECURITY_APP_BOT_LOGIN`), from this repository, not from a fork, and every commit of the pull request must be a verified one of either (anyone who can push to the branch could add one, and the squash merge would sign it as GitHub);
- it checks out the base commit, without credentials, and reads the pull request's files through the API **as data**: nothing of the pull request is installed, built or run;
- **labels never count**. `sécurité-auto` is only a display of its last decision.

A pull request is **eligible** only if all of these hold:

1. Only `uv.lock` changes, and in `webapp/pyproject.toml` at most the requirements on `django` and `wagtail`.
2. No package is added or removed, no source changes (registry, path, editable, git), the lock's options do not change, and the entry of every package whose version does not change is identical (no other file or hash behind the same version). Every changed package comes from `https://pypi.org/simple`, and every file the lock pins for it (URL and sha256) is one PyPI lists for that release.
3. `django` or `wagtail` changes, and was affected **at its old version** by an advisory of its **official source** (Django's release notes, Wagtail's repository advisories; an OSV record does not count).
4. Every change is a stable release of the same series (`8.1` → `8.1.1`, never `8.2`, never `rc`).
5. No changed package is still affected at its new version, and no advisory appears anywhere in the lock.
6. Every other package that changes is a dependency of the fixed package (a grouped update cannot ride along), and was published at least 24 h ago (`companions.min_age_hours`).
7. Every changed package has a wheel for the image (pure Python, or CPython Linux x86-64): nothing is built from sources.
8. No changed package adds a migration: the migration files of its old and new wheels, downloaded from PyPI and read as zips, are the same.
9. No changed release is yanked on PyPI.
10. **Django: its signed checksums.** Every file the lock pins for the new Django is listed, with the same sha256, in that release's checksum file on djangoproject.com, PGP-signed by one of the release managers' keys pinned in `trusted.django.signatures` (`.github/security/keys/django.asc`). A hijacked PyPI account is then not enough: the attacker would also need a release manager's private key. `gpgv` writes out only the text it verified, and only that text is read. Wagtail publishes no signature (nor do Django or Wagtail publish PEP 740 attestations on PyPI): its fixes wait instead (`gate.soak_minutes`).

Otherwise the gate comments with the reasons, and notifies Discord if it is a security pull request. It comments once and edits that comment at each run.

Then, for an eligible one, with the App's token:

0. **Warning** on Discord, with the run's link to cancel it, and when the merge may happen at the earliest. Best effort: a Discord outage does not hold the merge back.
1. **✅ CI** must pass on this commit.
2. **Production must run `main`**: the job « 🔴 Deploy webapp / 🔥 Smoke-test production » of the `deploy.yml` run that started last succeeded, and no other job of the webapp's deployment failed in it, and nothing that a release deploys changed on `main` since (`deployment.paths`: webapp, data platform, nginx, infrastructure, lock, deploy workflows). Otherwise merging, then releasing, would also ship what was never released. A deployment in progress is waited for. The deployed commit must be an ancestor of `main`, and fewer than 300 files apart (what the compare API lists); otherwise a human looks. The latest deploy is the run of `deploy.yml` (on `release` or `workflow_dispatch`) that started last, so a re-run of an older release (a rollback) counts; a run not over yet is a deployment in progress. Not seen: a re-run of one of the 100 runs before, and a production deploy by `deploy-webapp-scaleway.yml`. **After such a rollback, open an issue labelled `sécurité-pause`** until production runs the latest release again. Only the webapp's deployment counts (the jobs « 🔴 Deploy webapp / … »): a failed Airflow or nginx deploy does not hold security fixes back. Any failed job of the webapp's deployment does, even one that changed nothing (a failed image build), until the next successful deploy. A file renamed out of a deployed path counts. The `main` checked is kept for the next steps (`.github/security/production.sh`).
3. **Preview and window**: not used (`gate.preview` is `false`: speed first for security fixes, and rule 8 keeps out any fix that brings a migration). A security fix of Django or Wagtail merges once the CI passes and production runs main; production is smoke-tested after the rollout. Without a window, the only way to stop a fix is to cancel the gate's run, or close the pull request, while it waits for the CI.
5. **Soak**: no merge before the latest file upload of each trusted release plus `gate.soak_minutes` (Django 0, its checksums are signed; Wagtail 60 min). In the 2026 PyPI takeovers (LiteLLM, Telnyx), the malicious releases were quarantined within 2 h 30 to 3 h 45.
6. **Re-check**, just before the merge: the decision is computed again from the same files, with fresh advisories and PyPI facts (a yanked release, a new advisory), main's lock and manifest must not have changed since the pull request's base (the merge would combine two locks the gate never judged), `main` must still be the commit checked at step 2 (anything merged since would ship with the fix), and production must still run it (a rollback or a failed deployment since would ship everything up to main).
7. **Pause**: an open issue labelled `sécurité-pause` (`gate.pause_label`; only people with triage rights can label) holds back every automatic merge: the gate says "ready" instead. Close the issue to resume. A label never lets anything through, it can only hold merges back.
8. **Merge**, `gate.auto_merge` `true`: `gh pr merge --squash --match-head-commit`, as the App, with a fresh token, then Discord 🚀. A direct merge and not auto-merge: auto-merge would stay on after a later push by Renovate and merge a commit the gate never saw. `--match-head-commit` refuses a commit pushed while the gate ran, and the ruleset still refuses a merge its checks do not allow. Every run of the gate also turns off any auto-merge left on the pull request. With `gate.auto_merge` `false`: comment and Discord "ready to merge", a human merges.

9. **Release**, after an automatic merge: production follows a published release, not `main`. The gate waits for `cd.yml`'s « 🔢 Release » job on the merge commit (CI and preprod deployments over, release-drafter's draft written), checks that `main` is still that commit, that its parent is the `main` checked at step 2, that production still runs that `main`, and that the draft names the pull request, then publishes the draft as the App, with its tag pinned to the merge commit. That starts `deploy.yml`: backup, `bin/post_deploy`, rollout, smoke tests of production. Otherwise it says so on the pull request and on Discord, and a human publishes the release.

### When Trivy blocks a fix

`✅ CI` includes Trivy on the lockfiles: any HIGH or CRITICAL vulnerability that has a fix fails it, including one in another package, published while the fix waits. The gate does not work around it: it says on the pull request and on Discord that Trivy blocks it. Then, in a separate pull request: fix that vulnerability, or, if it cannot be fixed at once, add its ID to a `.trivyignore` at the root with an expiry date (`CVE-2026-1234 exp:2027-01-15`). Then run the gate again: for the App's pull request, close it, delete its branch and run `make security-watch`, which opens it again; for Renovate's, tick its "rebase" checkbox. A push or a reopen by a person does not start the gate (Actions policy, below), and a person's commit makes the pull request not eligible anyway.

## Setup, once

### 1. The GitHub App

`pfat-securite`, shared with plusfraisautravail (same client ID): repository permissions Contents read & write, Pull requests read & write, Issues read & write, Metadata read; nothing else, and in particular **not Workflows** nor Administration. Webhook off. Installed only on the repositories that use this circuit. Its private key gives write access to all of them: rotate it in every repository at once.

Why an App: a merge, a commit, a label or a release made with `GITHUB_TOKEN` starts no workflow, so the CI, the gate and the production deploy would never run. Its tokens last an hour and are scoped per step.

### 2. Variables and secrets of the repository

| Name | Kind | Value |
|---|---|---|
| `SECURITY_APP_CLIENT_ID` | variable | the App's Client ID |
| `SECURITY_APP_BOT_LOGIN` | variable | `pfat-securite[bot]` |
| `SECURITY_APP_PRIVATE_KEY` | secret | the App's private key |
| `SECURITY_WEBHOOK_URL` | secret | the Discord webhook |

Without the App, the watch still opens issues and notifies, and the gate still comments; the fix pull requests and the automatic merge wait for it.

### 3. Repository and ruleset

- Main's ruleset `main`: pull request, `✅ CI`, signed commits, targeting `main`. For phase 2, the App must be able to merge without a review: a bypass actor, or no required approval.
- **Actions policy** (Settings → Actions → Policies): GitHub blocks `pull_request_target` on public repositories by default, and the gate then fails at startup ("workflow file issue"). A policy allows that event for `.github/workflows/security-gate.yml` only, and only when `renovate[bot]` or `pfat-securite[bot]` triggers it.
- Labels `sécurité`, `dépendances`, `sécurité-auto`, `sécurité-pause`. No issue form sets `sécurité-pause`: only people with triage rights can.
- **Django's release managers**: when a release is signed by a key not in `trusted.django.signatures.fingerprints`, the fix goes to a human. Check the new key against the release manager's GitHub account and Django's announcement, then add its fingerprint and the key to `.github/security/keys/django.asc`, in a pull request.
- Subscribe the team's address to [django-announce](https://groups.google.com/g/django-announce): Django pre-announces its security releases there, a week before.

## Rolling back

An automatic fix never brings a migration (rule 8): revert its commit with a pull request, then publish a release. Purge the GitHub Actions caches afterwards (the image build shares them). The backup `before-deploy-<sha>` of the `webapp` database, taken by every production deploy, stays 14 days.

## Testing without risk

- `make security-test`: the tests of every decision (also run by `✅ CI`).
- `make security-check PR=<n>`: what the gate would say of any pull request, computed locally from the API, with the signed checksums verified (needs `gpgv`); changes nothing.
- `make smoke`: the smoke tests of production, or of `URL=…`.
- `make security-watch`: runs the watch now, on GitHub.

## Extraction to a shared repository

**Moves**: `security.py` and its tests, `smoke.sh`, `notify.sh`, `pr-comment.sh`, `check-pr.sh`, the reusable workflows `_security-{watch,poll,gate}.yml`. **Stays**: `.github/security.json`, the thin callers, the deployment's backup and smoke steps, the App, variables and secrets. Differences with plusfraisautravail are settings, not code: `notify.username`, `ecosystem.uv_version_file`, `deployment.events` and `deployment.release`.
