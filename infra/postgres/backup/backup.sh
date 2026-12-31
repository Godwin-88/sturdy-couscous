#!/bin/sh
# Backups of the ledger and the weekly proof that they can be restored (plan PAR1).
#
#   backup.sh loop            run what is due: nightly base backup and dump, weekly restore test
#   backup.sh now             base backup and dump now
#   backup.sh dump            dump only (before migrations)
#   backup.sh test            restore the newest backup beside the live database and compare
#   backup.sh after-restore   after a real restore: kill switch on, before anything can trade
#
# Runs beside the server (127.0.0.1). Every run is a row in backup_runs.
set -eu
umask 077  # the ledger is private
ROOT=${BACKUP_ROOT:-/backup}
SCRIPTS=$(cd "$(dirname "$0")" && pwd)
export PGHOST=${PGHOST:-127.0.0.1} PGTZ=UTC LC_ALL=C
DAY=86400

q() { psql -XAtq -v ON_ERROR_STOP=1 "$@"; }
say() { echo "$(date -u +%FT%TZ) $*" >&2; }
stamp() { date -u +%Y%m%dT%H%M%SZ; }

record() {  # record <kind> <started> <true|false> <detail json> [sample json]
  q -v k="$1" -v s="$2" -v ok="$3" -v d="$4" -v x="${5:-}" >/dev/null <<'SQL' || say "run not recorded: $1 $3 $4"
INSERT INTO backup_runs (kind, started_at, ok, detail, sample)
VALUES (:'k', to_timestamp(:'s'), :'ok', :'d', NULLIF(:'x', '')::jsonb);
SQL
}

cluster() { d=$ROOT/$(q -c "SELECT system_identifier FROM pg_control_system()"); mkdir -p "$d/base" "$d/dump" "$d/wal"; echo "$d"; }

base() {
  c=$(cluster); t=$(stamp); tmp=$c/base/.$t; dst=$c/base/$t
  rm -rf "$c"/base/.[0-9]*
  pg_basebackup -D "$tmp" -Ft -z -X stream --checkpoint=fast --label="graphalpha $t"
  # The first change-log file needed from here on.
  tar -xzOf "$tmp/base.tar.gz" backup_label | sed -n 's/^START WAL LOCATION.*(file \([0-9A-F]*\)).*/\1/p' > "$tmp/start_wal"
  [ -s "$tmp/start_wal" ]
  date +%s > "$tmp/finished"
  (cd "$tmp" && sha256sum base.tar.gz pg_wal.tar.gz backup_manifest start_wal finished > SHA256)
  sync
  mv "$tmp" "$dst"
  echo "$dst"
}

dump() {
  c=$(cluster); t=$(stamp); tmp=$c/dump/.$t; dst=$c/dump/$t.dump
  rm -f "$c"/dump/.[0-9]*
  pg_dump -Fc -f "$tmp"
  pg_restore -l "$tmp" >/dev/null
  sync "$tmp"
  mv "$tmp" "$dst"
  echo "$dst"
}

# Names newest first on stdin → the names to delete. Keeps the newest, one a day for 14 days,
# one a week for 8 weeks, one a month for 12 months.
expired() {
  sort -r | awk -v now="${NOW:-$(date +%s)}" '{
    n = $0; sub(/.*\//, "", n)
    t = mktime(substr(n,1,4) " " substr(n,5,2) " " substr(n,7,2) " " substr(n,10,2) " " substr(n,12,2) " " substr(n,14,2))
    a = (now - t) / 86400; d = substr(n,1,8); w = int((t + 3 * 86400) / 604800); m = substr(n,1,6)
    keep = NR == 1 || (a <= 14 && !(d in D)) || (a <= 56 && !(w in W)) || (a <= 366 && !(m in M))
    D[d]; W[w]; M[m]
    if (!keep) print
  }'
}

prune() {
  c=$(cluster)
  for k in base dump; do
    ls -d "$c/$k"/[0-9]* 2>/dev/null | TZ=UTC expired | while read -r f; do rm -rf "$f"; done
  done
  # Any moment of the last 14 days stays reachable: the log is kept from the newest base
  # backup that is at least that old, or from the oldest one.
  first=
  for b in $(ls -d "$c"/base/[0-9]* 2>/dev/null | sort -r); do
    first=$b
    [ $(( $(date +%s) - $(cat "$b/finished") )) -ge $((14 * DAY)) ] && break
  done
  [ -z "$first" ] || pg_archivecleanup -x .gz "$c/wal" "$(cat "$first/start_wal")"
}

