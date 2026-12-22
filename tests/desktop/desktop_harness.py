"""
@file tests/desktop/desktop_harness.py
@description The real desktop engine (`backend/desktop.py`) under test, shared
by the sidecar tests and the experience suite.

- PostgreSQL with pgvector, found through AEHUB_TEST_PG_BIN or on PATH;
- an OpenAI-compatible fake model in this process: the Worker asks for a
  shell command until it sees the tool's result, then answers; the Critic
  accepts;
- a file-backed fake keyring, never this machine's;
- `Engine`: the engine as the app starts it, on one data folder, as many
  times as a test needs: closed as the window does (stdin), or killed as the
  shell does after 30 seconds.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Dict, Iterator, List, Optional, Self, TypeVar

import httpx
import pytest
from catalog_servers import catalog_environment
from desktop_export import EXPORT as EXPORT

BACKEND = Path(__file__).resolve().parents[2] / "backend"
WORKER = "desk-worker"
# The Nucleo with the agent switch on (ADR-117): the commands typed in the page go to the agents.
AGENT_ON = "try { localStorage.setItem('aehub.nucleo.agent', 'on'); } catch (e) {}"

# Shared menu order. Individual journeys add the run detail, setup or guide.
CONTROL_PAGES = (
    "/control-plane/memory/",
    "/control-plane/documents/",
    "/control-plane/home/",
    "/control-plane/tools/",
    "/control-plane/skills/",
    "/control-plane/security/",
    "/control-plane/voice/",
    "/control-plane/settings/",
)
CRITIC = "desk-critic"
STARTUP_SECONDS = 180
COMMAND = "Run echo hello in the sandbox shell."
ANSWER = "The command ran after your approval."

T = TypeVar("T")


def find_pg_bin() -> Optional[Path]:
    sys.path.insert(0, str(BACKEND))
    from app.desktop.postgres import PostgresError, find_bin_dir

    try:
        return find_bin_dir(os.getenv("AEHUB_TEST_PG_BIN"))
    except PostgresError:
        return None


def has_pgvector(bin_dir: Path) -> bool:
    pg_config = bin_dir / ("pg_config.exe" if sys.platform == "win32" else "pg_config")
    candidates = [bin_dir.parent / "share" / "extension"]

    if pg_config.is_file():
        share = subprocess.run(
            [str(pg_config), "--sharedir"], capture_output=True, text=True, check=False
        ).stdout.strip()
        if share:
            candidates.append(Path(share) / "extension")

    return any((folder / "vector.control").is_file() for folder in candidates)


PG_BIN = find_pg_bin()
AVAILABLE = PG_BIN is not None and has_pgvector(PG_BIN)


def require_or_skip_reason() -> str:
    """
    CI sets AEHUB_REQUIRE_DESKTOP_TEST=1: there a missing pgvector is a broken
    setup, not a reason to skip.
    """
    if not AVAILABLE and os.getenv("AEHUB_REQUIRE_DESKTOP_TEST") == "1":
        raise RuntimeError(f"PostgreSQL with pgvector is required here (found binaries: {PG_BIN}).")
    return "PostgreSQL with pgvector not found (set AEHUB_TEST_PG_BIN)"


def browser_ready() -> bool:
    return os.getenv("AEHUB_BROWSER_SMOKE") == "1" and (EXPORT / "index.html").is_file()


BROWSER_REASON = "browser smoke: AEHUB_BROWSER_SMOKE=1, the static export and Playwright's Chromium"


def requires_engine() -> pytest.MarkDecorator:
    """Fail collection in required CI jobs, otherwise skip when pgvector is absent."""
    return pytest.mark.skipif(not AVAILABLE, reason=require_or_skip_reason())


def window_sizes(*, tall: bool = False) -> pytest.MarkDecorator:
    """Exercise Italian on a narrow screen and English on a desktop."""
    sizes = [(360, 800), (1280, 900)] if tall else [(360, 740), (1280, 860)]
    return pytest.mark.parametrize(
        ("language", "size"), [("it", sizes[0]), ("en", sizes[1])], ids=["italian-narrow", "english"]
    )


def requires_browser() -> pytest.MarkDecorator:
    return pytest.mark.skipif(not browser_ready(), reason=BROWSER_REASON)


# FAKE MODEL AND KEYRING


class FakeModelServer:
    """
    OpenAI-compatible Chat Completions. The Worker asks for a shell command
    until it sees the tool's result, then answers; the Critic accepts.
    """

    def __init__(self) -> None:
        self.requests: List[Dict[str, Any]] = []
        # Seconds each answer waits: a model that is still thinking.
        self.delay = 0.0
        # What GET .../models lists, as an OpenAI-compatible or Mistral server does.
        self.models: List[Dict[str, Any]] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_GET(self) -> None:  # noqa: N802 - http.server API
                if not self.path.split("?", 1)[0].endswith("/models"):
                    self.send_error(404)
                    return
                listed = json.dumps({"object": "list", "data": owner.models}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(listed)))
                self.end_headers()
                self.wfile.write(listed)

            def do_POST(self) -> None:  # noqa: N802 - http.server API
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                owner.requests.append(body)
                if owner.delay:
                    time.sleep(owner.delay)
                reply = json.dumps(owner.answer(body)).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def answer(self, body: Dict[str, Any]) -> Dict[str, Any]:
        message: Dict[str, Any] = {"role": "assistant", "content": None}

        if body["model"] == CRITIC:
            message["content"] = json.dumps({"decision": "ACCEPT", "issues": []})
        elif any(item.get("role") == "tool" for item in body["messages"]):
            message["content"] = ANSWER
        else:
            message["tool_calls"] = [
                {
                    "id": "call_shell_1",
                    "type": "function",
                    "function": {"name": "execute_shell_script", "arguments": json.dumps({"command": "echo hello"})},
                }
            ]

        return {
            "id": f"chatcmpl-{len(self.requests)}",
            "object": "chat.completion",
            "created": 0,
            "model": body["model"],
            "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
        }

    def __enter__(self) -> Self:
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.server.shutdown()
        self.server.server_close()


FAKE_LAUNCHER = """
import json
from pathlib import Path

