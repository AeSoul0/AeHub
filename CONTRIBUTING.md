# Contributing to ÆHub

ÆHub is a personal, single-user, local-first project. Its source is published for personal use with attribution: see [LICENSE](LICENSE) (use it, change it, but do not sell it or pass it off as your own work).

| You want to | Do this |
|---|---|
| Report a bug | Open an issue with the **Bug report** template |
| Suggest a feature | Open an issue with the **Feature request** template |
| Report a security problem | Do **not** open a public issue: follow [SECURITY.md](SECURITY.md) |
| Change the code | Ask first in an issue. A pull request can be merged only with the owner's written permission, which also grants the rights the licence otherwise withholds |

## How a change is made

```mermaid
flowchart LR
    I[Issue agreed] --> B[Branch from main]
    B --> C[Change + tests + docs]
    C --> L[Local checks]
    L --> P[Pull request, template filled]
    P --> CI{CI green?}
    CI -- no --> C
    CI -- yes --> O[Owner's explicit OK]
    O --> M[Squash merge]
```

- One pull request per piece of work, against `main`, squash-merged by hand when every CI check is green: `linux / test`, `docker / images`, `windows / backend`, `windows / launcher` (the jobs `build-and-test`, `docker-images`, `backend-windows`, `windows-launcher`; see [How CI is laid out](docs/developers/development.md#how-ci-is-laid-out)).
- A decision that changes how ÆHub works gets an ADR in `docs/adr/` (`ADR-NNN-Short-title.md`, sections Status, Context, Decision, Consequences).
- Everything written in the repository is in English: code, comments, commits, pull requests and docs. The interface speaks English and Italian.
- No secret ever goes in a file, a commit or a chat: keys live in the system keyring or in GitHub/Codespaces secrets.

## Local checks

Use the [code and test map](docs/architecture/inventory.md#find-code-and-tests) to pick a focused suite. The [development guide](docs/developers/development.md#testing) covers the services and fixtures these checks use.

| Area | Command (from the repository root) |
|---|---|
| Backend tests | `cd backend && python -m pytest ../tests -q` |
| Backend lint | `cd backend && ruff check . ../tests ../scripts ../evals` |
| Backend types | `cd backend && mypy` (strict) |
| Backend security | `cd backend && bandit -r app -ll -q` |
| Agent evaluations | `make eval` |
| Frontend tests | `cd frontend && npx vitest run` |
| Frontend lint and format | `cd frontend && npm run lint && npm run format:check` |
| Frontend types and build | `cd frontend && npx tsc --noEmit && npx next build` |
| Frontend weight | `python scripts/check_frontend_perf.py` (after the build) |
| File headers and sizes | `python scripts/check_headers.py` and `python scripts/check_file_sizes.py` |

A new API route, setting or environment variable also needs its row in `docs/coverage/frontend-coverage.md` and, for the API, `python scripts/export_openapi.py`, `npm run api:types` in `frontend/` and `python scripts/api_docs.py`: tests fail until they agree.

## What not to break

- The desktop app: `desktop/`, `backend/desktop.py`, `backend/app/desktop/`.
- The guardrail tests in `tests/security/` (API surface, API types, frontend routes and coverage): they keep the interface and the backend in step.
- The evaluation gate: a change that lowers a score is not merged.
