#!/usr/bin/env bash
# Whether production runs REF (default: the branch main, as it is now): prints the JSON of
# `security.py deployed`, plus "ref", the commit REF was resolved to.
#
#   production.sh [REF]
#
# The deploy job (deployment.job) of the latest run of deployment.workflow on
# deployment.event that reached it must have succeeded, on an ancestor of REF,
# and nothing deployed (deployment.paths) may differ between the two. Fails
# closed: a deployed commit that is not an ancestor, 300 files apart or more
# (the compare API lists no more), or any API error.
# Needs GH_TOKEN and GITHUB_REPOSITORY. SECURITY_CONFIG overrides the
# configuration's path.
set -euo pipefail

config=${SECURITY_CONFIG:-.github/security.json}
workflow=$(jq -r .deployment.workflow "$config")
job=$(jq -r .deployment.job "$config")
# push: every push to main deploys. release: production is deployed by
# publishing a release, whose run is on the tag, not on main.
event=$(jq -r '.deployment.event // "push"' "$config")
on_main=(--branch main)
[ "$event" = push ] || on_main=()

# heads/main: the branch, never a tag of the same name.
ref=$(gh api "repos/$GITHUB_REPOSITORY/commits/${1:-heads/main}" --jq .sha)
[[ "$ref" =~ ^[0-9a-f]{40}$ ]] || { echo "::error::Unexpected commit $ref" >&2; exit 1; }

# The deploy job that started last, across the latest runs: a re-run of an
# older release (a rollback) keeps its run's place in the list, not its job's
# time. A run not over yet whose job is not listed or not over (jobs of a
# reusable workflow appear late) is a deployment in progress. A finished run
# without the job deployed nothing (skipped) or was replaced in the queue.
ids=$(gh run list --workflow "$workflow" "${on_main[@]}" --event "$event" --limit 10 --json databaseId --jq '.[].databaseId')
run=$(for id in $ids; do
    gh run view "$id" --json headSha,status,jobs | jq -c --arg j "$job" '
        . as $r | ([.jobs[] | select(.name == $j and .conclusion != "skipped")] | first) as $job
        | if $job and $job.status == "completed" then
            {sha: $r.headSha, status: "completed", conclusion: $job.conclusion, started: $job.startedAt}
          elif $job or $r.status != "completed" then
            {sha: $r.headSha, status: "in_progress", conclusion: null, started: "9999"}
          else empty end'
done | jq -sc 'sort_by(.started) | last // null | if . then del(.started) else . end')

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
