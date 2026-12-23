# ÆHub Agent Engine v1

## 1. Overview
The agent engine of ÆHub is A.U.R.O.R.A.'s own execution loop: an explicit
loop written in the project, with no agent framework as the authority. The
language model only proposes text and tool calls; the engine decides what
runs, records every step and can stop, pause and resume a run.

The engine runs inside the backend process (`backend/app/agent_engine/`).
`AgentEngine` (`application.py`) is the entry point: `execute(Command)` takes
one typed command (`app/agent_engine/command.py`) and returns an `EngineResult`.
Before it, `app/agents/command/respond.py` tries its `HANDLERS` in order
(retry or analysis of a failed run, slash command, yes or no to an approval,
instant command); what none of them answers goes to the engine.

`AgentRuntime` (`runtime.py`) holds the loop. `_execute_task` is its
outline, and each step is a method over one `_RunLoop` state:
- `_start_run` or `_resume_run`;
- per attempt, `_run_attempt`, which covers the worker's turns, with
  `_run_proposals` for the tool calls of a turn;
- `_end_incomplete_attempt`;
- `_critic_verdict`.

The other parts of the runtime live in their own modules (Q1, ADR-081):

| Module | What it does |
| --- | --- |
| `runtime_start.py` | the start of a run (`_start_run`, `_resume_run`): the checks of its arguments, its first state, the context of a retry |
| `runtime_turns.py` | one attempt (`_run_attempt`): the worker's turns, each through the spend check, the Context Manager, the model and the limits on tool calls |
| `runtime_proposals.py` | the tool calls of one turn (`_run_proposals`): checked against the run's limits, run through the Tool Gateway, saved; an approval parks the run |
| `runtime_loop.py` | what the loop and its mixins share: the loop state, the end of a run, the turn limit, the quick path of simple answers, the draft |
| `runtime_tools.py` | the tools a run sees, and each proposal through the Tool Gateway |
| `runtime_limits.py` | capabilities, run limits, spend, the stop of a run, live usage |
| `runtime_resume.py` | parking a run on an approval and resuming it |
| `runtime_state.py` | live state events, long-term memory, saving the run |
| `runtime_subagents.py` | starting a subagent (`spawn_agent`) |
| `runtime_critic.py` | the end of an attempt: the Critic's verdict, the output guardrail, the spoken version |
| `runtime_host.py` | what the mixins use of one another, declared for the type checker |

Small leaf modules hold what several parts share without importing each
other: `classes.py` (the kind of a command: instant, simple, tools,
agentic), `render.py` (how a context block reads to the model) and
`timings.py` (how long each phase of a command takes, ADR-048).

The engine's sub-packages each hold one concern:

| Sub-package | What it holds |
| --- | --- |
| `adapters/` | the one model provider, over Pydantic AI (ADR-032) |
| `state/` | durable runs and idempotent tool calls |
| `approval/` | approvals of HIGH-risk calls |
| `reply/` | the answer as the user gets it: the streamed draft, the spoken version, the writing rules |
| `planning/` | the plan as the model reads it and the estimate of a long task | The engine's models and errors are
in `app/contracts/`; the providers, prices, roles and model chains in
`app/llm_config/` (ADR-081).

## 2. Core tenets
- **The model is untrusted**: it suggests; the Tool Gateway authorizes.
- **The engine is the authority** over the loop, persistence and state.
- **Roles are separate**: the worker (Architect, Research, Fast Worker) does
  the task, an independent **Critic** on a different model checks it, the
  triage picks the role (ADR-029).
- **One door for side effects**: every tool call goes through the Tool
  Gateway, including the ones the Control Plane sends (home, skills).

## 3. The loop

```mermaid
flowchart TD
    S[Command] --> T[Triage picks the role<br/>unless chosen or forced]
    T --> W[Worker's model: input rebuilt from the durable context<br/>effort: the setting, or auto per role and step]
    W --> P{Tool proposals?}
    P -- yes --> G[Tool Gateway: policy, guardrails,<br/>approval, budget, audit]
    G --> O[Observation stored with the run,<br/>compacted for the next request]
    O --> L{Limits reached?}
    L -- no --> W
    L -- yes --> X[Run stopped, says why]
    P -- "no" --> Q{Review required?}
    Q -- no --> A[Deliver answer]
    Q -- yes --> C{Critic}
    C -- "RETRY with attempts left" --> W
    C -- ACCEPT --> A
    C -- FAIL --> X
    C -- "Unavailable after two calls or final RETRY" --> R{Trusted and read-only?}
    R -- no --> X
    R -- yes --> U[Deliver with a warning and skip memory indexing]
    U --> K
    A --> K{Peak context fill ≥ 60%?}
    K -- yes --> Z[Session compacted after the task]
```

1. The triage picks the role, unless the user chose one or
   `AEHUB_FORCE_ROLE` is set.
2. The worker's model gets the input rebuilt from the durable context
   (`model_input.build_input`, ADR-032) and answers with text and tool
   proposals.
