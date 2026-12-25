#!/usr/bin/env bash
# Posts MESSAGE (Markdown) to the Discord webhook of SECURITY_WEBHOOK_URL, as
# notify.username of .github/security.json, and writes it in the job summary.
#
#   notify.sh MESSAGE
#
# Always exits 0: a notification that cannot be sent must never fail the
# deployment or the security circuit it reports on. A failure is a warning in
# the run, without the URL, which is a secret.
set -uo pipefail

message=${1:?usage: notify.sh MESSAGE}
echo "$message"
[ -z "${GITHUB_STEP_SUMMARY:-}" ] || printf '%s\n\n' "$message" >> "$GITHUB_STEP_SUMMARY"

if [ -z "${SECURITY_WEBHOOK_URL:-}" ]; then
    echo "::notice::SECURITY_WEBHOOK_URL is not set: nothing sent"
    exit 0
fi

config=${SECURITY_CONFIG:-"$(git rev-parse --show-toplevel 2> /dev/null || echo .)/.github/security.json"}
username=$(jq -r '.notify.username // "Sécurité"' "$config" 2> /dev/null || echo Sécurité)

# Discord refuses more than 2000 characters. No mention is ever resolved: the
# message quotes advisory titles and commit messages written by others, which
# must not be able to ping @everyone.
payload=$(jq -n --arg content "${message:0:1990}" --arg username "$username" \
    '{content: $content, username: $username, allowed_mentions: {parse: []}}')
response=$(mktemp)
status=$(curl -sS -o "$response" -w '%{http_code}' --max-time 15 --retry 3 --retry-all-errors \
    -H 'Content-Type: application/json' -d "$payload" "$SECURITY_WEBHOOK_URL" 2> /dev/null || echo 000)
case "$status" in
    2??) ;;
    *) echo "::warning::Notification not sent: HTTP $status $(head -c 300 "$response" | tr '\n' ' ')" ;;
esac
rm -f "$response"
exit 0
