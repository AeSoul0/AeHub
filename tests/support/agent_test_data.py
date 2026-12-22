"""
@file tests/support/agent_test_data.py
@description Scripted engine, test skills and tool names used across runtime tests.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, List

from pydantic_ai.models.function import FunctionModel

from app.agent_engine.adapters.pydantic_ai_adapter import PydanticAIAdapter
from app.agent_engine.application import AgentEngine
from app.agent_engine.runtime import AgentRuntime
from app.skills.base import BaseSkill, RiskLevel, SkillMetadata, ToolMetadata


class ScriptedEndpoint:
    """Record every request, including calls made after the last scripted answer."""

    def __init__(self, scripted: Iterable[Any], *, exhausted: Callable[[], Exception]) -> None:
        self.scripted = list(scripted)
        self.requests: List[Dict[str, Any]] = []
        self.exhausted = exhausted

    async def create(self, **request: Any) -> Any:
        self.requests.append(request)
        if not self.scripted:
            raise self.exhausted()
        return self.scripted.pop(0)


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


class PingSkill(BaseSkill):
    def __init__(self, *, name: str, description: str) -> None:
        self.calls: List[str] = []
        self._metadata = SkillMetadata(name=name, description=description)

    @property
    def metadata(self) -> SkillMetadata:
        return self._metadata

    @property
    def tools(self):
        def ping(target: str) -> str:
            self.calls.append(target)
            return f"pong {target}"

        return [ping]

    def get_tool_metadata(self) -> Dict[str, ToolMetadata]:
        return {
            "ping": ToolMetadata(
                name="ping",
                description="Ping a target.",
                risk_level=RiskLevel.LOW,
                input_schema={
                    "type": "object",
                    "properties": {"target": {"type": "string"}},
                    "required": ["target"],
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


def adapter_with(model: FunctionModel) -> PydanticAIAdapter:
    adapter = PydanticAIAdapter(model_name="fake", provider="openai", api_key="test-only")
    adapter._model = model
    adapter._model_client = adapter._client
    return adapter


def tool_schema(**properties: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}
