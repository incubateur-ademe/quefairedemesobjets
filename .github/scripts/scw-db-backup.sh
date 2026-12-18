#!/usr/bin/env bash
# Manual backup of a database of a Scaleway Managed PostgreSQL instance, found
# by name, and waits until it is ready. Needs SCW_SECRET_KEY.
#
#   scw-db-backup.sh INSTANCE DATABASE NAME
#
# Taken before the migrations of a deploy (cms.yml): the automatic backups are
# daily, so without it a failed or wrong migration loses up to a day of edits.
# Exits 1 if the backup cannot be made: the deploy stops before touching the
# database. It expires after RETENTION_DAYS (default 14), so they do not pile up.
# Prints the backup id and how long it took.
set -euo pipefail

instance_name=${1:?usage: scw-db-backup.sh INSTANCE DATABASE NAME}
database=${2:?usage: scw-db-backup.sh INSTANCE DATABASE NAME}
name=${3:?usage: scw-db-backup.sh INSTANCE DATABASE NAME}
api="https://api.scaleway.com/rdb/v1/regions/fr-par"
auth="X-Auth-Token: $SCW_SECRET_KEY"
start=$(date +%s)

instance=$(curl -fsS "$api/instances?name=$instance_name" -H "$auth" |
    jq -r --arg n "$instance_name" '.instances[] | select(.name == $n) | .id')
if [ -z "$instance" ]; then
    echo "::error::Database instance $instance_name not found" >&2
    exit 1
fi

expires=$(date -u -d "+${RETENTION_DAYS:-14} days" +%Y-%m-%dT%H:%M:%SZ 2> /dev/null ||
    date -u -v+"${RETENTION_DAYS:-14}"d +%Y-%m-%dT%H:%M:%SZ) # GNU on the runners, BSD on a Mac
backup=$(curl -fsS -X POST "$api/backups" -H "$auth" -H "Content-Type: application/json" \
    -d "$(jq -n --arg i "$instance" --arg d "$database" --arg n "$name" --arg e "$expires" \
        '{instance_id: $i, database_name: $d, name: $n, expires_at: $e}')" | jq -r .id)
echo "Backup $backup of $database ($instance_name) requested"

# A backup of the current base takes a few minutes; 30 is far beyond that and
# still under the deploy job's timeout.
for _ in $(seq 180); do
    status=$(curl -fsS "$api/backups/$backup" -H "$auth" | jq -r .status)
    case "$status" in
        ready)
            echo "Backup $backup ready in $(($(date +%s) - start)) s, expires $expires"
            exit 0
            ;;
        error | unknown | deleting)
            echo "::error::Backup $backup ended in status $status" >&2
            exit 1
            ;;
    esac
    sleep 10
done
echo "::error::Backup $backup still $status after 30 min" >&2
exit 1
