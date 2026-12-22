"""
@file tests/desktop/test_postgres_cluster_steps.py
@description The desktop app's Postgres cluster (ADR-020), step by step, with
fake `initdb` and `pg_ctl`: what each command gets and what happens when it
fails. These run everywhere; the test with the real binaries
(`test_desktop_runtime.py`) runs only where PostgreSQL is installed and the
user is not root (CI).
"""

from __future__ import annotations

import os
import sys
import types
from pathlib import Path
from typing import Any, Dict, List

import pytest

from app.desktop import postgres
from app.desktop.postgres import EmbeddedPostgres, PostgresError, find_bin_dir, free_port, hold_engine_lock


class FakeBinaries:
    """Stands in for subprocess.run: records each command and plays the server."""

    def __init__(self) -> None:
        self.calls: List[List[str]] = []
        self.running = False
        self.initdb_fails = False
        self.start_fails = False
        self.password_seen = ""
        # Stop modes the server ignores, as a server that hangs on a fast stop.
        self.ignored_stops: List[str] = []
        self.cwds: List[Any] = []

    def __call__(self, args: List[str], **kwargs: Any) -> types.SimpleNamespace:
        self.calls.append(list(args))
        self.cwds.append(kwargs.get("cwd"))
        program = Path(args[0]).stem

        if program == "initdb":
            pwfile = next(arg.split("=", 1)[1] for arg in args if arg.startswith("--pwfile="))
            self.password_seen = Path(pwfile).read_text(encoding="utf-8")
            if self.initdb_fails:
                return types.SimpleNamespace(returncode=1, stdout="", stderr="initdb: cannot be run as root")
            data = Path(args[args.index("-D") + 1])
            # Like initdb: an existing folder must be empty.
            assert not data.exists() or not any(data.iterdir())
            data.mkdir(parents=True, exist_ok=True)
            (data / "PG_VERSION").write_text("16\n", encoding="utf-8")
            (data / "postgresql.conf").write_text("# defaults\n", encoding="utf-8")
            return types.SimpleNamespace(returncode=0, stdout="ok", stderr="")

        if program == "pg_ctl":
            action = args[1]
            if action == "status":
                return types.SimpleNamespace(returncode=0 if self.running else 3, stdout="", stderr="")
            if action == "start":
                if self.start_fails:
                    kwargs["stdout"].write("could not bind IPv4 address: Address already in use")
                    return types.SimpleNamespace(returncode=1)
                self.running = True
                return types.SimpleNamespace(returncode=0)
            if action == "stop":
                if args[args.index("-m") + 1] not in self.ignored_stops:
                    self.running = False
                return types.SimpleNamespace(returncode=0, stdout="", stderr="")

        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    def ran(self, program: str, action: str = "") -> List[List[str]]:
        return [call for call in self.calls if Path(call[0]).stem == program and (not action or call[1] == action)]


@pytest.fixture
def binaries(monkeypatch) -> FakeBinaries:
    fake = FakeBinaries()
    monkeypatch.setattr(postgres.subprocess, "run", fake)
    # The fake server owns any pid file while it runs.
    monkeypatch.setattr(EmbeddedPostgres, "_pid_is_postgres", lambda self: fake.running)
    return fake


@pytest.fixture
def cluster(tmp_path, monkeypatch) -> EmbeddedPostgres:
    made = EmbeddedPostgres(bin_dir=tmp_path / "bin", data_dir=tmp_path / "data" / "pgdata", password="p@ss w/rd:1")
    created: List[str] = []
    monkeypatch.setattr(EmbeddedPostgres, "_ensure_database", lambda self: created.append(self.url()))
    made.created = created  # type: ignore[attr-defined]
    return made


def test_init_makes_a_loopback_cluster_and_leaves_no_password_file(cluster, binaries):
    cluster.init()

    initdb = binaries.ran("initdb")[0]
    assert "--auth=scram-sha-256" in initdb and "-U" in initdb and postgres.USER in initdb
    assert binaries.password_seen == "p@ss w/rd:1"
    assert not (cluster.data_dir.parent / ".pgpass-init").exists()

    conf = (cluster.data_dir / "postgresql.conf").read_text(encoding="utf-8")
    assert "listen_addresses = '127.0.0.1'" in conf
    assert "unix_socket_directories = ''" in conf
    assert cluster.initialized()


