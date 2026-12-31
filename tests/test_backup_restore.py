"""Plan PAR1 and PGR4 against a real server: lose the database, get it back, and find a
backup that would not work before it is needed.

Needs the Postgres server programs (initdb), and runs in the image that production uses:
    docker run --rm -v "$PWD:/repo:ro" postgres:16-alpine sh -c \
      "apk add -q python3 py3-pytest && gosu postgres env REQUIRE_PG_SERVER_TESTS=1 \
       python3 -m pytest /repo/tests/test_backup_restore.py -q -p no:cacheprovider --noconftest"
"""

import gzip
import json
import os
import shutil
import signal
import socket
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "infra" / "postgres" / "backup"

if not (shutil.which("initdb") and shutil.which("gosu")):
    if os.getenv("REQUIRE_PG_SERVER_TESTS") == "1":
        raise RuntimeError("the Postgres server programs are required")
    pytest.skip("needs the postgres:16-alpine image", allow_module_level=True)


class Server:
    def __init__(self, tmp: Path, name="data"):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.tmp, self.data, self.backup = tmp, tmp / name, tmp / "backup"
        self.backup.mkdir(exist_ok=True)
        self.env = {**os.environ, "PGHOST": "127.0.0.1", "PGPORT": str(port), "PGUSER": "postgres",
                    "PGDATABASE": "graphalpha", "PGDATA": str(self.data), "BACKUP_ROOT": str(self.backup),
                    "ARCHIVE_WAIT": "20", "RECOVERY_WAIT": "60"}

    def sh(self, *cmd, ok=True, env=None, **kw):
        r = subprocess.run([str(c) for c in cmd], env=env or self.env, capture_output=True, text=True, timeout=120, **kw)
        if ok:
            assert r.returncode == 0, r.stdout + r.stderr
        return r

    def create(self):
        self.sh("initdb", "-U", "postgres", "-A", "trust", "-N", "-D", self.data)
        self.start()
        self.sh("createdb", "graphalpha")
        self.sh("psql", "-v", "ON_ERROR_STOP=1", "-qf", ROOT / "infra/postgres/init.sql")
        return self

    def start(self):
        self.sh("pg_ctl", "-D", self.data, "-w", "-l", self.tmp / "log", "-o",
                f"-p {self.env['PGPORT']} -c unix_socket_directories= -c wal_level=replica -c archive_mode=on "
                f"-c archive_timeout=1 -c shared_buffers=32MB "
                f"-c \"archive_command=sh {SCRIPTS}/archive.sh %p %f\"", "start", stdin=subprocess.DEVNULL)

    def crash(self):
        """The power goes off."""
        pid = int((self.data / "postmaster.pid").read_text().split()[0])
        os.kill(pid, signal.SIGKILL)
        for _ in range(100):
            if self.sh("pg_isready", "-q", ok=False).returncode:
                break
            time.sleep(0.1)
        time.sleep(0.5)

    def q(self, sql):
        return self.sh("psql", "-XAtqc", sql).stdout.strip()

    def backup_sh(self, *a, ok=True):
        """With its own login, as in docker-compose.yml: it reads everything and changes nothing (plan PAR2)."""
        return self.sh("sh", SCRIPTS / "backup.sh", *a, ok=ok, env={**self.env, "PGUSER": "ga_backup", "ADMIN_USER": "postgres"})

    def restore(self, *a, ok=True):
        return self.sh("sh", SCRIPTS / "restore.sh", "run", *a, ok=ok)

    def decide(self, n=1):
        self.q("INSERT INTO risk_decisions (approved, reason, engine_version, request, decision) "
               f"SELECT TRUE, 'ok', 'x', '{{\"a\": \"b,\\\"c\"}}', '{{}}' FROM generate_series(1, {n})")

    def archived(self):
        """Wait until everything so far is in the archive."""
        f = self.q("SELECT pg_walfile_name(pg_switch_wal())")
        for _ in range(100):
            if list(self.backup.glob(f"*/wal/{f}.gz")):
                return
            time.sleep(0.1)
        raise AssertionError(f"{f} not archived")

    def count(self):
        return int(self.q("SELECT count(*) FROM risk_decisions"))


