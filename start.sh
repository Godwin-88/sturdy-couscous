#!/usr/bin/env bash
# GraphAlpha — one command to run the whole stack locally in Docker (Linux).
#
#   ./start.sh                     build if needed, start everything, wait until healthy
#   ./start.sh --with dreamdex     also start optional services (comma-separated):
#                                  dreamdex, monitoring, research, creditgraph, web3, ibkr
#   ./start.sh --rebuild           rebuild images (e.g. after QUANT_ENGINE_REF changes)
#   ./start.sh --reload-graph      reload the knowledge graph even if it is populated
#   ./start.sh stop                stop containers, keep data
#   ./start.sh status              containers, health, URLs
#   ./start.sh logs [service]      follow logs (all services, or one)
#   ./start.sh backup              back the database up now
#   ./start.sh backups             list the backups
#   ./start.sh restore [--to "2027-01-03 14:05:00"] [--from <database id>]
#                                  put a backup in place (UTC); trading stays off afterwards
#   ./start.sh reset               back up, then stop and DELETE all data volumes (asks first)
#
# What a start does, in order:
#   1. checks Docker, Compose v2, the daemon and the ports
#   2. creates .env from .env.example on first run, with generated passwords and a
#      trading admin key (never overwrites an existing .env; adds missing keys only)
#   3. builds the api / agent / frontend images; the first build compiles the Rust
#      quant_engine at QUANT_ENGINE_REF (several minutes; cached afterwards)
#   4. starts Neo4j, Postgres, Redis and waits for their health checks
#   5. backs the database up, then applies every Postgres migration (all idempotent, so existing databases are
#      brought up to date; a fresh volume already ran them through init.sql)
#   6. loads the knowledge graph if it is empty
#   7. starts the API, the agent worker and the frontend, waits for the API health
#      check, and checks that the API imports the Rust engine
#
# Code is mounted into the containers: API and frontend hot-reload on save.
set -Eeuo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO"

CORE_DB=(neo4j postgres redis postgres-backup)
CORE_APP=(api agent-worker frontend)
WAIT_TIMEOUT="${WAIT_TIMEOUT:-300}"   # seconds per health wait

# ── Output ────────────────────────────────────────────────────────────────────
if [[ -t 1 ]]; then
  R=$'\033[0;31m'; G=$'\033[0;32m'; Y=$'\033[1;33m'; C=$'\033[0;36m'; B=$'\033[1m'; N=$'\033[0m'
else
  R=""; G=""; Y=""; C=""; B=""; N=""
fi
STEP="starting"
step() { STEP="$*"; echo "${C}==>${N} ${B}$*${N}"; }
ok()   { echo "  ${G}✓${N} $*"; }
warn() { echo "  ${Y}!${N} $*"; }
die()  { echo "${R}✗ $*${N}" >&2; exit 1; }
trap 'die "failed during: ${STEP} (output above; ./start.sh logs for container logs)"' ERR

dc() { docker compose "${PROFILE_ARGS[@]}" "$@"; }

# ── Arguments ─────────────────────────────────────────────────────────────────
CMD="up"; WITH=""; REBUILD=false; RELOAD_GRAPH=false; LOG_SVC=""; RESTORE_ARGS=(); WITHOUT_BACKUP=false
while [[ $# -gt 0 ]]; do
  case "$1" in
    up|start) CMD="up" ;;
    stop|down) CMD="stop" ;;
    status|ps) CMD="status" ;;
    logs) CMD="logs"; LOG_SVC="${2:-}"; [[ -n "${2:-}" ]] && shift ;;
    reset) CMD="reset" ;;
    --without-backup) WITHOUT_BACKUP=true ;;
    backup|backups|restore) CMD="$1" ;;
    --to|--from) RESTORE_ARGS+=("$1" "${2:?$1 needs a value}"); shift ;;
    --with) WITH="${2:?--with needs a list, e.g. --with dreamdex,monitoring}"; shift ;;
    --with=*) WITH="${1#--with=}" ;;
    --rebuild) REBUILD=true ;;
    --reload-graph) RELOAD_GRAPH=true ;;
    -h|--help) sed -n '2,31p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "unknown argument: $1 (see ./start.sh --help)" ;;
  esac
  shift
done

