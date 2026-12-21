"""
@file tests/desktop/test_desktop_python_without_docker.py
@description Python without Docker (ADR-095) on the system the tests run on
(Windows, Linux): CPython for WebAssembly on wasmtime, in a child process.

- which tools the model is offered: without Docker only Python, with words
  that say "standard library only"; with Docker stopped both stay and Python
  goes to WebAssembly; the shell never runs without Docker;
- the real runtime, downloaded once and checked against its SHA-256: output,
  exit codes, Unicode on a Windows console, code longer than a Windows
  command line, the scratch folder and its removal;
- what the code cannot do: read a file of this computer, write the standard
  library, open a connection, see the backend's environment, run forever,
  take all the memory, print without end;
- the runtime folder under a user name with spaces and accents, two runs at
  once;
- the download: offline, tampered, an archive with unsafe paths or links,
  a partial download left behind, AEHUB_PYTHON_WASI=0.
"""

from __future__ import annotations

import asyncio
import io
import os
import shutil
import sys
import time
import zipfile
from pathlib import Path

import pytest

from app.skills import sandbox_skill
from app.workers import sandbox, wasi_python

REAL_ENABLED = wasi_python.enabled
HAS_WASMTIME = REAL_ENABLED()


def _no_docker(monkeypatch) -> None:
    monkeypatch.delenv("AEHUB_SANDBOX_URL", raising=False)
    monkeypatch.delenv("AEHUB_IN_CONTAINER", raising=False)
    monkeypatch.setattr(sandbox, "docker_cli", lambda: None)
    monkeypatch.setattr(sandbox, "_probe_daemon", lambda: pytest.fail("Docker was asked without a docker program"))
    sandbox.forget_docker_probe()


def _wasi_on(monkeypatch) -> None:
    monkeypatch.setattr(wasi_python, "enabled", lambda: True)


@pytest.fixture(scope="session")
def real_runtime(tmp_path_factory) -> Path:
    """The real runtime, downloaded and checked once for the whole run."""
    if not HAS_WASMTIME:
        # CI installs it (requirements-dev.txt): there a missing wasmtime fails.
        if os.getenv("AEHUB_REQUIRE_DESKTOP_TEST") == "1":
            pytest.fail("wasmtime is not installed: Python without Docker is untested")
        pytest.skip("wasmtime is not installed")
    data = tmp_path_factory.mktemp("aehub-data")
    previous = os.environ.get("AEHUB_DATA_DIR")
    os.environ["AEHUB_DATA_DIR"] = str(data)
    try:
        return wasi_python.ensure_runtime()
    finally:
        if previous is None:
            os.environ.pop("AEHUB_DATA_DIR", None)
        else:
            os.environ["AEHUB_DATA_DIR"] = previous


@pytest.fixture
def wasi(monkeypatch, real_runtime):
    """No Docker on this PC; Python without Docker on, on the real runtime."""
    _no_docker(monkeypatch)
    _wasi_on(monkeypatch)
    monkeypatch.setenv("AEHUB_DATA_DIR", str(real_runtime.parents[1]))
    monkeypatch.setattr(wasi_python, "_download", lambda target: pytest.fail("downloaded again"))
    return real_runtime


async def run(code: str, timeout: int = 10) -> sandbox.SandboxResult:
    return await sandbox.sandbox_manager.execute_python(code, timeout=timeout)


# WHICH TOOLS THE MODEL IS OFFERED


def test_without_docker_only_python_is_offered_and_says_standard_library(monkeypatch):
    _no_docker(monkeypatch)
    _wasi_on(monkeypatch)

    skill = sandbox_skill.SandboxSkill()

    assert [tool.__name__ for tool in skill.tools] == ["execute_python_code"]
    metadata = skill.get_tool_metadata()
    assert list(metadata) == ["execute_python_code"]
    assert "Standard library only" in metadata["execute_python_code"].description


def test_with_docker_both_tools_and_the_usual_description(monkeypatch):
    _wasi_on(monkeypatch)

    metadata = sandbox_skill.SandboxSkill().get_tool_metadata()

    assert set(metadata) == {"execute_python_code", "execute_shell_script"}
    assert "Standard library only" not in metadata["execute_python_code"].description


