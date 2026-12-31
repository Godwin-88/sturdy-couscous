#!/bin/sh
# archive_command = 'sh /backup-scripts/archive.sh %p %f'  (plan PGR4)
# Keeps one finished change-log file. 0 only if it is safely stored; never overwrites:
# the same file sent again is a success, a different one under the same name an error.
# Each database cluster has its own folder, so a fresh database cannot collide with an old one.
set -eu
umask 077  # the ledger is private
src=$1; name=$2
id=$(LC_ALL=C pg_controldata -D . | awk -F: '/system identifier/ {gsub(/ /, "", $2); print $2}')
[ -n "$id" ]
dir=${BACKUP_ROOT:-/backup}/$id/wal
dst=$dir/$name.gz
mkdir -p "$dir"
if [ -e "$dst" ]; then
  if gzip -dc "$dst" 2>/dev/null | cmp -s - "$src"; then exit 0; fi
  echo "archive.sh: $dst exists with other content: not overwritten" >&2
  exit 1
fi
tmp=$dir/.$name.$$
trap 'rm -f "$tmp"' EXIT
gzip -1 -c "$src" > "$tmp"
sync "$tmp"
mv "$tmp" "$dst"
sync "$dir"
