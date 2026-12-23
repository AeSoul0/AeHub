# ADR-119: The model libraries load after the start, not during the first question

## Status
**Accepted** (2026-12-23). Follows the speed measures the owner asked for after the architecture plan.

## Context
- Measured on the real desktop engine (embedded PostgreSQL, a model that answers at once, a 4-core Linux container): ÆHub reopens in about 2 s, its APIs answer within 0.05 s, and a command costs ÆHub 0.05 to 0.1 s apart from the model.
- One command was far off: the **first after every start**, about 1.5 s before its answer, and longer the first time after an install, when the files are not in the disk cache. It imported Pydantic AI and the provider's SDK, which ADR-077's and ADR-076's measures do not see: the performance gate uses a scripted model and never loads them.

## Decision
- `app/agent_engine/warm_up.py`: one second after the start, a worker thread builds and drops one model for each provider of the configured chains, the Chat one first. That imports the same modules the command would. Nothing is sent to a provider.
- A provider with no key or no sign-in is skipped, and an invalid routing ends the warm-up: the settings page and the command already report both.
- The one-second delay leaves the first page the CPU. A command sent before the end waits for the rest of the import only.

## Consequences
- The first answer after a start goes from about 1.5 s to 0.14 s once the warm-up ends, about 3 s after the window opens. Memory after the first command is the same; before it, the engine holds about 50 MB more than it did.
- While the libraries load, an API call can take up to about 0.3 s.
- A window closed during the load waits for the import in progress before the engine ends.
- Not changed: starting PostgreSQL and importing the app in parallel (PostgreSQL takes 0.13 s here), and the pages' weight, which is within ADR-077's ceilings (the Nucleo is the heaviest, 235.5 KB of 240).
- **Tests**: `tests/desktop/test_desktop_warm_up.py`.
