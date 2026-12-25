# ÆHub architecture

How ÆHub is built: the components, the repository's layout, memory and RAG, subagents, observability and security. Moved from the README (N10); the engine in detail is in [AEHUB_ENGINE_V1.md](AEHUB_ENGINE_V1.md), the decisions in [../adr/](../adr).

## Architecture

```mermaid
flowchart TD
    User[You: browser, desktop window, voice]
    Frontend[Next.js: Nucleo and Control Plane]
    API[FastAPI API]
    Instant[Instant commands<br/>no model]
    Engine[A.U.R.O.R.A. engine<br/>worker, Critic, triage]
    Models[Pydantic AI<br/>OpenAI, OpenRouter, local,<br/>Groq, Anthropic, Gemini, Mistral,<br/>the plans: ChatGPT, Claude,<br/>Mistral (Vibe), Gemini (Antigravity)]
    Gateway[Tool Gateway<br/>policy, approvals, budget, audit]
    Tools[Skills and tools<br/>web, browser, sandbox, files, documents,<br/>memory, home, Google, MCP, subagents]
    DB[(PostgreSQL + pgvector<br/>runs, approvals, audit,<br/>settings, memory, documents)]
    Bus[(Redis, or in process in the desktop app<br/>live events, cache, rate limits)]

    User --> Frontend
    Frontend -->|REST and SSE| API
    API --> Instant
    Instant --> Gateway
    API --> Engine
    Engine -->|one request per turn| Models
    Models -->|proposed tool calls| Engine
    Engine --> Gateway
    Gateway --> Tools
    Engine --> DB
    Gateway --> DB
    Engine --> Bus
    Bus -->|SSE| Frontend
```

### Core components

#### Frontend

The frontend is a **Next.js application** using React, TypeScript and Tailwind CSS. Fonts are bundled from npm, so it loads nothing from third parties.

