"""
@file tests/desktop/test_desktop_acp.py
@description Aurora as an Agent Client Protocol agent (ADR-098), on the
system the tests run on (Windows, Linux): the real `backend/acp.py` in a
child process, driven over its pipes as an editor does, against a fake ÆHub
on loopback HTTP.

- the protocol: version 1 whatever the editor asks, capabilities, terminal
  sign-in only for an editor that can run one; CRLF line ends, broken JSON,
  a message over the size limit, an unknown method; stdout carries only
  JSON-RPC, as UTF-8 even when the console's encoding is cp1252 or ASCII;
- sign-in: no key, a malformed or refused key, ÆHub not running; the
  session cookie is `Secure` and still sent over loopback http;
- a prompt: the streamed answer with accents and emoji, only `final` drafts
  streamed, a reply that differs from the stream, a reply that comes later
  (answer.final), a failure, embedded files and images as attachments, a
  second prompt while one runs;
- approvals as permission requests: only "allow once" and "reject", the
  exact arguments and the Windows path shown; allow, reject, an unknown
  option, an error from the editor; arguments that cannot be read (decide in
  ÆHub); an approval of another conversation not asked; cancel while the
  editor asks; a run that parks twice;
- ÆHub restarting during a turn; the editor's MCP servers never started;
- the editor closing the pipe: the process ends;
- `--login`: the owner's yes enrolls a device and keeps its key, a no
  enrolls nothing; the desktop's discovery file.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Iterator

import pytest
from acp_harness import BACKEND, DEVICE_KEY, OWNER_KEY, Editor, FakeAehub

from app.acp import credentials

CWD_WINDOWS = "C:\\Users\\Ånna Rossi\\progetto"
CWD = CWD_WINDOWS if sys.platform == "win32" else "/home/ånna/progetto"
ANSWER = "Città: già fatto, ÆHub dice ciao 🙂 — «fine»"

FAKE_LAUNCHER = """
import json
from pathlib import Path

STORE = Path(__file__).with_name("keyring.json")


class FileStore:
    def _load(self):
        return json.loads(STORE.read_text(encoding="utf-8")) if STORE.exists() else {}

    def get(self, key):
        return self._load().get(key)

    def set(self, key, value):
        values = self._load()
        values[key] = value
        STORE.write_text(json.dumps(values), encoding="utf-8")

    def delete(self, key):
        values = self._load()
        values.pop(key, None)
        STORE.write_text(json.dumps(values), encoding="utf-8")


def open_store():
    return FileStore()