def test_turned_off_without_docker_nothing_is_offered(monkeypatch):
    _no_docker(monkeypatch)
    monkeypatch.setattr(wasi_python, "enabled", REAL_ENABLED)
    monkeypatch.setenv("AEHUB_PYTHON_WASI", "0")

    assert wasi_python.enabled() is False
    assert sandbox_skill.SandboxSkill().tools == []


async def test_the_shell_never_runs_without_docker(monkeypatch):
    _no_docker(monkeypatch)
    _wasi_on(monkeypatch)

    async def refuse(*args, **kwargs):
        raise AssertionError(f"a process was started: {args[:3]}")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", refuse)

    result = await sandbox.sandbox_manager.execute_shell("echo 1")

    assert result.exit_code == 127 and "Docker is not installed" in result.stderr


async def test_docker_stopped_sends_python_to_webassembly(monkeypatch, wasi):
    monkeypatch.setattr(sandbox, "docker_cli", lambda: "docker")
    monkeypatch.setattr(sandbox, "_probe_daemon", lambda: False)
    sandbox.forget_docker_probe()

    result = await run("print(6 * 7)")

    assert result.exit_code == 0 and result.stdout.strip() == "42"
    assert {tool.__name__ for tool in sandbox_skill.SandboxSkill().tools} == {
        "execute_python_code",
        "execute_shell_script",
    }


# THE REAL RUNTIME


async def test_output_exit_code_and_the_tool_answer(wasi):
    result = await run("import sys, math; print(round(math.pi, 4)); print('warn', file=sys.stderr); sys.exit(3)")

    assert result.exit_code == 3
    assert result.stdout.strip() == "3.1416"
    assert "warn" in result.stderr

    answer = await sandbox_skill.execute_python_code("print('ciao')")
    assert answer == "Output:\nciao\n"


async def test_unicode_survives_the_console_of_this_system(wasi):
    result = await run("print('caffè ÆHub 日本 🙂')")

    assert result.exit_code == 0
    assert result.stdout.strip() == "caffè ÆHub 日本 🙂"


async def test_code_longer_than_a_windows_command_line(wasi):
    # 32 767 characters is the limit of a Windows command line: the code
    # goes on stdin, never as an argument of the host process.
    lines = "\n".join(f"x{n} = {n}" for n in range(6000))
    code = lines + "\nprint(x5999)"
    assert len(code) > 40_000

    result = await run(code)

    assert result.exit_code == 0 and result.stdout.strip() == "5999"


async def test_the_scratch_folder_works_and_is_removed(wasi, monkeypatch):
    made: list[str] = []
    real_mkdtemp = sandbox.tempfile.mkdtemp

    def spy(*args, **kwargs):
        made.append(real_mkdtemp(*args, **kwargs))
        return made[-1]

    monkeypatch.setattr(sandbox.tempfile, "mkdtemp", spy)

    result = await run("open('/tmp/a.txt', 'w').write('hi'); print(open('/tmp/a.txt').read())")

    assert result.exit_code == 0 and result.stdout.strip() == "hi"
    assert made and not Path(made[0]).exists()


async def test_the_compiled_module_is_kept_for_the_next_call(wasi):
    await run("pass")

    assert list(wasi.glob("python-*.cwasm")), "the compiled module was not kept"
    started = time.monotonic()
    result = await run("print('again')")
    assert result.exit_code == 0
    assert time.monotonic() - started < 20


# WHAT THE CODE CANNOT DO


