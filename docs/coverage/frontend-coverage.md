# Interface coverage: how much of the backend the UI controls

The `v1.0.0` tag (2026-12-09) came when this table was at **100%** (end of F10) and after D1 (migrations), P1 (Pydantic AI), R1 (general review) and Q1 (`runtime.py`), as ROADMAP §6 said (2026-11-24). Every milestone updates it.

**Rules:**

| Mark | Meaning |
|---|---|
| ✓ | Covered: the function is used or changed from the interface, the Nucleo or the Control Plane. A start-up parameter (ports, database URL, data folders) counts as covered when the System page shows it read-only |
| ◐ | Partial, counts as half: for example it is shown but cannot be changed, or changes only by writing JSON |
| ⏸ | **Waiting**: it can only be checked on the real desktop app (Tauri). It counts neither as covered nor as missing |

**Counting rule.** Count each feature ID once, including entries with a letter suffix such as `70a`. The chart excludes waiting rows. This measures the features listed here, separately from automated test coverage.
**Coverage:** 84 rows of 84, that is **100%**, plus 1 waiting row (⏸). F10 compared the table with every route and every setting of the backend: the [index](#index-every-route-and-every-setting) at the end says which row covers each, and a CI test keeps it in step with the code.

```mermaid
pie title Rows by area
    "Conversation and voice" : 13
    "Engine and runs" : 10
    "Models, keys and limits" : 15
    "Tools, skills and security" : 27
    "Memory and documents" : 4
    "Home" : 2
    "System" : 12
    "Desktop app only (Tauri)" : 1
```

## Conversation and voice

| # | Backend function | In the interface | State | Milestone |
|---|---|---|---|---|
| 1 | Typed command with optional attachments (`POST /api/orchestrator/ask`); before an image goes, which model would answer and a warning when it cannot read images (`POST /api/orchestrator/route`, roadmap point 4b); the model for the next messages, automatic or one of the implementers' chains, answering first (`model`, also on `/listen`), and where the model changed in a past conversation | Nucleo, command field and attachment button; the model picker beside CONVERSATION and HISTORY | ✓ | F1, ADR-105 |
| 2 | Voice command (`POST /api/orchestrator/listen`) | Nucleo, microphone | ✓ | F1 |
| 73 | Messages written while Aurora works (`AEHUB_BUSY_MESSAGES`): queue (default) in the browser, attachments included, with edit, reorder, remove, pause and resume, send all at once as one message; paused, not lost, after a stop, a failure, a restart of ÆHub or a reload; steer, a note to the answer being written (`POST /api/orchestrator/steer`), read at its next step, back to the queue when the answer ended; parallel; Alt+Enter sends with the other of queue and steer | Nucleo, the queue above the command field; SETTINGS → Messages written while Aurora works | ✓ | ADR-103 |
| 1b | Files a model makes are drafts of their conversation, never written on the computer by themselves: `create_draft` (text), and the files Python without Docker leaves in `/tmp/out`; kept under the data folder per conversation (`GET /api/conversations/{conversation_id}/drafts`, a draft served so it cannot run `GET …/drafts/{name}`); Save to computer into Downloads or an allowed folder, never over a file (`POST …/drafts/{name}/save`, and `save_draft` on a clear request); delete (`DELETE …/drafts/{name}`) | Nucleo → FILES tab: each draft with kind and size, Preview (Markdown formatted, text as its source, images), Save to computer (Save in: Downloads or an allowed folder), Delete in the app's own dialog | ✓ | Roadmap 12, ADR-112 |
| 69 | Written-only answers: the same engine loop, the `output=text` field of `/ask` (no spoken version or audio; the whole answer in markdown, `written`) | Nucleo, the voice switch beside the microphone (remembered in the browser); the formatted answer, the draft growing as it is written with a cursor | ✓ | ADR-087 |
| 4 | Speech recognition model and language | Control Plane → VOICE | ✓ | F3 |
| 5 | Voice engine (Piper, ElevenLabs or SpaceXAI), voice, model or language, key | Control Plane → VOICE | ✓ | F3 |
| 6 | Voice preview | Control Plane → VOICE | ✓ | F3 |
| 7 | Voice answer of a run asked by voice and resumed after an approval | Nucleo | ✓ | F3 |
| 8 | Voice models already downloaded, with their size | Control Plane → VOICE | ✓ | F3 |
| 8b | The Piper voice catalogue: every voice with its language, quality and size, read once a day and kept for offline (`GET /api/voice/piper/voices`); a download checked against the catalogue's size and MD5, with progress, cancel and retry, nothing half written (`GET/POST/DELETE /api/voice/piper/install`); delete an installed voice, never the one in use (`DELETE /api/voice/piper/voices/{name}`) | Control Plane → VOICE → Piper voices (search, language, quality, only installed; Use, Download, Delete in the app's own dialog) | ✓ | Roadmap 11, ADR-111 |
| 9 | Voice on or off (`AEHUB_VOICE`) and when the models are freed (`AEHUB_VOICE_IDLE_MINUTES`) | Control Plane → VOICE, Power and memory | ✓ | F9 |
| 63 | Past conversations: list, search in commands and answers, going back (`GET /api/conversations`, `GET /api/conversations/{conversation_id}`; the `conversation` field of `/ask` and `/listen`); delete one conversation or the whole chat history, with its memory of turns and its drafts, never while a command runs in it (`DELETE /api/conversations/{conversation_id}`, `DELETE /api/conversations`) | Nucleo → HISTORY (search, open to go on, New conversation, ✕ to delete one, Clear history; each asked in the app's own dialog) | ✓ | N6, ADR-045 |

## Engine and runs

| # | Backend function | In the interface | State | Milestone |
|---|---|---|---|---|
| 10 | The engine's live events | Nucleo, ENGINE pane → EVENTS | ✓ | F1 |
| 11 | Approvals: list and decision | Nucleo; Control Plane → APPROVALS | ✓ | F1, F2 |
| 12 | Running runs against their limits; stopping a run | Nucleo → RUNS; Control Plane → RUNS | ✓ | F2 |
| 13 | Stopping every run, and resuming | Nucleo, STOP ALL; Control Plane → RUNS | ✓ | F2 |
| 14 | Run history with filters | Control Plane → RUNS | ✓ | F2 |
| 15 | A run's view and timeline | Control Plane → RUNS → Details | ✓ | F2 |
| 16 | Spend and statistics; what each model was asked (calls, tokens, cost, last use, `usage_by_model`); efficiency (prompt cache: reads, writes, net saving; context window fill and compacted conversations; the Critic's first answers on short and long tasks, ADR-087) | Nucleo (the Limits menu, whose last line opens USAGE); Control Plane → RUNS, EFFICIENCY; USAGE → Used through ÆHub | ✓ | F2, ADR-087, ADR-106 |
| 17 | The subagent tree and the Critic's verdicts, including unverified answers with a written and spoken notice | Control Plane → RUNS (tree history; Details → SUBAGENTS and timeline); Nucleo → RUNS | ✓ | F8 |
| 18 | Forced role (`AEHUB_FORCE_ROLE`) and a command's role | SETTINGS → Advanced → Models and local server ("Always use one role"); Nucleo, the role choice beside the command | ✓ | F4, F8 |
| 49 | Delegating to a subagent (`delegate_task`) and subagents per run (`AEHUB_RUN_MAX_SUBAGENTS`) | TOOLS (on or off); SETTINGS → Advanced → Safety limits of a run; the counter in the run | ✓ | F8 |

## Models, keys and limits

| # | Backend function | In the interface | State | Milestone |
|---|---|---|---|---|
| 19 | Models per role with failover (`AEHUB_MODEL_ROLES`), on the OpenAI, OpenRouter and local-server providers and, from P1, Groq, Anthropic and Google Gemini | SETTINGS → Models per role (editor, with each provider's model list; new providers appear when they have a key) | ✓ | F4, P1 |
| 20 | The Critic's model | SETTINGS → Which model does what, and Advanced → Models and local server | ✓ | M12, F4 |
| 20b | Model effort (`AEHUB_MODEL_EFFORT`: auto · low · medium · high · xhigh · max) | SETTINGS → How Aurora answers ("How much the models think") | ✓ | ADR-079, ADR-087 |
| 21 | Model prices: the owner's, else the provider's published price from LiteLLM's table, read once a day (`AEHUB_PRICE_UPDATES`, `GET /api/settings/prices`, `POST /api/settings/prices/refresh`), else "price unknown"; the price in use and its source per model | SETTINGS → Model prices (the In use column, Update now) | ✓ | M12, F4, ADR-107 |
| 22 | Monthly budget, warning threshold, limits for runs and message attachments, long-task estimate thresholds | SETTINGS | ✓ | M12, Z4 |
| 23 | Provider keys in the system keyring (also Groq, Anthropic and Gemini from P1) | First run and SETTINGS → AI service keys (desktop app); the launcher `scripts/aehub.py` | ✓ | M14, F4, P1 |
| 24 | OpenAI-compatible local server (`AEHUB_LOCAL_BASE_URL`, key) | SETTINGS → Advanced → Models and local server; AI service keys | ✓ | F4 |
| 70 | The owner's ChatGPT plan as a provider (`chatgpt`), instead of a key: Continue with ChatGPT, the account, plan use, the last limit the plan reported and the usage windows read every few minutes as the Codex CLI reads them (ADR-120), Manage usage, Disconnect (`GET`, `DELETE /api/models/chatgpt`, `POST /api/models/chatgpt/connect`, `GET /auth/callback`); the plan's models in the role editor | SETTINGS → ChatGPT plan; Models per role | ✓ | ADR-092 |
| 70a | The owner's Claude plan through Claude Code (`claude_code`), instead of a key: whether Claude Code is installed and signed in with a Claude plan, Sign in (a terminal with `claude auth login`, or the command to type), Check again, the plan's windows as Claude Code reported them, the plan's windows asked to Claude Code between runs (ADR-120), the last limit, Manage usage, Disconnect in ÆHub only (`GET`, `DELETE /api/models/claude-code`, `POST /api/models/claude-code/login`, ADR-121); its models (`haiku`, `sonnet`, `opus`) in the role editor. Mistral (`mistral`) with its key | SETTINGS → Claude plan; Keys; Models per role | ✓ | ADR-100 |
| 70c | The owner's Mistral plan through Vibe (`vibe`), instead of a key: whether Vibe is installed and has a key to answer with, Sign in (a terminal with `vibe --setup`, or the command to type), Check again, Manage usage, Disconnect in ÆHub only; the plans in one section, "AI subscriptions", cards of one size (`GET`, `DELETE /api/models/vibe`, `POST /api/models/vibe/login`, ADR-121); `vibe:default` in the role editor | SETTINGS → AI subscriptions; Models per role | ✓ | ADR-101 |
| 70d | The owner's Gemini plan through the Antigravity CLI (`gemini_plan`), instead of a key: whether `agy` is installed and has a sign-in cached, Sign in (a terminal with an interactive `agy` session, or the command to type), Check again, the plan's quota windows when the program reports them, Manage usage, Disconnect in ÆHub only (`GET`, `DELETE /api/models/gemini-plan`, `POST /api/models/gemini-plan/login`, ADR-121); `gemini_plan:default` (or a named model) in the role editor | SETTINGS → AI subscriptions; Models per role | ✓ | ADR-102 |
| 70b | What is left of each provider in use: the ChatGPT plan's five-hour and weekly windows when OpenAI reports them, the Claude plan's windows when Claude Code reports them, OpenRouter's key credit (`GET /api/v1/key`), Anthropic's rate limits from the official SDK's answers, "not available" where a provider has no official endpoint (`GET /api/settings/provider-limits`) | USAGE → Limits per provider (moved from SETTINGS, ADR-106); the Nucleo's limits chip opens USAGE | ✓ | ADR-099, ADR-106 |
| 25 | The providers' circuit breaker | SETTINGS → Advanced → Models that fail | ✓ | F4 |
| 26 | How long approvals last | SETTINGS → Advanced → Safety limits of a run | ✓ | F4 |
| 27 | Context budget and snapshots; conversation compaction at the model window's threshold, prompt cache, short writing, context windows (ADR-087) | SETTINGS → How Aurora answers (prompt cache, short answers) and Advanced → The model's working memory | ✓ | F4, ADR-087 |

## Tools, skills and security

| # | Backend function | In the interface | State | Milestone |
|---|---|---|---|---|
| 28 | The catalogue of tools and skills, with each one's risk | Control Plane → TOOLS | ✓ | F5 |
| 29 | Turning tools on and off (workspace policy, `AEHUB_DISABLED_TOOLS`) | TOOLS, a switch per tool | ✓ | F5 |
| 30 | `SKILL.md` skills downloaded from the internet, as many on as wanted (one skill index entry each, `find_skill` in TOOLS' catalogue) | Control Plane → SKILLS: import from a link or a file, text and warnings, on or off, delete | ✓ | F5, ADR-109 |
| 30b | Skills and plugins from GitHub marketplaces: a source (`anthropics/skills`, `anthropics/claude-plugins-official`, or a repository the owner adds, `AEHUB_SKILL_SOURCES`), its plugins and a search, a plugin's skills with their warnings and the parts left out before installing, the install window (progress in files and KB, result, Cancel, Retry), Uninstall in the app's dialog (`GET /api/skill-hub`, `GET /api/skill-hub/plugin`, `DELETE /api/skill-hub/plugin`, `GET /api/skill-hub/install`, `POST /api/skill-hub/install`, `DELETE /api/skill-hub/install`) | Control Plane → SKILLS → Browse skills and plugins | ✓ | ADR-110 |
| 31 | Allowed MCP servers | TOOLS → Boundaries | ✓ | F5 |
| 32 | Tool selection (the skill index) | TOOLS → Skill index; the chosen tools in the run's view | ✓ | F5 |
| 33 | Folders allowed to the tools: the working folder (`AEHUB_ALLOWED_DIRS`, a start-up parameter) and the folders chosen for the agents (`AEHUB_AGENT_FOLDERS`) | TOOLS → Boundaries: the working folder read-only, the others added and removed | ✓ | F5, F11 |
| 52 | MCP client: each allowed server's state (connected and with how many tools, or the error; token yes or no) and the button to reconnect (`POST /api/tools/mcp/refresh`); OAuth sign-in to the servers that ask for it, Sign in and Sign out (`POST /api/tools/mcp/oauth/connect`, `GET /api/tools/mcp/oauth/callback`, `DELETE /api/tools/mcp/oauth`) | TOOLS → MCP servers | ✓ | ADR-033, ADR-086 |
| 72 | Connections: the MCP services ÆHub connects with one click (Notion, Linear, Atlassian, Sentry, Canva, Miro, Vercel, Supabase, Stripe, Hugging Face; Gmail, Drive, Calendar, Docs, Sheets and Tasks with the owner's Google client) and any server by address: Connect (adds it to the allowlist and opens the service's sign-in page), the link to open again or copy when no browser opened, Cancel, Reconnect after an expired or revoked access, Disconnect; each state, its tools, whether the access renews by itself or when it ends; the reason a sign-in was refused, in plain words (another issuer), and a refused sign-in keeping the one there was; Connect, Reconnect and Sign in as plain buttons (ADR-108); the Google client guide (`GET /api/tools/mcp/services`, `POST /api/tools/mcp/services/connect`, `POST /api/tools/mcp/services/cancel`, `DELETE /api/tools/mcp/services`, `PUT /api/tools/mcp/services/google-client`, `DELETE /api/tools/mcp/services/google-client`) | TOOLS → Connections | ✓ | ADR-097, ADR-108 |
| 53 | MCP tools' risk: high (approval at every call) until lowered, tool by tool (`AEHUB_MCP_TOOL_RISK`) | TOOLS → the catalogue's MCP servers card, a menu per tool | ✓ | ADR-033 |
| 54 | Interface language: English (default) or Italian (`AEHUB_UI_LANGUAGE`, `GET /api/interface`); Aurora changes it too | SETTINGS → Language; every page changes at once | ✓ | ADR-034 |
| 55 | A notice when the chosen voice speaks another language than the interface, with "don't show again" (`AEHUB_VOICE_LANGUAGE_WARNING`); SETTINGS or Aurora turn it back on | A notice on every page; SETTINGS → Language | ✓ | ADR-034 |
| 56 | Instant commands: simple commands (open an app or a folder, a light, lock) start without the model (`AEHUB_INSTANT_COMMANDS`) | Nucleo, the answer marked "instant · N ms"; SETTINGS → How Aurora answers | ✓ | V1, ADR-035 |
| 56b | Slash commands: "/timer 10", "/apri Spotify", "/volume su" and the rest run with no model (even with none connected), in Italian or English; what cannot run (an unknown command or app, wrong words, a computer control in a container) is answered at once; "/cerca" and "/riassumi" ask the model; "/nuova" and "/voce" are done by the app itself (`GET /api/instant/commands`) | Nucleo, a "/" in the command field opens the menu: ↑ ↓ Enter Tab Esc, "uses the model" and "only on your PC" tags, why the model may not answer | ✓ | ADR-113 |
| 57 | Apps ÆHub can open (`AEHUB_APPS`, `apps` skill: `open_app`, `open_folder`) | SETTINGS → Apps, one row per app (name, program, arguments) | ✓ | V1, ADR-035 |
| 71 | The apps installed on this computer (Start menu on Windows, the apps menu on Linux, ADR-093): the owner's own "apri <app>" opens any of them, the agent only the listed ones; Find my apps adds one to the list (`GET /api/tools/installed-apps`) | Nucleo, the command or the voice; SETTINGS → Apps → Find my apps, search, Add | ✓ | ADR-093 |
| 58 | The user's files for the agents (`files` skill: list, search, read, write, make folders, move; replace and delete with approval) | TOOLS: the tools, each with its switch and risk; the folders in Boundaries (row 33) | ✓ | F11, ADR-036 |
| 59 | One-word approvals and notifications: a waiting run's short question, "yes"/"no" by voice or in writing, the system notification and the count in the title; reminders that survive a restart, and the inbox where an offline device finds them | Nucleo (the question; the answer marked "instant · N ms"); a notification on every page; APPROVALS: the notifications' state and the button to turn them on; the Nucleo reads the inbox when it opens | ✓ | ADR-037, ADR-089 |
| 60 | Streamed answers: the draft while the model writes (`delivery=live`, `answer.delta`/`answer.reset`) and the voice sentence by sentence (`reply_chars` on `/api/voice/speak`) | Nucleo: "draft · being checked", then the accepted answer, read piece by piece | ✓ | N1, ADR-040 |
| 61 | Wake word: "Hey Jarvis", "Alexa", "Hey Mycroft" or your own «Aurora» model, recognised in the page; the models from `GET /api/voice/wake/{model}` (downloaded once, SHA-256 checked); sensitivity | VOICE: Wake word (word, sensitivity, where the Aurora model goes); Nucleo: listening indicator, sound, the command ends when you stop speaking | ✓ | N2, ADR-041 |
| 68 | Interrupting the voice by speaking: while an answer is read, speaking over it stops it and the Nucleo listens to the new command (`AEHUB_BARGE_IN`, `voice.barge_in` in `GET /api/interface`); the microphone opens only during the reading, with echo cancellation, and the page reads only the volume | VOICE → Interrupt by speaking; Nucleo: the reading stops and recording starts | ✓ | Z6, ADR-066 |
| 66 | Command times per class (instant, simple, with tools, agentic): median and 95th percentile of the total time, the first visible sign and the first word, model, Critic and tools time, against each class's promised time (`GET /api/system/timings`; Prometheus histograms `aehub_command_*`); the voice's time, from the end of the spoken sentence to the first word read, measured by the Nucleo (`POST /api/system/timings/voice`, promise 2 s, Z6); when a live command arrives, its expected class and estimate (event `answer.class`) | Control Plane → SYSTEM, Response times; Nucleo: "Answering" / "Working on it", "usually about…", "… so far" until the draft arrives | ✓ | Z1, ADR-048 |
| 65 | Multi-step plans for long tasks (`plan` skill: `plan_steps`, `plan_step`; event `plan.updated`; the plan in the run's state, in `GET /api/runs/live` and `GET /api/runs/{run_id}`) | Nucleo → RUNS: the plan with each step's state; the timeline "plan: N of M steps done"; run details → Plan | ✓ | N7, ADR-047 |
| 64 | The owner's Google Calendar and Gmail (`google` skill: `calendar_list_events`, `calendar_create_event`, `gmail_search`, `gmail_read`, `gmail_send` with approval); OAuth link (`GET /api/google`, `POST /api/google/connect`, `GET /api/google/callback`, `DELETE /api/google`) | TOOLS → Google (the steps for the OAuth client with the address to register, Connect, the linked account, Disconnect, the token to save once) | ✓ | N4, ADR-046 |
| 62 | Trash: what `delete_path` deletes goes to ÆHub's trash and can be restored for `AEHUB_TRASH_DAYS` days (`GET /api/tools/trash`, restore, remove, empty); "yes, delete" by voice to delete or overwrite | TOOLS → Trash (list, Restore, Delete for good, Empty); Nucleo: the question asks for "yes, delete" | ✓ | N5, ADR-044 |
| 74 | The month's expenses shared with the ÆPlan app (`planner` skill: `planner_month`, `planner_add_expense`, `planner_add_planned`, `planner_pay_planned`, `planner_set_budget`, `planner_change`, `planner_delete`; `POST /api/v1/planner/sync`) | The ÆPlan app shows and changes them; Nucleo, by asking Aurora; TOOLS: each tool with its switch and risk | ✓ | ADR-122 |
| 34 | The audit log, with provenance | Control Plane → SECURITY | ✓ | M11, F5 |

## Memory and documents

| # | Backend function | In the interface | State | Milestone |
|---|---|---|---|---|
| 35 | Memory: list, search, add, edit, "I trust this", delete | Control Plane → MEMORY | ✓ | M11, F6 |
| 36 | Memory on or off, embedder, similarity threshold; recomputing the vectors | MEMORY → How it remembers | ✓ | F6 |
| 37 | Document index, background indexing with progress (Z7), upload, search; citations in the answers; the Nucleo's own file picker (indexed search and the allowed folders) | Control Plane → DOCUMENTS; citation chips in the Nucleo and the run's view; the + of the Nucleo's dock | ✓ | F6 |
| 38 | Maximum document size; OCR of scanned PDFs, with the notice when Tesseract is missing (Z7, ADR-071) | DOCUMENTS → Working folder | ✓ | F6, Z7 |

## Home

| # | Backend function | In the interface | State | Milestone |
|---|---|---|---|---|
| 39 | Devices and each action's risk (`home.json`) | HOME: devices, state, commands through the Tool Gateway; opening a door asks for confirmation | ✓ | F7 |
| 40 | MQTT broker | HOME: address, user, password in the keyring, connection test | ✓ | F7 |

## System

| # | Backend function | In the interface | State | Milestone |
|---|---|---|---|---|
| 41 | Sign-in and sign-out, also of an external client with its device key (`POST /api/v1/session`) | The sign-in screen; Sign out; the device key shown once on SYSTEM → DEVICES | ✓ | M11, ADR-089 |
| 42 | A three-step first run: model (language, key, model and Critic), folders, voice and check; prices, budget and roles stay at their defaults | Control Plane → First run | ✓ | M12, F4, N6 |
| 43 | State of the database (with the schema revision), sidecar, event bus and updates | Control Plane → SYSTEM, State and Updates | ✓ | F9, D1 |
| 44 | Start-up parameters, read-only (database, Redis, bus, the API's hosts and names, origins, data and model folders, environment, traces, OpenAI and OpenRouter addresses) | Control Plane → SYSTEM, Start-up parameters | ✓ | F9, F10 |
| 45 | Flight recorder: search and export | Control Plane → SYSTEM, Flight recorder | ✓ | F9 |
| 46 | Evals from the interface | Control Plane → SYSTEM, Evals | ✓ | F9 |
| 47 | Rotating the access key; the owner's other devices: add, revoke, last use | Control Plane → SYSTEM, Access key (with the keyring or, with Docker, the encrypted vault); SYSTEM → DEVICES | ✓ | F9, Z5, ADR-089 |
| 48 | The components' RAM | Control Plane → SYSTEM, Memory | ✓ | F9 |
| 50 | The backend's recent warnings and errors (`GET /api/system/logs`) | Control Plane → SYSTEM, Warnings | ✓ | F9 (row added in F10) |
| 67 | Encrypted database backup and restore | Control Plane → SYSTEM, Backup | ✓ | Z5 |
| 51 | The API's own pages: documentation (`/docs`, `/redoc`, `/openapi.json`), Prometheus metrics (`/metrics`), health check (`/health`) | Control Plane → SYSTEM, API: one link each | ✓ | F10 |
| 51b | ÆHub's documentation in the app: the pages of `docs/` by group, a search over their sections, a page with its contents and pictures, only on the computer ÆHub runs on (127.0.0.1; `GET /api/manual`, `GET /api/manual/page`, `GET /api/manual/search`, `GET /api/manual/image`; the folder `AEHUB_DOCS_DIR`); the models read the same pages, the HTTP API reference first, with `search_docs` and `read_docs` | Control Plane → GUIDE: search, pages by group, the page and "On this page" | ✓ | ADR-115 |

## Desktop app only (Tauri)

| # | Backend function | In the interface | State | Milestone |
|---|---|---|---|---|
| S1 | Starting the desktop app: launch token (`GET /desktop/launch/{token}`), launcher (`AEHUB_LAUNCHER`), the embedded PostgreSQL's password (`AEHUB_DESKTOP_DB_PASSWORD`) | The desktop app itself: no control to add | ✓ | M14, Phase 1.5 |
| S2 | WebView2 with the window minimised (memory at the low level, the sphere still) | To be measured on the real app | ⏸ | postponed from F9 |

## History

| Milestone | Rows covered | Coverage |
|---|---|---|
| F3 (the table's first version) | 24.5 of 48 | 51% |
| F4 | 30 of 48 | 62.5% |
| F5 | 35.5 of 48 | 74% |
| F6 | 38.5 of 48 | 80% |
| F7 | 40.5 of 48 | 84% |
| F8 (one new row: delegation) | 42.5 of 49 | 87% |
| F9 | 49 of 49 | 100% |
| F10 (compared with routes and settings: two new rows, two suspended) | 51 of 51 | 100% |
| D1 (the schema revision in row 43) | 51 of 51 | 100% |
| P1 (Groq, Anthropic and Gemini in rows 19 and 23) | 51 of 51 | 100% |
| R1 (removed `POST /api/memory/preferences`, a duplicate of `POST /api/memory`; a new check: every address the frontend calls is a real route, `tests/security/test_frontend_api_routes.py`) | 51 of 51 | 100% |
| Q1 (`runtime.py` split into modules, no route or setting changed) | 51 of 51 | 100% |
| ADR-033 and ADR-034 (MCP client, interface language: four new rows) | 55 of 55 | 100% |
| V1 (instant commands and the apps list) | 57 of 57 | 100% |
| F11 (the user's files for the agents, folders chosen by the user) | 58 of 58 | 100% |
| ADR-037 (one-word approvals and system notifications) | 59 of 59 | 100% |
| ADR-038 (the SpaceXAI voice in row 5) | 59 of 59 | 100% |
| N1 (streamed answers and voice sentence by sentence) | 60 of 60 | 100% |
| Z3 (removed row 3, the `/ws/orchestrator` WebSocket: no client used it; commands come in only through `/ask` and `/listen`, ADR-050) | 65 of 65 | 100% |
| Z4 (the long-task estimate thresholds in row 22, ADR-054) | 65 of 65 | 100% |
| Z5 (row 67: encrypted backup and restore, ADR-060) | 66 of 66 | 100% |
| Z6 (row 68: interrupting the voice by speaking, ADR-066) | 67 of 67 | 100% |
| ADR-087 (row 69: written-only answers with the voice switch) | 68 of 68 | 100% |
| Phase 1.5 (the desktop app ships: S1 counted; devices, notification inbox and `/api/v1` in rows 41, 47 and 59, ADR-089) | 69 of 69 | 100% |
| ADR-092 (row 70: the ChatGPT plan as a model provider) | 70 of 70 | 100% |
| ADR-093 (row 71: the apps installed on the computer) | 71 of 71 | 100% |
| ADR-122 (row 74: the expenses shared with the ÆPlan app) | 84 of 84 | 100% |

## Index: every route and every setting

F10 (2026-11-24, updated in P1): the list comes from the code (`tests/security/test_api_surface.py`, `app/core/setting_specs.py`, `app/system/status.py`), and `tests/security/test_frontend_coverage.py` checks in CI that nothing is missing. A new route or setting is added here with its row.

### Route

| Route | Row |
|---|---|
| `GET /api/approvals` | 11, 59 |
| `POST /api/approvals/{approval_id}` | 11, 59 |
| `GET /api/audit` | 34 |
| `POST /api/auth/login` | 41 |
| `POST /api/auth/logout` | 41 |
| `GET /api/auth/verify` | 41 |
| `POST /api/v1/session` | 41 (external-client login) |
| `GET /api/v1/notifications` | 59 |
| `PUT /api/v1/notifications/{notice_id}/receipt` | 59 |
| `POST /api/v1/planner/sync` | 74 (the ÆPlan app) |
| `GET /api/desktop` | 23 |
| `PUT /api/desktop/secrets` | 23 |
| `GET /api/conversations` | 63 |
| `GET /api/conversations/{conversation_id}` | 63 |
| `DELETE /api/conversations` | 63 |
| `DELETE /api/conversations/{conversation_id}` | 63 |
| `GET /api/documents` | 37 |
| `GET /api/documents/browse` | 37 |
| `GET /api/google` | 64 |
| `DELETE /api/google` | 64 |
| `GET /api/google/callback` | 64 |
| `POST /api/google/connect` | 64 |
| `GET /api/documents/index` | 37 |
| `POST /api/documents/index` | 37 |
| `DELETE /api/documents/index` | 37 |
| `GET /api/documents/passage` | 37 |
| `GET /api/documents/search` | 37 |
| `POST /api/documents/sync` | 37 |
| `POST /api/documents/upload` | 37 |
| `GET /api/events` | 10 |
| `GET /api/home` | 39, 40 |
| `POST /api/home/broker/check` | 40 |
| `PUT /api/home/devices` | 39 |
| `POST /api/home/devices/{device_id}/command` | 39 |
| `POST /api/home/devices/{device_id}/state` | 39 |
| `GET /api/instant/commands` | 56b |
| `GET /api/interface` | 54, 55 |
| `GET /api/manual` | 51b |
| `GET /api/manual/image` | 51b |
| `GET /api/manual/page` | 51b |
| `GET /api/manual/search` | 51b |
| `DELETE /api/memory` | 35 |
| `GET /api/memory` | 35 |
| `POST /api/memory` | 35 |
| `POST /api/memory/reembed` | 36 |
| `DELETE /api/memory/{memory_id}` | 35 |
| `PUT /api/memory/{memory_id}` | 35 |
| `GET /api/models/chatgpt` | 70 |
| `DELETE /api/models/chatgpt` | 70 |
| `POST /api/models/chatgpt/connect` | 70 |
| `GET /api/models/claude-code` | 70a |
| `POST /api/models/claude-code/login` | 70a |
| `DELETE /api/models/claude-code` | 70a |
| `GET /api/models/vibe` | 70c |
| `POST /api/models/vibe/login` | 70c |
| `DELETE /api/models/vibe` | 70c |
| `GET /api/models/gemini-plan` | 70d |
| `POST /api/models/gemini-plan/login` | 70d |
| `DELETE /api/models/gemini-plan` | 70d |
| `GET /auth/callback` | 70 |
| `POST /api/orchestrator/ask` | 1 |
| `POST /api/orchestrator/steer` | 73 |
| `POST /api/orchestrator/route` | 1 |
| `POST /api/orchestrator/listen` | 2 |
| `GET /api/runs` | 14 |
| `GET /api/runs/live` | 12 |
| `POST /api/runs/resume` | 13 |
| `GET /api/runs/stats` | 16 |
| `POST /api/runs/stop-all` | 13 |
| `GET /api/runs/{run_id}` | 15, 17 |
| `POST /api/runs/{run_id}/cancel` | 12 |
| `GET /api/runs/{run_id}/events` | 15 |
| `GET /api/settings` | 18–27, 29, 31–32, 36, 38, 49 (vedi le impostazioni) |
| `PUT /api/settings` | 18–27, 29, 31–32, 36, 38, 49 (vedi le impostazioni) |
| `POST /api/settings/onboarding` | 42 |
| `GET /api/settings/provider-models/{provider}` | 19 |
| `GET /api/settings/provider-limits` | 70b |
| `GET /api/settings/prices` | 21 |
| `POST /api/settings/prices/refresh` | 21 |
| `GET /api/skill-hub` | 30b |
| `GET /api/skill-hub/plugin` | 30b |
| `DELETE /api/skill-hub/plugin` | 30b |
| `GET /api/skill-hub/install` | 30b |
| `POST /api/skill-hub/install` | 30b |
| `DELETE /api/skill-hub/install` | 30b |
| `GET /api/skills` | 30 |
| `POST /api/skills/import` | 30 |
| `DELETE /api/skills/{skill_id}` | 30 |
| `GET /api/skills/{skill_id}` | 30 |
| `PUT /api/skills/{skill_id}` | 30 |
| `GET /api/system` | 43, 44, 48 |
| `POST /api/system/access-key/rotate` | 47 |
| `GET /api/system/access-devices` | 47 |
| `POST /api/system/access-devices` | 47 |
| `DELETE /api/system/access-devices/{device_id}` | 47 |
| `POST /api/system/backup` | 67 |
| `POST /api/system/backup/restore` | 67 |
| `GET /api/system/evals` | 46 |
| `POST /api/system/evals` | 46 |
| `GET /api/system/events` | 45 |
| `GET /api/system/events/export` | 45 |
| `GET /api/system/logs` | 50 |
| `GET /api/system/timings` | 66 |
| `POST /api/system/timings/voice` | 66 |
| `POST /api/system/updates/check` | 43 |
| `GET /api/tools` | 28, 29, 31–33, 52, 53 |
| `POST /api/tools/mcp/refresh` | 52 |
| `DELETE /api/tools/mcp/oauth` | 52 |
| `GET /api/tools/mcp/oauth/callback` | 52 |
| `POST /api/tools/mcp/oauth/connect` | 52 |
| `GET /api/tools/mcp/services` | 72 |
| `POST /api/tools/mcp/services/connect` | 72 |
| `POST /api/tools/mcp/services/cancel` | 72 |
| `DELETE /api/tools/mcp/services` | 72 |
| `PUT /api/tools/mcp/services/google-client` | 72 |
| `DELETE /api/tools/mcp/services/google-client` | 72 |
| `GET /api/tools/trash` | 62 |
| `DELETE /api/tools/trash` | 62 |
| `DELETE /api/tools/trash/{item_id}` | 62 |
| `POST /api/tools/trash/{item_id}/restore` | 62 |
| `GET /api/tools/installed-apps` | 71 |
| `GET /api/voice` | 4, 5, 8, 9 |
| `GET /api/voice/elevenlabs/voices` | 5 |
| `POST /api/voice/speak` | 6 |
| `GET /api/conversations/{conversation_id}/drafts` | 1b |
| `GET /api/conversations/{conversation_id}/drafts/{name}` | 1b |
| `POST /api/conversations/{conversation_id}/drafts/{name}/save` | 1b |
| `DELETE /api/conversations/{conversation_id}/drafts/{name}` | 1b |
| `GET /api/voice/wake/{model}` | 61 |
| `GET /api/voice/piper/voices` | 8b |
| `DELETE /api/voice/piper/voices/{name}` | 8b |
| `GET /api/voice/piper/install` | 8b |
| `POST /api/voice/piper/install` | 8b |
| `DELETE /api/voice/piper/install` | 8b |
| `GET /desktop/launch/{token}` | S1 |
| `GET /docs` | 51 |
| `GET /docs/oauth2-redirect` | 51 |
| `GET /health` | 51 |
| `MOUNT /metrics` | 51 |
| `GET /openapi.json` | 51 |
| `GET /redoc` | 51 |

### Settings with no restart (SETTINGS, VOICE, MEMORY, HOME, TOOLS)

| Setting | Row |
|---|---|
| `AEHUB_BARGE_IN` | 68 |
| `AEHUB_APPROVAL_TTL_SECONDS` | 26 |
| `AEHUB_AGENT_FOLDERS` | 33, 58 |
| `AEHUB_APPS` | 57 |
| `AEHUB_BUSY_MESSAGES` | 73 |
| `AEHUB_ATTACHMENTS_MAX_FILES` | 1, 22 |
| `AEHUB_ATTACHMENTS_MAX_FILE_MB` | 1, 22 |
| `AEHUB_ATTACHMENTS_MAX_TOTAL_MB` | 1, 22 |
| `AEHUB_BREAKER_COOLDOWN_SECONDS` | 25 |
| `AEHUB_BREAKER_THRESHOLD` | 25 |
| `AEHUB_BUDGET_WARNING_RATIO` | 22 |
| `AEHUB_CHECKER_MODEL` | 20 |
| `AEHUB_CONTEXT_BUDGET` | 27 |
| `AEHUB_CONTEXT_COMPACT_AT` | 27 |
| `AEHUB_DEFAULT_MODEL_PRICE` | 21 |
| `AEHUB_DISABLED_TOOLS` | 29 |
| `AEHUB_DOCUMENTS_MAX_FILE_MB` | 38 |
| `AEHUB_DOCUMENTS_OCR` | 38 |
| `AEHUB_ELEVENLABS_MODEL` | 5 |
| `AEHUB_ELEVENLABS_VOICE` | 5 |
| `AEHUB_EMBEDDER` | 36 |
| `AEHUB_EMBEDDING_MODEL` | 36 |
| `AEHUB_FORCE_ROLE` | 18 |
| `AEHUB_INSTANT_COMMANDS` | 56 |
| `AEHUB_LOCAL_BASE_URL` | 24 |
| `AEHUB_MCP_ALLOWED_SERVERS` | 31, 52 |
| `AEHUB_MCP_TOOL_RISK` | 53 |
| `AEHUB_MEMORY_ENABLED` | 36 |
| `AEHUB_MEMORY_MIN_SIMILARITY` | 36 |
| `AEHUB_MODEL_CONTEXT` | 27 |
| `AEHUB_MODEL_EFFORT` | 20b |
| `AEHUB_MODEL_PRICES` | 21 |
| `AEHUB_MODEL_ROLES` | 19 |
| `AEHUB_MONTHLY_BUDGET` | 22 |
| `AEHUB_MQTT_URL` | 40 |
| `AEHUB_MQTT_USERNAME` | 40 |
| `AEHUB_PLAN_CONFIRM_COST` | 22 |
| `AEHUB_PLAN_CONFIRM_MINUTES` | 22 |
| `AEHUB_PRICE_UPDATES` | 21 |
| `AEHUB_PROMPT_CACHE` | 27 |
| `AEHUB_RUN_MAX_COST` | 22 |
| `AEHUB_RUN_MAX_FAILED_TOOL_CALLS` | 22 |
| `AEHUB_RUN_MAX_FILES_MODIFIED` | 22 |
| `AEHUB_RUN_MAX_SUBAGENTS` | 49 |
| `AEHUB_RUN_TIMEOUT_SECONDS` | 22 |
| `AEHUB_SNAPSHOT_EVERY` | 27 |
| `AEHUB_SPACEXAI_LANGUAGE` | 5 |
| `AEHUB_SPACEXAI_VOICE` | 5 |
| `AEHUB_STT_LANGUAGE` | 4 |
| `AEHUB_STT_MODEL` | 4 |
| `AEHUB_TERSE_STYLE` | 27 |
| `AEHUB_TOOL_SELECTION` | 32 |
| `AEHUB_TOOL_TOP_K` | 32 |
| `AEHUB_SKILL_SOURCES` | 30b |
| `AEHUB_TTS_ENGINE` | 5 |
| `AEHUB_TTS_VOICE` | 5 |
| `AEHUB_UI_LANGUAGE` | 54 |
| `AEHUB_VOICE` | 9 |
| `AEHUB_VOICE_IDLE_MINUTES` | 9 |
| `AEHUB_VOICE_LANGUAGE_WARNING` | 55 |
| `AEHUB_WAKE_SENSITIVITY` | 61 |
| `AEHUB_WAKE_WORD` | 61 |
| `OPENAI_MODEL` | 19, 20 |

### Start-up parameters (SYSTEM, read-only)

| Parameter | Row |
|---|---|
| `POSTGRES_URL` | 44 |
| `REDIS_URL` | 44 |
| `AEHUB_EVENT_BUS` | 44 |
| `AEHUB_HOST` | 44 |
| `AEHUB_ALLOWED_HOSTS` | 33, 44 |
| `FRONTEND_URL` | 44 |
| `AEHUB_ALLOWED_ORIGINS` | 44 |
| `AEHUB_DATA_DIR` | 44 |
| `AEHUB_ALLOWED_DIRS` | 33, 44 |
| `AEHUB_VOICE_MODELS_DIR` | 44 |
| `AEHUB_SKILL_INDEX_PATH` | 44 |
| `AEHUB_FLIGHT_RECORDER_PATH` | 44 |
| `AEHUB_HOME_DEVICES` | 44 |
| `AEHUB_PG_BIN` | 44 |
| `AEHUB_FRONTEND_DIR` | 44 |
| `AEHUB_TELEMETRY_CONSOLE` | 44 |
| `ENVIRONMENT` | 44 |
| `OPENAI_BASE_URL` | 44 |
| `OPENROUTER_BASE_URL` | 44 |
| `MISTRAL_BASE_URL` | 70a |

### Secrets and internal variables

| Variable | What it is | Row |
|---|---|---|
| `AEHUB_SECRET_KEY` | The access key: rotated from SYSTEM (in the keyring) | 41, 47 |
| `AEHUB_SKILL_HUB_RAW` | Where the skill browser reads GitHub's files (default `https://raw.githubusercontent.com`): a mirror or a test, environment only (ADR-110) | 30b |
| `AEHUB_SKILL_HUB_API` | Where the skill browser reads GitHub's lists of files (default `https://api.github.com`): a mirror or a test, environment only (ADR-110) | 30b |
| `OPENAI_API_KEY` | The provider's key, in the keyring | 23 |
| `OPENROUTER_API_KEY` | The provider's key, in the keyring | 23 |
| `ELEVENLABS_API_KEY` | The cloud voice's key, in the keyring | 5 |
| `XAI_API_KEY` | The SpaceXAI voice's key, in the keyring | 5 |
| `AEHUB_PIPER_VOICES_URL` | Where Piper voices are read instead of Hugging Face (a mirror; the desktop tests' fake server); unset, `huggingface.co/rhasspy/piper-voices` (ADR-111) | 8b |
| `AEHUB_CHATGPT_PLAN` | The ChatGPT plan's tokens and issued client id, in the keyring or the vault; written by Continue with ChatGPT (ADR-092) | 70 |
| `AEHUB_CHATGPT_HOST_ID` | This installation's opaque id for OpenAI, made on the first ChatGPT sign-in | 70 |
| `AEHUB_LOCAL_API_KEY` | The local server's key, in the keyring | 24 |
| `AEHUB_DOCS_DIR` | Where the documentation is read from (ADR-115): by default `docs/` beside the backend, in the repository and in the desktop app alike; set only by tests and special installs | 51b |
| `AEHUB_SANDBOX_URL` | The sandbox service's address, set by Compose (ADR-062); without it the sandbox calls Docker directly (desktop app). In TOOLS → Docker sandbox, the state is "available (sandbox service)" with the service; without it, available, installed but not running, or not installed, with what to do (ADR-094) | 33 |
| `AEHUB_SANDBOX_TOKEN` | The token between the backend and the sandbox service, made by the launcher in `.env` (ADR-062) | 33 |
| `AEHUB_PRICE_CATALOG_URL` | Another address for LiteLLM's price table (a mirror); empty reads it from LiteLLM's repository (ADR-107). SETTINGS → Model prices shows where the prices come from | 21 |
| `AEHUB_PYTHON_WASI` | `0` turns Python without Docker off (ADR-095): without Docker, `execute_python_code` runs in WebAssembly when wasmtime is installed (the desktop app). In TOOLS → Docker sandbox, the line "Python without Docker" says on, on (downloaded at first use) or off, and the note says what it cannot do | 33 |
| `AEHUB_CRITIC_SIMPLE` | `check` makes the Critic check simple requests with no writing tools too (by default `skip`: skipped; `checker.skipped` in the timeline) | 20 |
| `AEHUB_CONFIRM_DELETIONS` | `off` removes the "yes, delete" by voice or in writing to delete and overwrite (on by default) | 62 |
| `AEHUB_TRASH_DAYS` | Days the trash keeps what was deleted (30 by default) | 62 |
| `AEHUB_LOCAL_TIMEOUT_SECONDS` | The longest wait for an answer of the local server (600 in the Codespace with Ollama, from the script) | 24 |
| `AEHUB_VOICE_VERSION_TIMEOUT_SECONDS` | The longest wait for the spoken version the fast worker writes for a report that has none (6 s); then the first sentence stays (ADR-079) | 20b |
| `AEHUB_DONE_LINE_TIMEOUT_SECONDS` | The longest wait for the "Done: …" of an instant voice command (1.5 s); then the command's fixed sentence stays (ADR-079) | 20b |
| `AEHUB_ANSWER_TIMEOUT_SECONDS` | How long a Nucleo command's request waits; then the run goes on to its limit and the answer arrives as an event (900 in the Codespace with Ollama, from the script) | 24 |
| `AEHUB_MQTT_PASSWORD` | The broker's password, in the keyring | 40 |
| `AEHUB_MCP_TOKENS` | Fixed tokens of MCP servers with a login (`host=token`, or JSON `{"host": "token"}`), in the keyring | 52 |
| `GOOGLE_CLIENT_ID` | The Google OAuth client's id, in the keyring: Google sign-in (ADR-046) and the Google MCP services when no client was pasted in Connections (ADR-097) | 64, 72 |
| `GOOGLE_CLIENT_SECRET` | The Google OAuth client's secret, in the keyring (ADR-046, ADR-097) | 64, 72 |
| `AEHUB_MCP_CLIENT_METADATA_URL` | Where ÆHub's OAuth Client ID Metadata Document is published, for MCP sign-ins (ADR-097); set by whoever publishes it | 72 |
| `AEHUB_MCP_REDIRECT_URI` | The return address of an MCP sign-in, when it is not the API's own (behind a proxy) (ADR-086) | 52 |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Google's OAuth client made by the owner, in the keyring or as a Codespace secret | 64 |
| `GOOGLE_REFRESH_TOKEN` | The linked Google account: in the keyring from the desktop app, otherwise shown once on TOOLS to save as a secret | 64 |
| `AEHUB_GOOGLE_REDIRECT_URI` | The return address from Google, when it is not the API's own (behind a proxy) | 64 |
| `AEHUB_APP_VERSION` | The version passed by the desktop app, shown in STATE | 43 |
| `AEHUB_LAUNCHER` | The desktop launcher's internal signal | S1 |
| `AEHUB_URL` | Where the editors' agent (`backend/acp.py`) finds ÆHub, set in the editor's settings; without it the desktop engine's `desktop-api.json`, then Docker's address (ADR-098) | S1 |
| `AEHUB_ACP_KEY` | The editors' agent's device key, set in the editor's settings when there is no keyring; the device is revoked from SYSTEM (ADR-098) | 47 |
| `AEHUB_ACP_LANGUAGE` | The language of the editors' agent's own messages and permission buttons, `it` or `en`, set in the editor's settings (ADR-098) | S1 |
| `AEHUB_DESKTOP_DB_PASSWORD` | The desktop PostgreSQL password in the OS keyring | S1 |
| `AEHUB_DESKTOP_PORT` | Optional fixed loopback port for forwarding the desktop engine through Tailcat | S1 |
| `XDG_DATA_HOME` | Linux desktop data directory root | S1 |
| `XDG_CONFIG_HOME` | Linux: where `user-dirs.dirs` is, for the real Downloads, Documents... folders (ADR-116) | 71 |
| `XDG_DATA_DIRS` | Linux: the folders of the system's app menu entries, for the installed apps (ADR-093) | 71 |
| `GROQ_API_KEY` | The groq provider's key, in the keyring (P1) | 23 |
| `ANTHROPIC_API_KEY` | The anthropic provider's key, in the keyring (P1) | 23 |
| `GEMINI_API_KEY` | The google (Gemini) provider's key, in the keyring (P1) | 23 |
| `MISTRAL_API_KEY` | The mistral provider's key, in the keyring (ADR-100) | 70a |
| `USERPROFILE` | Windows: the user's folder, where Claude Code's installer puts `claude` (ADR-100) | 70a |
| `APPDATA` | Windows: where npm puts `claude` (ADR-100) | 70a |
| `AEHUB_CLAUDE_CODE_PATH` | The Claude Code program, when it is neither on PATH nor in its installer's folder; read from the environment only (ADR-100) | 70a |
| `AEHUB_IN_CONTAINER` | `1` in the backend's Docker image: the PC's apps and folders do not open from there (ADR-035) | 57 |
| `AEHUB_BROWSER` | Chosen when the backend's Docker image is built: `1` with Chromium for the browser skill, `0` (default) without, and the skill offers no tool (ADR-039) | 57 |