def test_a_failed_initdb_says_why_and_still_removes_the_password_file(cluster, binaries):
    binaries.initdb_fails = True

    with pytest.raises(PostgresError, match="initdb failed: initdb: cannot be run as root"):
        cluster.init()

    assert not (cluster.data_dir.parent / ".pgpass-init").exists()
    assert not cluster.initialized()


def test_start_initialises_once_picks_a_port_and_creates_the_database(cluster, binaries):
    cluster.start()

    assert len(binaries.ran("initdb")) == 1
    start = binaries.ran("pg_ctl", "start")[0]
    assert cluster.port > 0 and f"-p {cluster.port}" in start
    assert str(cluster.log_file) in start
    assert cluster.created == [cluster.url()]  # type: ignore[attr-defined]

    # The password is quoted in the URL, so its @, / and : do not break it.
    assert cluster.url().startswith("postgresql://aehub:p%40ss%20w%2Frd%3A1@127.0.0.1:")
    assert cluster.url(database="postgres").endswith("/postgres")

    cluster.stop()
    assert binaries.ran("pg_ctl", "stop") and not binaries.running

    # A second start reuses the cluster: no new initdb.
    cluster.start()
    assert len(binaries.ran("initdb")) == 1


def test_a_stale_pid_file_is_removed_before_starting(cluster, binaries):
    cluster.init()
    stale = cluster.data_dir / "postmaster.pid"
    stale.write_text("4242\n", encoding="utf-8")

    cluster.start()

    assert not stale.exists()
    assert binaries.running


def test_a_server_already_on_the_folder_is_refused(cluster, binaries):
    cluster.init()
    (cluster.data_dir / "postmaster.pid").write_text("4242\n", encoding="utf-8")
    binaries.running = True

    with pytest.raises(PostgresError, match="is ÆHub already open"):
        cluster.start()

    # The pid file of a live server is never removed.
    assert (cluster.data_dir / "postmaster.pid").exists()
    assert not binaries.ran("pg_ctl", "start")


def test_a_failed_start_shows_what_pg_ctl_said(cluster, binaries):
    binaries.start_fails = True

    with pytest.raises(PostgresError, match="Address already in use"):
        cluster.start()

    assert cluster.created == []  # type: ignore[attr-defined]


def test_stop_does_nothing_without_a_running_cluster(cluster, binaries):
    cluster.stop()
    assert binaries.calls == []

    cluster.init()
    cluster.stop()
    assert binaries.ran("pg_ctl", "status") and not binaries.ran("pg_ctl", "stop")


def test_on_windows_the_current_account_gets_the_folder(cluster, binaries, monkeypatch):
    folder = cluster.data_dir.parent
    monkeypatch.setenv("USERNAME", "sam")
    monkeypatch.setenv("USERDOMAIN", "HOME-PC")

    with monkeypatch.context() as windows:
        windows.setattr(postgres.os, "name", "nt")
        cluster._grant_current_user(folder)
    assert binaries.calls[-1] == ["icacls", str(folder), "/grant", "HOME-PC\\sam:(OI)(CI)F"]

    monkeypatch.delenv("USERDOMAIN")
    with monkeypatch.context() as windows:
        windows.setattr(postgres.os, "name", "nt")
        cluster._grant_current_user(folder)
    assert binaries.calls[-1][-1] == "sam:(OI)(CI)F"

    # No account name, or not Windows: nothing runs.
    calls = len(binaries.calls)
    monkeypatch.delenv("USERNAME")
    with monkeypatch.context() as windows:
        windows.setattr(postgres.os, "name", "nt")
        cluster._grant_current_user(folder)
    cluster._grant_current_user(folder)
    assert len(binaries.calls) == calls


def test_the_database_is_created_only_when_missing(tmp_path, monkeypatch):
    statements: List[str] = []
    existing: Dict[str, bool] = {"present": False}

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params=None):
            statements.append(sql)

        def fetchone(self):
            return (1,) if existing["present"] else None

    class Connection:
        autocommit = False
        closed = False

        def cursor(self):
            return Cursor()

        def close(self):
            Connection.closed = True

    urls: List[str] = []
    fake = types.ModuleType("psycopg2")
    fake.connect = lambda url: urls.append(url) or Connection()  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "psycopg2", fake)

    cluster = EmbeddedPostgres(bin_dir=tmp_path, data_dir=tmp_path / "pgdata", password="pw", port=5544)
    cluster._ensure_database()
    assert urls == ["postgresql://aehub:pw@127.0.0.1:5544/postgres"]
    assert statements[-1] == 'CREATE DATABASE "aehub"' and Connection.closed

    statements.clear()
    existing["present"] = True
    cluster._ensure_database()
    assert not any(sql.startswith("CREATE") for sql in statements)


