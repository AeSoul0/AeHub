"""
@file tests/support/catalog_servers.py
@description Serve the skill marketplace and Piper voices on loopback for desktop and API tests.
"""

from __future__ import annotations

import hashlib
import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Iterator, Self


class _CatalogServer:
    def __init__(self, handler: type[BaseHTTPRequestHandler]) -> None:
        self.release = threading.Event()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __enter__(self) -> Self:
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


def _skill(name: str, description: str) -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n# {name}\nFollow the steps.\n"


MARKET = {
    "name": "anthropic-agent-skills",
    "metadata": {"description": "Skills for the desktop test"},
    "plugins": [
        {
            "name": "document-skills",
            "description": "Spreadsheets and PDF forms",
            "source": "./",
            "skills": ["./skills/pdf", "./skills/xlsx"],
        },
        {
            "name": "slow-skills",
            "description": "A download that takes its time",
            "source": "./",
            "skills": ["./skills/slow"],
        },
        {
            "name": "gitlab-thing",
            "description": "Lives on GitLab",
            "source": {"source": "url", "url": "https://gitlab.com/x/y.git"},
        },
    ],
}
FILES = {
    ".claude-plugin/marketplace.json": json.dumps(MARKET),
    "skills/pdf/SKILL.md": _skill("pdf-forms", "Fill PDF forms."),
    "skills/pdf/scripts/fill.py": "print('never run')",
    "skills/xlsx/SKILL.md": _skill("spreadsheets", "Build spreadsheets."),
    "skills/slow/SKILL.md": _skill("slow-one", "Arrives slowly."),
    "hooks/hooks.json": "{}",
}


class FakeGitHub(_CatalogServer):
    """raw.githubusercontent.com under /raw and api.github.com under /api, for anthropics/skills."""

    def __init__(self) -> None:
        # The details read the slow file at once; the install waits on it.
        self.slow_reads = 0
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_GET(self) -> None:  # noqa: N802 - http.server API
                path = self.path.split("?")[0]
                if path.startswith("/api/repos/anthropics/skills/git/trees/"):
                    body = json.dumps({"tree": [{"path": item, "type": "blob"} for item in FILES], "truncated": False})
                    return self._send(200, body)
                prefix = "/raw/anthropics/skills/HEAD/"
                if path.startswith(prefix) and path[len(prefix) :] in FILES:
                    if path.endswith("slow/SKILL.md"):
                        owner.slow_reads += 1
                        if owner.slow_reads > 1:
                            owner.release.wait(15)
                    return self._send(200, FILES[path[len(prefix) :]])
                return self._send(404, "not found")

            def _send(self, status: int, text: str) -> None:
                data = text.encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        super().__init__(Handler)

    @property
    def env(self) -> dict[str, str]:
        return {"AEHUB_SKILL_HUB_RAW": f"{self.origin}/raw", "AEHUB_SKILL_HUB_API": f"{self.origin}/api"}


MODEL = bytes(range(256)) * 1600  # 400 KB
CONFIG = json.dumps({"audio": {"sample_rate": 22050}, "espeak": {"voice": "it"}}).encode()
VOICES = ("it_IT-paola-medium", "it_IT-riccardo-x_low", "it_IT-slow-low", "it_IT-broken-medium", "en_US-lessac-high")


def _entry(key: str) -> Dict[str, Any]:
    code, name, quality = key.split("-")
    family = code.split("_")[0]
    folder = f"{family}/{code}/{name}/{quality}"
    native, english, country = (
        ("Italiano", "Italian", "Italy") if family == "it" else ("English", "English", "United States")
    )
    return {
        "key": key,
        "name": name,
        "language": {
            "code": code,
            "family": family,
            "name_native": native,
            "name_english": english,
            "country_english": country,
        },
        "quality": quality,
        "num_speakers": 1,
        "files": {
            f"{folder}/{key}.onnx": {"size_bytes": len(MODEL), "md5_digest": hashlib.md5(MODEL).hexdigest()},
            f"{folder}/{key}.onnx.json": {"size_bytes": len(CONFIG), "md5_digest": hashlib.md5(CONFIG).hexdigest()},
        },
        "aliases": [],
    }


class FakeHuggingFace(_CatalogServer):
    """rhasspy/piper-voices: voices.json and the voices' files."""

    def __init__(self) -> None:
        catalogue = {key: _entry(key) for key in VOICES}
        files: Dict[str, bytes] = {}
        for key, entry in catalogue.items():
            for path in entry["files"]:
                body = MODEL if path.endswith(".onnx") else CONFIG
                if key == "it_IT-broken-medium" and path.endswith(".onnx"):
                    body = MODEL[:-1] + b"\x00"
                files[path] = body
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_GET(self) -> None:  # noqa: N802 - http.server API
                path = self.path.split("?")[0].removeprefix("/rhasspy/piper-voices/resolve/main/")
                if path == "voices.json":
                    return self._send(json.dumps(catalogue).encode())
                if path not in files:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return None
                return self._send(files[path], slow="it_IT-slow-low" in path)

            def _send(self, data: bytes, slow: bool = False) -> None:
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if slow:
                    self.wfile.write(data[:65536])
                    self.wfile.flush()
                    owner.release.wait(20)
                    data = data[65536:]
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        super().__init__(Handler)

    def env(self, voices: Path) -> dict[str, str]:
        return {
            "AEHUB_PIPER_VOICES_URL": f"{self.origin}/rhasspy/piper-voices/resolve/main",
            "AEHUB_VOICE_MODELS_DIR": str(voices),
        }


@contextmanager
def catalog_environment(root: Path) -> Iterator[dict[str, str]]:
    """Exercise both catalogue routes without contacting the public services or sharing cached voices."""
    with FakeGitHub() as github, FakeHuggingFace() as voices:
        yield {**github.env, **voices.env(root / "voice-models")}