@pytest.fixture
def server(tmp_path):
    s = Server(tmp_path).create()
    yield s
    subprocess.run(["pg_ctl", "-D", s.data, "-m", "immediate", "stop"], capture_output=True)


def test_archive_keeps_a_file_once_and_never_overwrites(server, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_bytes(os.urandom(200_000)), b.write_bytes(os.urandom(200_000))

    def archive(src, name, prefix=""):
        return server.sh("sh", "-c", f"{prefix} sh {SCRIPTS}/archive.sh {src} {name}", ok=False, cwd=server.data)

    def stored(name):
        return [gzip.decompress(p.read_bytes()) for p in server.backup.glob(f"*/wal/{name}.gz")]

    assert archive(a, "T1").returncode == 0 and stored("T1") == [a.read_bytes()]
    assert archive(a, "T1").returncode == 0
    assert archive(b, "T1").returncode == 1 and stored("T1") == [a.read_bytes()]
    assert archive(a, "T2", "ulimit -f 64;").returncode != 0 and stored("T2") == []  # no room
    assert not list(server.backup.glob("*/wal/.T2*"))


def test_the_weekly_test_passes_on_good_backups_and_finds_bad_ones(server):
    server.decide(30)
    server.backup_sh("now")
    server.decide(5)
    server.archived()
    server.decide(5)
    server.backup_sh("test")
    row = "FROM backup_runs WHERE kind = 'restore_test' ORDER BY id DESC LIMIT 1"
    assert server.q(f"SELECT ok, jsonb_array_length(sample), detail->'tables'->>'risk_decisions' {row}").startswith("t|20|40:")
    assert server.q(f"SELECT sample->0->'request'->>'a' {row}") == 'b,"c'
    assert not (server.backup / ".restore_test").exists() and server.count() == 40

    base = max(server.backup.glob("*/base/[0-9]*"))
    first = (base / "start_wal").read_text().strip()
    later = sorted(p for p in server.backup.glob("*/wal/*.gz") if len(p.name) == 27 and p.name[:24] > first)[0]
    later.rename(later.with_suffix(".away"))  # a hole in the archive
    assert server.backup_sh("test", ok=False).returncode == 1
    assert server.q(f"SELECT ok, detail->>'error' LIKE '%recovery%' {row}") == "f|t"
    later.with_suffix(".away").rename(later)
    server.backup_sh("test")

    server.decide(5)  # the hole far from the backup: recovery has long begun when it fails
    server.archived()
    server.decide(5)
    server.archived()
    end = server.q("SELECT pg_walfile_name('%s')" % json.loads((base / "backup_manifest").read_text())["WAL-Ranges"][0]["End-LSN"])
    far = sorted(p for p in server.backup.glob("*/wal/*.gz") if len(p.name) == 27 and p.name[:24] > end)[-1]
    far.rename(far.with_suffix(".away"))
    assert server.backup_sh("test", ok=False).returncode == 1
    assert server.q(f"SELECT ok, detail->>'error' LIKE '%recovery ended before%' {row}") == "f|t"
    far.with_suffix(".away").rename(far)

    f = base / "base.tar.gz"
    x = bytearray(f.read_bytes())
    x[len(x) // 2] ^= 1  # one damaged bit
    f.write_bytes(x)
    assert server.backup_sh("test", ok=False).returncode == 1
    assert server.q(f"SELECT ok {row}") == "f"


def test_a_lost_database_comes_back_and_nothing_trades(server):
    server.decide(10)
    server.backup_sh("now")
    server.decide(7)
    server.archived()
    server.decide(1)  # not archived when the disk dies: at most archive_timeout is lost
    server.crash()
    shutil.rmtree(server.data)
    server.restore()
    server.start()
    server.backup_sh("after-restore")
    assert server.count() in (17, 18)
    assert server.q("SELECT kill_switch, kill_switch_reason LIKE 'restored from a backup%' FROM trading_controls") == "t|t"
    assert server.q("SELECT count(*) FROM trading_control_log WHERE changed_by = 'restore'") == "1"
    assert server.q("SELECT ok FROM backup_runs WHERE kind = 'restore'") == "t"
    server.backup_sh("after-restore")  # nothing left to do
    assert server.q("SELECT count(*) FROM backup_runs WHERE kind = 'restore'") == "1"
    server.decide(1)
    server.archived()  # the archive goes on after a restore
    server.backup_sh("now")
    server.backup_sh("test")


def test_back_to_a_chosen_minute_and_the_old_files_are_kept(server):
    server.decide(10)
    server.backup_sh("now")
    time.sleep(1.1)
    server.decide(3)
    time.sleep(1.1)
    before = server.q("SELECT to_char(NOW() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')")
    time.sleep(1.1)
    server.q("DELETE FROM risk_decisions")  # the mistake
    server.archived()
    server.crash()
    server.restore("--to", before)
    server.start()
    server.backup_sh("after-restore")
    assert server.count() == 13
    assert len(list(server.backup.glob("replaced/*/PG_VERSION"))) == 1
    assert server.restore("--to", "2020-01-01 00:00:00", ok=False).returncode == 1


def test_changes_not_yet_archived_are_taken_from_the_old_disk(server):
    server.backup_sh("now")
    server.archived()
    server.sh("pg_ctl", "-D", server.data, "-m", "fast", "-w", "stop")
    server.sh("pg_ctl", "-D", server.data, "-w", "-l", server.tmp / "log", "-o",
              f"-p {server.env['PGPORT']} -c unix_socket_directories= -c archive_mode=on -c archive_command=false",
              "start", stdin=subprocess.DEVNULL)
    server.decide(4)
    server.crash()
    server.restore()
    server.start()
    server.backup_sh("after-restore")
    assert server.count() == 4


def test_it_does_not_guess_between_two_databases(server, tmp_path):
    server.decide(3)
    server.backup_sh("now")
    first = next(server.backup.glob("[0-9]*")).name
    server.sh("pg_ctl", "-D", server.data, "-m", "fast", "-w", "stop")
    other = Server(tmp_path, "fresh").create()
    try:
        other.backup_sh("now")
    finally:
        other.sh("pg_ctl", "-D", other.data, "-m", "immediate", "stop")
    r = server.restore(ok=False)
    assert r.returncode == 1 and "choose one with --from" in r.stderr
    assert (server.data / "PG_VERSION").exists()  # refused before anything moved
    server.restore("--from", first)
    server.start()
    server.backup_sh("after-restore")
    assert server.count() == 3


def test_what_is_kept():
    """14 days, 8 weeks, 12 months; never the newest."""
    now = datetime(2027, 6, 30, 3, tzinfo=timezone.utc)
    names = [(now - timedelta(days=d)).strftime("%Y%m%dT%H%M%SZ") for d in range(500)]
    env = {**os.environ, "NOW": str(int(now.timestamp())), "TZ": "UTC"}

    def expired(ns):
        r = subprocess.run(["sh", SCRIPTS / "backup.sh", "expired"], input="\n".join(ns) + "\n", env=env,
                           capture_output=True, text=True, check=True)
        return set(r.stdout.split())

    left = [n for n in names if n not in expired(names)]
    assert left[:15] == names[:15]
    weekly = [n for n in left if 14 < names.index(n) <= 56]
    assert 6 <= len(weekly) <= 8
    assert {n[:6] for n in left} >= {f"2026{m:02d}" for m in range(8, 13)} | {f"2027{m:02d}" for m in range(1, 7)}
    assert len(left) <= 15 + 8 + 12 and names.index(left[-1]) <= 366
    assert expired(names[400:401]) == set()  # the only one, however old
    assert expired([names[0], names[0][:9] + "010000Z"]) == {names[0][:9] + "010000Z"}  # one a day
