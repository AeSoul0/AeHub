"""
@file scripts/aehub.py
@description The ÆHub launcher: secrets in the OS keyring, the stack with
Docker Compose (M12).

    python scripts/aehub.py setup       keys into the OS keyring, working folder
    python scripts/aehub.py up          start the stack with the keys from the keyring
    python scripts/aehub.py down        stop the stack
    python scripts/aehub.py secrets     which keys are set (never their values)
    python scripts/aehub.py login-key   print the Control Plane login key
    python scripts/aehub.py perf        RAM, CPU and response times of the running stack (Z9)

Keys never touch the disk: `up` reads them from the keyring and hands them to
`docker compose` through its environment, and docker-compose.yaml passes them
to the backend container. Keys found in `backend/.env` are moved into the
keyring and removed from the file. Model roles, prices and budget are set in
the Control Plane (Settings), not here.

Keyring: the `keyring` package when installed (Windows Credential Manager,
macOS Keychain, Secret Service on Linux). Without it, Windows Credential
Manager is used directly, so a fresh Windows machine needs only Python.
Elsewhere: `pip install keyring`.

Only the Python standard library is required, as for `make demo`.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
import secrets as token_source
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Protocol, Tuple
from urllib import request as urllib_request

ROOT = Path(__file__).resolve().parents[1]
ROOT_ENV = ROOT / ".env"
BACKEND_ENV = ROOT / "backend" / ".env"

SERVICE = "aehub"

# Name -> what it is for. AEHUB_SECRET_KEY is the Control Plane login key.
SECRETS: Dict[str, str] = {
    "AEHUB_SECRET_KEY": "Control Plane login key",
    "AEHUB_VAULT_KEY": "encrypts the keys changed from the Control Plane (created by setup and up, ADR-059)",
    "OPENAI_API_KEY": "OpenAI models",
    "OPENROUTER_API_KEY": "OpenRouter models",
    "GROQ_API_KEY": "Groq models (optional, ADR-032)",
    "ANTHROPIC_API_KEY": "Anthropic models (optional, ADR-032)",
    "GEMINI_API_KEY": "Google Gemini models (optional, ADR-032)",
    "MISTRAL_API_KEY": "Mistral models (optional, ADR-100)",
    "AEHUB_MQTT_PASSWORD": "MQTT broker of the home devices (optional)",
    "AEHUB_LOCAL_API_KEY": "local OpenAI-compatible server (optional)",
    "ELEVENLABS_API_KEY": "ElevenLabs cloud voice (optional, ADR-024)",
    "XAI_API_KEY": "SpaceXAI (xAI) cloud voice (optional, ADR-038)",
    "AEHUB_MCP_TOKENS": 'MCP servers that need a login, as host=token,host=token or {"host": "token"} (optional, ADR-033)',
    "GOOGLE_CLIENT_ID": "Google OAuth client for Calendar and Gmail (optional, ADR-046)",
    "GOOGLE_CLIENT_SECRET": "Google OAuth client secret (optional, ADR-046)",
    "GOOGLE_REFRESH_TOKEN": "connected Google account, as STRUMENTI → Google shows it once (optional, ADR-046)",
}

# Keys the stack no longer reads: their lines are removed from the env file,
# never moved. GROQ_API_KEY left this list in P1 (ADR-032): Groq is a model
# provider again, so a real key moves to the keyring like the others.
RETIRED: Tuple[str, ...] = ()

# Any of these lets the agent run.
MODEL_KEYS = (
    "OPENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "GROQ_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "MISTRAL_API_KEY",
)

# Values older `make demo` runs wrote as placeholders: not real keys.
PLACEHOLDERS = {"", "not-configured", "changeme", "your-key-here"}


class LauncherError(RuntimeError):
    pass


# KEYRING


class SecretStore(Protocol):
    name: str

    def get(self, key: str) -> Optional[str]: ...

    def set(self, key: str, value: str) -> None: ...

    def delete(self, key: str) -> None: ...


class PackageStore:
    """
    The `keyring` package, with whatever backend it picked for this system.
    """

    def __init__(self, module) -> None:
        self._keyring = module
        self.name = f"keyring ({type(module.get_keyring()).__name__})"

    def get(self, key: str) -> Optional[str]:
        return self._keyring.get_password(SERVICE, key)

    def set(self, key: str, value: str) -> None:
        self._keyring.set_password(SERVICE, key, value)

    def delete(self, key: str) -> None:
        from keyring.errors import PasswordDeleteError

        try:
            self._keyring.delete_password(SERVICE, key)
        except PasswordDeleteError:  # the key was not there
            pass


class WindowsCredentialStore:
    """
    Windows Credential Manager through advapi32, readable by the `keyring`
    package too: generic credentials named "<key>@aehub", UTF-16 blobs.
    """

    name = "Windows Credential Manager"

    CRED_TYPE_GENERIC = 1
    CRED_PERSIST_LOCAL_MACHINE = 2
    ERROR_NOT_FOUND = 1168

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        class FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

        class CREDENTIAL(ctypes.Structure):
            _fields_ = [
                ("Flags", wintypes.DWORD),
                ("Type", wintypes.DWORD),
                ("TargetName", wintypes.LPWSTR),
                ("Comment", wintypes.LPWSTR),
                ("LastWritten", FILETIME),
                ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                ("Persist", wintypes.DWORD),
                ("AttributeCount", wintypes.DWORD),
                ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR),
                ("UserName", wintypes.LPWSTR),
            ]

        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        advapi32.CredReadW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.POINTER(CREDENTIAL)),
        ]
        advapi32.CredReadW.restype = wintypes.BOOL
        advapi32.CredWriteW.argtypes = [ctypes.POINTER(CREDENTIAL), wintypes.DWORD]
        advapi32.CredWriteW.restype = wintypes.BOOL
        advapi32.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        advapi32.CredDeleteW.restype = wintypes.BOOL
        advapi32.CredFree.argtypes = [ctypes.c_void_p]
        advapi32.CredFree.restype = None

        self._ctypes = ctypes
        self._credential = CREDENTIAL
        self._api = advapi32

    def _read(self, target: str) -> Optional[Tuple[str, str]]:
        ctypes = self._ctypes
        pointer = ctypes.POINTER(self._credential)()

        if not self._api.CredReadW(target, self.CRED_TYPE_GENERIC, 0, ctypes.byref(pointer)):
            if ctypes.get_last_error() == self.ERROR_NOT_FOUND:
                return None
            raise ctypes.WinError(ctypes.get_last_error())

        try:
            credential = pointer.contents
            blob = ctypes.string_at(credential.CredentialBlob, credential.CredentialBlobSize)
            return credential.UserName or "", blob.decode("utf-16-le")
        finally:
            self._api.CredFree(pointer)

    def get(self, key: str) -> Optional[str]:
        found = self._read(f"{key}@{SERVICE}")

        if found is None:
            # Where the `keyring` package writes the first key of a service.
            found = self._read(SERVICE)
            if found is not None and found[0] != key:
                found = None

        return found[1] if found else None

    def set(self, key: str, value: str) -> None:
        ctypes = self._ctypes
        blob = value.encode("utf-16-le")
        buffer = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)

        credential = self._credential()
        credential.Type = self.CRED_TYPE_GENERIC
        credential.TargetName = f"{key}@{SERVICE}"
        credential.UserName = key
        credential.CredentialBlobSize = len(blob)
        credential.CredentialBlob = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))
        credential.Persist = self.CRED_PERSIST_LOCAL_MACHINE

        if not self._api.CredWriteW(ctypes.byref(credential), 0):
            raise ctypes.WinError(ctypes.get_last_error())

    def delete(self, key: str) -> None:
        self._api.CredDeleteW(f"{key}@{SERVICE}", self.CRED_TYPE_GENERIC, 0)


def open_store() -> SecretStore:
    try:
        import keyring  # type: ignore[import-not-found]
    except ImportError:
        keyring = None

    if keyring is not None:
        backend = type(keyring.get_keyring()).__name__

        # keyring's "fail" backend means no usable OS keyring was found.
        if "fail" not in backend.lower() and "null" not in backend.lower():
            return PackageStore(keyring)

    if sys.platform == "win32":
        return WindowsCredentialStore()

    raise LauncherError(
        "No OS keyring available. Install one with: pip install keyring\n"
        "(macOS Keychain and the Linux Secret Service are used through it.)"
    )


# ENV FILES


def read_env(path: Path) -> Dict[str, str]:
    values: Dict[str, str] = {}

    if not path.exists():
        return values

    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()

        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")

    return values


def append_env(path: Path, values: Dict[str, str], note: str) -> None:
    if not values:
        return

    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    lines = [] if not existing or existing.endswith("\n") else [""]
    lines.append(f"# {note}")
    lines.extend(f"{key}={value}" for key, value in values.items())
    path.write_text(existing + "\n".join(lines) + "\n", encoding="utf-8")


def set_env_value(path: Path, key: str, value: str, note: str) -> None:
    """
    Replace the line of `key`, or append it.
    """
    if not path.exists() or key not in read_env(path):
        append_env(path, {key: value}, note)
        return

    lines = path.read_text(encoding="utf-8").splitlines()
    updated = [
        f"{key}={value}" if line.strip().split("=", 1)[0].strip() == key and not line.strip().startswith("#") else line
        for line in lines
    ]
    path.write_text("\n".join(updated) + "\n", encoding="utf-8")


def remove_env_keys(path: Path, keys: List[str]) -> None:
    if not keys or not path.exists():
        return

    kept = [
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip().startswith("#") or "=" not in line or line.split("=", 1)[0].strip() not in keys
    ]
    path.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")


# SETUP


def migrate_env_secrets(store: SecretStore, path: Path = BACKEND_ENV) -> List[str]:
    """
    Move keys from a plaintext env file into the keyring. A key that differs
    from the one already in the keyring stays in the file, with a warning:
    the keyring value is the one the stack uses.
    """
    found = read_env(path)
    moved: List[str] = []
    removable: List[str] = [key for key in RETIRED if key in found]

    for key in SECRETS:
        if key not in found:
            continue

        value = found[key]

        if value.strip().lower() in PLACEHOLDERS:
            removable.append(key)
            continue

        current = store.get(key)

        if current is None:
            store.set(key, value)
            moved.append(key)
            removable.append(key)
        elif current == value:
            removable.append(key)
        else:
            print(
                f"  ! {key} in {path} differs from the one in the keyring. The keyring "
                "one is used; remove the line from the file once you have checked."
            )

    remove_env_keys(path, removable)
    return moved


def ensure_login_key(store: SecretStore) -> bool:
    """
    Create the Control Plane login key once. Returns True when created.
    """
    if store.get("AEHUB_SECRET_KEY"):
        return False

    store.set("AEHUB_SECRET_KEY", token_source.token_urlsafe(32))
    return True


def ensure_vault_key(store: SecretStore) -> bool:
    """
    Create the key of the backend's vault once (ADR-059): 32 random bytes,
    base64url. Returns True when created. The backend keeps the keys changed
    from the Control Plane encrypted with it; it lives only here.
    """
    if store.get("AEHUB_VAULT_KEY"):
        return False

    store.set("AEHUB_VAULT_KEY", base64.urlsafe_b64encode(token_source.token_bytes(32)).decode("ascii"))
    return True


def ensure_database_password(path: Path = ROOT_ENV) -> bool:
    # The database runs only on this machine, behind the Compose network; its
    # password stays in .env because the postgres container reads it too.
    if "POSTGRES_PASSWORD" in read_env(path):
        return False

    append_env(
        path,
        {"POSTGRES_PASSWORD": token_source.token_urlsafe(24)},
        "Created by the ÆHub launcher: password of the local PostgreSQL container.",
    )
    return True


def _ensure_env_secret(path: Path, name: str, comment: str) -> bool:
    if name in read_env(path):
        return False
    append_env(path, {name: token_source.token_urlsafe(32)}, comment)
    return True


def ensure_sandbox_token(path: Path = ROOT_ENV) -> bool:
    # The token between the backend and the sandbox service (ADR-062). Both
    # containers read it, like the database password, so it stays in .env;
    # it opens only the sandbox, on a network only those two share.
    return _ensure_env_secret(
        path, "AEHUB_SANDBOX_TOKEN", "Created by the ÆHub launcher: token between the backend and the sandbox service."
    )


def ensure_redis_password(path: Path = ROOT_ENV) -> bool:
    # Redis asks for a password (ADR-063). Redis and the backend read it, so
    # it stays in .env like the database password.
    return _ensure_env_secret(
        path, "REDIS_PASSWORD", "Created by the ÆHub launcher: password of the local Redis container."
    )


def has_model_key(store: SecretStore) -> bool:
    return any(store.get(key) for key in MODEL_KEYS)


Ask = Callable[[str, bool], str]


def prompt(question: str, secret: bool = False) -> str:
    return (getpass.getpass(question) if secret else input(question)).strip()


def setup(
    store: SecretStore, ask: Ask = prompt, root_env: Path = ROOT_ENV, backend_env: Path = BACKEND_ENV, root: Path = ROOT
) -> None:
    print(f"Keyring: {store.name}")

    if ensure_database_password(root_env):
        print("  created .env with a random database password")

    if ensure_sandbox_token(root_env):
        print("  created the token of the sandbox service")

    if ensure_redis_password(root_env):
        print("  created a random Redis password")

    moved = migrate_env_secrets(store, backend_env)
    if moved:
        print(f"  moved {', '.join(moved)} from {backend_env.name} into the keyring")

    if ensure_login_key(store):
        print("  created the Control Plane login key (show it with: python scripts/aehub.py login-key)")

    if ensure_vault_key(store):
        print("  created the key that encrypts the keys changed from the Control Plane")

    if not has_model_key(store):
        print(
            "\n  A model provider key is needed for the agent to run. Press Enter to\n"
            "  skip one; you can run setup again later.\n"
        )
        for key in ("OPENAI_API_KEY", "OPENROUTER_API_KEY"):
            value = ask(f"  {key} (hidden): ", True)
            if value:
                store.set(key, value)
                print(f"  saved {key} in the keyring")
                break

    if not store.get("AEHUB_MQTT_PASSWORD"):
        value = ask("  AEHUB_MQTT_PASSWORD of the home MQTT broker (hidden, Enter to skip): ", True)
        if value:
            store.set("AEHUB_MQTT_PASSWORD", value)
            print("  saved AEHUB_MQTT_PASSWORD in the keyring")

    if not store.get("ELEVENLABS_API_KEY"):
        value = ask("  ELEVENLABS_API_KEY for the optional cloud voice (hidden, Enter to skip): ", True)
        if value:
            store.set("ELEVENLABS_API_KEY", value)
            print("  saved ELEVENLABS_API_KEY in the keyring")

    if not store.get("XAI_API_KEY"):
        value = ask("  XAI_API_KEY for the optional SpaceXAI voice (hidden, Enter to skip): ", True)
        if value:
            store.set("XAI_API_KEY", value)
            print("  saved XAI_API_KEY in the keyring")

    current = read_env(root_env).get("AEHUB_WORKSPACE_DIR", "./workspace")
    answer = ask(f"  Working folder for the agent's files [{current}]: ", False) or current
    folder = Path(os.path.expanduser(answer))
    absolute = folder if folder.is_absolute() else root / folder
    absolute.mkdir(parents=True, exist_ok=True)
    set_env_value(
        root_env,
        "AEHUB_WORKSPACE_DIR",
        answer,
        "Folder mounted as the agent's workspace (python scripts/aehub.py setup).",
    )
    print(f"  working folder: {absolute}")

    print(
        "\nNext: python scripts/aehub.py up, then finish the setup (models, prices,\n"
        "budget) at http://localhost:3000/control-plane/setup"
    )


# STACK


def compose_env(store: SecretStore, base: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """
    The environment of `docker compose`: the current one plus the keys.
    """
    env = dict(os.environ if base is None else base)

    for key in SECRETS:
        value = store.get(key)
        if value:
            env[key] = value

    if env.get("AEHUB_DOCKER_SOCKET") or read_env(ROOT_ENV).get("AEHUB_DOCKER_SOCKET"):
        profiles = env.get("COMPOSE_PROFILES") or read_env(ROOT_ENV).get("COMPOSE_PROFILES", "")
        env["COMPOSE_PROFILES"] = ",".join(dict.fromkeys(filter(None, (*profiles.split(","), "sandbox"))))
        env["AEHUB_SANDBOX_URL"] = "http://sandbox:8090"

    return env


def compose(args: List[str], env: Dict[str, str], root: Path = ROOT) -> None:
    if shutil.which("docker") is None:
        raise LauncherError("Docker is required: https://docs.docker.com/get-docker/")

    command = ["docker", "compose", *args]
    print("  $ " + " ".join(command))
    subprocess.run(command, cwd=root, env=env, check=True)


def up(store: SecretStore, build: bool = True, services: Optional[List[str]] = None) -> Dict[str, str]:
    """
    Start the stack with the keys from the keyring. Returns the environment
    handed to compose (for callers that need the login key).
    """
    if not store.get("AEHUB_SECRET_KEY"):
        raise LauncherError("No login key yet: run python scripts/aehub.py setup first.")

    leftovers = [key for key in SECRETS if read_env(BACKEND_ENV).get(key, "").strip().lower() not in PLACEHOLDERS]
    if leftovers:
        print(f"  ! {', '.join(leftovers)} still in backend/.env: the keyring values are used. Run setup to move them.")

    # Installations set up before ADR-062 get their sandbox token here.
    if ensure_sandbox_token(ROOT_ENV):
        print("  created the token of the sandbox service")

    # And those set up before ADR-063 their Redis password.
    if ensure_redis_password(ROOT_ENV):
        print("  created a random Redis password")

    # Installations set up before ADR-059 get their vault key here.
    if ensure_vault_key(store):
        print("  created the key that encrypts the keys changed from the Control Plane")

    env = compose_env(store)
    compose(["up", "-d", *(["--build"] if build else []), *(services or [])], env)
    return env


# PERFORMANCE (Z9, ADR-076)

BACKEND_URL = "http://localhost:3002"
PERF_IN_CONTAINER = "import sys; from app.evaluation.perf import run; sys.exit(run([]))"


def container_usage() -> List[str]:
    """RAM and CPU of the stack's containers, from `docker stats`."""
    ids = subprocess.run(
        ["docker", "compose", "ps", "-q"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    if not ids:
        return ["  The stack is not running: python scripts/aehub.py up"]
    rows = subprocess.run(
        ["docker", "stats", "--no-stream", "--format", "{{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}", *ids],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    return [
        f"  {name:<28} RAM {memory:<24} CPU {cpu}" for name, memory, cpu in (row.split("\t") for row in rows if row)
    ]


def _api(path: str, cookie: str = "", body: Optional[Dict[str, Any]] = None) -> Tuple[Any, str]:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    if cookie:
        headers["Cookie"] = cookie
    call = urllib_request.Request(BACKEND_URL + path, data=data, headers=headers, method="POST" if data else "GET")
    with urllib_request.urlopen(call, timeout=15) as answer:  # nosec B310 - the local backend
        set_cookie = answer.headers.get("Set-Cookie", "")
        return json.loads(answer.read() or b"null"), set_cookie.split(";", 1)[0]


def live_timings(key: str) -> List[str]:
    """The times of the commands given since the backend started (GET /api/system/timings)."""
    _, cookie = _api("/api/auth/login", body={"key": key})
    view, _ = _api("/api/system/timings", cookie=cookie)
    lines = [f"  {view['commands']} commands since the backend started"]
    for name, item in view["classes"].items():
        if not item["count"]:
            lines.append(f"  {name:<9} no commands yet")
            continue
        verdict = "within the promise" if item["within"] else "OVER the promise"
        lines.append(
            f"  {name:<9} {item['count']:>3} commands  whole p95 {item['total_p95']} s, "
            f"first sign p95 {item['visible_p95']} s: {verdict}"
        )
    voice = view.get("voice") or {}
    if voice.get("count"):
        lines.append(f"  voice     {voice['count']:>3} commands  first word p95 {voice.get('p95')} s")
    return lines


def perf(store: SecretStore) -> int:
    """
    The performance of the running stack on this PC: ÆHub's own times
    measured inside the backend container, RAM and CPU of each container,
    and the times of the real commands given so far. Sends no command to a
    model, so it costs nothing.
    """
    key = store.get("AEHUB_SECRET_KEY")
    if not key:
        raise LauncherError("No login key yet: run python scripts/aehub.py setup first.")
    print("ÆHub's own times on this PC (inside the backend container):")
    try:
        compose(["exec", "-T", "backend", "python", "-c", PERF_IN_CONTAINER], compose_env(store))
        own = 0
    except subprocess.CalledProcessError as exc:
        own = exc.returncode or 1
    print("\nContainers right now:")
    print("\n".join(container_usage()))
    print("\nThe commands given so far (SISTEMA -> Tempi delle risposte):")
    try:
        print("\n".join(live_timings(key)))
    except OSError as exc:
        print(f"  Not readable: {exc}. Is the stack running?")
    return own


def secrets_report(store: SecretStore) -> List[str]:
    return [f"  {key:<22} {'set' if store.get(key) else 'not set':<8} {purpose}" for key, purpose in SECRETS.items()]


# CLI


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup", help="keys into the OS keyring, working folder")
    start = commands.add_parser("up", help="start the stack with the keys from the keyring")
    start.add_argument("--no-build", action="store_true", help="reuse existing images")
    commands.add_parser("down", help="stop the stack")
    commands.add_parser("secrets", help="which keys are set (never their values)")
    commands.add_parser("login-key", help="print the Control Plane login key")
    commands.add_parser("perf", help="RAM, CPU and response times of the running stack")
    args = parser.parse_args(argv)

    try:
        if args.command == "down":
            compose(["down"], dict(os.environ))
            return 0

        store = open_store()

        if args.command == "setup":
            setup(store)
        elif args.command == "up":
            up(store, build=not args.no_build)
            print("  Control Plane: http://localhost:3000/control-plane")
        elif args.command == "perf":
            return perf(store)
        elif args.command == "secrets":
            print(f"Keyring: {store.name}")
            print("\n".join(secrets_report(store)))
        elif args.command == "login-key":
            key = store.get("AEHUB_SECRET_KEY")
            if not key:
                raise LauncherError("No login key yet: run python scripts/aehub.py setup first.")
            print(key)
            print("  (If you changed the key from SISTEMA, the new one shown there is the valid one.)", file=sys.stderr)

    except LauncherError as exc:
        print(exc, file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        return exc.returncode or 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
