#!/bin/sh
# Periodic backups of PostgreSQL or Redis into /backups/<kind>/.
#
#   backup.sh postgres|redis          take a backup every BACKUP_INTERVAL_S seconds
#   backup.sh postgres|redis once     take one backup and exit
#
# Runs in the postgres-backup (postgres image, has pg_dump) and redis-backup
# (redis image, has redis-cli) services. Each file is written as *.tmp and renamed
# when complete, so a half-written backup never looks valid. Only the newest
# BACKUP_KEEP files are kept.

kind="${1:?usage: backup.sh postgres|redis [once]}"
mode="${2:-loop}"
interval="${BACKUP_INTERVAL_S:-3600}"
keep="${BACKUP_KEEP:-24}"
dir="/backups/$kind"
mkdir -p "$dir"

log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) [$kind-backup] $*"; }

take() {
  ts=$(date -u +%Y%m%dT%H%M%SZ)
  case "$kind" in
    postgres)
      file="$dir/fraud-$ts.dump"
      # Custom format: compressed, restorable table by table with pg_restore.
      pg_dump -h "${PGHOST:-postgres}" -U "$PGUSER" -d "$PGDATABASE" -Fc -f "$file.tmp" || return 1
      ;;
    redis)
      file="$dir/redis-$ts.rdb"
      # Asks the running Redis for a consistent RDB snapshot over the network.
      redis-cli -h "${REDIS_HOST:-redis}" --rdb "$file.tmp" >/dev/null || return 1
      ;;
    *)
      log "unknown kind: $kind"; return 1 ;;
  esac
  [ -s "$file.tmp" ] || { rm -f "$file.tmp"; return 1; }
  mv "$file.tmp" "$file"
  log "ok $file ($(wc -c < "$file") bytes)"
  # Drop everything older than the newest $keep backups.
  ls -1t "$dir" | grep -v '\.tmp$' | tail -n +"$((keep + 1))" | while read -r old; do
    rm -f "$dir/$old" && log "removed old backup $old"
  done
}

if [ "$mode" = "once" ]; then
  take || { log "FAILED"; exit 1; }
  exit 0
fi

# BACKUP_INTERVAL_S is measured start to start, so backups land on a steady
# cadence; a backup that takes longer than the interval is followed immediately
# by the next one.
log "every ${interval}s (start to start), keeping the newest $keep"
while true; do
  started=$(date +%s)
  rm -f "$dir"/*.tmp
  take || log "FAILED (will retry at the next interval)"
  elapsed=$(( $(date +%s) - started ))
  [ "$elapsed" -lt "$interval" ] && sleep $(( interval - elapsed ))
done
