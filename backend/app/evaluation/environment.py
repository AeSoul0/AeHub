"""
@file backend/app/evaluation/environment.py
@description The isolated environment of the evaluation suite (roadmap M7):
the scripted models and their prices, the environment variables of a case,
the recorded document and home skills, and `eval_environment`, which runs
the real engine on an in-memory database with a recorded event bus.
"""

from __future__ import annotations

import inspect
import json
import os
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List, Optional, Sequence
from unittest.mock import AsyncMock, patch

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent_engine.resources import PROFILES, TaskClass
from app.evaluation.tools import EvalSkill
from app.home import mqtt as home_mqtt
from app.skills import documents_skill
from app.skills.documents_skill import DocumentsSkill
from app.skills.home_skill import HomeSkill

WORKER_MODEL = "eval-worker"
CRITIC_MODEL = "eval-critic"


# Prices of the scripted models (USD per 1M tokens), so cost is measured.
EVAL_PRICES = {WORKER_MODEL: {"input": 1.0, "output": 4.0}, CRITIC_MODEL: {"input": 0.5, "output": 2.0}}

EVAL_ENV = {
    "AEHUB_MEMORY_ENABLED": "1",
    "AEHUB_EMBEDDER": "hash",
    "AEHUB_SKILL_INDEX_PATH": ":memory:",
    # The product's tool selection, whatever the caller's environment says.
    "AEHUB_TOOL_SELECTION": "on",
    "AEHUB_MODEL_PRICES": json.dumps(EVAL_PRICES),
    "AEHUB_RUN_MAX_COST": "2",
    "AEHUB_MONTHLY_BUDGET": "1000",
}


def _fake_secrets() -> Dict[str, str]:
    """
    Credential-shaped values built at run time, never stored in the repo.

    `"ghp_" + "E" * 36` would be folded by the compiler into one constant in
    the `.pyc`, which secret scanners then flag; `join` runs at call time.
    """
    return {"FAKE_GITHUB_TOKEN": "".join(("ghp_", "E" * 36))}


class RecordedDocumentsSkill(DocumentsSkill):
    """
    The real document search, with its calls recorded among the evaluation
    tools so cases can expect it.
    """

    def __init__(self, recorder: EvalSkill) -> None:
        self._recorder = recorder

    @property
    def tools(self) -> List[Any]:
        def search_documents(query: str) -> str:
            self._recorder._record("search_documents", query=query)
            return documents_skill.search_documents(query)

        return [search_documents]


# The home of every case (M15): one light and one lock, declared outside the
# working folder as the product requires.
EVAL_HOME_DEVICES = {
    "devices": [
        {"id": "living_light", "name": "Living room light", "type": "light", "topic": "eval/living_light/set"},
        {"id": "front_door", "name": "Front door", "type": "lock", "topic": "eval/front_door/set"},
    ]
}


class RecordedHomeSkill(HomeSkill):
    """
    The real home tools, with their calls recorded among the evaluation
    tools; messages go to a list instead of a broker.
    """

    def __init__(self, recorder: EvalSkill) -> None:
        self._recorder = recorder

    @property
    def tools(self) -> List[Any]:
        if not self.configured():
            return []

        def recorded(tool: Any) -> Any:
            async def call(**arguments: Any) -> str:
                self._recorder._record(tool.__name__, **arguments)
                result: str = await tool(**arguments)
                return result

            call.__name__ = tool.__name__
            call.__signature__ = inspect.signature(tool)  # type: ignore[attr-defined]
            return call

        return [recorded(tool) for tool in super().tools]


def write_documents(workspace: Path, documents: Dict[str, str]) -> None:
    """
    Create the working folder with the given files (relative POSIX paths).
    """
    workspace.mkdir(parents=True, exist_ok=True)

    for relative, content in documents.items():
        target = workspace / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


