#!/usr/bin/env bash
# Try every migration twice on a copy of real records before it touches the ledger (plan PAR6).
#
#   scripts/rehearse_migrations.sh                  the newest nightly backup (BACKUP_DIR in .env)
#   scripts/rehearse_migrations.sh --from <ref>     the tables of a git ref with the sample records (CI)
#   POSTGRES_IMAGE=postgres:17-alpine ...           the same on a new version of Postgres
#
# Works in a container of its own without a network; the live database is not touched.
set -euo pipefail
cd "$(dirname "$0")/.."
REPO=$PWD; REF=""; [[ "${1:-}" == --from ]] && REF="$2"
C=graphalpha-rehearsal-$$; T=$(mktemp -d)
cleanup() { docker rm -f "$C" >/dev/null 2>&1 || true; rm -rf "$T"; }
trap cleanup EXIT

mounts=(-v "$REPO/infra/postgres:/pg:ro" -v "$REPO/infra/postgres/postgresql.conf:/etc/graphalpha/postgresql.conf:ro" -v "$REPO/tests/fixtures:/fixtures:ro")
if [[ -n "$REF" ]]; then
  mkdir "$T/old"; git archive "$REF" infra/postgres | tar -x -C "$T/old"; chmod -R a+rX "$T"
  mounts+=(-v "$T/old/infra/postgres:/old:ro")
else
  dir=${BACKUP_DIR:-$(grep -E '^BACKUP_DIR=' .env 2>/dev/null | cut -d= -f2- || true)}
  mounts+=(-v "${dir:-$HOME/graphalpha-backups}:/backup:ro")
fi
docker run -d --name "$C" --network none --memory 600m -e POSTGRES_PASSWORD=x -e POSTGRES_USER=admin -e POSTGRES_DB=ledger \
  -e POSTGRES_INITDB_ARGS=--data-checksums "${mounts[@]}" "${POSTGRES_IMAGE:-postgres:16-alpine}" \
  postgres -c config_file=/etc/graphalpha/postgresql.conf -c archive_mode=off >/dev/null
# Ready over TCP only once the image's own preparation is over.
for i in $(seq 60); do docker exec "$C" pg_isready -q -h 127.0.0.1 -U admin && break; [[ $i == 60 ]] && { docker logs --tail 20 "$C"; exit 1; }; sleep 0.5; done
db() { docker exec -i -e PGOPTIONS="${ROLE:+-c role=$ROLE} -c client_min_messages=warning" "$C" psql -XAtq -v ON_ERROR_STOP=1 -U admin -d ledger "$@"; }

if [[ -n "$REF" ]]; then
  db -f /old/init.sql >/dev/null; db -f /fixtures/ledger_sample.sql
  echo "start: tables of $REF with the sample records"
else
  dump=$(docker exec "$C" sh -c 'ls /backup/*/dump/[0-9]*.dump | sort -t/ -k5 | tail -1')
  docker exec "$C" pg_restore --exit-on-error --no-owner --no-privileges -U admin -d ledger "$dump"
  echo "start: $dump"
fi

# What was recorded must read the same afterwards: a hash of every row, over the columns that exist now.
db > "$T/ask" <<'SQL'
SELECT format('SELECT %L || count(*) || '' rows '' || COALESCE(md5(string_agg(h, '''' ORDER BY h)), ''-'') FROM (SELECT md5(ROW(%s)::text) AS h FROM %I t) x;',
              c.table_name || ': ', string_agg('t.' || quote_ident(c.column_name), ', ' ORDER BY c.ordinal_position), c.table_name)
FROM information_schema.columns c
WHERE c.table_schema = 'public' AND c.table_name IN ('risk_decisions', 'orders', 'order_events', 'fills', 'positions', 'cash_entries', 'reconciliation_runs', 'trading_control_log')
GROUP BY c.table_name ORDER BY c.table_name;
SQL
db < "$T/ask" > "$T/before"; cat "$T/before"
[[ -s "$T/before" ]] || { echo "no records to compare" >&2; exit 1; }

for round in 1 2; do
  s=$(date +%s%N)
  db -f /pg/migrations/roles.sql
  for f in infra/postgres/migrations/[0-9]*.sql; do
    ROLE=ga_owner db -f "/pg/migrations/$(basename "$f")" >/dev/null 2>"$T/err" || { echo "round $round: $(basename "$f") FAILED"; cat "$T/err"; exit 1; }
    ! grep -q WARNING "$T/err" || cat "$T/err"
  done
  db -f /pg/migrations/roles.sql
  db < "$T/ask" > "$T/after"
  diff "$T/before" "$T/after" || { echo "round $round CHANGED stored records" >&2; exit 1; }
  echo "round $round: all migrations applied in $(( ($(date +%s%N) - s) / 1000000 )) ms, no stored record changed"
done