3. Each proposal goes through the Tool Gateway; its observation is stored
   with the run before the next turn.
4. The Critic checks the answer unless the run is a read-only diagnosis or
   qualifies for the simple-answer shortcut (`AEHUB_CRITIC_SIMPLE=skip`).
   RETRY sends feedback to the worker while attempts remain. FAIL ends the run.
   A provider or response-format error gets one more Critic call.
   Under [ADR-118](../adr/ADR-118-A-Critic-that-fails-less.md), only a trusted,
   read-only run can complete after an unavailable check or a final RETRY.
   The runtime records `metadata.unverified`, flags `checker.accepted` with
   `details.unverified` and skips long-term indexing. The warning appears in
   both versions of the answer and stays outside any voice summary rewrite.
5. Limits stop the run: cost (per run and monthly), active time, failed tool
   calls, subagents and modified files (`control.RunLimits`), and the stop
   buttons of the Nucleo and of the Runs page.

## 4. Subsystems

### Tool Gateway
`backend/app/runtime/tool_gateway.py`. Before anything runs:
identity → policy (tools disabled in the Control Plane included) → guardrail
(arguments, SSRF, paths) → schema → idempotency → budget → approval → audit
(fail-closed) → executor → post-guardrail (secret redaction) → audit.
The audit is a hash chain in PostgreSQL (`runtime/audit_chain.py`), shown on
the SECURITY page. Its records are written in a thread
(`_log_audit_async`), so the event loop keeps turning; the call still waits
for each record, and no record means no side effect (ADR-094).
The identity and policy steps live in `core/identity_service.py` and
`core/policy_engine.py`, with the Principal in `core/principal.py`;
`core/security.py` re-exports them (ADR-081).

### Durable runs and approvals
`AgentStateManager` (`agent_engine/state/manager.py`) keeps every run in
PostgreSQL, bound to its principal, session and workspace. A HIGH-risk call
pauses the run (`WAITING_APPROVAL`); after the decision it resumes with the
same `run_id`, and a tool already executed is not executed again
(`state/idempotency.py`). An approval left undecided is denied after
`AEHUB_APPROVAL_TTL_SECONDS`.
The reply of a run that stops on an approval is one short question in the
interface language ("May I delete old.txt? Yes or no."); while an approval
waits, a command that is only a yes or a no decides the oldest one through
the same path as the button (ADR-037).
A command from the Nucleo is streamed (N1, ADR-040): the draft goes out as
`answer.delta` while the worker writes, the Critic and subagents never
write into it, and only the accepted, guarded answer stays and is spoken.

### Subagents
The `delegate_task` tool (ADR-029) goes through the Tool Gateway like any
other tool and needs the `agent:invoke` permission. The subagent:
- works with the role asked for, otherwise the one triage picks, and is
  checked by the same Critic;
- gets at most its parent's tools and permissions, and half of the budget
  the parent has left unless it asks for less (1 USD by default when the
  parent has no cost cap);
- starts tainted when the parent read untrusted content, and its answer is
  untrusted for the parent;
- cannot delegate again; a run starts at most `AEHUB_RUN_MAX_SUBAGENTS`;
- costs its parent what it spent, even when it fails. If it needs an
  approval it waits on its own, and the parent is told and goes on.

### Context Manager and memory
`context.py` builds each request inside one token budget
(`AEHUB_CONTEXT_BUDGET`, never more than 85% of the smallest context window
of the run chains, `llm_config/context_window.py`, ADR-087), in levels L0–L5:

| Level | Share | Contents |
|---|---|---|
| L0 | 5% | System prompt (contract, app context, writing rules, spoken rule when the voice is on) and tool schemas; never trimmed |
| L1 | 10% | The task and the Critic's feedback; the plan |
| L2 | 5% | Trusted preferences and rules |
| L3 | 10% | The State Snapshot of the calls compacted out of L4 |
| L4 | 55% + what the others leave | The recent tool calls, each without its noise (`core/output_compactor.py`) and cut to its share |
| L5 | 15% | Memories from earlier sessions: the last turns of the conversation, then those found by the goal |

The request's prefix is stable within a run, so the providers' prompt cache
reads it back cheaply (`cache=True` for the roles that loop, ADR-087). Every
model call records how full the model's window got; a run whose fullest
request passed `AEHUB_CONTEXT_COMPACT_AT` (0.60) compacts its conversation
as soon as it ends.
Long-term memory (`memory/store.py`, table `memory_chunks`, ADR-027; the
pieces that need no database, such as chunking, BM25 and RRF, in
`memory/retrieval.py`) is
scoped to workspace and user, not to the login session, so a fact saved in
one session is recalled in the next.
- **Indexing.** The memory tools (`save_semantic_memory`,
  `save_procedural_memory`, `save_user_preference`) and every run the
  Critic accepted, chunked and embedded.
- **Retrieval.** PostgreSQL full-text search (GIN on `tsvector`) and
  pgvector cosine distance, fused with Reciprocal Rank Fusion, packed into
  L5 at the start of each run.
