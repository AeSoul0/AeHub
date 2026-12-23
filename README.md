# ÆHub

> A personal, local-first agent operating system: one owner, one machine, an agent that uses real tools under explicit rules — approvals, budgets, audit — with long-term memory, voice and home control.

[![Backend](https://img.shields.io/badge/backend-FastAPI-009688?logo=fastapi)](https://fastapi.tiangolo.com/)
[![Frontend](https://img.shields.io/badge/frontend-Next.js%2016-000000?logo=next.js)](https://nextjs.org/)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python)](https://www.python.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.x-3178C6?logo=typescript)](https://www.typescriptlang.org/)
[![Docker](https://img.shields.io/badge/Docker-ready-2496ED?logo=docker)](https://www.docker.com/)

## Overview

![The Nucleo: Aurora's sphere, the conversation on the left, the engine's events and runs on the right](docs/images/nucleo.jpg)

ÆHub is a personal assistant that runs on your own computer, for you alone. Ask it something by text or by voice: **Aurora** works out what to do, uses only the tools you allow, has a second AI check the result, and shows you every step as it happens.

```mermaid
flowchart LR
    U[You: text or voice] --> N[Nucleo]
    N --> R{What is it?}
    R -- "/command" --> S[Runs at once]
    R -- "yes or no to<br/>a waiting approval" --> D[Decides it]
    R -- "instant command:<br/>open an app, a light, a timer" --> G
    R -- "anything else" --> E[A.U.R.O.R.A. engine:<br/>triage, context, memory]
    M[(Models per role: API keys, or<br/>your plans: ChatGPT, Claude,<br/>Gemini, Mistral, or local)] <--> E
    E -- "proposes a tool call" --> G[Tool Gateway:<br/>policy, guardrails, budget,<br/>approval, audit]
    G -. "HIGH risk: waits for your yes" .-> N
    G --> T[Tools: files, web, documents,<br/>home, Google, MCP, sandbox]
    T -- "result, compacted,<br/>marked untrusted" --> E
    T -- "instant: done" --> N
    E -- "answer" --> C{Critic:<br/>another model}
    C -- "retry with feedback<br/>if attempts remain" --> E
    E -- "eligible simple answer" --> N
    C -- "accepted" --> N
    C -- "low risk, verification incomplete" --> U[Answer with a warning] --> N
    C -- "FAIL or unsafe to deliver" --> X[Run stops]
```

### 💬 Talk to it

- **Type or speak.** Ask by text or by voice; the answer appears while it is written, then Aurora reads it aloud.
- **Hands-free.** Say a wake word ("Hey Jarvis", "Alexa", or your own "Aurora") and just speak. Nothing is heard or sent before it.
- **Quiet when you want.** One switch turns the voice off: the answers come in writing only.
- **Everyday things at once.** "Turn up the volume", "lock the screen", "open Spotify", "timer for 5 minutes", "remind me at 6 to call Marco": done in an instant, without the AI.
- **Your language.** The pages are in English or Italian; Aurora can switch them for you.

### 🛡️ You stay in control

- **It asks before anything risky.** Running a command, deleting a file, sending an email, unlocking a door: Aurora asks one short question, and a "yes" or "no" decides.
- **You are told when it waits.** A notification and the tab title tell you, even when ÆHub is in the background.
- **Deleting can be undone.** Deleted files go to ÆHub's trash for 30 days.
- **Limits you set.** A budget per task and per month, time limits, and a stop button for one task or all of them.
- **Untrusted is untrusted.** What comes from the web, files or other services can never give orders; after reading it, every risky step needs your yes.
- **Everything is recorded.** A tamper-evident log of every action, checked on the SECURITY page.

### 🧠 Any AI you like

- **The model you choose, for each job.** Planning, research, quick tasks and checking each have their own model, with backups if one fails. OpenAI, Anthropic, Google Gemini, Groq, OpenRouter, Mistral, or a model on your own computer (Ollama, LM Studio).
- **Your AI subscriptions instead of keys.** Sign in once with the plan you already pay for and ÆHub runs the jobs you choose on it, with no bill per word: **ChatGPT** (one click), **Claude** through the Claude Code program, **Gemini** through Google's Antigravity CLI, **Mistral** through Vibe. The AI Subscriptions section keeps every sign-in at a glance, and the Nucleo's chip shows the plan window that ends soonest. When a plan's limit is reached, the next model takes over and SETTINGS tells you.
- **A second opinion on every answer.** A different model checks the result before you get it.
- **Less spending, same facts.** Shorter answers, smarter reuse of what was already sent, and a page that shows what it saved.

### 📚 It remembers

- **Facts and preferences** across sessions, which you can see, correct and delete on MEMORY.
- **The conversation.** "And tomorrow?" knows what you were talking about; past conversations are in HISTORY, ready to continue.
- **Your documents.** It searches your folders, PDFs and Office files and tells you where each answer comes from.
- **Long tasks in steps.** It writes a plan and ticks each step; after a restart it carries on from where it was.

### 🏠 Connected to your world

- **Your files**, in the folders you choose, and only those.
- **Google Calendar and Gmail**, with your own account; an email leaves only after your yes.
- **Lights and locks** at home, through your MQTT broker.
- **More tools** from MCP servers you allow, with their own sign-in.

### 📱 Wherever you are

- **On your phone or laptop.** Add a device in SYSTEM: it gets its own key, which you can revoke at any time.
- **From another computer**, through an encrypted tunnel ([how](docs/user/installation.md#open-your-docker-installation-from-another-computer-with-tailcat)).
- **Reminders that don't get lost.** Timers, reminders and questions wait for each device, even after a restart.
- **Updates by themselves.** The Windows, Fedora and Ubuntu apps check for a new version at start and install it after your yes.

### ♿ For everyone

- Every control works with the keyboard and a screen reader, and the colours are easy to read.
- Every setting of ÆHub can be changed from its pages: no files to edit.

How each of these works, and why it was built that way, is in the [documentation](docs/README.md) and the [decisions](docs/adr/).

ÆHub has one owner, and it listens only on your own computer: nothing is open to the network unless you open it.

| | |
|---|---|
| ![TOOLS: every tool with its risk, and the skill index](docs/images/tools.jpg) | ![RUNS: the running runs, the month's budget and the history](docs/images/runs.jpg) |
| **TOOLS**: every tool with its risk; any of them can be switched off | **RUNS**: what is running, what it costs, the history |
| ![SECURITY: the audit chain and what counts as external content](docs/images/security.jpg) | ![SYSTEM: the owner's other devices, each revocable](docs/images/system.jpg) |
| **SECURITY**: the hash-chained audit, checked | **SYSTEM**: your other devices, the access key, backups |

More of the pages, with what to do on each, in the [guide](docs/user/guide.md).

The engine is described in [`docs/architecture/AEHUB_ENGINE_V1.md`](docs/architecture/AEHUB_ENGINE_V1.md), the decisions in [`docs/adr/`](docs/adr), and the repository in [`docs/architecture/inventory.md`](docs/architecture/inventory.md).

---

# Installation

Download the installer for your system from the [latest release](https://github.com/AeSoul0/AeHub/releases/latest):

| System | File |
|---|---|
| Windows (x64) | `AEHub_<version>_x64-setup.exe`: run it |
| Fedora 43 and later (x86-64) | `AEHub-<version>-1.x86_64.rpm`: `sudo dnf install ./AEHub-*.rpm` |
| Ubuntu 24.04 LTS and Linux Mint 22 (x86-64) | `sudo apt install ./AEHub_*_amd64.deb` |

After the install, open ÆHub: the first start takes you through the **first run** (language, a model key, folders and voice). You need a key for at least one model provider, or a local server such as Ollama.

![The first run: the language and the model providers' keys](docs/images/first-run.jpg)

Docker, GitHub Codespaces and development from source: [docs/user/installation.md](docs/user/installation.md).

---

# Documentation

The index of everything is [docs/README.md](docs/README.md).

| Read | For |
| --- | --- |
| [docs/user/guide.md](docs/user/guide.md) | **Everyday use**: what to say to Aurora, approvals, folders, voice, the history |
| [docs/user/installation.md](docs/user/installation.md) | Every way to install: the desktop app, Docker, Codespaces, from source; remote access and security notes |
| [docs/developers/usage.md](docs/developers/usage.md) | The API for developers: requests, documents, Python client, voice, home, slash commands, the `/api/v1` client API |
| [docs/architecture/overview.md](docs/architecture/overview.md) | How ÆHub is built: components, repository, memory and RAG, subagents, observability, security |
| [docs/architecture/AEHUB_ENGINE_V1.md](docs/architecture/AEHUB_ENGINE_V1.md) | The A.U.R.O.R.A. engine in detail |
| [docs/developers/development.md](docs/developers/development.md) | Contributing: schema changes, code quality, tests, agent evaluations and releases |
| [docs/developers/release-acceptance.md](docs/developers/release-acceptance.md) | The checks an installed release passes: remote access, restart, device revocation |
| [docs/user/configuration.md](docs/user/configuration.md) | Every setting and environment variable |
| [docs/coverage/frontend-coverage.md](docs/coverage/frontend-coverage.md) | Where every backend feature is in the interface |
| [docs/adr/](docs/adr) | The decisions, one record each |
| [docs/security/threat-model.md](docs/security/threat-model.md) | The threat model, with every boundary and where it is tested |
| [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md) | How a change is made, and how to report a security problem |

---

# License

All rights reserved: see [LICENSE](LICENSE). ÆHub is not open source; using, copying, modifying or redistributing it needs the owner's written permission. The third-party components keep their own licenses.

---

# Acknowledgements

ÆHub is built on open-source projects, among them [Python](https://www.python.org/), [FastAPI](https://fastapi.tiangolo.com/), [Pydantic AI](https://ai.pydantic.dev/), [Next.js](https://nextjs.org/), [React](https://react.dev/), [PostgreSQL](https://www.postgresql.org/) and [pgvector](https://github.com/pgvector/pgvector), [Alembic](https://alembic.sqlalchemy.org/), [Redis](https://redis.io/), [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [Piper](https://github.com/rhasspy/piper), [ONNX Runtime](https://onnxruntime.ai/) with the [sentence-transformers](https://www.sbert.net/) MiniLM model, [Playwright](https://playwright.dev/), [Tauri](https://tauri.app/), [MCP](https://modelcontextprotocol.io/) and [Docker](https://www.docker.com/).

---

**© 2026 Samuele (AeSoul0). All rights reserved.**
