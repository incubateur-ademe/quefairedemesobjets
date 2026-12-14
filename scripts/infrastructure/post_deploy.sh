#!/usr/bin/env bash
# Runs bin/post_deploy from the image a webapp stack is about to roll out.
# Called by the CI from the stack's directory, before its apply: if it fails,
# the live version is untouched.
set -euo pipefail
exec "$(dirname "$0")/webapp_run.sh" bash /app/bin/post_deploy