- **Poisoning.** Anything written while untrusted content is in the run is
  stored as untrusted: it never becomes a preference or a rule (L2) and is
  recalled only inside a fence.
- **Control.** `GET`, `POST`, `PUT` and `DELETE /api/memory` let the owner
  review, add, edit, vouch for and forget memories (the MEMORY page).

### Guardrails
In `core/guardrails.py`:
1. **InputGuardrail**: refuses prompt-injection patterns in user text.
2. **ToolGuardrail**: checks arguments before a call and truncates huge
   outputs after it.
3. **OutputGuardrail**: removes secrets from what the user sees.

File tools (`skills/files_skill.py`, ADR-036) reach only the working
folders and the folders the owner adds (`AEHUB_AGENT_FOLDERS`):
`validate_path` resolves links and `..`, then refuses ÆHub's own code and
data, the home device file, hidden files and folders, and AppData. The Tool
Gateway checks every path argument before the call, and the tool again.

Untrusted tool output (web, files, MCP, imported skills) reaches the model
inside an `<untrusted_tool_output>` fence; after it, every HIGH-risk action
needs an approval.

### The app itself
On every turn the worker gets, after its fixed contract, a short context
about the app (`core/interface.app_context`, ADR-034): what ÆHub is, its
pages, the interface language, the language of the chosen voice and whether
the notice about the two is on. The `interface` skill lets Aurora change the
interface language and that notice (`set_interface_language`,
`set_voice_language_warning`): low risk, saved and audited like a change
from Settings, and every open page switches at once.

### Instant commands
Before the engine starts, `generate_ai_response` (`agents/command/respond.py`,
through `agents/command/shortcuts.py`) asks
`instant.runner.try_instant` (ADR-035). A whole sentence of a fixed form
whose object the user declared (an app of `AEHUB_APPS`, a known folder, a
light, a door to lock) runs its tool at once through the Tool Gateway
(`runtime/direct_tool.py`, also used by the Casa page) and answers with a
fixed sentence in the language spoken: no model, no Critic, no cost. Anything
else, a tool that needs an approval, or one not available here goes to the
engine unchanged. The `apps` skill (`open_app` MEDIUM, `open_folder` LOW)
starts programs detached, without a shell, and offers nothing inside a
container.

### MCP servers
`skills/mcp_bridge.py` (ADR-033) lists the tools of the allowed MCP servers
(Streamable HTTP; https, or http only to this computer) as
`mcp_<server>_<tool>` in the `mcp` skill. Each one is HIGH risk and asks for
approval on every call until the owner lowers it (`AEHUB_MCP_TOOL_RISK`, only above its floor: ADR-091); its
output is always untrusted. Each call opens its own connection, with the
host's token from the keyring when there is one. What a server says about
its tools (schemas, regexes, hidden characters) is checked first in
`skills/mcp_schema.py`, which `mcp_bridge.py` re-exports (ADR-094).

### Models, routing and circuit breakers
Every model call goes through one `ModelProvider`, `PydanticAIAdapter`
(ADR-032): Pydantic AI makes exactly one request per turn and returns the
proposed tool calls, which run only through the Tool Gateway. Providers:
OpenAI (Responses API), OpenRouter, a local OpenAI-compatible server, Groq,
Anthropic and Google Gemini.
Each role runs on its own chain of `provider:model` (the chains in
`llm_config/routing.py`, the triage and failover in `agent_engine/routing.py`), and the
Critic never shares a model with a worker. If a provider fails (for example
HTTP 503), a per-target **circuit breaker** moves the call to the next model
of the chain (`FailoverProvider`); the input is rebuilt from the run's
durable observations, so no tool runs twice.

### Resources
`resources.py` guesses from its text what a task needs (light, standard,
browser, audio, vision, heavy) and gives it the RAM, run time and
parallelism of that class.

### Observability and evaluation
- **Live events**: each step is published on the event bus (Redis, or in
  process in the desktop app) and streamed to the Nucleo and the Control
  Plane over SSE.
- **Flight recorder**: every event is written to a JSONL file
  (`AEHUB_FLIGHT_RECORDER_PATH`), searchable and exportable from the SYSTEM
  page.
- **Logs and metrics**: JSON logs, OpenTelemetry traces and the Prometheus
  `/metrics` endpoint.
- **Evaluation** (`backend/app/evaluation/`, `evals/`): four gates run in CI,
  offline and free, through the real engine with a scripted model and
  deterministic tools:
  - `run_evals.py`: 51 cases. The release gate fails when a security case
    fails or a metric is worse than `evals/baseline.json`. `--live` uses the
    configured models instead.
  - `run_retrieval.py`: the memory and document search on a fixed corpus
    (recall, MRR, citations, ADR-068).
  - `run_tool_choice.py`: which tools the skill index shows for 148 requests
    (ADR-073).
  - `run_perf.py`: ÆHub's own time against the promise of each kind of
    command, alone and under load, the cold start, RAM and CPU (ADR-076).
