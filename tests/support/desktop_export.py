"""
@file tests/support/desktop_export.py
@description Serve the static Nucleo in Chromium with local API replies and a quiet event stream.
"""

import json
import mimetypes
from pathlib import Path
from typing import Any

from desktop_browser import localized_context

EXPORT = Path(__file__).resolve().parents[2] / "frontend" / "out"

FAKE_STREAM = """
(() => {
    class FakeEventSource {
        constructor() { setTimeout(() => this.onopen && this.onopen(), 0); }
        close() {}
        addEventListener() {}
        removeEventListener() {}
    }
    window.EventSource = FakeEventSource;
})();
"""

LIMITS = {
    "max_run_cost": 2,
    "max_run_seconds": 900,
    "max_failed_tool_calls": 10,
    "max_files_modified": 20,
    "max_subagents": 3,
    "monthly_budget": 30,
}


def serve_export(route: Any, path: str) -> None:
    """Resolve both Next export layouts, falling back to the app for client-side routes."""
    file = EXPORT / path.lstrip("/")
    if path.endswith("/") or file.is_dir():
        file = file / "index.html"
    if not file.is_file():
        html = file.with_suffix(".html")
        file = html if html.is_file() else EXPORT / "index.html"
    kind = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
    route.fulfill(status=200, content_type=kind, body=file.read_bytes())


def interface_reply(language: str, *, voice: str = "") -> dict[str, Any]:
    return {
        "language": language,
        "languages": ["en", "it"],
        "voice_language_warning": False,
        "voice": {"enabled": bool(voice), "engine": "piper", "name": voice, "language": language, "barge_in": False},
        "wake": {"word": "off", "label": "", "threshold": 0.5},
    }


def nucleo_context(browser: Any, origin: str, language: str, width: int, *, asks: list[bytes] | None = None) -> Any:
    """Attachment tests provide a list to capture the original multipart request bodies."""
    context = localized_context(browser, language, (width, 860))
    context.add_init_script(FAKE_STREAM)
    interface = interface_reply(language)
    replies: dict[str, Any] = {
        "/api/auth/verify": {"status": "ok", "role": "admin", "workspace_id": "w"},
        "/api/interface": interface,
        "/api/runs/live": {"halted": False, "halt_reason": None, "limits": LIMITS, "runs": []},
        "/api/runs/stats": {"budget": {"month_spent": 0, "monthly_budget": 30}},
    }
    if asks is not None:
        interface["attachments"] = {"max_files": 4, "max_file_mb": 5, "max_total_mb": 10}
        replies["/api/documents"] = {"files": []}
        replies["/api/documents/browse"] = {
            "path": None,
            "parent": None,
            "folders": [],
            "files": [],
            "truncated": False,
        }
        replies["/api/orchestrator/ask"] = {"transcription": "Done.", "audio_base64": ""}

    def serve(route: Any) -> None:
        request = route.request
        path = request.url[len(origin) :].split("?", 1)[0]
        if not path.startswith("/api/"):
            return serve_export(route, path)
        if path == "/api/orchestrator/ask" and asks is not None:
            asks.append(request.post_data_buffer or b"")
        route.fulfill(status=200, content_type="application/json", body=json.dumps(replies.get(path, [])))

    context.route(f"{origin}/**", serve)
    return context