PROFILE_ARGS=(); EXTRA=()
IFS=',' read -r -a PROFILES <<< "$WITH"
for p in "${PROFILES[@]}"; do
  [[ -z "$p" ]] && continue
  case "$p" in
    dreamdex)    EXTRA+=(somnia-relay) ;;
    monitoring)  EXTRA+=(prometheus grafana) ;;
    research)    EXTRA+=(research) ;;
    creditgraph) EXTRA+=(attestation-service execution-service) ;;
    web3)        EXTRA+=(web3-relay) ;;
    ibkr)        EXTRA+=(ib-gateway) ;;
    *) die "unknown optional service set: $p (dreamdex, monitoring, research, creditgraph, web3, ibkr)" ;;
  esac
  PROFILE_ARGS+=(--profile "$p")
done

# ── Preflight ─────────────────────────────────────────────────────────────────
preflight() {
  step "Checking prerequisites"
  [[ "$(uname -s)" == "Linux" ]] || warn "written for Linux; $(uname -s) may work but is untested"
  command -v docker >/dev/null || die "docker is not installed: https://docs.docker.com/engine/install/"
  docker compose version >/dev/null 2>&1 \
    || die "Docker Compose v2 is missing (the 'docker compose' plugin): sudo apt-get install docker-compose-plugin"
  if ! docker info >/dev/null 2>&1; then
    if [[ -S /var/run/docker.sock && ! -w /var/run/docker.sock ]]; then
      die "no permission on the Docker socket: sudo usermod -aG docker \$USER, then log out and in (or run with sudo)"
    fi
    die "the Docker daemon is not running: sudo systemctl start docker"
  fi
  ok "Docker $(docker version --format '{{.Server.Version}}'), Compose $(docker compose version --short)"
  local mem_kb
  mem_kb=$(awk '/MemTotal/ {print $2}' /proc/meminfo 2>/dev/null || echo 0)
  (( mem_kb > 0 && mem_kb < 6000000 )) && warn "$((mem_kb / 1024)) MB RAM: Neo4j alone may take 4 GB"
  return 0
}

port_owner_is_ours() {  # a port held by one of this project's containers is fine
  docker ps --filter "publish=$1" --format '{{.Names}}' | grep -q '^graphalpha-'
}

