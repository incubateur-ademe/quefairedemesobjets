#!/usr/bin/env bash
# Runs bin/post_deploy from the image a webapp stack is about to roll out.
# Called by the CI from the stack's directory, before its plan: if it fails,
# the webapp and worker are untouched.
#
# Only the manage container is applied first, to take the new image and
# environment; manage_run.sh then calls it.
set -euo pipefail

terragrunt apply -input=false -auto-approve -target=scaleway_container.manage
"$(dirname "$0")/manage_run.sh"
