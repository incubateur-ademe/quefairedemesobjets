#!/bin/bash
# Wait until the ml-deduplication inference instance is running AND cloud-init
# has completed (Docker installed + inference image pulled).
#
# Readiness is detected via SSH: once we can connect and `docker image inspect`
# returns the image, cloud-init is done. Requires an SSH private key (see
# ML_DEDUPLICATION_SSH_KEY env / Airflow secret) and the public key injected at creation.
#
# Prints the instance public IP once ready.

set -euo pipefail

# Local mode: no Scaleway instance to wait for, so this is a no-op.
if [ "${ML_DEDUPLICATION_RUN_LOCAL:-0}" = "1" ] || [ "${ML_DEDUPLICATION_RUN_LOCAL:-0}" = "true" ]; then
  echo "ml-deduplication: local mode, skipping instance readiness wait"
  exit 0
fi

# Route the whole ml-deduplication infrastructure process through the dedicated
# _INFRA Scaleway credentials (exposed as env vars by the scheduler container
# secret). The scw CLI reads SCW_ACCESS_KEY / SCW_SECRET_KEY, so we map the
# infra credentials onto those standard names.
export SCW_ACCESS_KEY="${SCW_ACCESS_KEY_INFRA:?SCW_ACCESS_KEY_INFRA must be set (infra credentials)}"
export SCW_SECRET_KEY="${SCW_SECRET_KEY_INFRA:?SCW_SECRET_KEY_INFRA must be set (infra credentials)}"

ENVIRONMENT="${ENVIRONMENT:?ENVIRONMENT must be set (prod|preprod)}"
PREFIX="${PREFIX:-lvao}"
# Zone chosen at instance creation (propagated via XCom as ML_DEDUPLICATION_ZONE).
ZONE="${ML_DEDUPLICATION_ZONE:-${ZONE:-fr-par-2}}"
INSTANCE_NAME="${PREFIX}-${ENVIRONMENT}-ml-deduplication"
# Private SSH key: prefer the base64-encoded value injected as a container
# secret (ML_DEDUPLICATION_SSH_KEY_B64, e.g. from Terraform); decode it to a
# temp file. Otherwise fall back to a pre-placed key file path (ML_DEDUPLICATION_SSH_KEY).
if [ -n "${ML_DEDUPLICATION_SSH_KEY_B64:-}" ]; then
  SSH_KEY="$(mktemp)"
  chmod 0600 "${SSH_KEY}"
  printf '%s' "${ML_DEDUPLICATION_SSH_KEY_B64}" | base64 -d > "${SSH_KEY}"
  trap 'rm -f "${SSH_KEY}"' EXIT
else
  SSH_KEY="${ML_DEDUPLICATION_SSH_KEY:?ML_DEDUPLICATION_SSH_KEY (path to SSH private key) must be set}"
fi
SSH_USER="${ML_DEDUPLICATION_SSH_USER:-root}"
IMAGE_REF="${ML_DEDUPLICATION_IMAGE:?ML_DEDUPLICATION_IMAGE must be set (full registry image ref)}"
TIMEOUT="${ML_DEDUPLICATION_WAIT_TIMEOUT:-600}"
POLL_INTERVAL="${ML_DEDUPLICATION_POLL_INTERVAL:-15}"

ssh_cmd() {
  ssh -i "${SSH_KEY}" \
      -o StrictHostKeyChecking=no \
      -o UserKnownHostsFile=/dev/null \
      -o ConnectTimeout=10 \
      "${SSH_USER}@${1}" "${2}"
}

# Resolve the instance ID first: scw CLI >= 2.68 implements `server wait`
# against the instance API v2alpha1, which only accepts server-id (no name).
instance_id="$(scw instance server list zone="${ZONE}" -o json 2>/dev/null \
  | jq -r ".[] | select(.name==\"${INSTANCE_NAME}\") | .id" | head -n1 || true)"

# 1. Wait for the server to be running (best-effort: the SSH polling below
# remains the actual readiness gate)
if [ -n "${instance_id}" ]; then
  echo "ml-deduplication: waiting for instance ${INSTANCE_NAME} (${instance_id}) to be running…"
  scw instance server wait zone="${ZONE}" server-id="${instance_id}" >/dev/null 2>&1 || true
fi

# Get the public IP
public_ip="$(scw instance server list zone="${ZONE}" -o json \
  | jq -r ".[] | select(.name==\"${INSTANCE_NAME}\") | .public_ip.address" | head -n1)"
[ -n "${public_ip}" ] || { echo "ml-deduplication: ERROR no public IP for ${INSTANCE_NAME}"; exit 1; }

# 2. Wait for cloud-init to finish (SSH reachable + image present)
echo "ml-deduplication: waiting for cloud-init + image pull on ${public_ip}…"
deadline=$(( $(date +%s) + TIMEOUT ))
while [ "$(date +%s)" -lt "${deadline}" ]; do
  if ssh_cmd "${public_ip}" "docker image inspect '${IMAGE_REF}' >/dev/null 2>&1"; then
    echo "ml-deduplication: instance ${public_ip} ready (image ${IMAGE_REF} present)"
    echo "${public_ip}"
    exit 0
  fi
  sleep "${POLL_INTERVAL}"
done

echo "ml-deduplication: ERROR timed out waiting for instance readiness" >&2
exit 1
