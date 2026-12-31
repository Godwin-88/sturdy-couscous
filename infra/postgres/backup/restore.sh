#!/bin/sh
# Put a backup in place of the database (plan PAR1). The server must be stopped: use
# `./start.sh restore`, which stops everything, runs this and switches trading off.
#
#   restore.sh list
#   restore.sh run [--to "2027-01-03 14:05:00+00"] [--from <database id>]
#
# Nothing is deleted: what stands in the data folder is moved to /backup/replaced/<time>.
set -eu
umask 077  # the ledger is private
ROOT=${BACKUP_ROOT:-/backup}; PGDATA=${PGDATA:-/var/lib/postgresql/data}
die() { echo "restore: $*" >&2; exit 1; }
ids() { for d in "$ROOT"/[0-9]*; do [ -n "$(ls -d "$d"/base/[0-9]* 2>/dev/null)" ] && basename "$d"; done; true; }

if [ "${1:-}" = list ]; then
  for i in $(ids); do
    echo "$i: $(ls -d "$ROOT/$i"/base/[0-9]* | wc -l) base backups, $(basename "$(ls -d "$ROOT/$i"/base/[0-9]* | sort | head -1)") to $(basename "$(ls -d "$ROOT/$i"/base/[0-9]* | sort | tail -1)"); last log $(stat -c %y "$ROOT/$i/wal/$(ls -t "$ROOT/$i/wal" | head -1)" | cut -c1-19) UTC"
  done
  exit 0
fi
[ "${1:-}" = run ] || die "list or run"
shift; to=; from=
while [ $# -gt 0 ]; do
  case "$1" in --to) to=$2; shift 2 ;; --from) from=$2; shift 2 ;; *) die "unknown: $1" ;; esac
done
if [ -z "$from" ]; then
  # A new, empty database may have been backed up since the loss: never guess between two.
  [ "$(ids | wc -l)" = 1 ] || die "backups of $(ids | wc -l) databases: choose one with --from ($(ids | tr '\n' ' '))"
  from=$(ids)
fi
c=$ROOT/$from; limit=$(date +%s)
[ -z "$to" ] || limit=$(date -u -d "$(echo "$to" | sed 's/+00$//')" +%s) || die "time not understood: $to (UTC, 2027-01-03 14:05:00)"
b=
for x in $(ls -d "$c"/base/[0-9]* | sort); do [ "$(cat "$x/finished")" -le "$limit" ] && b=$x; done
[ -n "$b" ] || die "no base backup finished before $to"
(cd "$b" && sha256sum -c SHA256 >/dev/null) || die "$b is damaged; choose an earlier time"

old=
if [ -n "$(ls -A "$PGDATA" 2>/dev/null)" ]; then
  if [ -f "$PGDATA/postmaster.pid" ] && [ -S "/var/run/postgresql/.s.PGSQL.5432" ] && pg_isready -q; then die "the server is running"; fi
  old=$ROOT/replaced/$(date -u +%Y%m%dT%H%M%SZ)
  mkdir -p "$ROOT/replaced"
  cp -a "$PGDATA" "$old"
  sync
  find "$PGDATA" -mindepth 1 -delete
fi
mkdir -p "$PGDATA"
tar -xzf "$b/base.tar.gz" -C "$PGDATA"
tar -xzf "$b/pg_wal.tar.gz" -C "$PGDATA/pg_wal"
# The lost server's last changes may not be archived yet: add them, if it is the same database.
if [ -n "$old" ] && [ -z "$to" ] && [ "$(pg_controldata -D "$old" 2>/dev/null | awk -F: '/system identifier/ {gsub(/ /,"",$2); print $2}')" = "$from" ]; then
  find "$old/pg_wal" -maxdepth 1 -type f -exec cp {} "$PGDATA/pg_wal/" \;
fi
conf=$PGDATA/postgresql.auto.conf
sed -i '/# graphalpha restore$/d' "$conf"
echo "restore_command = 'gzip -dc $c/wal/%f.gz > %p' # graphalpha restore" >> "$conf"
echo "recovery_target_timeline = 'latest' # graphalpha restore" >> "$conf"
if [ -n "$to" ]; then
  echo "recovery_target_time = '$(date -u -d "@$limit" '+%Y-%m-%d %H:%M:%S')+00' # graphalpha restore" >> "$conf"
  echo "recovery_target_action = 'promote' # graphalpha restore" >> "$conf"
fi
touch "$PGDATA/recovery.signal"
chmod 700 "$PGDATA"
[ "$(id -u)" != 0 ] || chown -R postgres:postgres "$PGDATA" "$ROOT"
echo "backup $(basename "$b"), records up to ${to:-the last archived change}" > "$ROOT/.after-restore"
echo "ready to start: $(cat "$ROOT/.after-restore")${old:+; the replaced files are in $old}"