STORE = Path(__file__).with_name("keyring.json")
SECRETS = {
    "AEHUB_SECRET_KEY": "login key",
    "OPENAI_API_KEY": "OpenAI",
    "OPENROUTER_API_KEY": "OpenRouter",
    "GROQ_API_KEY": "Groq",
}


class FileStore:
    name = "test file store"

    def _load(self):
        return json.loads(STORE.read_text()) if STORE.exists() else {}

    def get(self, key):
        return self._load().get(key)

    def set(self, key, value):
        values = self._load()
        values[key] = value
        STORE.write_text(json.dumps(values))


def open_store():
    return FileStore()


def ensure_login_key(store):
    if not store.get("AEHUB_SECRET_KEY"):
        store.set("AEHUB_SECRET_KEY", "desktop-test-login-key")
"""


# THE ENGINE


def sidecar_env(root: Path, model_url: str) -> Dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("AEHUB_", "OPENAI_", "OPENROUTER_", "GROQ_", "POSTGRES_", "REDIS_"))
    }
    env.update(
        {
            "AEHUB_LAUNCHER": str(root / "launcher" / "aehub_launcher.py"),
            "AEHUB_LOCAL_BASE_URL": model_url,
            "AEHUB_ALLOWED_DIRS": str(root / "workspace"),
            "AEHUB_EMBEDDER": "hash",
            # No speech model downloads in a test run.
            "AEHUB_VOICE": "off",
            # No download of LiteLLM's prices (their desktop test serves them).
            "AEHUB_PRICE_UPDATES": "off",
            # The first run goes through the Critic too (a simple answer would skip it).
            "AEHUB_CRITIC_SIMPLE": "check",
            "AEHUB_TELEMETRY_CONSOLE": "0",
            "PYTHONUNBUFFERED": "1",
        }
    )
    return env


def read_line(stream: Any, timeout: float) -> Dict[str, Any]:
    lines: "queue.Queue[str]" = queue.Queue()
    threading.Thread(target=lambda: lines.put(stream.readline()), daemon=True).start()

    try:
        line = lines.get(timeout=timeout)
    except queue.Empty:
        raise AssertionError("The engine did not announce itself in time.") from None

    assert line, "The engine exited before announcing itself."
    announced: Dict[str, Any] = json.loads(line)
    return announced


def wait_for(predicate: Callable[[], Optional[T]], timeout: float, what: str) -> T:
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.2)

    raise AssertionError(f"Timed out waiting for {what}.")


def pg_ctl_status(data_dir: Path) -> bool:
    """True while a Postgres server runs on the data folder's cluster."""
    assert PG_BIN is not None
    status = subprocess.run(
        [
            str(PG_BIN / ("pg_ctl.exe" if sys.platform == "win32" else "pg_ctl")),
            "status",
            "-D",
            str(data_dir / "pgdata"),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    return status.returncode == 0


class Engine:
    """
    The real engine as the app starts it: bundled-style command line, its own
    data folder, stdin as the window's lifeline. `start` can be called again
    after `close` or `kill`, on the same data.
    """

    def __init__(
        self,
        root: Path,
        model: FakeModelServer,
        frontend: Path,
        data_dir: Optional[Path] = None,
        cwd: Optional[Path] = None,
        env: Optional[Dict[str, str]] = None,
        launcher: str = FAKE_LAUNCHER,
    ) -> None:
        self.root = root
        self.model = model
        self.frontend = frontend
        self.data_dir = data_dir or root / "data"
        self.cwd = cwd
        self.env = env or {}
        self.process: Optional[subprocess.Popen[str]] = None
        self.starts = 0
        self.log = root / "engine-0.log"
        self.announced: Dict[str, Any] = {}
        self.ready_seconds = 0.0
        (root / "launcher").mkdir(parents=True, exist_ok=True)
        script = root / "launcher" / "aehub_launcher.py"
        if not script.exists() or launcher is not FAKE_LAUNCHER:
            script.write_text(launcher, encoding="utf-8")

    @property
    def keyring(self) -> Dict[str, str]:
        values: Dict[str, str] = json.loads((self.root / "launcher" / "keyring.json").read_text(encoding="utf-8"))
        return values

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.announced['port']}"

    @property
    def launch_url(self) -> str:
        url: str = self.announced["url"]
        return url

    def log_tail(self) -> str:
        return self.log.read_text(encoding="utf-8", errors="replace")[-4000:] if self.log.exists() else ""

    def launch(self) -> subprocess.Popen[str]:
        """Start the process only: the caller reads what it announces."""
        self.starts += 1
        self.log = self.root / f"engine-{self.starts}.log"

        with open(self.log, "w", encoding="utf-8") as stderr:
            return subprocess.Popen(
                [
                    sys.executable,
                    str(BACKEND / "desktop.py"),
                    "--data-dir",
                    str(self.data_dir),
                    "--pg-bin",
                    str(PG_BIN),
                    "--frontend-dir",
                    str(self.frontend),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=stderr,
                text=True,
                encoding="utf-8",
                env={**sidecar_env(self.root, self.model.base_url), **self.env},
                cwd=self.cwd,
            )

    def start(self) -> Dict[str, Any]:
        started = time.monotonic()
        self.process = self.launch()
        assert self.process.stdout is not None
        self.announced = read_line(self.process.stdout, STARTUP_SECONDS)
        self.ready_seconds = time.monotonic() - started
        assert self.announced["event"] == "ready", (self.announced, self.log_tail())
        return self.announced

    @contextmanager
    def client(self) -> Iterator[httpx.Client]:
        """A browser's session: the one-time launch URL signs it in."""
        with httpx.Client(base_url=self.origin, timeout=120) as client:
            opened = client.get(self.launch_url, follow_redirects=False)
            assert opened.status_code == 303, opened.text
            yield client

    def close(self, timeout: float = 60) -> float:
        """Close stdin, as the window does; the seconds until the engine exited."""
        process = self.process
        if process is None:
            return 0.0

        started = time.monotonic()
        try:
            if process.stdin and not process.stdin.closed:
                process.stdin.close()
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=30)
            raise AssertionError(f"The engine did not stop within {timeout} seconds.\n{self.log_tail()}") from None
        finally:
            if process.stdout:
                process.stdout.close()
            self.process = None

        return time.monotonic() - started

    def kill(self) -> None:
        """What the shell does to an engine that does not stop in 30 seconds."""
        process = self.process
        assert process is not None
        process.kill()
        process.wait(timeout=30)
        for pipe in (process.stdin, process.stdout):
            if pipe:
                pipe.close()
        self.process = None


@contextmanager
def running_engine(engine: Engine) -> Iterator[Engine]:
    """Started, and closed as the window does at the end (or stopped at all costs)."""
    try:
        engine.start()
        yield engine
    finally:
        if engine.process is not None:
            engine.close()


@contextmanager
def running_sidecar(tmp_path: Path, frontend: Path) -> Iterator[SimpleNamespace]:
    """
    The real sidecar from an empty data folder, the fake model behind it.
    On exit stdin is closed, as the window does; `app.process` is then done.
    """
    with FakeModelServer() as model, catalog_environment(tmp_path) as env:
        engine = Engine(tmp_path, model, frontend, env=env)
        try:
            engine.start()
            process = engine.process
            app = SimpleNamespace(
                process=process,
                model=model,
                log=engine.log,
                data_dir=engine.data_dir,
                ready=engine.announced,
                launch_url=engine.launch_url,
                origin=engine.origin,
            )
            yield app
        finally:
            engine.close()


# WHAT A PERSON DOES


PutSettings = Callable[[str, Dict[str, Any]], Any]


def configure_models(put: PutSettings, post: Callable[[str], Any]) -> None:
    """
    Onboarding as the setup page sends it: local models, prices, budget.
    """
    roles = {role: [f"local:{WORKER}"] for role in ("architect", "research", "fast_worker", "triage")}
    roles["critic"] = [f"local:{CRITIC}"]
    configured = put(
        "/api/settings",
        {
            "values": {
                "AEHUB_MODEL_ROLES": json.dumps(roles),
                "AEHUB_MODEL_PRICES": json.dumps(
                    {WORKER: {"input": 1.0, "output": 2.0}, CRITIC: {"input": 0.5, "output": 1.0}}
                ),
                "AEHUB_MONTHLY_BUDGET": "5",
                "AEHUB_RUN_MAX_COST": "1",
            }
        },
    )
    assert configured["ready"] is True, configured["issues"]
    assert post("/api/settings/onboarding")["onboarding"]["completed"] is True


def onboard_client(client: httpx.Client) -> PutSettings:
    """Finish setup through the API and keep the same session for later changes."""

    def put(path: str, body: Dict[str, Any]) -> Any:
        return client.put(path, json=body).json()

    configure_models(put, lambda path: client.post(path).json())
    return put


def onboard_page(page: Any, engine: Engine) -> PutSettings:
    """Use the browser session created by the single-use desktop launch URL."""
    page.goto(engine.launch_url)
    page.wait_for_url(f"{engine.origin}/control-plane**")
    return configure_browser(page.context, engine.origin)


def configure_browser(context: Any, origin: str) -> PutSettings:
    """Set up models in an already authenticated browser context."""
    request = context.request

    def put(path: str, body: Dict[str, Any]) -> Any:
        return request.put(f"{origin}{path}", data=body).json()

    configure_models(put, lambda path: request.post(f"{origin}{path}").json())
    return put


def set_language(context: Any, engine: Engine, language: str) -> None:
    response = context.request.put(f"{engine.origin}/api/settings", data={"values": {"AEHUB_UI_LANGUAGE": language}})
    assert response.ok, response.text()


def finished(client: httpx.Client, run_id: str) -> Optional[Dict[str, Any]]:
    detail: Dict[str, Any] = client.get(f"/api/runs/{run_id}").json()
    return detail if detail["status"] in ("completed", "failed") else None


def approved_run(client: httpx.Client, text: str = COMMAND) -> Dict[str, Any]:
    """
    A command whose shell call waits for the owner, allowed, run to its end.
    Returns the run with the seconds of each half: `to_approval`, `to_end`.
    """
    started = time.monotonic()
    asked = client.post("/api/orchestrator/ask", data={"text": text})
    assert asked.status_code == 200, asked.text

    pending = wait_for(lambda: client.get("/api/approvals").json(), 60, "the approval request")
    to_approval = time.monotonic() - started
    approval = pending[0]
    assert approval["tool"] == "execute_shell_script"

    allowed = time.monotonic()
    decided = client.post(f"/api/approvals/{approval['id']}", json={"decision": "allow"})
    assert decided.status_code == 200, decided.text
    run = wait_for(lambda: finished(client, approval["run_id"]), 120, "the run to finish")

    return {**run, "run_id": approval["run_id"], "to_approval": to_approval, "to_end": time.monotonic() - allowed}
