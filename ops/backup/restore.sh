#!/bin/sh
# Restore a backup taken by backup.sh. See README "Sao lưu và khôi phục".
#
#   restore.sh postgres <file.dump>   restore into the running PostgreSQL
#                                     (stop the app services first)
#   restore.sh redis <file.rdb>       restore into the Redis data volume
#                                     (the redis service must be stopped)
#
# <file> is a path under /backups, e.g. /backups/postgres/fraud-20261204T100000Z.dump

kind="${1:?usage: restore.sh postgres|redis <file>}"
file="${2:?usage: restore.sh postgres|redis <file>}"
[ -s "$file" ] || { echo "backup file not found or empty: $file" >&2; exit 1; }

case "$kind" in
  postgres)
    # --clean --if-exists drops each object before recreating it, so the database
    # ends up exactly as in the backup.
    pg_restore -h "${PGHOST:-postgres}" -U "$PGUSER" -d "$PGDATABASE" \
      --clean --if-exists --no-owner --single-transaction "$file" || exit 1
    echo "PostgreSQL restored from $file"
    ;;
  redis)
    if redis-cli -h "${REDIS_HOST:-redis}" ping >/dev/null 2>&1; then
      echo "Redis is still running: run 'docker compose stop redis' first" >&2
      exit 1
    fi
    # With appendonly enabled Redis 7 ignores dump.rdb and starts empty, so load
    # the snapshot with AOF off, then switch AOF on: Redis rewrites the AOF from
    # memory, and the normal (AOF) start afterwards sees the restored data.
    rm -rf /data/appendonlydir /data/appendonly.aof /data/dump.rdb
    cp "$file" /data/dump.rdb
    redis-server --appendonly no --dir /data --port 6379 --daemonize yes >/dev/null || exit 1
    until redis-cli ping 2>/dev/null | grep -q PONG; do sleep 0.2; done
    keys=$(redis-cli dbsize)
    redis-cli config set appendonly yes >/dev/null
    until [ "$(redis-cli info persistence | grep -E '^aof_rewrite_(in_progress|scheduled):' \
               | cut -d: -f2 | tr -d '\r\n')" = "00" ]; do sleep 0.2; done
    redis-cli shutdown >/dev/null 2>&1
    echo "Redis restored from $file ($keys keys); start it with 'docker compose up -d redis'"
    ;;
  *)
    echo "unknown kind: $kind" >&2; exit 1 ;;
esac
