#!/usr/bin/env bash
# What the security gate would say of pull request PR, computed here: reads it
# through the API, verifies the maintainers' signed checksums as the gate does
# (needs gpgv), and changes nothing.
#
#   check-pr.sh PR
#
# SECURITY_APP_BOT_LOGIN: the App's login, as in the repository's variable.
set -euo pipefail

pr=${1:?usage: check-pr.sh PR}
cd "$(git rev-parse --show-toplevel)"
sec() { uv run -q --no-project --python 3.12 python .github/security/security.py "$@"; }
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
lock=$(jq -r .ecosystem.lock .github/security.json)
manifest=$(jq -r .ecosystem.manifest .github/security.json)
repo=$(gh repo view --json nameWithOwner --jq .nameWithOwner)
app=${SECURITY_APP_BOT_LOGIN:-$(gh variable get SECURITY_APP_BOT_LOGIN 2> /dev/null || true)}

read -r base head < <(gh pr view "$pr" --json baseRefOid,headRefOid --jq '"\(.baseRefOid) \(.headRefOid)"')
gh api "repos/$repo/pulls/$pr/files" --paginate --jq '.[] | .filename, (.previous_filename // empty)' > "$dir/files.txt"
gh api "repos/$repo/pulls/$pr/commits" --paginate \
    --jq '.[] | {sha, author: .author.login, verified: .commit.verification.verified}' | jq -s . > "$dir/commits.json"
raw() { gh api "repos/$repo/contents/$1?ref=$2" -H "Accept: application/vnd.github.raw"; }
raw "$lock" "$base" > "$dir/base.lock"
raw "$lock" "$head" > "$dir/head.lock"
raw "$manifest" "$base" > "$dir/base.toml"
raw "$manifest" "$head" > "$dir/head.toml"

export GH_TOKEN="${GH_TOKEN:-$(gh auth token)}"
sec advisories --lock "$dir/base.lock" --lock "$dir/head.lock" > "$dir/advisories.json"
sec release-info --base-lock "$dir/base.lock" --head-lock "$dir/head.lock" > "$dir/releases.json"

mkdir -p "$dir/signed"
sec signatures --base-lock "$dir/base.lock" --head-lock "$dir/head.lock" | jq -c '.[]' | while read -r sig; do
    pkg=$(jq -r .package <<< "$sig")
    url=$(jq -r .url <<< "$sig")
    gpg --dearmor < "$(jq -r --arg p "$pkg" '.trusted[$p].signatures.keyring' .github/security.json)" > "$dir/keyring.gpg"
    if curl -sSfL --max-time 30 -o "$dir/checksums.asc" "$url" &&
        gpgv --keyring "$dir/keyring.gpg" --status-fd 3 --output "$dir/signed/$pkg.txt" "$dir/checksums.asc" 3> "$dir/status" 2> /dev/null &&
        ! grep -qE '^\[GNUPG:\] (BADSIG|ERRSIG|EXPSIG|EXPKEYSIG|REVKEYSIG) ' "$dir/status" &&
        [ "$(grep -c '^\[GNUPG:\] VALIDSIG ' "$dir/status")" = 1 ]; then
        awk '$2 == "VALIDSIG" { print $NF }' "$dir/status" > "$dir/signed/$pkg.fpr"
    else
        rm -f "$dir/signed/$pkg."*
        echo "No valid signature of $url" >&2
    fi
done

sec eligibility --files "$dir/files.txt" --base-lock "$dir/base.lock" --head-lock "$dir/head.lock" \
    --base-manifest "$dir/base.toml" --head-manifest "$dir/head.toml" \
    --advisories "$dir/advisories.json" --releases "$dir/releases.json" --commits "$dir/commits.json" \
    --author "$(jq -r .authors.renovate .github/security.json)" ${app:+--author "$app"} \
    --signed-dir "$dir/signed"