async def test_a_file_of_this_computer_cannot_be_read(wasi, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOPSECRET", encoding="utf-8")
    targets = [str(secret), str(Path(sys.executable)), "/etc/passwd", "C:\\Windows\\win.ini"]

    code = (
        "import json\nfound = []\n"
        f"for path in {targets!r}:\n"
        "    try:\n        found.append(open(path, 'rb').read(20).decode('latin-1'))\n"
        "    except OSError:\n        pass\n"
        "print(json.dumps(found))"
    )
    result = await run(code)

    assert result.exit_code == 0, result.stderr
    assert result.stdout.strip() == "[]"


async def test_only_lib_and_tmp_are_visible(wasi):
    result = await run(
        "import os\n"
        "for path in ('/', '..', '/tmp/..', '/lib/..'):\n"
        "    try:\n        print(path, sorted(os.listdir(path)))\n"
        "    except OSError as exc:\n        print(path, 'refused', exc.errno)\n"
    )

    assert result.exit_code == 0, result.stderr
    for line in result.stdout.splitlines():
        assert "refused" in line, line


async def test_the_standard_library_cannot_be_changed(wasi):
    result = await run("open('/lib/python3.14/os.py', 'a').write('x')")

    assert result.exit_code != 0
    assert "PermissionError" in result.stderr or "OSError" in result.stderr
    assert "x" != (wasi / "lib" / "python3.14" / "os.py").read_text(encoding="utf-8")[-1:]


async def test_no_network(wasi):
    result = await run(
        "import socket\n"
        "try:\n    socket.create_connection(('1.1.1.1', 53), timeout=2)\n    print('connected')\n"
        "except Exception as exc:\n    print('refused', type(exc).__name__)\n"
    )

    assert "connected" not in result.stdout
    assert "refused" in result.stdout or result.exit_code != 0


async def test_the_backends_environment_is_not_visible(wasi, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-must-not-leak")

    result = await run("import os; print(dict(os.environ))")

    assert result.exit_code == 0
    assert "sk-must-not-leak" not in result.stdout
    assert "OPENAI_API_KEY" not in result.stdout


async def test_an_endless_loop_stops_at_the_timeout(wasi):
    started = time.monotonic()

    result = await run("while True:\n    pass", timeout=2)

    assert result.exit_code == 124
    assert "timed out" in result.stderr
    assert time.monotonic() - started < 2 + sandbox.WASI_GRACE_SECONDS


async def test_memory_beyond_the_limit_fails_inside_the_guest(wasi):
    result = await run(f"x = bytearray({(wasi_python.MEMORY_MB + 64) * 1024 * 1024})\nprint('allocated')")

    assert result.exit_code != 0
    assert "allocated" not in result.stdout
    assert "MemoryError" in result.stderr or "Sandbox Error" in result.stderr


async def test_endless_output_is_capped(wasi, monkeypatch):
    monkeypatch.setattr(sandbox.sandbox_manager, "max_output_bytes", 64 * 1024)

    result = await run("while True:\n    print('x' * 1000)", timeout=20)

    assert result.exit_code == 137
    assert len(result.stdout.encode()) <= 64 * 1024
    assert "Output stopped" in result.stderr


async def test_a_package_import_says_only_the_standard_library(wasi):
    result = await run("import numpy")

    assert result.exit_code != 0
    assert "only the standard library" in result.stderr


async def test_two_runs_at_once(wasi):
    first, second = await asyncio.gather(run("print('one')"), run("print('two')"))

    assert (first.stdout.strip(), second.stdout.strip()) == ("one", "two")


async def test_a_data_folder_with_spaces_and_accents(monkeypatch, real_runtime, tmp_path):
    _no_docker(monkeypatch)
    _wasi_on(monkeypatch)
    data = tmp_path / "Utente Müller Ø"
    target = data / real_runtime.relative_to(real_runtime.parents[1])
    shutil.copytree(real_runtime, target)
    monkeypatch.setenv("AEHUB_DATA_DIR", str(data))
    monkeypatch.setattr(wasi_python, "_download", lambda target: pytest.fail("downloaded again"))

    result = await run("print('ok')")

    assert result.exit_code == 0 and result.stdout.strip() == "ok"


# THE DOWNLOAD


def _zip(entries: dict[str, bytes], links: tuple[str, ...] = ()) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        for name, data in entries.items():
            bundle.writestr(name, data)
        for name in links:
            info = zipfile.ZipInfo(name)
            info.external_attr = 0o120777 << 16
            bundle.writestr(info, "/etc/passwd")
    return buffer.getvalue()


async def test_offline_the_call_says_so_and_starts_nothing(monkeypatch, tmp_path):
    _no_docker(monkeypatch)
    _wasi_on(monkeypatch)
    monkeypatch.setenv("AEHUB_DATA_DIR", str(tmp_path))

    def offline(target):
        raise ConnectionError("no network")

    async def refuse(*args, **kwargs):
        raise AssertionError("a process was started")

    monkeypatch.setattr(wasi_python, "_download", offline)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", refuse)

    result = await run("print(1)")

    assert result.exit_code == 127
    assert "could not be downloaded" in result.stderr
    assert "never runs code outside the sandbox" in result.stderr
    assert not wasi_python.runtime_ready()
    assert not [path for path in (tmp_path / "python-wasi").iterdir() if path.name.startswith(".partial-")]


def test_a_tampered_download_is_refused_and_removed(monkeypatch, tmp_path):
    monkeypatch.setenv("AEHUB_DATA_DIR", str(tmp_path))

    def tampered(target: Path) -> None:
        target.write_bytes(_zip({"python.wasm": b"\0asm", "lib/x.py": b""}))
        raise RuntimeError("the Python runtime has SHA-256 0000, expected 8de7; it was not used")

    with pytest.raises(RuntimeError, match="was not used"):
        wasi_python.ensure_runtime(download=tampered)

    assert not wasi_python.runtime_ready()
    assert list((tmp_path / "python-wasi").iterdir()) == []


def test_the_real_check_refuses_other_bytes(monkeypatch, tmp_path):
    import httpx

    payload = b"not the runtime"

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def raise_for_status(self):
            return None

        def iter_bytes(self, size):
            yield payload

    monkeypatch.setattr(httpx, "stream", lambda *args, **kwargs: Answer())

    with pytest.raises(RuntimeError, match="expected"):
        wasi_python._download(tmp_path / "archive.zip")


@pytest.mark.parametrize(
    "entries, links",
    [
        ({"../evil.py": b"x", "python.wasm": b"", "lib/a.py": b""}, ()),
        ({"/abs.py": b"x", "python.wasm": b"", "lib/a.py": b""}, ()),
        ({"lib/../../evil.py": b"x", "python.wasm": b""}, ()),
        ({"C:/evil.py": b"x", "python.wasm": b""}, ()),
        ({"python.wasm": b"", "lib/a.py": b""}, ("lib/link",)),
    ],
    ids=["dot-dot", "absolute", "nested-dot-dot", "drive-letter", "symlink"],
)
def test_an_unsafe_archive_is_refused(monkeypatch, tmp_path, entries, links):
    monkeypatch.setenv("AEHUB_DATA_DIR", str(tmp_path))

    def serve(target: Path) -> None:
        target.write_bytes(_zip(entries, links))

    with pytest.raises(RuntimeError, match="unsafe path|link"):
        wasi_python.ensure_runtime(download=serve)

    assert not (tmp_path / "evil.py").exists()
    assert not wasi_python.runtime_ready()


def test_an_archive_without_the_interpreter_is_refused(monkeypatch, tmp_path):
    monkeypatch.setenv("AEHUB_DATA_DIR", str(tmp_path))

    with pytest.raises(RuntimeError, match="no python.wasm"):
        wasi_python.ensure_runtime(download=lambda target: target.write_bytes(_zip({"README": b""})))


def test_a_ready_runtime_is_not_downloaded_again(monkeypatch, tmp_path):
    monkeypatch.setenv("AEHUB_DATA_DIR", str(tmp_path))
    root = wasi_python.runtime_root()
    (root / "lib").mkdir(parents=True)
    (root / "python.wasm").write_bytes(b"\0asm")

    assert wasi_python.ensure_runtime(download=lambda target: pytest.fail("downloaded")) == root
    assert wasi_python.status()["downloaded"] is True


def test_the_runner_is_this_interpreter_isolated_and_takes_code_on_stdin(tmp_path):
    command = wasi_python.runner_command(tmp_path / "rt", tmp_path / "scratch", 5)

    assert command[0] == sys.executable and command[1] == "-I"
    assert command[2].endswith("wasi_runner.py")
    assert command[-2:] == ["5", str(wasi_python.MEMORY_MB)]


def test_the_sandbox_service_image_still_imports_with_only_its_two_files(tmp_path):
    """
    sandbox.dockerfile copies only sandbox.py and sandbox_service.py: Python
    without Docker must not be a top-level import of either.
    """
    import subprocess

    workers = Path(sandbox.__file__).parent
    target = tmp_path / "app" / "workers"
    target.mkdir(parents=True)
    for name in ("sandbox.py", "sandbox_service.py"):
        shutil.copy2(workers / name, target / name)

    probe = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            "import sys; sys.path.insert(0, sys.argv[1]); import app.workers.sandbox_service; "
            "from app.workers import sandbox; print(sandbox._wasi_enabled())",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert probe.returncode == 0, probe.stderr
    assert probe.stdout.strip() == "False"