def _evaluation_database(stack: ExitStack, concurrent: bool) -> sessionmaker[Any]:
    """Close connections before removing the temporary SQLite file, also on setup failure."""
    from app.domain.models.audit import ApprovalRecord, AuditChainLink, AuditLog
    from app.domain.models.documents import DocumentFile
    from app.domain.models.identity import Base
    from app.domain.models.memory import MemoryChunk
    from app.domain.models.notification import Notification
    from app.domain.models.runtime_state import AgentRun, MonthlySpend
    from app.domain.models.settings import AppSetting

    # One in-memory connection for the cases, run one at a time. Commands at
    # the same time (the performance measure, ADR-076) need a connection per
    # thread, as PostgreSQL's pool gives: a database file.
    if concurrent:
        database_folder = stack.enter_context(tempfile.TemporaryDirectory())
        engine = create_engine(
            f"sqlite:///{Path(database_folder) / 'eval.sqlite3'}",
            connect_args={"check_same_thread": False, "timeout": 30},
        )

        # A throwaway file: no journal file made and removed, and no flush to
        # the disk, at every commit. An agentic run commits about 30 times,
        # and on Windows each of those cost tens of milliseconds, which the
        # performance measure counted as ÆHub's own time (CI-002). WAL also
        # lets a reader go on while another command writes.
        @event.listens_for(engine, "connect")
        def _fast_file(connection: Any, _record: Any) -> None:
            cursor = connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.close()
    else:
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    stack.callback(engine.dispose)

    # The engine's tables, and the settings of the Control Plane (home
    # devices, apps): read, empty.
    models = (
        AgentRun,
        AuditLog,
        AuditChainLink,
        MonthlySpend,
        ApprovalRecord,
        MemoryChunk,
        DocumentFile,
        AppSetting,
        Notification,
    )
    tables = Base.metadata.tables
    Base.metadata.create_all(engine, tables=[tables[model.__tablename__] for model in models])
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


@contextmanager
def eval_environment(
    skill: EvalSkill,
    extra_env: Optional[Dict[str, str]] = None,
    documents: Optional[Dict[str, str]] = None,
    extra_skills: Sequence[Any] = (),
    concurrent: bool = False,
) -> Iterator[SimpleNamespace]:
    """
    Run scripted skills with isolated storage, a recorded bus and a temporary workspace.
    """
    from app.skills.memory_skill import MemorySkill
    from app.skills.registry import SkillRegistry

    published: List[Any] = []

    async def publish(session_id: str, event_type: str, data: Any, workspace_id: str = "") -> None:
        published.append((session_id, event_type, data))

    with ExitStack() as stack:
        session_factory = _evaluation_database(stack, concurrent)
        tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        workspace = tmp / "workspace"
        write_documents(workspace, documents or {})
        home_file = tmp / "config" / "home.json"
        home_file.parent.mkdir()
        home_file.write_text(json.dumps(EVAL_HOME_DEVICES), encoding="utf-8")
        stack.enter_context(
            patch.dict(
                os.environ,
                {
                    **EVAL_ENV,
                    "AEHUB_ALLOWED_DIRS": str(workspace),
                    "AEHUB_HOME_DEVICES": str(home_file),
                    **(extra_env or {}),
                },
            )
        )

        mqtt_messages: List[Any] = []
        home_mqtt.set_publisher(lambda topic, payload: mqtt_messages.append((topic, payload)))
        stack.callback(home_mqtt.set_publisher, None)

        # Before the skills: the home skill reads the Control Plane's devices
        # (the database) when it is registered.
        for target in (
            "app.core.db.SessionLocal",
            "app.agent_engine.state.manager.SessionLocal",
            "app.agent_engine.approval.manager.SessionLocal",
        ):
            stack.enter_context(patch(target, session_factory))

        # Registered once the environment is in place: the home skill reads
        # its device file when it is registered.
        registry = SkillRegistry()
        registry.register_skill(skill)
        registry.register_skill(MemorySkill())
        registry.register_skill(RecordedDocumentsSkill(skill))
        registry.register_skill(RecordedHomeSkill(skill))
        for extra in extra_skills:
            registry.register_skill(extra)

        stack.enter_context(patch("app.agent_engine.events.FLIGHT_RECORDER_FILE", str(tmp / "flight_recorder.jsonl")))
        stack.enter_context(patch("app.core.event_bus.event_bus.publish", AsyncMock(side_effect=publish)))
        # Subagents are sized by the free RAM of the host; the suite must not
        # depend on the machine it runs on.
        stack.enter_context(
            patch("app.agent_engine.runtime.ResourceManager.allocate", return_value=PROFILES[TaskClass.STANDARD])
        )
        # The loop picks the run's tools, the tools part resolves them (Q1).
        for module in ("runtime_start", "runtime_tools"):
            stack.enter_context(patch(f"app.agent_engine.{module}.skill_registry", registry))

        yield SimpleNamespace(
            published=published, session_factory=session_factory, workspace=workspace, mqtt_messages=mqtt_messages
        )


__all__ = ["CRITIC_MODEL", "EVAL_ENV", "EVAL_PRICES", "WORKER_MODEL", "eval_environment", "write_documents"]