def _fake_bin(folder: Path) -> Path:
    suffix = ".exe" if sys.platform == "win32" else ""
    folder.mkdir(parents=True)
    for name in ("initdb", "pg_ctl"):
        (folder / f"{name}{suffix}").write_text("", encoding="utf-8")
    return folder


def test_the_binaries_are_found_explicitly_by_setting_or_on_path(tmp_path, monkeypatch):
    explicit = _fake_bin(tmp_path / "explicit")
    by_setting = _fake_bin(tmp_path / "setting")
    on_path = _fake_bin(tmp_path / "path")
    monkeypatch.setenv("PATH", str(tmp_path / "empty") + os.pathsep + str(on_path))
    monkeypatch.delenv("AEHUB_PG_BIN", raising=False)

    assert find_bin_dir(str(explicit)) == explicit
    assert find_bin_dir() == on_path

    monkeypatch.setenv("AEHUB_PG_BIN", str(by_setting))
    assert find_bin_dir() == by_setting

    # A folder with only one of the two programs does not count.
    (by_setting / ("pg_ctl.exe" if sys.platform == "win32" else "pg_ctl")).unlink()
    assert find_bin_dir() == on_path


def test_a_free_port_is_a_real_port():
    port = free_port()
    assert 1024 <= port <= 65535


# THE ENGINE LOCK AND A SERVER LEFT BEHIND


def test_one_engine_at_a_time_holds_the_data_folder(tmp_path):
    first = hold_engine_lock(tmp_path / "data")

    try:
        with pytest.raises(PostgresError, match="already open"):
            hold_engine_lock(tmp_path / "data")
    finally:
        first.close()

    # Closed (or its process ended): the next engine gets it.
    hold_engine_lock(tmp_path / "data").close()


def test_a_killed_engine_lets_the_lock_go(tmp_path):
    """The system frees the lock of a process that is killed, not only of one that closes it."""
    import subprocess

    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import sys; sys.path.insert(0, sys.argv[1]);"
                "from app.desktop.postgres import hold_engine_lock;"
                "from pathlib import Path; lock = hold_engine_lock(Path(sys.argv[2]));"
                "print('held', flush=True); sys.stdin.read()"
            ),
            str(Path(postgres.__file__).resolve().parents[2]),
            str(tmp_path / "data"),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )

    try:
        assert holder.stdout is not None and holder.stdout.readline().strip() == "held"
        with pytest.raises(PostgresError, match="already open"):
            hold_engine_lock(tmp_path / "data")
    finally:
        holder.kill()
        holder.wait(timeout=30)
        if holder.stdin:
            holder.stdin.close()
        if holder.stdout:
            holder.stdout.close()

    hold_engine_lock(tmp_path / "data").close()


def test_nothing_is_stopped_when_no_server_was_left(cluster, binaries):
    assert cluster.stop_leftover() is False
    assert binaries.calls == []

    cluster.init()
    assert cluster.stop_leftover() is False
    assert not binaries.ran("pg_ctl", "stop")


def test_a_server_left_behind_is_stopped_fast_and_the_engine_starts(cluster, binaries):
    cluster.init()
    binaries.running = True

    assert cluster.stop_leftover() is True
    stops = binaries.ran("pg_ctl", "stop")
    assert len(stops) == 1 and stops[0][stops[0].index("-m") + 1] == "fast"

    cluster.start()
    assert binaries.running and binaries.ran("pg_ctl", "start")


def test_a_server_that_ignores_a_fast_stop_gets_an_immediate_one(cluster, binaries):
    cluster.init()
    binaries.running = True
    binaries.ignored_stops = ["fast"]

    assert cluster.stop_leftover() is True
    assert [call[call.index("-m") + 1] for call in binaries.ran("pg_ctl", "stop")] == ["fast", "immediate"]


def test_a_server_that_will_not_stop_is_reported(cluster, binaries):
    cluster.init()
    binaries.running = True
    binaries.ignored_stops = ["fast", "immediate"]

    with pytest.raises(PostgresError, match="does not stop: restart the computer"):
        cluster.stop_leftover()
    assert not binaries.ran("pg_ctl", "start")


