# ÆHub documentation

Start from what you want to do.

## Using ÆHub — [`user/`](user/)

| Read | For |
| --- | --- |
| [guide.md](user/guide.md) | Everyday use: what to say to Aurora, approvals, folders, voice, costs, other devices |
| [installation.md](user/installation.md) | Every way to install: the desktop app, Docker, Codespaces, from source; remote access; security notes |
| [configuration.md](user/configuration.md) | Every setting and environment variable, with its default |

## Building on ÆHub — [`developers/`](developers/)

| Read | For |
| --- | --- |
| [development.md](developers/development.md) | Contributing: schema changes, code quality, tests, evaluations, releases |
| [usage.md](developers/usage.md) | The API in practice: requests, documents, Python client, voice, home, the `/api/v1` client API |
| [api.md](developers/api.md) | The API reference, generated from the OpenAPI schema (`python scripts/api_docs.py`) |
| [client-api-v1.json](developers/client-api-v1.json) | The pinned `/api/v1` contract CI checks (`scripts/check_client_contract.py`) |
| [release-acceptance.md](developers/release-acceptance.md) | The checks an installed release passes by hand |

## How it is built — [`architecture/`](architecture/)

| Read | For |
| --- | --- |
| [overview.md](architecture/overview.md) | Components, repository, memory and RAG, subagents, observability, security |
| [AEHUB_ENGINE_V1.md](architecture/AEHUB_ENGINE_V1.md) | The A.U.R.O.R.A. engine in detail |
| [inventory.md](architecture/inventory.md) | [Find code and tests by feature](architecture/inventory.md#find-code-and-tests), then browse folders and dependencies |
| [design/hud-prototype.html](architecture/design/hud-prototype.html) | The visual reference of the Nucleo |

## Decisions, coverage and security

| Folder | What is there |
| --- | --- |
| [`adr/`](adr/) | One record per decision, numbered (ADR-001 …) |
| [`coverage/`](coverage/) | [frontend-coverage.md](coverage/frontend-coverage.md): where every backend route and setting is in the interface (checked by CI); [V1-coverage.md](coverage/V1-coverage.md): the test behind every V1 requirement |
| [`security/`](security/) | [threat-model.md](security/threat-model.md): every boundary and the test that guards it |
| [`images/`](images/) | The screenshots of the guide and the README, retaken by `python scripts/screenshots.py` |
