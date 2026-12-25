#!/usr/bin/env bash
# Whether production runs REF (default: the branch main, as it is now): prints the JSON of
# `security.py deployed`, plus "ref", the commit REF was resolved to.
#
#   production.sh [REF]
#
# The deploy job (deployment.job) of the run that started last, among the
# workflow's runs on deployment.events, must have succeeded on an ancestor of
# REF, and nothing deployed (deployment.paths) may differ between the two.
# Fails closed: a deployed commit that is not an ancestor, 300 files apart or
# more (the compare API lists no more), or any API error.
# Not seen: a re-run of a run older than the latest 100, and deployments by
# other workflows (docs/reference/infrastructure/security-updates.md).
# Needs GH_TOKEN and GITHUB_REPOSITORY. SECURITY_CONFIG overrides the
# configuration's path.
set -euo pipefail

config=${SECURITY_CONFIG:-.github/security.json}
workflow=$(jq -r .deployment.workflow "$config")
job=$(jq -r .deployment.job "$config")
# push: every push to main deploys. release: production is deployed by
# publishing a release, whose run is on the tag, not on main; workflow_dispatch
# also deploys, a rollback for instance.
events=$(jq -c '.deployment.events // [.deployment.event // "push"]' "$config")

# heads/main: the branch, never a tag of the same name.
ref=$(gh api "repos/$GITHUB_REPOSITORY/commits/${1:-heads/main}" --jq .sha)
[[ "$ref" =~ ^[0-9a-f]{40}$ ]] || { echo "::error::Unexpected commit $ref" >&2; exit 1; }

# Runs ordered by when they started: a re-run (a rollback to an older
# release) starts again, but keeps its place in the list by creation. The
# first one whose deploy job is known says what production runs. A run not
# over yet whose job is not listed or not over (jobs of a reusable workflow
# appear late) is a deployment in progress. A finished run without the job
# deployed nothing of it (skipped) or was replaced in the queue.
# Each call is an assignment of its own: any API error stops here (set -e).
if [ "$(jq -r 'index("push") != null' <<< "$events")" = true ]; then
    runs=$(gh run list --workflow "$workflow" --branch main --event push --limit 100 --json databaseId,startedAt,event)
else
    runs=$(gh run list --workflow "$workflow" --limit 100 --json databaseId,startedAt,event)
fi
ids=$(jq -r --argjson ev "$events" \
    '[.[] | select(.event as $e | $ev | index($e))]
     | sort_by(if (.startedAt // "") < "1971" then "9999" else .startedAt end) | reverse
     | .[0:10][].databaseId' <<< "$runs")
run=null
for id in $ids; do
    view=$(gh run view "$id" --json headSha,status,jobs)
    # Any job of the same deployment (the deploy job's caller, e.g.
    # "🔴 Deploy webapp / ") that failed decides too: a rollout that failed
    # after the migrations skips the smoke tests, and production is then
    # neither the old release nor the new one.
    found=$(jq -c --arg j "$job" '
        . as $r | ($j | split(" / ")[0] + " / ") as $p
        | ([.jobs[] | select(.name == $j and .conclusion != "skipped")] | first) as $job
        | ([.jobs[] | select((.name | startswith($p)) and (.conclusion | IN("failure", "cancelled", "timed_out", "startup_failure")))] | first) as $bad
        | if $bad then {sha: $r.headSha, status: "completed", conclusion: $bad.conclusion}
          elif $job and $job.status == "completed" then {sha: $r.headSha, status: "completed", conclusion: $job.conclusion}
          elif $job or $r.status != "completed" then {sha: $r.headSha, status: "in_progress", conclusion: null}
          else empty end' <<< "$view")
    if [ -n "$found" ]; then
        run=$found
        break
    fi
done

changed=$(mktemp)
compare=$(mktemp)
trap 'rm -f "$changed" "$compare"' EXIT
sha=$(jq -r '.sha // empty' <<< "$run")
if [ -n "$sha" ]; then
    gh api "repos/$GITHUB_REPOSITORY/compare/$sha...$ref" > "$compare"
    if ! jq -e '(.status == "ahead" or .status == "identical") and (.files | length) < 300' "$compare" > /dev/null; then
        run=$(jq -c '.conclusion = "not comparable with the commit checked"' <<< "$run")
    fi
    # A rename out of a deployed path changes what is deployed too.
    jq -r '.files[] | .filename, (.previous_filename // empty)' "$compare" > "$changed"
fi
python3 "$(dirname "$0")/security.py" --config "$config" deployed --run "$run" --changed-since "$changed" | jq --arg ref "$ref" '. + {ref: $ref}'