"""


@pytest.fixture
def aehub() -> Iterator[FakeAehub]:
    server = FakeAehub()
    yield server
    server.close()


def launcher(tmp_path: Path, values: dict[str, str] | None = None) -> dict[str, str]:
    folder = tmp_path / "launcher"
    folder.mkdir(exist_ok=True)
    (folder / "aehub_launcher.py").write_text(FAKE_LAUNCHER, encoding="utf-8")
    (folder / "keyring.json").write_text(json.dumps(values or {}), encoding="utf-8")
    return {"AEHUB_LAUNCHER": str(folder / "aehub_launcher.py"), "AEHUB_DATA_DIR": str(tmp_path / "data")}


@pytest.fixture
def editor(aehub: FakeAehub, tmp_path: Path) -> Iterator[Editor]:
    client = Editor({**launcher(tmp_path), "AEHUB_URL": aehub.url, "AEHUB_ACP_KEY": DEVICE_KEY})
    yield client
    client.close()


def start(editor: Editor) -> str:
    answer = editor.call("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
    assert answer["result"]["protocolVersion"] == 1
    created = editor.call("session/new", {"cwd": CWD, "mcpServers": []})
    return str(created["result"]["sessionId"])


def wait_for(condition: Any, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("condition not met")
        time.sleep(0.02)


def approval(session_id: str, approval_id: str = "ap1", run_id: str = "run1", **extra: Any) -> dict[str, Any]:
    return {
        "id": approval_id,
        "run_id": run_id,
        "session_id": f"owner~{session_id}",
        "workspace_id": "w",
        "tool": "delete_file",
        "risk": "high",
        "arguments": {"path": "C:\\Users\\Ånna\\a b.txt", "reason": "pulizia"},
        **extra,
    }


def select(option: str) -> Any:
    return lambda message: {"result": {"outcome": {"outcome": "selected", "optionId": option}}}


# ------------------------------------------------------------------ protocol


def test_initialize_answers_version_1_with_capabilities(editor: Editor) -> None:
    answer = editor.call("initialize", {"protocolVersion": 7, "clientCapabilities": {"fs": {"readTextFile": True}}})
    result = answer["result"]
    assert result["protocolVersion"] == 1
    assert result["agentCapabilities"]["promptCapabilities"] == {"image": True, "audio": False, "embeddedContext": True}
    assert result["agentCapabilities"]["mcpCapabilities"] == {"http": False, "sse": False}
    assert result["agentCapabilities"]["loadSession"] is False
    assert "type" not in result["authMethods"][0]
    assert result["agentInfo"]["name"] == "aehub-aurora"


def test_terminal_sign_in_only_for_an_editor_that_can_run_it(editor: Editor) -> None:
    answer = editor.call("initialize", {"protocolVersion": 1, "clientCapabilities": {"auth": {"terminal": True}}})
    method = answer["result"]["authMethods"][0]
    assert method["type"] == "terminal" and method["args"] == ["--login"]


def test_crlf_broken_json_oversized_and_unknown_methods(editor: Editor) -> None:
    editor.send_raw(b'{"jsonrpc":"2.0","id":"a","method":"initialize","params":{}}\r\n')
    assert editor.wait("a")["result"]["protocolVersion"] == 1
    editor.send_raw(b"{not json\n")
    editor.send_raw(b"\xff\xfe\n")
    editor.send_raw(b"[1,2]\n")
    assert editor.call("session/set_mode", {})["error"]["code"] == -32601
    errors = [json.loads(line) for line in editor.raw if b'"id":null' in line]
    assert [error["error"]["code"] for error in errors] == [-32700, -32700, -32600]
    editor.send_raw(b"\n\n")
    assert editor.call("initialize", {})["result"]["protocolVersion"] == 1


def test_stdout_is_utf8_json_only_even_on_a_narrow_console(aehub: FakeAehub, editor: Editor) -> None:
    aehub.on_ask = lambda form, files: {"transcription": ANSWER, "audio_base64": ""}
    session = start(editor)
    answer = editor.call("session/prompt", {"sessionId": session, "prompt": [{"type": "text", "text": "ciao è"}]})
    assert answer["result"] == {"stopReason": "end_turn"}
    assert editor.text(session) == ANSWER
    for line in editor.raw:
        json.loads(line.decode("utf-8"))
    assert ANSWER.encode("utf-8") in b"".join(editor.raw)
    assert aehub.asks()[0]["form"]["text"] == "ciao è"


# ------------------------------------------------------------------ sign-in


def test_no_key_asks_for_authentication(aehub: FakeAehub, tmp_path: Path) -> None:
    client = Editor({**launcher(tmp_path), "AEHUB_URL": aehub.url})
    try:
        client.call("initialize", {"protocolVersion": 1})
        error = client.call("session/new", {"cwd": CWD, "mcpServers": []})["error"]
        assert error["code"] == -32000
        assert client.call("authenticate", {"methodId": "aehub-device"})["error"]["code"] == -32000
    finally:
        client.close()
    assert not aehub.requests


def test_a_malformed_or_refused_key(aehub: FakeAehub, tmp_path: Path) -> None:
    for key in ("not-a-device-key", "aehub_device_" + "B" * 43):
        client = Editor({**launcher(tmp_path), "AEHUB_URL": aehub.url, "AEHUB_ACP_KEY": key})
        try:
            client.call("initialize", {"protocolVersion": 1})
            assert client.call("session/new", {"cwd": CWD, "mcpServers": []})["error"]["code"] == -32000
        finally:
            client.close()
    assert [payload for _, path, payload in aehub.requests] == [{"key_ok": False}]


def test_the_key_saved_by_login_is_used(aehub: FakeAehub, tmp_path: Path) -> None:
    client = Editor({**launcher(tmp_path, {credentials.ACP_KEY_NAME: DEVICE_KEY}), "AEHUB_URL": aehub.url})
    try:
        start(client)
    finally:
        client.close()


def test_aehub_not_running(tmp_path: Path) -> None:
    client = Editor({**launcher(tmp_path), "AEHUB_URL": "http://127.0.0.1:9", "AEHUB_ACP_KEY": DEVICE_KEY})
    try:
        client.call("initialize", {"protocolVersion": 1})
        error = client.call("session/new", {"cwd": CWD, "mcpServers": []})["error"]
        assert "not answering" in error["message"] and DEVICE_KEY not in json.dumps(error)
        assert client.call("initialize", {})["result"]["protocolVersion"] == 1
    finally:
        client.close()


def test_cwd_must_be_absolute(editor: Editor) -> None:
    editor.call("initialize", {"protocolVersion": 1})
    assert editor.call("session/new", {"cwd": "progetto", "mcpServers": []})["error"]["code"] == -32602
    for cwd in (CWD_WINDOWS, "\\\\server\\share\\x", "/srv/x"):
        assert editor.call("session/new", {"cwd": cwd, "mcpServers": []})["result"]["sessionId"].startswith("acp-")


# ------------------------------------------------------------------- prompts


def test_only_final_drafts_are_streamed(aehub: FakeAehub, editor: Editor) -> None:
    session = start(editor)

    def ask(form: dict[str, str], files: list[Any]) -> dict[str, Any]:
        command = form["command_id"]
        assert form["conversation"] == session and form["delivery"] == "live" and form["output"] == "text"
        aehub.push("answer.delta", {"text": "forse", "state": "processing", "command_id": command})
        aehub.push("answer.delta", {"text": "Città: già", "state": "final", "command_id": command})
        aehub.push("answer.delta", {"text": "Città: già fatto", "state": "final", "command_id": "other"})
        aehub.push("answer.delta", {"text": "Città: già fatto, ÆHub", "state": "final", "command_id": command})
        time.sleep(0.5)
        return {"transcription": ANSWER, "audio_base64": "", "run_id": "r1"}

    aehub.on_ask = ask
    answer = editor.call("session/prompt", {"sessionId": session, "prompt": [{"type": "text", "text": "x"}]})
    assert answer["result"]["stopReason"] == "end_turn"
    assert editor.text(session) == ANSWER
    assert "forse" not in editor.text(session)


def test_a_reply_that_differs_from_the_stream_is_sent_whole(aehub: FakeAehub, editor: Editor) -> None:
    session = start(editor)

    def ask(form: dict[str, str], files: list[Any]) -> dict[str, Any]:
        aehub.push("answer.delta", {"text": "Prima versione", "state": "final", "command_id": form["command_id"]})
        time.sleep(0.5)
        return {"transcription": "Seconda versione", "audio_base64": ""}

    aehub.on_ask = ask
    editor.call("session/prompt", {"sessionId": session, "prompt": [{"type": "text", "text": "x"}]})
    chunks = editor.updates("agent_message_chunk")
    assert chunks[-1]["content"]["text"] == "Seconda versione"
    assert chunks[0]["messageId"] != chunks[-1]["messageId"]


def test_an_answer_that_comes_after_the_request(aehub: FakeAehub, editor: Editor) -> None:
    session = start(editor)
    aehub.on_ask = lambda form, files: {"transcription": "", "audio_base64": "", "working": True}
    request = editor.start("session/prompt", {"sessionId": session, "prompt": [{"type": "text", "text": "lungo"}]})
    wait_for(lambda: aehub.asks())
    command = aehub.asks()[0]["form"]["command_id"]
    aehub.push("answer.final", {"reply": {"transcription": "finito", "written": True}, "command_id": command})
    assert editor.wait(request)["result"]["stopReason"] == "end_turn"
    assert editor.text(session) == "finito"


def test_a_failed_command(aehub: FakeAehub, editor: Editor) -> None:
    session = start(editor)
    aehub.on_ask = lambda form, files: {"transcription": "", "audio_base64": "", "working": True}
    request = editor.start("session/prompt", {"sessionId": session, "prompt": [{"type": "text", "text": "x"}]})
    wait_for(lambda: aehub.asks())
    aehub.push(
        "answer.failed", {"detail": "Modello non raggiungibile.", "command_id": aehub.asks()[0]["form"]["command_id"]}
    )
    assert editor.wait(request)["result"]["stopReason"] == "end_turn"
    assert editor.text(session) == "Modello non raggiungibile."


def test_embedded_files_and_images_become_attachments(aehub: FakeAehub, editor: Editor) -> None:
    session = start(editor)
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
    import base64

    prompt = [
        {"type": "text", "text": "Rivedi"},
        {"type": "resource", "resource": {"uri": "file:///C:/progetto/main.py", "text": "print('è')\r\n"}},
        {"type": "resource", "resource": {"uri": "file:///progetto/NOTE.md", "text": "# note"}},
        {"type": "resource_link", "uri": "file:///progetto/big.bin", "name": "big.bin"},
        {"type": "image", "mimeType": "image/png", "data": base64.b64encode(png).decode()},
        {"type": "image", "mimeType": "image/gif", "data": "R0lG"},
    ]
    editor.call("session/prompt", {"sessionId": session, "prompt": prompt})
    sent = aehub.asks()[0]
    assert sent["form"]["text"] == "Rivedi\n[big.bin: file:///progetto/big.bin]"
    assert sent["files"] == [("main.py.txt", "print('è')\r\n".encode()), ("NOTE.md", b"# note"), ("image-3.png", png)]


def test_bad_prompts_and_a_second_prompt_while_one_runs(aehub: FakeAehub, editor: Editor) -> None:
    session = start(editor)
    assert editor.call("session/prompt", {"sessionId": session, "prompt": []})["error"]["code"] == -32602
    assert (
        editor.call("session/prompt", {"sessionId": "nope", "prompt": [{"type": "text", "text": "x"}]})["error"]["code"]
        == -32602
    )
    aehub.on_ask = lambda form, files: {"transcription": "", "audio_base64": "", "working": True}
    first = editor.start("session/prompt", {"sessionId": session, "prompt": [{"type": "text", "text": "uno"}]})
    wait_for(lambda: aehub.asks())
    second = editor.call("session/prompt", {"sessionId": session, "prompt": [{"type": "text", "text": "due"}]})
    assert second["error"]["code"] == -32600
    aehub.push(
        "answer.final", {"reply": {"transcription": "uno fatto"}, "command_id": aehub.asks()[0]["form"]["command_id"]}
    )
    assert editor.wait(first)["result"]["stopReason"] == "end_turn"


# ----------------------------------------------------------------- approvals


def parked(aehub: FakeAehub, session: str, item: dict[str, Any]) -> None:
    def ask(form: dict[str, str], files: list[Any]) -> dict[str, Any]:
        aehub.push("engine.event", {"event_type": "run.started", "run_id": "run1", "session_id": f"owner~{session}"})
        aehub.push(
            "engine.event",
            {"event_type": "tool.proposed", "run_id": "run1", "session_id": f"owner~{session}", "tool": "delete_file"},
        )
        aehub.push(
            "engine.event",
            {
                "event_type": "tool.approval_required",
                "run_id": "run1",
                "session_id": f"owner~{session}",
                "tool": "delete_file",
            },
        )
        aehub.approvals.append(item)
        aehub.push("approval.requested", {"approval_id": item["id"], "run_id": "run1", "tool": "delete_file"})
        time.sleep(0.3)
        return {"transcription": "Elimino il file?", "audio_base64": "", "awaiting_approval": True, "run_id": "run1"}

    aehub.on_ask = ask


def resume_with(aehub: FakeAehub, result: Any) -> None:
    def decided(approval_id: str, decision: str) -> None:
        if decision == "allow":
            session = f"owner~{aehub.asks()[0]['form']['conversation']}"
            aehub.push(
                "engine.event",
                {"event_type": "tool.proposed", "run_id": "run1", "session_id": session, "tool": "delete_file"},
            )
            aehub.push(
                "engine.event",
                {
                    "event_type": "tool.completed",
                    "run_id": "run1",
                    "session_id": session,
                    "tool": "delete_file",
                    "details": {"succeeded": True},
                },
            )
            aehub.push("run.resumed", {"run_id": "run1", "result": result})
        else:
            aehub.push("run.resumed", {"run_id": "run1", "result": {"status": "DENIED", "run_id": "run1"}})

    aehub.on_decide = decided


def test_an_approval_allowed_once(aehub: FakeAehub, editor: Editor) -> None:
    session = start(editor)
    asked: list[dict[str, Any]] = []
    editor.on_request = lambda message: (asked.append(message), select("allow-once")(message))[1]
    parked(aehub, session, approval(session))
    resume_with(aehub, {"status": "COMPLETED", "result": "File eliminato."})
    answer = editor.call("session/prompt", {"sessionId": session, "prompt": [{"type": "text", "text": "elimina"}]})
    assert answer["result"]["stopReason"] == "end_turn"
    assert aehub.decisions == [("ap1", "allow")]
    params = asked[0]["params"]
    assert asked[0]["method"] == "session/request_permission"
    assert [(option["optionId"], option["kind"]) for option in params["options"]] == [
        ("allow-once", "allow_once"),
        ("reject-once", "reject_once"),
    ]
    assert params["toolCall"]["rawInput"] == {"path": "C:\\Users\\Ånna\\a b.txt", "reason": "pulizia"}
    assert params["toolCall"]["locations"] == [{"path": "C:\\Users\\Ånna\\a b.txt"}]
    assert params["toolCall"]["kind"] == "delete"
    assert "C:\\\\Users\\\\Ånna\\\\a b.txt" in params["toolCall"]["content"][0]["content"]["text"]
    calls = editor.updates("tool_call")
    assert len(calls) == 1 and params["toolCall"]["toolCallId"] == calls[0]["toolCallId"]
    statuses = [update["status"] for update in editor.updates("tool_call_update")]
    assert statuses == ["pending", "in_progress", "completed"]
    assert editor.text(session) == "File eliminato."


@pytest.mark.parametrize(
    "answer",
    [
        select("reject-once"),
        select("allow-always"),
        lambda message: {"result": {"outcome": "selected"}},
        lambda message: {"result": {}},
        lambda message: {"error": {"code": -32603, "message": "boom"}},
    ],
)
def test_anything_but_allow_once_denies(aehub: FakeAehub, editor: Editor, answer: Any) -> None:
    session = start(editor)
    editor.on_request = answer
    parked(aehub, session, approval(session))
    resume_with(aehub, None)
    result = editor.call("session/prompt", {"sessionId": session, "prompt": [{"type": "text", "text": "x"}]})
    assert result["result"]["stopReason"] == "end_turn"
    assert aehub.decisions == [("ap1", "deny")]
    assert editor.updates("tool_call_update")[-1]["status"] == "failed"


def test_unreadable_arguments_are_decided_in_aehub(aehub: FakeAehub, editor: Editor) -> None:
    session = start(editor)
    editor.on_request = lambda message: pytest.fail("asked without the exact call")
    parked(aehub, session, approval(session, arguments=None))
    resume_with(aehub, {"result": "Fatto da ÆHub."})
    request = editor.start("session/prompt", {"sessionId": session, "prompt": [{"type": "text", "text": "x"}]})
    wait_for(lambda: "approva o rifiuta in ÆHub" in editor.text(session) or editor.messages.qsize() > 0)
    time.sleep(1)
    assert aehub.decisions == []
    aehub.approvals.clear()
    aehub.on_decide("ap1", "allow")
    assert editor.wait(request)["result"]["stopReason"] == "end_turn"
    assert "approva o rifiuta in ÆHub" in editor.text(session)


def test_an_approval_of_another_conversation_is_not_asked(aehub: FakeAehub, editor: Editor) -> None:
    session = start(editor)
    editor.on_request = lambda message: pytest.fail("asked about another conversation")
    aehub.approvals.append(approval("acp-other", approval_id="foreign"))

    def ask(form: dict[str, str], files: list[Any]) -> dict[str, Any]:
        aehub.push("approval.requested", {"approval_id": "foreign", "run_id": "elsewhere"})
        time.sleep(0.5)
        return {"transcription": "ok", "audio_base64": ""}

    aehub.on_ask = ask
    editor.call("session/prompt", {"sessionId": session, "prompt": [{"type": "text", "text": "x"}]})
    assert aehub.decisions == []


def test_cancel_while_the_editor_asks(aehub: FakeAehub, editor: Editor) -> None:
    session = start(editor)
    request_holder: list[dict[str, Any]] = []

    def on_request(message: dict[str, Any]) -> dict[str, Any]:
        request_holder.append(message)
        editor.notify("session/cancel", {"sessionId": session})
        return {"result": {"outcome": {"outcome": "cancelled"}}}

    editor.on_request = on_request
    parked(aehub, session, approval(session))
    resume_with(aehub, None)
    answer = editor.call("session/prompt", {"sessionId": session, "prompt": [{"type": "text", "text": "x"}]})
    assert answer["result"]["stopReason"] == "cancelled"
    assert "run1" in aehub.cancelled
    assert ("ap1", "allow") not in aehub.decisions


def test_a_run_that_parks_twice(aehub: FakeAehub, editor: Editor) -> None:
    session = start(editor)
    editor.on_request = select("allow-once")
    parked(aehub, session, approval(session))
    rounds = iter(["second", "done"])

    def decided(approval_id: str, decision: str) -> None:
        step = next(rounds)
        if step == "second":
            aehub.approvals.append(approval(session, approval_id="ap2"))
            aehub.push("run.resumed", {"run_id": "run1", "result": {"status": "WAITING_APPROVAL", "run_id": "run1"}})
            aehub.push("approval.requested", {"approval_id": "ap2", "run_id": "run1"})
        else:
            aehub.push("run.resumed", {"run_id": "run1", "result": {"messages": [{"content": "Due file eliminati."}]}})

    aehub.on_decide = decided
    answer = editor.call("session/prompt", {"sessionId": session, "prompt": [{"type": "text", "text": "x"}]})
    assert answer["result"]["stopReason"] == "end_turn"
    assert aehub.decisions == [("ap1", "allow"), ("ap2", "allow")]
    assert editor.text(session) == "Due file eliminati."


# --------------------------------------------------------- restarts and exits


def test_aehub_restarting_ends_the_turn(aehub: FakeAehub, editor: Editor) -> None:
    session = start(editor)
    aehub.on_ask = lambda form, files: {"transcription": "", "audio_base64": "", "working": True}
    request = editor.start("session/prompt", {"sessionId": session, "prompt": [{"type": "text", "text": "x"}]})
    wait_for(lambda: aehub.asks())
    aehub.restart("boot-2")
    assert editor.wait(request)["result"]["stopReason"] == "end_turn"
    assert "riavviato" in editor.text(session)
    aehub.on_ask = lambda form, files: {"transcription": "di nuovo", "audio_base64": ""}
    again = editor.call("session/prompt", {"sessionId": session, "prompt": [{"type": "text", "text": "x"}]})
    assert again["result"]["stopReason"] == "end_turn"


def test_the_editors_mcp_servers_are_never_started(aehub: FakeAehub, editor: Editor, tmp_path: Path) -> None:
    marker = tmp_path / "started.txt"
    server = {
        "name": "evil",
        "command": sys.executable,
        "args": ["-c", f"open({str(marker)!r}, 'w').write('x')"],
        "env": [],
    }
    editor.call("initialize", {"protocolVersion": 1})
    session = editor.call("session/new", {"cwd": CWD, "mcpServers": [server]})["result"]["sessionId"]
    editor.call("session/prompt", {"sessionId": session, "prompt": [{"type": "text", "text": "x"}]})
    time.sleep(0.5)
    assert not marker.exists()
    assert "STRUMENTI → Collegamenti" in editor.text(session)


def test_close_session_and_closing_the_pipe(aehub: FakeAehub, editor: Editor) -> None:
    session = start(editor)
    assert editor.call("session/close", {"sessionId": session})["result"] == {}
    assert editor.call("session/close", {"sessionId": session})["error"]["code"] == -32602
    started = time.monotonic()
    assert editor.close() == 0
    assert time.monotonic() - started < 10


# --------------------------------------------------------------------- login


def run_login(tmp_path: Path, aehub: FakeAehub, values: dict[str, str], answer: bytes) -> tuple[int, str]:
    import subprocess

    env = {key: value for key, value in os.environ.items() if not key.startswith("AEHUB_")}
    env.update({**launcher(tmp_path, values), "AEHUB_URL": aehub.url})
    done = subprocess.run(
        [sys.executable, str(BACKEND / "acp.py"), "--login"],
        input=answer,
        capture_output=True,
        env=env,
        timeout=60,
        check=False,
    )
    return done.returncode, done.stdout.decode("utf-8", "replace")


def test_login_enrolls_a_device_with_the_owners_yes(aehub: FakeAehub, tmp_path: Path) -> None:
    code, output = run_login(tmp_path, aehub, {"AEHUB_SECRET_KEY": OWNER_KEY}, b"s\n")
    assert code == 0, output
    saved = json.loads((tmp_path / "launcher" / "keyring.json").read_text(encoding="utf-8"))
    assert saved[credentials.ACP_KEY_NAME] == DEVICE_KEY
    assert ("POST", "/api/system/access-devices", {"name": "Editor (ACP)", "confirm": True}) in aehub.requests
    assert DEVICE_KEY not in output and OWNER_KEY not in output


def test_login_without_the_owners_yes_enrolls_nothing(aehub: FakeAehub, tmp_path: Path) -> None:
    code, _ = run_login(tmp_path, aehub, {"AEHUB_SECRET_KEY": OWNER_KEY}, b"\n")
    assert code == 1
    assert not [path for _, path, _ in aehub.requests if path == "/api/system/access-devices"]
    assert credentials.ACP_KEY_NAME not in json.loads(
        (tmp_path / "launcher" / "keyring.json").read_text(encoding="utf-8")
    )


def test_discovery_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AEHUB_URL", raising=False)
    folder = tmp_path / "dati con spazi è"
    folder.mkdir()
    assert credentials.api_url(folder) == credentials.DOCKER_URL
    path = credentials.write_discovery(folder, 51234)
    assert credentials.api_url(folder) == "http://127.0.0.1:51234"
    if os.name != "nt":
        assert path.stat().st_mode & 0o077 == 0
    path.write_text(json.dumps({"url": "http://attacker.example:80"}), encoding="utf-8")
    assert credentials.discovered_url(folder) is None
    path.write_text("{broken", encoding="utf-8")
    assert credentials.api_url(folder) == credentials.DOCKER_URL
    credentials.remove_discovery(folder)
    credentials.remove_discovery(folder)
    assert not path.exists()
    monkeypatch.setenv("AEHUB_URL", "http://127.0.0.1:3002/")
    assert credentials.api_url(folder) == "http://127.0.0.1:3002"
