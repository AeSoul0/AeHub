"""
@file tests/desktop/test_desktop_backend_layout.py
@description The split engine modules in the installed app, on the system
it runs on (Windows and Linux).

orchestrator.py, runtime.py, the memory store, the evaluation suite, the
runs API and security.py (into request_origin, principal, identity_service
and policy_engine) were split into smaller modules. The installed
app does not run them from the repository: desktop/scripts/bundle.py copies
backend/ into the app's resources, and the engine starts with `python -I`
(no PYTHONPATH, no current folder on the path). Where that goes wrong:

- a new module left out of the bundle, or importable only from the
  repository;
- a public import of the old modules gone (desktop.py, main.py, the API
  and the evals import them by their old names);
- two modules whose names differ only in case, or a module beside a
  package of the same name: on Windows' and macOS' disks one hides the
  other;
- a path too long for Windows (MAX_PATH, 260 characters) under the
  per-user install folder with the longest user name Windows allows.

Needs no PostgreSQL: it runs wherever the desktop suite runs.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Dict, List

import pytest
from bundle_test_data import ROOT, WINDOWS_MAX_PATH, WINDOWS_RESOURCES, bundle_module, run_in_bundle

BACKEND = ROOT / "backend"

# The modules the split made, relative to backend/.
SPLIT_MODULES = (
    "app/agents/command/__init__.py",
    "app/agents/command/channels.py",
    "app/agents/command/live.py",
    "app/agents/command/prompt.py",
    "app/agents/command/respond.py",
    "app/agents/command/shortcuts.py",
    "app/agents/command/speech.py",
    "app/agent_engine/runtime_execution.py",
    "app/core/setting_specs.py",
    "app/core/settings_validation.py",
    "app/agent_engine/runtime_turns.py",
    "app/agent_engine/runtime_proposals.py",
    "app/memory/retrieval.py",
    "app/evaluation/environment.py",
    "app/evaluation/report.py",
    "app/api/run_views.py",
    "app/api/run_stats.py",
    "app/core/request_origin.py",
    "app/core/principal.py",
    "app/core/identity_service.py",
    "app/core/policy_engine.py",
)

# What the rest of ÆHub (and the evals) imports from the split modules by
# their old names: it must all still be there.
PUBLIC_NAMES: Dict[str, List[str]] = {
    "app.agents.orchestrator": [
        "AESOUL_SYSTEM_PROMPT", "CONVERSATION_SEPARATOR", "DELIVERIES", "INPUT_CHANNELS", "OUTPUTS",
        "STILL_WORKING", "_STOPPED", "_stopped_note", "clean_text_for_speech", "command_id_of",
        "conversation_session", "generate_ai_response",
        "process_orchestration_text", "process_orchestration_voice", "router",
    ],
    "app.agent_engine.runtime": [
        "AgentRuntime", "DEFAULT_MAX_ATTEMPTS", "DEFAULT_MAX_TURNS", "DEFAULT_MAX_TOOL_CALLS",
        "DEFAULT_MAX_TOTAL_TOOL_CALLS", "ResourceManager", "_draft_state", "_usd",
        "live_active_seconds", "live_usage",
    ],
    "app.memory.store": [
        "CHUNK_MAX_CHARS", "CHUNK_OVERLAP", "DIRECTIVE_KINDS", "RECENT_TURNS", "SUMMARY_AFTER",
        "SUMMARY_BATCH", "SUMMARY_SOURCE", "MemoryHit", "MemoryKind", "MemoryStore", "bm25_scores",
        "chunk_text", "content_hash", "memory_enabled", "min_similarity", "query_terms", "rrf_fuse",
        "stem", "stemmed_terms", "ts_query_text",
    ],
    "app.evaluation.engine": [
        "CRITIC_MODEL", "DATASET_PATH", "WORKER_MODEL", "CaseResult", "EvalSkill", "SuiteReport",
        "_fake_secrets", "_principal", "_run_step", "baseline_view", "compare_to_baseline",
        "eval_environment", "live_verdict", "load_dataset", "run", "run_case", "run_suite",
        "select_cases",
    ],
    "app.api.runs": [
        "LONG_RUN_CALLS", "_snapshot", "build_stats", "efficiency_of", "limits_view", "live_view",
        "router", "run_detail", "run_history", "run_timeline",
    ],
    "app.core.security": [
        "LOOPBACK_HOSTS", "MIN_ACCESS_KEY_LENGTH", "ROLE_PERMISSIONS", "SESSION_COOKIE",
        "UNSAFE_METHODS", "BudgetState", "IdentityService", "Permission", "PolicyEngine",
        "Principal", "SubagentCapabilitySet", "TaskExecutionContext", "WorkspacePolicy",
        "allowed_hosts", "allowed_origins", "disabled_tools", "hash_session_token", "host_name",
        "is_cross_origin_write", "is_host_allowed", "is_origin_allowed", "is_short_access_key",
        "resolve_principal", "resolve_session", "workspace_policy",
        # Imported from here before the split, though defined elsewhere.
        "RoleEnum", "PolicyDecision", "PolicyDecisionEnum", "ToolProposal", "ToolSpec",
    ],
}

WINDOWS_BACKEND = WINDOWS_RESOURCES + "backend\\"
# What Python writes beside a module: __pycache__\<name>.cpython-312.pyc.
PYC_EXTRA = len("__pycache__\\") + len(".cpython-312.pyc") - len(".py")


@pytest.fixture(scope="module")
def bundled(tmp_path_factory) -> Path:
    """backend/ as the installer carries it."""
    return bundle_module().bundle_backend(tmp_path_factory.mktemp("resources"))


def _sources() -> List[Path]:
    return [
        path
        for path in (BACKEND / "app").rglob("*.py")
        if "__pycache__" not in path.parts
    ]


def test_every_split_module_is_in_the_installed_app(bundled):
    missing = [relative for relative in SPLIT_MODULES if not (bundled / relative).is_file()]
    assert missing == []
    # No cache of the build machine goes with them.
    assert not list(bundled.rglob("*.pyc"))


def test_the_installed_engine_imports_the_old_names_in_isolated_mode(bundled, tmp_path):
    """As the app starts it: python -I, from another folder, only the bundle on the path."""
    script = (
        f"wanted = json.loads({json.dumps(json.dumps(PUBLIC_NAMES))})\n"
        "missing = {}\n"
        "for name, attributes in wanted.items():\n"
        "    module = importlib.import_module(name)\n"
        "    if not module.__file__.startswith(sys.path[0]):\n"
        "        missing[name] = ['imported from ' + module.__file__]\n"
        "        continue\n"
        "    gone = [attribute for attribute in attributes if not hasattr(module, attribute)]\n"
        "    if gone:\n"
        "        missing[name] = gone\n"
        "print(json.dumps(missing))\n"
    )
    assert run_in_bundle(bundled, tmp_path, script) == {}


def test_the_old_modules_hand_out_the_same_objects_as_the_new_ones():
    """A re-export, not a copy: a patch or a registry on one is seen by the other."""
    from app.agent_engine import runtime_execution, runtime_loop
    from app.agent_engine.runtime import AgentRuntime
    from app.agent_engine.runtime_proposals import ProposalsMixin
    from app.agent_engine.runtime_turns import TurnsMixin
    from app.agents import orchestrator
    from app.agents.command import respond, shortcuts
    from app.core import identity_service, policy_engine, principal, request_origin, security
    from app.memory import retrieval, store

    assert orchestrator.generate_ai_response is respond.generate_ai_response
    assert orchestrator._stopped_note is shortcuts._stopped_note
    assert runtime_loop._RunLoop is runtime_execution._RunLoop
    assert runtime_loop._Ended is runtime_execution._Ended
    assert issubclass(AgentRuntime, TurnsMixin) and issubclass(AgentRuntime, ProposalsMixin)
    assert security.is_origin_allowed is request_origin.is_origin_allowed
    assert security.Principal is principal.Principal
    assert security.TaskExecutionContext is principal.TaskExecutionContext
    assert security.ROLE_PERMISSIONS is principal.ROLE_PERMISSIONS
    assert security.IdentityService is identity_service.IdentityService
    assert security.resolve_principal is identity_service.resolve_principal
    assert security.PolicyEngine is policy_engine.PolicyEngine
    assert security.workspace_policy is policy_engine.workspace_policy
    assert store.MemoryKind is retrieval.MemoryKind


# Each module the split of security.py made, imported first in a fresh
# interpreter: the installed engine may load any of them before security.py
# (a route imports policy_engine, a migration principal), and the forward
# reference of TaskExecutionContext must already be resolved then.
SECURITY_PARTS = ("app.core.principal", "app.core.identity_service", "app.core.policy_engine")


@pytest.mark.parametrize("first", SECURITY_PARTS)
def test_each_part_of_security_imports_first_in_the_installed_app(bundled, tmp_path, first):
    script = (
        f"importlib.import_module({first!r})\n"
        "from app.core.principal import SubagentCapabilitySet, TaskExecutionContext\n"
        "caps = SubagentCapabilitySet(allowed_tools=['*'], allowed_scopes=[], max_budget=1.0,\n"
        "    max_runtime=1, workspace='w', permissions=[])\n"
        "context = TaskExecutionContext(is_subagent=True, subagent_capabilities=caps)\n"
        "from app.core import security\n"
        "print(json.dumps({'ok': context.subagent_capabilities.workspace,\n"
        "    'same': security.TaskExecutionContext is TaskExecutionContext}))\n"
    )
    assert run_in_bundle(bundled, tmp_path, script) == {"ok": "w", "same": True}


def test_a_patch_of_the_old_name_still_reaches_the_callers(monkeypatch):
    """Tests and the orchestrator patch app.core.security.resolve_principal by
    its old name; the orchestrator looks it up there at call time."""
    from app.core import identity_service, security

    replacement = lambda request, db: None  # noqa: E731 - a stand-in
    monkeypatch.setattr("app.core.security.resolve_principal", replacement)
    from app.core.security import resolve_principal

    assert resolve_principal is replacement
    # The module it lives in keeps the real one.
    assert identity_service.resolve_principal is not replacement
    assert security.__all__.count("resolve_principal") == 1


def test_the_session_cookie_hash_is_the_same_on_every_system():
    """A session row written before the split (or on another OS) is still
    found: the token hash is plain SHA-256 of the UTF-8 token."""
    import hashlib

    from app.core.security import hash_session_token

    token = "tøken-ünïcode-\u00e8"
    assert hash_session_token(token) == hashlib.sha256(token.encode("utf-8")).hexdigest()
    assert len(hash_session_token("")) == 64


def test_no_two_modules_clash_on_a_disk_that_ignores_case():
    by_name: Dict[str, List[str]] = defaultdict(list)
    for path in (BACKEND / "app").rglob("*"):
        if "__pycache__" in path.parts:
            continue
        by_name[path.relative_to(BACKEND).as_posix().lower()].append(path.name)
    assert {name: found for name, found in by_name.items() if len(found) > 1} == {}

    # A module beside a package of the same name: one of them is never imported.
    shadowed = [
        path.relative_to(BACKEND).as_posix()
        for path in _sources()
        if path.name != "__init__.py" and path.with_suffix("").is_dir()
    ]
    assert shadowed == []


def test_every_module_fits_windows_max_path_in_the_per_user_install():
    too_long = {
        relative: length
        for relative, length in (
            (path.relative_to(BACKEND).as_posix(), len(WINDOWS_BACKEND) + len(str(path.relative_to(BACKEND))) + PYC_EXTRA)
            for path in _sources()
        )
        if length >= WINDOWS_MAX_PATH
    }
    assert too_long == {}


def test_the_path_check_sees_a_path_too_long():
    deep = "app/" + "/".join(["a_rather_long_package_name"] * 8) + "/module.py"
    assert len(WINDOWS_BACKEND) + len(deep) + PYC_EXTRA >= WINDOWS_MAX_PATH
