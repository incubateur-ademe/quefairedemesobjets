#!/usr/bin/env bash
# Runs bin/post_deploy in the manage container of a webapp stack (module
# webapp_container, manage.tf), with the image the stack has applied to it.
# Run from the stack's directory, by post_deploy.sh in CI or by hand:
#   make -C infrastructure manage-run ENV=<env>
# Prints the stdout of bin/post_deploy. Its stderr is in Cockpit.
set -euo pipefail

: "${SCW_SECRET_KEY:?}"

OUTPUTS=$(terragrunt output -json)
ID=$(jq -er '.manage_container_id.value' <<<"$OUTPUTS")
URL=$(jq -er '.manage_endpoint.value' <<<"$OUTPUTS")
URL="https://${URL#https://}" # with or without its scheme, depending on the provider
URL="${URL%/}"
IMAGE=$(jq -er '.manage_registry_image.value' <<<"$OUTPUTS")

"$(dirname "$0")/wait_container_ready.sh" "$ID"

# A new revision is ready before the old one stops answering: only the
# container tells which image runs. Up to 10 min, a cold start included.
echo "Waiting for $URL to run $IMAGE"
for _ in $(seq 60); do
  SERVED=$(curl -fsS --max-time 30 "$URL/" -H "X-Auth-Token: $SCW_SECRET_KEY" || true)
  [[ "$SERVED" == "$IMAGE" ]] && break
  sleep 10
done
[[ "$SERVED" == "$IMAGE" ]] || { echo "::error::$URL runs ${SERVED:-nothing}, not $IMAGE"; exit 1; }

# Longer than the container's timeout, so that its answer arrives rather than
# a client-side cut.
curl --fail-with-body -sS --max-time 1900 -X POST "$URL/run" -H "X-Auth-Token: $SCW_SECRET_KEY"
