#!/usr/bin/env bash
# stdout = только зашифрованный Restic snapshot, извлечённый в tar.gz; секреты не выводятся.
set -Eeuo pipefail
umask 077
source <(grep -E '^export RESTIC_(REPOSITORY|PASSWORD_FILE|PASSWORD)=' /usr/local/sbin/backup-anna-standby.sh)
test -n "${RESTIC_REPOSITORY:-}"
test -n "${RESTIC_PASSWORD_FILE:-}${RESTIC_PASSWORD:-}"
sid="$(restic snapshots --json | python3 -c 'import json,sys,datetime
x=[s for s in json.load(sys.stdin) if s.get("hostname")=="nyx-standby" and {"anna-web","pgaf-standby"}.issubset(s.get("tags") or [])]
assert x
s=max(x,key=lambda s:s["time"]);age=(datetime.datetime.now(datetime.timezone.utc)-datetime.datetime.fromisoformat(s["time"].replace("Z","+00:00"))).total_seconds()
assert 0<=age<=172800,"Snapshot older than 48h"
print("SNAPSHOT_ID="+s["id"][:8]+" SNAPSHOT_AGE_SECONDS="+str(int(age)),file=sys.stderr)
print(s["id"])')"
restic dump "$sid" anna-web/full-backup.tar.gz
