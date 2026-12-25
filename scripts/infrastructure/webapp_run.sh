#!/usr/bin/env bash
# Runs a command in the webapp image, with the environment of its containers:
# the one-off commands of the webapp (management commands, shell).
# From a webapp_container stack directory, with the Scaleway credentials:
#   ../../../../scripts/infrastructure/webapp_run.sh python manage.py shell
# The image is IMAGE_TAG's, as for the stack; without IMAGE_TAG, the running one.
#
# The environment is the stack's inputs as rendered, so it matches what the
# container gets, except module defaults that are not inputs (GUNICORN_*).
set -euo pipefail
[[ $# -gt 0 ]] || { echo "usage: $0 <command...>" >&2; exit 2; }

if [[ -z "${IMAGE_TAG:-}" ]]; then
  # Apart, so that no init output ends up in the image name
  terragrunt init -input=false >/dev/null
  IMAGE=$(terragrunt output -json | jq -er '.registry_image.value')
  export IMAGE_TAG="${IMAGE##*:}"
fi

ENV_FILE=$(mktemp)
trap 'rm -f "$ENV_FILE"' EXIT

# Captured, never printed: it holds the secrets.
INPUTS=$(terragrunt render --json | jq '.inputs')

# Masks go to the job log before any value is used. Only in GitHub Actions:
# anywhere else, they would print the secrets.
if [[ "${GITHUB_ACTIONS:-}" == true ]]; then
  jq -r '
    ((.extra_secret_environment_variables // {}) | to_entries[] | .value),
    (.DATABASE_URL, .SECRET_KEY, .NOTION_TOKEN, .AWS_ACCESS_KEY_ID,
     .AWS_SECRET_ACCESS_KEY, .SENTRY_DSN, .POSTHOG_PERSONAL_API_KEY)
    | select(. != null and . != "") | "::add-mask::\(.)"' <<<"$INPUTS"
  jq -r '.DATABASE_URL, .extra_secret_environment_variables.DB_WAREHOUSE
    | select(. != null) | capture("//[^:]+:(?<pw>[^@]+)@")?.pw
    | "::add-mask::\(.)"' <<<"$INPUTS"
fi

# docker reads one variable per line: the newlines of a PEM key are written \n,
# which the settings read back.
jq -r '
  with_entries(select(.key | test("^[A-Z][A-Z0-9_]*$")))
  + (.extra_environment_variables // {})
  + (.extra_secret_environment_variables // {})
  | to_entries[] | "\(.key)=\(.value | tostring | gsub("\n"; "\\n"))"' <<<"$INPUTS" >"$ENV_FILE"

echo "$SCW_SECRET_KEY" | docker login rg.fr-par.scw.cloud -u nologin --password-stdin
# -t only from a terminal: the CI has none
TTY=()
[[ -t 0 && -t 1 ]] && TTY=(-it)
docker run --rm "${TTY[@]}" --env-file "$ENV_FILE" "$(jq -r '.registry_image' <<<"$INPUTS")" "$@"
