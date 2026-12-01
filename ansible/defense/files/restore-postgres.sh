#!/usr/bin/env bash
# Изолированный PostgreSQL 16 из encrypted Restic: ни одного подключения к production.
set -Eeuo pipefail
umask 077
export LC_ALL=C
test "$(id -u)" -eq 0
BIN=/usr/lib/postgresql/16/bin
for x in initdb pg_ctl pg_restore createdb psql; do test -x "$BIN/$x"; done
CRED_SRC=/usr/local/sbin/backup-anna-standby.sh
test -r "$CRED_SRC"
# Источник настроек уже используется действующим verifier. Никогда не печатать credentials.
source <(grep -E '^export RESTIC_(REPOSITORY|PASSWORD_FILE|PASSWORD)=' "$CRED_SRC")
test -n "${RESTIC_REPOSITORY:-}"
test -n "${RESTIC_PASSWORD_FILE:-}${RESTIC_PASSWORD:-}"
WORK="$(mktemp -d -p /var/tmp otus-ansible-pgrestore.XXXXXXXX)"
running=0
cleanup() {
  local rc=$?
  trap - EXIT
  if [[ "$running" == 1 ]]; then
    if ! runuser -u postgres -- "$BIN/pg_ctl" -D "$WORK/data" -m fast -w -t 30 stop >/dev/null 2>&1; then
      echo "LAB_CLEANUP=BLOCKED; изолированный каталог сохранён: $WORK"
      exit 1
    fi
  fi
  [[ "$WORK" == /var/tmp/otus-ansible-pgrestore.* && -d "$WORK" ]] && rm -rf -- "$WORK"
  echo "LAB_CLEANUP=PASS"
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
start=$(date +%s)
restic snapshots --json > "$WORK/snapshots.json"
python3 - "$WORK/snapshots.json" "$WORK/id" <<'PY'
import json,datetime,sys
from pathlib import Path
x=[s for s in json.loads(Path(sys.argv[1]).read_text()) if s.get('hostname')=='nyx-standby' and {'anna-web','pgaf-standby'}.issubset(s.get('tags') or [])]
assert x, 'Нет подтверждённого снапшота Anna Web'
s=max(x,key=lambda s:s['time'])
age=(datetime.datetime.now(datetime.timezone.utc)-datetime.datetime.fromisoformat(s['time'].replace('Z','+00:00'))).total_seconds()
assert 0<=age<=172800,'Снапшот старше 48 часов'
Path(sys.argv[2]).write_text(s['id'])
print('SNAPSHOT_ID='+s['id'][:8])
print('SNAPSHOT_AGE_SECONDS='+str(int(age)))
PY
SID="$(cat "$WORK/id")"
restic dump "$SID" anna-web/full-backup.tar.gz | tar -xz -C "$WORK" pgaf-state.txt strapi_prod.dump anna_web_source_uploads.tar.gz
grep -qx 'pg_is_in_recovery=t' "$WORK/pgaf-state.txt"
test -s "$WORK/strapi_prod.dump"
test -s "$WORK/anna_web_source_uploads.tar.gz"
tar -tzf "$WORK/anna_web_source_uploads.tar.gz" > "$WORK/archive-list.txt"
grep -q 'anna_web/compose/docker-compose' "$WORK/archive-list.txt"
echo "DUMP_SHA256=$(sha256sum "$WORK/strapi_prod.dump" | cut -d' ' -f1)"
echo "ARCHIVE_SHA256=$(sha256sum "$WORK/anna_web_source_uploads.tar.gz" | cut -d' ' -f1)"
# root:postgres позволяет PostgreSQL пройти только в этот выделенный каталог.
chgrp postgres "$WORK" "$WORK/strapi_prod.dump"
chmod 0710 "$WORK"
chmod 0640 "$WORK/strapi_prod.dump"
install -d -o postgres -g postgres -m 0700 "$WORK/data" "$WORK/socket"
runuser -u postgres -- "$BIN/initdb" -D "$WORK/data" --locale=C --encoding=UTF8 --auth-local=peer --auth-host=scram-sha-256 >"$WORK/initdb.log" 2>&1
# TCP отключён; уникальный unix socket; не используется системный кластер PostgreSQL.
running=1
runuser -u postgres -- "$BIN/pg_ctl" -D "$WORK/data" -l "$WORK/data/lab.log" -o "-c listen_addresses='' -c unix_socket_directories=$WORK/socket -c port=55432 -c shared_buffers=32MB -c max_connections=10" -w -t 30 start >/dev/null
runuser -u postgres -- "$BIN/createdb" -h "$WORK/socket" -p 55432 -U postgres otus_restore_lab
runuser -u postgres -- "$BIN/pg_restore" -h "$WORK/socket" -p 55432 -U postgres -d otus_restore_lab --exit-on-error --no-owner --no-acl "$WORK/strapi_prod.dump" >"$WORK/restore.log" 2>&1 || { echo "PG_RESTORE=FAIL"; exit 1; }
tables="$(runuser -u postgres -- "$BIN/psql" -X -h "$WORK/socket" -p 55432 -U postgres -d otus_restore_lab -Atqc "select count(*) from pg_tables where schemaname='public';")"
[[ "$tables" =~ ^[0-9]+$ ]] && (( tables >= 45 ))
echo "RESTORED_PUBLIC_TABLES=$tables"
rows="$(runuser -u postgres -- "$BIN/psql" -X -h "$WORK/socket" -p 55432 -U postgres -d otus_restore_lab -Atq <<'SQL'
SELECT format('SELECT count(*) FROM %I.%I;',schemaname,tablename) FROM pg_tables WHERE schemaname='public' ORDER BY tablename \gexec
SQL
)"
echo "RESTORED_ROWS_TOTAL=$(printf '%s\n' "$rows" | awk '/^[0-9]+$/{s+=$1}END{printf "%.0f",s}')"
echo "RESTORE_DURATION_SECONDS=$(( $(date +%s) - start ))"
echo "ISOLATED_PG_RESTORE=PASS"