- **The Nucleo** (`/`, ADR-022) is the home:
  - a dotted sphere in the centre reacts to what the engine does: model calls, tool calls, subagents as small moons, approvals in amber, the microphone, the spoken reply;
  - the conversation sits on the left and the engine's live events on the right; both panes grow from their top edge and can be hidden;
  - pending approvals are decided there;
  - the **RUN** tab of the right pane follows each run of the session (ADR-023): cost, active time, failed tool calls, written files and subagents against the per-run limits, live, with a stop button and the run's timeline; **FERMA TUTTO** in the top bar stops every run (a second click confirms) and **RIPRENDI** lifts the stop;
  - the **FILES** tab of the left pane holds the files the model made in that conversation as drafts, with a preview; they reach the computer only through **Save to computer**, or `save_draft` on a clear request (ADR-112);
  - a **/** in the command field opens the slash commands' menu: they run with no model, except `/cerca` and `/riassumi`, which the menu marks (ADR-113);
  - next to the command field a role can be chosen for the next commands (Architect, Research, Fast Worker, Triage); "auto" leaves it to the triage (ADR-029).
- **The Control Plane** (`/control-plane`) has runs, approvals, memory, documents, home, tools, skills, security, voice, settings, system and setup, all in the Nucleo's style; the history of the runs filters by text, status, period and subagents, and shows each subagent under its parent. A run's page lists its subagents, and its timeline shows each verdict of the Critic with the attempt and the correction it asked for (ADR-029).
- **Settings** (ADR-025) choose the LLM of each role (Architect, Research, Critic, Fast Worker, Triage) with its fallbacks, suggesting each provider's models (OpenRouter with prices), and refuse a Critic that shares a model with another role. They also hold keys, default models, the local server, prices, budget and limits, the approval window, the circuit breaker and the context budget, all applied without a restart.
![The Control Plane's TOOLS page: the skill index and the catalogue, each tool with its risk](../images/tools.jpg)

- **Tools and skills** (ADR-026):
  - **TOOLS** lists every skill and tool with its risk, approval, network and file access, and whether it returns untrusted content. It switches tools off: a disabled tool is never shown to the agent and is refused if proposed. The page also sets the skill index, the allowed MCP servers and the risk of each MCP tool; it shows what each MCP server answered, with a button to reconnect, and the tools' folders, the API host names and the sandbox.
  - **SKILL** imports skills in the open `SKILL.md` format (Claude Code, Codex, OpenClaw) from an https link (a GitHub page is turned into its raw file) or a file. Only the text is imported, and the skill starts off. The page shows the whole text and flags patterns to check before it can be turned on: download-and-run commands, encoded blobs, instruction overrides, secrets, bundled files and links. The agent reads an enabled skill through the `use_skill` tool as untrusted content, so after reading it every high-risk action waits for an approval. There is no cap on how many skills are on: each has its own entry in the skill index, and `find_skill` searches them by what they do (ADR-109). SKILLS also browses GitHub marketplaces of plugins: a plugin's skills and the parts ÆHub leaves out are shown before installing, and only the skills' text is installed, off (ADR-110).
  - **SECURITY** shows the audit hash chain, the log (Control Plane changes included) filtered by decision and tool, and which entries returned untrusted content.
- **SYSTEM** (ADR-030), for the owner only:
  - the state of the database and the event bus, the app's version and uptime;
  - the response times by kind of request (instant, simple, with tools, agentic): median and 95th percentile of the first sign and of the whole command, against each kind's promise (ADR-048);
  - the RAM of ÆHub's processes (backend with voice, PostgreSQL, the browser's Chromium, the desktop window) and the local models in memory (voice and the memory's embedder);
  - whether a newer desktop version is published;
  - the startup parameters, read only, with no password shown;
  - flight recorder search and JSONL export;
  - the offline evals, run in a separate process (the release gate when `evals/baseline.json` is there);
  - rotating the access key (desktop app, keyring), which closes every other session;
  - the owner's other devices (ADR-089): enroll one with its own key, shown once, or revoke one, which closes its sessions;
  - the backend's recent warnings and errors;
  - links to the API's own pages: `/docs`, `/redoc`, `/openapi.json`, the Prometheus `/metrics` and the `/health` probe (they need no login and answer on the API's host).
  - **The run view** also lists the tools the skill index picked for the run.
- **Home** (ADR-028): the **HOME** page lists your devices with what ÆHub last sent and, on request, what the device says; it adds and edits devices, sets the MQTT broker and tests the connection.
- **Memory and documents** (ADR-027):
  - **MEMORY** turns long-term memory on or off and sets the similarity threshold, the embedder and its model. After an embedder change it recomputes the old vectors.
  - On the same page you add facts, preferences and rules, search with the engine's hybrid retrieval, and filter by kind and trust. A memory can be edited in place, forgotten, or vouched for ("Mi fido", audited) when it was written from untrusted content. All untrusted memories can be forgotten at once.
  - **DOCUMENTS** shows the working folder and its index. It syncs, uploads a file into the folder, sets the size limit and searches the index.
  - **Citations** `[doc: file#lines]` in answers (Nucleo and run view) open the cited passage.
- **How much of the backend the interface controls** is tracked in `docs/coverage/frontend-coverage.md`: 100% since F10. Its index maps every route, setting, startup parameter and secret to the row that covers it, and `tests/security/test_frontend_coverage.py` fails when something new is missing.

The look is a deep-blue space theme with squircle corners. The visual reference is `docs/architecture/design/hud-prototype.html`.

The frontend development server is configured to run on port `2003`.

#### FastAPI backend

`backend/main.py` builds the application: routers, the session check on every `/api/` route, the host and origin checks, rate limits, telemetry and, in the desktop app, the static frontend. The API speaks REST and Server-Sent Events (`/api/events`): commands enter through `POST /api/orchestrator/ask` (text) and `/listen` (voice), and their progress and answers come back as events (the WebSocket `/ws/orchestrator`, which no client used, was removed in Z3, ADR-050). The exact list of routes is in `tests/security/test_api_surface.py`.

#### A.U.R.O.R.A. engine

**Autonomous Uplink & Real-time Operations Robotic Assistant** is the project's own execution loop (`backend/app/agent_engine/`), with no agent framework as the authority:

```text
task → triage picks the role
     → worker model: text and proposed tool calls
     → Tool Gateway: each call checked, approved if needed, run, audited
     → observations stored with the run → next turn
     → final answer → review when required → accept, retry, deliver with a warning or stop
```

The Critic uses a different model. Only trusted, read-only runs can deliver an unverified answer, and those answers stay out of long-term memory (ADR-118). The input of every turn is rebuilt from the run's durable state, so a run can resume after an approval or a crash, or move to a fallback model, without repeating a tool call. Details in [`AEHUB_ENGINE_V1.md`](AEHUB_ENGINE_V1.md).

#### Models

One adapter, `PydanticAIAdapter` (`backend/app/agent_engine/adapters/pydantic_ai_adapter.py`, ADR-032), makes exactly one model request per turn with `pydantic_ai.direct.model_request` and returns the text, the proposed tool calls, the token usage and the response id. Pydantic AI runs no tool: the loop stays A.U.R.O.R.A.'s.

| Provider | Model class | Key |
| --- | --- | --- |
| `openai` | OpenAI Responses API | `OPENAI_API_KEY` |
| `openrouter` | Chat Completions on OpenRouter | `OPENROUTER_API_KEY` |
| `local` | Chat Completions on an OpenAI-compatible server (`AEHUB_LOCAL_BASE_URL`) | none, or `AEHUB_LOCAL_API_KEY` |
| `groq` | Groq | `GROQ_API_KEY` |
| `anthropic` | Anthropic | `ANTHROPIC_API_KEY` |
| `google` | Gemini | `GEMINI_API_KEY` |

Each role has its chain of `provider:model` (Settings, or `AEHUB_MODEL_ROLES`). When a provider fails, a per-target circuit breaker moves the call to the next model of the chain. A provider appears in the role editor once its key is set. LiteLLM is not used.

#### Skills and tools

Skills live in `backend/app/skills/` and expose plain Python functions with metadata: risk (LOW, MEDIUM, HIGH), approval, permissions, network and file access, and whether the output is untrusted. The registry loads every module with a `get_skill()`.

At the start of a run the skill index shows the model only the tools the task names (see [Which tools a run sees](../developers/usage.md#which-tools-a-run-sees)). Skills in the open `SKILL.md` format can be imported from the SKILL page; their text reaches the agent as untrusted content. The MCP client (ADR-033) connects only to the allowed servers, over Streamable HTTP. Each MCP tool is high risk and waits for your approval on every call until you lower its risk on TOOLS; only a tool the server declares read-only, named as a plain read, can be lowered (ADR-091). Its output is always untrusted, and a server that needs a login gets its token from the keyring (`AEHUB_MCP_TOKENS`).

#### Memory

Long-term memory (`backend/app/memory/store.py`, with the retrieval pieces in `retrieval.py`; ADR-027) is scoped to the workspace and the user, not to the login session. Each run recalls what matches its task, by hybrid retrieval (full text and pgvector, fused with Reciprocal Rank Fusion), and runs accepted by the Critic are indexed. See [Memory, context and subagents](#memory-context-and-subagents).

#### PostgreSQL

PostgreSQL (with pgvector) holds everything durable: identities and sessions, runs and approvals, the hash-chained audit, settings, long-term memory with its vectors and full-text index, the document index and imported skills. The schema comes from the Alembic revisions in `backend/alembic/versions/`, applied at every start (see [Changing the schema](../developers/development.md#changing-the-schema)).

#### Redis

Redis carries the live events (the Nucleo and the Control Plane follow runs and approvals over SSE), the cache and the API's rate limits. It holds nothing durable. The desktop app runs without it: `AEHUB_EVENT_BUS=memory` (or `REDIS_URL=memory://`) keeps events, cache and limits inside the process.

#### External services

Only what you turn on: the model providers you give a key to, DuckDuckGo for web search, the pages the browser tool opens, your MQTT broker, ElevenLabs if you choose it for voice, Hugging Face for the Piper voice catalogue and the voices you download (ADR-111), and GitHub Releases for desktop updates. The voice, the embedder and the database run on this machine.

---

## Project structure

```text
-Hub/
├── backend/
│   ├── main.py              # the FastAPI application
│   ├── desktop.py           # desktop sidecar: PostgreSQL and API on 127.0.0.1
│   ├── alembic/             # schema revisions (ADR-031)
│   └── app/
│       ├── agent_engine/    # A.U.R.O.R.A.: loop, Critic, routing, context, budget, adapter
│       ├── contracts/       # the engine's models and errors (ADR-081)
│       ├── llm_config/      # providers, prices, roles and model chains (ADR-081)
│       ├── runtime/         # Tool Gateway and audit hash chain
│       ├── api/             # HTTP, SSE and WebSocket routes, and the /api/v1 client API
│       ├── core/            # database, event bus, cache, security (principal, identity, policy), settings, telemetry
│       ├── skills/          # tools: web, browser, sandbox, files, documents, memory, home, expenses, MCP, delegation
│       ├── instant/         # instant and slash commands, reminders, notifications
│       ├── memory/          # long-term memory
│       ├── documents/       # index of the working folder
│       ├── files/ google/   # ÆHub's trash (ADR-044); Calendar and Gmail
│       ├── voice/ home/     # local voice; MQTT devices
│       ├── planner/         # the expenses shared with the ÆPlan app (ADR-122)
│       ├── system/          # the SYSTEM page: status, logs, evals, recorder, backup, updates
│       ├── agents/          # the request orchestrator and command/: text, voice, / commands
│       ├── desktop/         # keyring, launch and embedded PostgreSQL of the desktop app
│       ├── workers/         # the Docker sandbox and its service (never on the host, ADR-094)
│       ├── evaluation/      # eval suite and release gate
│       └── domain/models/   # SQLAlchemy models
├── frontend/                # Next.js: src/app (pages), src/components, src/lib, tests
├── desktop/                 # Tauri app: Windows installer and Fedora RPM, signed updates (ADR-020)
├── tests/                   # backend tests (pytest)
├── evals/                   # the four offline gates and their baselines
├── scripts/                 # aehub.py launcher, release, docs, screenshots and checks
├── docs/                    # ADRs, architecture, configuration, coverage, guide, API
├── config/                  # home.example.json
└── docker-compose.yaml
```

---


## Memory, context and subagents

- **Context.** Every model request is assembled by the Context Manager inside one token budget, in six levels from the system prompt (L0) to memories of earlier sessions (L5).
- **Memory.** Long-term memory is in PostgreSQL. It is searched by words and by meaning together, and anything learned while untrusted content was in the run stays untrusted.
- **Subagents.** A run can hand part of its task to a subagent with `delegate_task`. The subagent has at most its parent's tools and budget, and is checked by the same Critic. When the owner's request asks for agents ("usa gli agenti per…", "split the work between subagents"), the run always sees `delegate_task` and is told to use it. If no subagent runs, the answer ends by saying so and why: delegation is off, the call was refused (limit or budget), or the model did the work alone (`agent_engine/delegation_request.py`).

The details, with the share of each level and the rules of delegation, are in [AEHUB_ENGINE_V1.md](AEHUB_ENGINE_V1.md#context-manager-and-memory).

---

## Observability

- **Live events.** Every step of a run (model calls, tool calls, approvals, subagents, the Critic's verdicts) is published on the event bus and streamed over SSE:

  ```text
  GET /api/events                    events of the login session
  GET /api/events?scope=workspace    run states and approvals of the whole workspace
  ```

  The Nucleo draws them live; the Control Plane pages re-read their data when a run changes state or an approval is requested or decided, instead of polling.
- **Run timeline.** `GET /api/runs/{id}/events` returns the recorded steps of one run, shown on its page.
- **Flight recorder.** Every event is also written to a JSONL file, searchable and exportable from the SYSTEM page.
- **Logs.** Structured JSON logs; the latest warnings and errors are on the SYSTEM page.
- **Tracing and metrics.** OpenTelemetry instruments FastAPI and SQLAlchemy (spans are printed on the console unless `AEHUB_TELEMETRY_CONSOLE=0`); Prometheus metrics are at `/metrics`.

---

## Security

The model is treated as untrusted; the engine and the Tool Gateway hold the authority. In short:

| Layer | What it does |
| --- | --- |
| Login | One owner, one access key (`AEHUB_SECRET_KEY`), plus a revocable key per enrolled device, stored as a hash (ADR-089); an HttpOnly session cookie is the only credential. The key can be rotated from SYSTEM, which closes every other session. After 5 wrong keys the address is blocked for 5 minutes, doubling with each new block up to one hour (ADR-055). |
| Network | Every port on `127.0.0.1`; loopback host names only; other computers reach it only through an encrypted Tailcat tunnel to loopback (ADR-089); state-changing requests only from the frontend's origin; rate limits per user (API, model calls, uploads) |
| Tool Gateway | Policy, argument guardrails (SSRF, paths, dangerous commands), schema, idempotency, budget, approval and audit before every call; secrets redacted from the output. |
| Approvals | HIGH-risk calls wait for the owner, in the Nucleo or on the Approvals page; undecided ones are denied after `AEHUB_APPROVAL_TTL_SECONDS`. After untrusted content, and for voice commands, every HIGH-risk call needs one. |
| Untrusted content | Web pages, files, MCP output and imported skills reach the model inside an `<untrusted_tool_output>` fence. Memories written after reading them are untrusted and never become preferences or rules. |
| Guardrails | Prompt-injection patterns in user text are refused; answers have secrets removed. CI runs a prompt-injection gate. |
| Sandbox | Python and shell run in Docker with no network, a read-only root, a memory, CPU and process limit, and no capabilities; the sandbox service that holds the Docker socket builds the one command itself (ADR-088). |
| MCP | Every connection through the pinned proxy, bounded listings and schemas (ADR-088); every tool high risk, lowered only above its floor (ADR-091). |
| Audit | A hash chain in PostgreSQL of every tool call, every Control Plane change and every device enrolled, revoked or signed in; the SECURITY page verifies it. |
| Secrets | In the OS keyring, never in the database or in logs; the interface writes keys but never shows them again. |

The threat model is in [`docs/security/threat-model.md`](../security/threat-model.md).

---