def test_a_stop_that_times_out_moves_on_to_an_immediate_one(cluster, binaries, monkeypatch):
    import subprocess

    cluster.init()
    binaries.running = True
    real = binaries.__call__

    def slow_fast_stop(args: List[str], **kwargs: Any) -> types.SimpleNamespace:
        if Path(args[0]).stem == "pg_ctl" and args[1] == "stop" and "fast" in args:
            binaries.calls.append(list(args))
            raise subprocess.TimeoutExpired(args, kwargs.get("timeout", 0))
        return real(args, **kwargs)

    monkeypatch.setattr(postgres.subprocess, "run", slow_fast_stop)

    assert cluster.stop_leftover() is True
    assert [call[call.index("-m") + 1] for call in binaries.ran("pg_ctl", "stop")] == ["fast", "immediate"]


def test_the_programs_run_next_to_the_cluster_not_where_the_app_started(cluster, binaries, tmp_path, monkeypatch):
    """
    Run as an administrator on Windows, initdb restarts itself with a
    restricted token that may not enter the app's working folder ("The
    current directory is invalid") nor look at the folders above the cluster
    ("could not create directory ...: File exists"). Found by the desktop
    experience suite on the Windows runner.
    """
    elsewhere = tmp_path / "started here"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    cluster.start()

    assert binaries.ran("initdb") and binaries.ran("pg_ctl", "start")
    assert set(binaries.cwds) == {str(cluster.data_dir.parent)}
    # initdb was given the cluster's folder ready, not left to create it.
    initdb = binaries.calls.index(binaries.ran("initdb")[0])
    assert binaries.cwds[initdb] == str(cluster.data_dir.parent)
    assert list(elsewhere.iterdir()) == []


def test_a_pid_file_naming_another_program_is_stale(tmp_path):
    """
    After a crash and a restart of the computer, postmaster.pid can name a
    process number some other program now has: never a server, never stopped.
    """
    cluster = EmbeddedPostgres(bin_dir=tmp_path / "bin", data_dir=tmp_path / "pgdata", password="pw")
    cluster.data_dir.mkdir()
    pid_file = cluster.data_dir / "postmaster.pid"

    assert cluster._pid_is_postgres() is False  # no file
    pid_file.write_text(f"{os.getpid()}\n{cluster.data_dir}\n", encoding="utf-8")
    assert cluster._pid_is_postgres() is False  # this test's own Python
    pid_file.write_text("not a number\n", encoding="utf-8")
    assert cluster._pid_is_postgres() is False


def test_a_pid_file_with_a_folder_outside_utf8_still_names_the_server(tmp_path, monkeypatch):
    """
    On Windows postmaster.pid holds the data folder in the system's code
    page: a folder named "Utente d'Æ" is the byte 0xC6, not UTF-8. The
    server must still be recognised, or the window would close and leave it
    running, and the next start would delete its pid file.
    """
    cluster = EmbeddedPostgres(bin_dir=tmp_path / "bin", data_dir=tmp_path / "pgdata", password="pw")
    cluster.data_dir.mkdir()
    folder = "C:\\Users\\Utente d'\xc6\\AppData\\Local\\\xc6Hub\\data"
    (cluster.data_dir / "postmaster.pid").write_bytes(b"4242\n" + folder.encode("cp1252") + b"\n1765360000\n5432\n")

    class Server:
        def __init__(self, pid: int) -> None:
            assert pid == 4242

        def name(self) -> str:
            return "postgres.exe"

    monkeypatch.setitem(
        sys.modules,
        "psutil",
        types.SimpleNamespace(
            Process=Server,
            NoSuchProcess=ProcessLookupError,
            ZombieProcess=ChildProcessError,
            AccessDenied=PermissionError,
        ),
    )

    assert cluster._pid_is_postgres() is True


def test_a_stale_pid_of_another_program_is_removed_and_nothing_is_stopped(cluster, binaries, monkeypatch):
    cluster.init()
    pid_file = cluster.data_dir / "postmaster.pid"
    pid_file.write_text(f"{os.getpid()}\n", encoding="utf-8")
    # pg_ctl, which only asks whether the number is alive, would say running.
    binaries.running = True
    monkeypatch.setattr(EmbeddedPostgres, "_pid_is_postgres", lambda self: False)

    assert cluster.stop_leftover() is False
    assert not binaries.ran("pg_ctl", "stop")
    binaries.running = False
    cluster.start()
    assert binaries.ran("pg_ctl", "start")
