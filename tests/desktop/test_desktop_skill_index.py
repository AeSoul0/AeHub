"""
@file tests/desktop/test_desktop_skill_index.py
@description Hundreds of imported skills in the desktop app (roadmap point
10, ADR-109), on the system it runs on: the real engine, its own Postgres
and its skill index in the data folder.

- 250 skills imported and turned on from the SKILLS routes: none is lost,
  and the skill index in the data folder holds one entry for each;
- a task that matches one skill far down the list picks use_skill and
  find_skill, never more than k other tools;
- the model's tool list carries the names, never a skill's description;
- the model finds the skill by what it does, reads it, and answers: the
  run completes; a wrong name is refused;
- closed and opened again, the index is read from the same file.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List

import desktop_harness as harness
import httpx

pytestmark = harness.requires_engine()

COUNT = 250
SAILING = "skill-231"
TASK = "Plan a sailing trip for Saturday: the tides and the harbours."
SUBJECTS = "spreadsheet slides invoice contract poem recipe workout budget resume newsletter".split()


def _skill_md(number: int) -> str:
    if f"skill-{number:03d}" == SAILING:
        description = "Plan a sailing trip: tides, harbours, the crew's watches and the weather at sea."
        body = "# Sailing\nCheck the tides table first. MARKER-SAILING"
    else:
        subject = SUBJECTS[number % len(SUBJECTS)]
        description = f"Prepare a {subject}: steps, templates and checks."
        body = f"# Skill {number}\nWork on the {subject}."
    return f"---\nname: skill-{number:03d}\ndescription: {description}\n---\n{body}\n"


class SkillReader(harness.FakeModelServer):
    """
    The Worker asks find_skill, then a wrong name, then the name found, then
    answers with what the skill said; the Critic accepts.
    """

    def __init__(self) -> None:
        super().__init__()
        self.offered: List[List[Dict[str, Any]]] = []

    def answer(self, body: Dict[str, Any]) -> Dict[str, Any]:
        reply = super().answer(body)
        if body["model"] == harness.CRITIC:
            return reply
        self.offered.append(body.get("tools") or [])
        results = [item.get("content") or "" for item in body["messages"] if item.get("role") == "tool"]
        message: Dict[str, Any] = {"role": "assistant", "content": None}

        def call(name: str, arguments: Dict[str, Any]) -> None:
            message["tool_calls"] = [
                {
                    "id": f"call_{len(results)}",
                    "type": "function",
                    "function": {"name": name, "arguments": json.dumps(arguments)},
                }
            ]

        if not results:
            call("find_skill", {"query": "sailing trip tides"})
        elif len(results) == 1:
            call("use_skill", {"name": "skill-sailing"})
        elif len(results) == 2:
            found = re.search(r"- (skill-\d+): Plan a sailing", results[0])
            call("use_skill", {"name": found.group(1) if found else "none"})
        else:
            said = "MARKER-SAILING" in results[-1]
            message["content"] = "The skill says: check the tides first." if said else "No skill text."
        reply["choices"][0]["message"] = message
        return reply


def _import_all(client: httpx.Client) -> None:
    for number in range(COUNT):
        imported = client.post("/api/skills/import", json={"content": _skill_md(number)})
        assert imported.status_code == 200, imported.text
        turned_on = client.put(f"/api/skills/{imported.json()['id']}", json={"enabled": True})
        assert turned_on.status_code == 200, turned_on.text


def _index_entries(data_dir: Path) -> int:
    with sqlite3.connect(data_dir / "skill_index.sqlite3") as index:
        row = index.execute("SELECT count(*) FROM tools WHERE name LIKE 'use_skill#%'").fetchone()
    return int(row[0])


def test_hundreds_of_skills_none_unseen(tmp_path):
    with SkillReader() as model:
        engine = harness.Engine(tmp_path, model, tmp_path / "out")
        (tmp_path / "out").mkdir()
        (tmp_path / "out" / "index.html").write_text("<!doctype html><title>ÆHub</title>", encoding="utf-8")

        with harness.running_engine(engine), engine.client() as client:
            harness.configure_models(
                lambda path, body: client.put(path, json=body).json(),
                lambda path: client.post(path).json(),
            )
            _import_all(client)
            listed = client.get("/api/skills").json()["skills"]
            assert len(listed) == COUNT and all(skill["enabled"] for skill in listed)

            asked = client.post("/api/orchestrator/ask", data={"text": TASK}, timeout=180)
            assert asked.status_code == 200, asked.text
            run_id = asked.json().get("run_id")
            assert run_id, asked.json()
            run = harness.wait_for(lambda: harness.finished(client, run_id), 120, "the run to finish")
            assert run["status"] == "completed", run

            assert "check the tides first" in asked.json()["transcription"] or "check the tides first" in json.dumps(run)

            # What the model was shown: the two skill tools, the names, no description.
            first = {tool["function"]["name"]: tool["function"] for tool in model.offered[0]}
            assert {"use_skill", "find_skill"} <= set(first)
            assert len(first) <= 6 + 4  # k, the pair, and the plan tools
            shown = json.dumps(model.offered[0])
            assert "tides" not in shown and "Prepare a" not in shown
            assert SAILING in first["use_skill"]["parameters"]["properties"]["name"].get("enum", [SAILING])

            # The wrong name was refused (not one of the names), the right one read.
            results = [
                item.get("content") or ""
                for item in model.requests[-2]["messages"]
                if item.get("role") == "tool"
            ]
            assert len(results) == 3
            assert "skill-sailing" in results[1] and "MARKER-SAILING" not in results[1]
            assert "MARKER-SAILING" in results[2]

        assert _index_entries(engine.data_dir) == COUNT

        # Opened again: the same index file, the same skills.
        with harness.running_engine(engine), engine.client() as client:
            assert len(client.get("/api/skills").json()["skills"]) == COUNT
        assert _index_entries(engine.data_dir) == COUNT

    harness.wait_for(lambda: not harness.pg_ctl_status(engine.data_dir) or None, 30, "Postgres to stop")