check_ports() {
  local busy=()
  for p in 8000 5173 5432 6379 7474 7687; do
    if (exec 3<>"/dev/tcp/127.0.0.1/$p") 2>/dev/null && ! port_owner_is_ours "$p"; then
      busy+=("$p")
    fi
  done
  if (( ${#busy[@]} )); then
    die "port(s) ${busy[*]} already in use by something else (a local Postgres/Redis? an old dev server?). Free them: sudo ss -ltnp | grep -E ':(${busy[*]// /|})\\b'"
  fi
  ok "ports 8000 5173 5432 6379 7474 7687 free"
}

# ── .env ──────────────────────────────────────────────────────────────────────
rand() { head -c 48 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c "${1:-32}"; }
volume_exists() { docker volume ls -q | grep -qx "$(basename "$REPO" | tr '[:upper:]' '[:lower:]' | tr -cd 'a-z0-9_-')_$1"; }
set_env() {  # set KEY=VALUE in .env (replace the line, or append)
  if grep -qE "^$1=" .env; then sed -i "s|^$1=.*|$1=$2|" .env; else echo "$1=$2" >> .env; fi
}
env_get() { grep -E "^$1=" .env | tail -1 | cut -d= -f2- | sed 's/[[:space:]]#.*$//; s/^"//; s/"$//'; }

ensure_env() {
  step "Configuration (.env)"
  if [[ ! -f .env ]]; then
    [[ -f .env.example ]] || die ".env.example is missing"
    cp .env.example .env
    chmod 600 .env
    # New passwords only for a database that does not exist yet: an existing data
    # volume keeps the password it was created with.
    if volume_exists postgres_data; then
      warn "existing Postgres volume: keeping POSTGRES_PASSWORD from .env.example"
    else
      set_env POSTGRES_PASSWORD "$(rand 24)"
    fi
    if volume_exists neo4j_data; then
      warn "existing Neo4j volume: keeping NEO4J_PASSWORD from .env.example"
    else
      set_env NEO4J_PASSWORD "$(rand 24)"
    fi
    set_env GRAFANA_PASSWORD "$(rand 16)"
    ok "created .env from .env.example (generated passwords; mode 600)"
    warn "connect your broker and AI model on the Settings page: http://localhost:5173/settings"
  else
    ok ".env exists (not modified except for missing keys below)"
  fi
  # Keys newer than an older .env: add, never overwrite.
  if [[ -z "$(env_get TRADING_ADMIN_KEYS)" ]]; then
    set_env TRADING_ADMIN_KEYS "$(rand 40)"
    ok "generated TRADING_ADMIN_KEYS (X-Admin-Key for /trading/* admin routes)"
  fi
  # Logins with only the rights each program needs (infra/postgres/migrations/roles.sql).
  local k
  [[ "$(env_get GRAFANA_PASSWORD)" != admin ]] || set_env GRAFANA_PASSWORD ""
  for k in POSTGRES_APP_PASSWORD POSTGRES_READ_PASSWORD GRAFANA_PASSWORD; do
    [[ -n "$(env_get $k)" ]] || { set_env $k "$(rand 32)"; ok "generated $k"; }
  done
  # Encrypts the keys saved on the Settings page. Kept out of the database and its backups on purpose.
  if [[ -z "$(env_get CREDENTIALS_MASTER_KEY)" ]]; then
    set_env CREDENTIALS_MASTER_KEY "$(head -c 32 /dev/urandom | base64 | tr '+/' '-_')"
    ok "generated CREDENTIALS_MASTER_KEY (encrypts the keys saved in Settings; keep a copy of .env)"
  fi
  grep -qE "^TRADING_MODE=" .env || set_env TRADING_MODE paper
  [[ "$(env_get TRADING_MODE)" == "live" ]] && warn "TRADING_MODE=live in .env — real orders are possible"
  # Outside the project folder and outside Docker's volumes, so that neither `reset` nor a
  # cleaned folder takes the backups along.
  [[ -n "$(env_get BACKUP_DIR)" ]] || { set_env BACKUP_DIR "$HOME/graphalpha-backups"; ok "backups go to $HOME/graphalpha-backups"; }
  set -a
  # shellcheck disable=SC1091
  source <(grep -E '^(POSTGRES_USER|POSTGRES_DB|NEO4J_USER|NEO4J_PASSWORD)=' .env | sed 's/[[:space:]]#.*$//')
  set +a
  POSTGRES_USER="${POSTGRES_USER:-graphalpha}"; POSTGRES_DB="${POSTGRES_DB:-graphalpha}"
  NEO4J_USER="${NEO4J_USER:-neo4j}"; NEO4J_PASSWORD="${NEO4J_PASSWORD:-graphalpha}"
  (( ${#NEO4J_PASSWORD} >= 8 )) || die "NEO4J_PASSWORD must be at least 8 characters (Neo4j 5 rule)"
}

# ── Waits ─────────────────────────────────────────────────────────────────────
wait_healthy() {  # wait_healthy <container> — needs a Docker health check
  local name="$1" t=0 s
  while :; do
    s=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$name" 2>/dev/null || echo missing)
    case "$s" in
      healthy) ok "$name healthy (${t}s)"; return 0 ;;
      exited|dead|missing) docker logs --tail 40 "$name" 2>&1 || true; die "$name is $s" ;;
    esac
    (( t >= WAIT_TIMEOUT )) && { docker logs --tail 40 "$name" 2>&1 || true; die "$name not healthy after ${WAIT_TIMEOUT}s (status: $s)"; }
    sleep 3; t=$((t + 3))
  done
}

wait_http() {  # wait_http <url> <label>
  local t=0
  until curl -fsS -o /dev/null --max-time 3 "$1"; do
    (( t >= WAIT_TIMEOUT )) && die "$2 did not answer at $1 after ${WAIT_TIMEOUT}s (./start.sh logs)"
    sleep 3; t=$((t + 3))
  done
  ok "$2 → $1 (${t}s)"
}

# ── Steps ─────────────────────────────────────────────────────────────────────
build_images() {
  local imgs=(api agent-worker frontend)
  if [[ "$REBUILD" == true ]]; then
    step "Rebuilding images"
    dc build "${imgs[@]}" "${EXTRA[@]}"
  else
    step "Building images (cached after the first run; the first compiles the Rust engine)"
    dc build "${imgs[@]}" "${EXTRA[@]}"
  fi
  ok "images ready (quant_engine @ $(grep -m1 -oE 'QUANT_ENGINE_REF=[0-9a-f]{7}' api/Dockerfile | cut -d= -f2))"
}

start_databases() {
  step "Starting databases"
  checksums
  dc up -d "${CORE_DB[@]}"
  wait_healthy graphalpha-postgres
  roles
  wait_healthy graphalpha-redis
  wait_healthy graphalpha-neo4j   # first boot can take ~90 s
  dc exec -T postgres-backup gosu postgres sh /backup-scripts/backup.sh after-restore || die "the restore was not finished: trading must not start"
}

admin_sql() {  # as the database's administrator, inside its own container
  dc exec -T -e PGOPTIONS="${PGOPT:-} -c client_min_messages=warning" postgres psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" "$@"
}

roles() {
  local i=0
  until [[ "$(admin_sql -Atc 'SELECT pg_is_in_recovery()')" == f ]]; do (( ++i <= 900 )) || die "the restore does not finish"; sleep 1; done
  admin_sql -f /docker-entrypoint-initdb.d/migrations/roles.sql >/dev/null || die "the database logins could not be set up"
  # Through stdin and not logged: a password appears in no list of processes and in no log.
  printf "SET log_statement = none; SET log_min_duration_statement = -1;\nALTER ROLE ga_app PASSWORD '%s';\nALTER ROLE ga_read PASSWORD '%s';\n" \
    "$(env_get POSTGRES_APP_PASSWORD)" "$(env_get POSTGRES_READ_PASSWORD)" | admin_sql >/dev/null || die "the database logins could not be set up"
  ok "database logins ga_app, ga_read, ga_backup"
}

checksums() {  # once, for a data folder made before: the server must be stopped, which takes seconds here
  volume_exists postgres_data || return 0
  local run=(dc run --rm --no-deps -T --entrypoint gosu postgres postgres pg_controldata -D /var/lib/postgresql/data)
  [[ "$("${run[@]}" 2>/dev/null | awk -F: '/page checksum version/ {gsub(/ /,"",$2); print $2}')" == 0 ]] || return 0
  dc stop agent-worker api postgres-backup postgres >/dev/null 2>&1
  dc run --rm --no-deps -T --entrypoint gosu postgres postgres pg_checksums --enable -D /var/lib/postgresql/data >/dev/null \
    || die "page checksums could not be switched on; nothing was changed in the tables"
  ok "page checksums on"
}

backup() { dc exec -T postgres-backup gosu postgres sh /backup-scripts/backup.sh "$@"; }

migrate() {
  step "Backing up, then applying Postgres migrations"
  backup dump || die "no backup, so no change to the tables"
  local f
  for f in infra/postgres/migrations/[0-9]*.sql; do   # in the owner's name, so the new tables are its own
    PGOPT="-c role=ga_owner" admin_sql -f "/docker-entrypoint-initdb.d/migrations/$(basename "$f")" >/dev/null \
      || die "migration $(basename "$f") failed"
    ok "$(basename "$f")"
  done
  roles   # the rights on what the migrations added
}

load_graph() {
  step "Knowledge graph"
  local n now was
  now=$(cat master.cypher graph/schema/*.cypher | sha256sum | cut -c1-16)
  was=$(dc exec -T neo4j cypher-shell -u "$NEO4J_USER" -p "$NEO4J_PASSWORD" --format plain \
        "MATCH (v:GraphFiles {id: 'loaded'}) RETURN v.sum" 2>/dev/null | tail -1 | tr -dc '0-9a-f')
  n=$(dc exec -T neo4j cypher-shell -u "$NEO4J_USER" -p "$NEO4J_PASSWORD" --format plain \
        "MATCH (n) RETURN count(n)" 2>/dev/null | tail -1 | tr -dc '0-9')
  if [[ "$RELOAD_GRAPH" == true || -z "$n" || "$n" == "0" || "$now" != "$was" ]]; then   # every statement may run again, so a changed file is simply loaded
    dc run --rm graph-loader >/dev/null || die "the graph files could not be loaded"
    dc exec -T neo4j cypher-shell -u "$NEO4J_USER" -p "$NEO4J_PASSWORD" "MERGE (v:GraphFiles {id: 'loaded'}) SET v.sum = '$now'" >/dev/null
    n=$(dc exec -T neo4j cypher-shell -u "$NEO4J_USER" -p "$NEO4J_PASSWORD" --format plain \
          "MATCH (n) RETURN count(n)" | tail -1 | tr -dc '0-9')
    ok "loaded ($n nodes)"
  else
    ok "already loaded ($n nodes); --reload-graph to reload"
  fi
}

start_apps() {
  step "Starting API, agent worker and frontend${EXTRA:+ (+ ${EXTRA[*]})}"
  dc up -d "${CORE_APP[@]}" "${EXTRA[@]}"
  wait_healthy graphalpha-api
  wait_http "http://localhost:8000/health" "API"
  local v
  v=$(dc exec -T api python -c "from agent.trading import quant; print(quant.engine_version())" 2>&1 | tail -1) \
    || die "the API cannot import the Rust quant_engine: $v (try ./start.sh --rebuild)"
  ok "Rust quant_engine $v loaded in the API"
  wait_http "http://localhost:5173" "frontend"
  sleep 3
  if [[ "$(docker inspect -f '{{.State.Status}}' graphalpha-agent 2>/dev/null)" != "running" ]]; then
    docker logs --tail 40 graphalpha-agent 2>&1 || true
    die "agent worker is not running"
  fi
  ok "agent worker running (trading mode: $(env_get TRADING_MODE))"
}

summary() {
  cat <<EOF

${B}GraphAlpha is running${N}
  Frontend        ${G}http://localhost:5173${N}
  API docs        ${G}http://localhost:8000/docs${N}
  Neo4j browser   ${G}http://localhost:7474${N}   (user ${NEO4J_USER}, password in .env)
  Postgres        localhost:5432  db ${POSTGRES_DB}  user ${POSTGRES_USER}
  Redis           localhost:6379
EOF
  for s in "${EXTRA[@]}"; do
    case "$s" in
      somnia-relay) echo "  DreamDEX relay  ${G}http://localhost:8450/status${N}" ;;
      prometheus)   echo "  Prometheus      ${G}http://localhost:9090${N}" ;;
      grafana)      echo "  Grafana         ${G}http://localhost:3001${N}   (admin / GRAFANA_PASSWORD in .env)" ;;
      attestation-service) echo "  Attestation     ${G}http://localhost:8080/health${N}" ;;
      execution-service)   echo "  Execution       ${G}http://localhost:8081/health${N}" ;;
      web3-relay)   echo "  Web3 relay      ${G}http://localhost:8460/status${N}" ;;
      ib-gateway)   echo "  IB Gateway      localhost:4002 (paper)" ;;
    esac
  done
  cat <<EOF

  Admin key       TRADING_ADMIN_KEYS in .env  (header X-Admin-Key)
  Logs            ./start.sh logs [api|agent-worker|frontend|postgres|neo4j]
  Tests           docker compose exec api python -m pytest /app/tests -q
  Stop            ./start.sh stop        (data kept)
EOF
}

# ── Commands ──────────────────────────────────────────────────────────────────
case "$CMD" in
  up)
    preflight
    check_ports
    ensure_env
    build_images
    start_databases
    migrate
    load_graph
    start_apps
    summary
    ;;
  stop)
    step "Stopping GraphAlpha (data volumes kept)"
    docker compose --profile '*' stop
    ok "stopped"
    ;;
  status)
    docker compose --profile '*' ps -a --format 'table {{.Name}}\t{{.Status}}\t{{.Ports}}'
    curl -fsS --max-time 3 http://localhost:8000/health >/dev/null 2>&1 \
      && ok "API healthy: http://localhost:8000/docs" || warn "API not answering on :8000"
    ;;
  logs)
    if [[ -n "$LOG_SVC" ]]; then docker compose --profile '*' logs -f --tail 200 "$LOG_SVC"
    else docker compose --profile '*' logs -f --tail 50; fi
    ;;
  backup)
    step "Backing up"
    backup now
    ok "done: $(env_get BACKUP_DIR)"
    ;;
  backups)
    docker compose run --rm --no-deps -T --entrypoint sh postgres-backup /backup-scripts/restore.sh list
    ;;
  restore)
    echo "${B}This replaces the database with a backup. The files that are there now are kept in the backup folder.${N}"
    read -r -p "Type RESTORE to confirm: " a
    [[ "$a" == "RESTORE" ]] || die "aborted"
    ensure_env
    step "Restoring"
    docker compose --profile '*' stop api agent-worker postgres-backup postgres
    vol="$(docker compose config --format json | sed -n 's/.*"name": *"\([^"]*postgres_data\)".*/\1/p' | head -1)"
    docker compose create postgres >/dev/null   # the volume must exist, also after a loss
    docker run --rm -v "${vol:?no postgres_data volume}:/var/lib/postgresql/data" -v "$(env_get BACKUP_DIR):/backup" \
      -v "$REPO/infra/postgres/backup:/backup-scripts:ro" --entrypoint sh postgres:16-alpine \
      /backup-scripts/restore.sh run "${RESTORE_ARGS[@]}"
    start_databases
    migrate
    start_apps
    warn "the kill switch is on. Compare with the broker (Controls, Reconcile), then switch trading on again"
    ;;
  reset)
    echo "${R}${B}This deletes ALL GraphAlpha data: Postgres (orders, fills, ledger, audit), Neo4j, Redis.${N}"
    read -r -p "Type DELETE to confirm: " a
    [[ "$a" == "DELETE" ]] || die "aborted"
    if [[ "$WITHOUT_BACKUP" == true ]]; then warn "no backup is made"
    else
      step "Backing up first"
      backup now || die "the backup failed, so nothing was deleted (start the databases, or add --without-backup)"
    fi
    docker compose --profile '*' down -v --remove-orphans
    ok "containers and volumes removed; ./start.sh to start fresh"
    ;;
esac