run() {  # run <kind> <function>: do it, record it
  s=$(date +%s)
  if out=$(sh "$0" "_$2" 2>"$ROOT/.last_error"); then
    record "$1" "$s" true "{\"path\": \"$out\", \"bytes\": $(( $(du -sk "$out" | cut -f1) * 1024 ))}"
    say "$1 done: $out"
  else
    why=$(tail -3 "$ROOT/.last_error" | tr -c '[:alnum:] .,:/_()=-' ' ')
    record "$1" "$s" false "{\"error\": \"$why\"}"
    say "$1 FAILED: $why"
    return 1
  fi
}

TABLES="risk_decisions fills order_events cash_entries portfolio_state"
print_of() {  # print_of <table> <max id>: number of rows and a hash of all of them
  echo "SELECT count(*) || ':' || COALESCE(md5(string_agg(md5(t::text), '' ORDER BY id)), '-') FROM $1 t WHERE id <= $2"
}

restore_test() {
  c=$(cluster); b=$(ls -d "$c"/base/[0-9]* | sort | tail -1)
  w=$ROOT/.restore_test; pg=$w/data; port=5499; export PGUSER="${PGUSER:-$(id -un)}"; me=$PGUSER
  cleanup() { [ -f "$pg/postmaster.pid" ] && pg_ctl -D "$pg" -m immediate -w stop >/dev/null 2>&1; rm -rf "$w"; }
  trap cleanup EXIT
  cleanup || true
  mkdir -p "$pg" "$w/run"; chmod 700 "$pg"
  # What the live database holds at this moment …
  for t in $TABLES; do
    n=$(q -c "SELECT COALESCE(MAX(id), 0) FROM $t")
    echo "$t $n $(q -c "$(print_of "$t" "$n")")" >> "$w/live"
  done
  lsn=$(q -c "SELECT pg_current_wal_insert_lsn()")
  q -c "SELECT pg_logical_emit_message(true, 'backup', 'restore test')" >/dev/null
  f=$(q -c "SELECT pg_walfile_name(pg_switch_wal())")
  i=0; until [ -e "$c/wal/$f.gz" ]; do i=$((i + 1)); [ $i -le "${ARCHIVE_WAIT:-90}" ] || { echo "change log $f was not archived" >&2; return 1; }; sleep 1; done
  # … must come back from the files alone. The log comes from the archive, not from the
  # copy inside the base backup, so that a missing file is found.
  (cd "$b" && sha256sum -c SHA256 >/dev/null)
  tar -xzf "$b/base.tar.gz" -C "$pg"
  pg_verifybackup -n -m "$b/backup_manifest" "$pg" >/dev/null
  touch "$pg/recovery.signal"
  why_not() {  # the server's own reason, without the answers to our own questions
    x=$(grep -E 'FATAL|PANIC' "$w/log" 2>/dev/null | grep -v 'not accepting connections\|is starting up' | tail -2) || true
    echo "${x:-the restored copy stopped without a reason}" >&2
  }
  # Recovery that ends before this point is an error in Postgres, not a shorter ledger.
  pg_ctl -D "$pg" -l "$w/log" -w -t "${RECOVERY_WAIT:-900}" -o "-c listen_addresses='' -c unix_socket_directories='$w/run' \
    -c port=$port -c archive_mode=off -c shared_buffers=32MB -c hot_standby=off -c recovery_target_lsn='$lsn' \
    -c recovery_target_action=promote -c recovery_target_timeline=latest \
    -c restore_command='gzip -dc $c/wal/%f.gz > %p'" start >/dev/null 2>&1 || { why_not; return 1; }
  export PGUSER="${ADMIN_USER:-$PGUSER}"  # from here on inside the copy, except for the last record
  r() { PGHOST=$w/run PGPORT=$port q "$@"; }
  # pg_ctl returns when recovery has begun, not when it is done: it can still fail, or take long.
  i=0; until [ "$(r -c 'SELECT pg_is_in_recovery()' 2>/dev/null)" = f ]; do
    pg_ctl -D "$pg" status >/dev/null || { why_not; return 1; }
    i=$((i + 1)); [ $i -le "${RECOVERY_WAIT:-900}" ] || { echo "recovery not finished after $i seconds" >&2; return 1; }
    sleep 1
  done
  while read -r t n want; do
    got=$(r -c "$(print_of "$t" "$n")")
    [ "$got" = "$want" ] || { echo "$t differs after the restore: $got instead of $want" >&2; return 1; }
  done < "$w/live"
  # The second, independent form.
  d=$(ls "$c"/dump/[0-9]*.dump | sort | tail -1)
  r -c "CREATE DATABASE from_dump" >/dev/null
  PGHOST=$w/run PGPORT=$port pg_restore --exit-on-error --no-owner --no-privileges -d from_dump "$d"
  dumped=$(PGDATABASE=from_dump r -c "SELECT count(*) FROM risk_decisions")
  # The agent replays these with the risk engine and writes the result (agent/trading/backups.py).
  r -c "SELECT COALESCE(jsonb_agg(jsonb_build_object('id', id, 'request', request, 'decision', decision)), '[]')
        FROM (SELECT * FROM risk_decisions ORDER BY random() LIMIT 20) x" > "$w/sample"
  PGUSER=$me
  q -c "CREATE TEMP TABLE x (j jsonb)" -c "\\copy x FROM PROGRAM 'cat $w/sample' WITH (FORMAT csv, DELIMITER E'\\x01', QUOTE E'\\x02')" \
    -c "INSERT INTO backup_runs (kind, started_at, ok, detail, sample) SELECT 'restore_test', to_timestamp($START), TRUE,
        jsonb_build_object('path', '$b', 'dump', '$d', 'dump_decisions', $dumped, 'seconds', $(date +%s) - $START,
                           'tables', $(awk '{printf "%s'\''%s'\'', '\''%s'\''", (NR>1?", ":"jsonb_build_object("), $1, $3} END {print ")"}' "$w/live")), j FROM x"
  echo "$b"
}

test_now() {
  START=$(date +%s); export START
  if out=$(sh "$0" _restore_test 2>"$ROOT/.last_error"); then say "restore test passed: $out"
  else
    why=$(tail -3 "$ROOT/.last_error" | tr -c '[:alnum:] .,:/_()=-' ' ')
    record restore_test "$START" false "{\"error\": \"$why\"}"
    say "RESTORE TEST FAILED: $why"
    return 1
  fi
}

due() {  # due <kind> <seconds>: nothing good for that long, and no attempt in the last hour
  [ "$(q -c "SELECT COALESCE(MAX(finished_at) FILTER (WHERE ok), 'epoch') < NOW() - $2 * INTERVAL '1 second'
             AND COALESCE(MAX(finished_at), 'epoch') < NOW() - INTERVAL '1 hour' FROM backup_runs WHERE kind = '$1'")" = t ]
}

loop() {
  while :; do
    if [ "$(q -c "SELECT to_regclass('backup_runs') IS NOT NULL AND NOT pg_is_in_recovery()" 2>/dev/null)" = t ] \
        && [ ! -e "$ROOT/.after-restore" ]; then
      # At night; after a day without one (a computer that was off), as soon as it is on.
      wait=$DAY; [ "$(date -u +%H)" = "${BACKUP_HOUR:-02}" ] && wait=$((DAY / 2))
      if due base $wait; then run base base && prune || true; fi
      if due dump $wait; then run dump dump || true; fi
      if due restore_test $((7 * DAY)); then test_now || true; fi
    fi
    sleep 60
  done
}

after_restore() {
  [ -e "$ROOT/.after-restore" ] || return 0
  i=0; until [ "$(q -c 'SELECT pg_is_in_recovery()' 2>/dev/null)" = f ]; do i=$((i + 1)); [ $i -le 900 ]; sleep 1; done
  why="restored from a backup: $(cat "$ROOT/.after-restore"). Orders wait for a clean comparison with the broker"
  PGUSER=${ADMIN_USER:-$PGUSER} q -1 -v why="$why" >/dev/null <<'SQL'
UPDATE trading_controls SET kill_switch = TRUE, kill_switch_reason = :'why', changed_by = 'restore', changed_at = NOW();
INSERT INTO trading_control_log (kill_switch, reason, changed_by) VALUES (TRUE, :'why', 'restore');
INSERT INTO backup_runs (kind, started_at, ok, detail) VALUES ('restore', NOW(), TRUE, jsonb_build_object('what', :'why'));
SQL
  rm "$ROOT/.after-restore"
  say "kill switch on: $why"
}

case "${1:-}" in
  loop) loop ;;
  now) run base base; run dump dump; prune ;;
  dump) if [ "$(q -c "SELECT to_regclass('backup_runs') IS NOT NULL")" = t ]; then run dump dump; else sh "$0" _dump; fi ;;
  test) test_now ;;
  prune) prune ;;
  expired) expired ;;
  after-restore) after_restore ;;
  _base) base ;; _dump) dump ;; _restore_test) restore_test ;;
  *) sed -n '2,10p' "$0"; exit 2 ;;
esac
