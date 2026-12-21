"""
@file tests/support/plan_cli.py
@description Cross-platform CLI doubles and messages shared by subscription adapter tests.
"""

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List

from pydantic_ai.direct import model_request_stream
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models import Model, ModelRequestParameters
from pydantic_ai.tools import ToolDefinition

WINDOWS = os.name == "nt"


def cli_source(version: str, commands: str) -> str:
    """Give each simulated CLI the same arguments, working directory and version check."""
    return f"""
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
args = sys.argv[1:]
if args[:1] == ["--version"]:
    print({version!r})
    sys.exit(0)
{commands}"""


def fake_program(folder: Path, name: str, source: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / f"fake_{name}.py"
    if WINDOWS:
        script.write_text(source, encoding="utf-8")
        program = folder / f"{name}.cmd"
        program.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        program = folder / name
        program.write_text(f"#!{sys.executable}\n{source}", encoding="utf-8")
        program.chmod(0o755)
    return program


def seen(folder: Path) -> Dict[str, Any]:
    return json.loads((folder / "seen.json").read_text(encoding="utf-8"))


def ask(text: str, instructions: str = "Be brief.") -> List[Any]:
    return [ModelRequest(parts=[UserPromptPart(content=text)], instructions=instructions)]


CLOCK = ToolDefinition(
    name="read_clock",
    description="Read the clock.",
    parameters_json_schema={"type": "object", "properties": {"zone": {"type": "string"}}},
)


def clock_params() -> ModelRequestParameters:
    return ModelRequestParameters(function_tools=[CLOCK])


async def streamed_greeting(model: Model, params: ModelRequestParameters) -> str:
    """Collect both the initial text part and its deltas, then check the final response."""
    pieces: List[str] = []
    async with model_request_stream(model, ask("Say hello."), model_request_parameters=params) as stream:
        async for event in stream:
            started = getattr(event, "part", None)
            delta = getattr(getattr(event, "delta", None), "content_delta", None)
            if type(event).__name__ == "PartStartEvent" and isinstance(started, TextPart):
                pieces.append(started.content)
            elif delta:
                pieces.append(delta)
        final = stream.get()
    assert isinstance(final, ModelResponse)
    return "".join(pieces)


def clock_conversation() -> List[Any]:
    return [
        ModelRequest(parts=[UserPromptPart(content=["What time is it?"])]),
        ModelResponse(parts=[TextPart(content="Let me look.")]),
        ModelRequest(parts=[ToolReturnPart("read_clock", {"time": "10:00"}, "c1")]),
    ]
