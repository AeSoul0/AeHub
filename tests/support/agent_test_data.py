"""
@file tests/support/agent_test_data.py
@description Scripted engine, note skill and tool names used across runtime tests.
"""

from __future__ import annotations

from typing import Any, Dict, List

from app.agent_engine.application import AgentEngine
from app.agent_engine.runtime import AgentRuntime
from app.skills.base import BaseSkill, SkillMetadata, ToolMetadata


class NoteSkill(BaseSkill):
    def __init__(self) -> None:
        self.calls: List[str] = []

    @property
    def metadata(self) -> SkillMetadata:
        return SkillMetadata(name="notes", description="Notes.")

    @property
    def tools(self):
        def note(text: str) -> str:
            self.calls.append(text)
            return f"noted {text}"

        return [note]

    def get_tool_metadata(self) -> Dict[str, ToolMetadata]:
        return {
            "note": ToolMetadata(
                name="note",
                description="Write a note.",
                input_schema={
                    "type": "object",
                    "properties": {"text": {"type": "string"}},
                    "required": ["text"],
                    "additionalProperties": False,
                },
            )
        }


def scripted_engine(fake_model, worker_script: List[Any], checker_script: List[Any]) -> AgentEngine:
    worker = fake_model.adapter(worker_script)
    engine = AgentEngine(
        model_provider=worker, checker_provider=fake_model.checker(checker_script), runtime=AgentRuntime()
    )
    engine.model_requests = worker._client.responses.requests
    return engine


def single_tool_engine(fake_model, name: str, arguments: Dict[str, Any], reply: str) -> AgentEngine:
    """Propose one tool call, then answer once the call completes or resumes."""
    script = [fake_model.function_call("call_1", name, arguments), fake_model.text(reply)]
    return scripted_engine(fake_model, script, [fake_model.accept(), fake_model.accept()])


def tool_names(request: Dict[str, Any]) -> List[str]:
    return sorted(tool["name"] for tool in request.get("tools") or [])
