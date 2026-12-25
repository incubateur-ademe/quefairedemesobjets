#!/usr/bin/env bash
# One comment of a workflow on a pull request, edited in place at each run,
# found by its marker (default: the gate's). Not `gh pr comment --edit-last`:
# the gate and preview.yml both post as github-actions[bot], and would edit
# each other's comment.
#
#   pr-comment.sh PR BODY [MARKER]        (GH_TOKEN, GITHUB_REPOSITORY)
set -euo pipefail

pr=${1:?usage: pr-comment.sh PR BODY}
marker="<!-- ${3:-security-gate} -->"
body="$marker
$2"
id=$(gh api "repos/$GITHUB_REPOSITORY/issues/$pr/comments" --paginate \
    --jq ".[] | select(.user.login == \"github-actions[bot]\" and (.body | startswith(\"$marker\"))) | .id" | head -1)
if [ -n "$id" ]; then
    gh api -X PATCH "repos/$GITHUB_REPOSITORY/issues/comments/$id" -f body="$body" > /dev/null
else
    gh api "repos/$GITHUB_REPOSITORY/issues/$pr/comments" -f body="$body" > /dev/null
fi
