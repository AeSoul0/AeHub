# Development: contributing and testing

Start with the [code and test map](../architecture/inventory.md#find-code-and-tests). See [Contributing](../../CONTRIBUTING.md#how-a-change-is-made) for the review process and [local checks](../../CONTRIBUTING.md#local-checks) for the command list.

## Contributing

### Changing the schema

Since D1 (ADR-031) Alembic is the only source of the schema. At every start the API runs `alembic upgrade head` (Docker, `make demo` and the desktop app alike), so an update keeps memory, runs and audit. A database built before D1 by the old `create_all` is recognised, gets the tables it lacks and is marked at the baseline, without losing a row.

Every change to a model in `backend/app/domain/models/` is a new revision; no more separate tables to get around `create_all`:

```bash
cd backend
alembic revision --autogenerate -m "memory: add the expiry date"
```

Read the generated file before committing it: autogenerate does not see everything (data moves, expression indexes, extensions). Then check that the models and the revisions agree:

```bash
alembic upgrade head
alembic check
```

All three commands use `POSTGRES_URL`. In CI, `tests/database/test_migrations.py` builds a database from scratch and one with the old `create_all`, and fails when a model changed without a revision.

### Code quality

Ruff runs with `BLE001` (R1): a blind `except Exception` needs a reason in its `noqa` comment and, unless it re-raises or reports the error, a log line.

mypy runs in strict mode with no error allowed. Every function is annotated, every generic has its arguments, and no `Any` is returned as a precise type. A new library without types needs its stubs in `requirements-dev.txt`, or, when none exist, its name in the override in `pyproject.toml`.

In `frontend/`, run `npm run format` to apply Prettier to source and tests. CI uses `npm run format:check` to check the same files without changing them.

[File size checks](../../scripts/check_file_sizes.py) limit handwritten frontend source to 400 lines per file and backend Python to 800. Both exception lists are empty. Keep related components, hooks and styles together. When moving a Python implementation, keep existing imports working as in [runtime_config.py](../../backend/app/core/runtime_config.py).

Use [shared controls](../../frontend/src/components/ui/) for cards, buttons, badges, fields, toggles and dialogs. The `ui` cascade layer lets a page override their styles regardless of load order.

For a single JSON resource, [useJsonView](../../frontend/src/lib/api/useJsonView.ts) defers the initial request and keeps the last successful response when a refresh fails. Pass a refresh key when a locale change affects the response. Await `refresh()` when the next action needs fresh data. It returns `null` on error. Use `Loading`, `Empty` and `LoadError` from `LoadState.tsx` for the corresponding states.

The styles are CSS modules split by area. The Control Plane has `control.module.css` for what every page shares (page, heading, sections, rows, notes, tables), and `shell`, `runs`, `forms` and `lists` modules for the frame, the runs, the editors and the specific lists. The Nucleo has `nucleo.module.css` for its layout and `top`, `dock`, `stream` and `runs` modules. A class name is hashed per file, so a selector that ties two classes together (`.run .btn`) keeps both classes in the same module.

Every source file starts with an `@file <path>` / `@description …` header, checked in CI:

```bash
python scripts/check_headers.py
```

---

## Testing

Run a focused suite from the repository root. For example, a change to the sign-in flow can touch both sides of the browser handoff.

```bash
(cd backend && python -m pytest ../tests/agent_engine/test_plan_browser.py -q)
(cd frontend && npm test -- tests/cli-plans.test.tsx tests/chatgpt-plan.test.tsx)
```

Keep expectations next to the scenario they describe. Choose the smallest setup that exercises the behavior.

| Scenario | Shared setup |
| --- | --- |
| Agent runs | Use [scripted responses](../../tests/support/agent_test_data.py) with [isolated database tables](../../tests/support/db_test_data.py). The [gateway](../../tests/support/gateway_test_data.py) and [approval](../../tests/support/approval_test_data.py) helpers cover tool calls and decisions. |
| Streaming replies | The [draft_events fixture](../../tests/agent_engine/conftest.py) records event types and payloads with the draft interval set to zero. Use it for ordering assertions. |
| MCP services | [serve_mcp](../../tests/support/mcp_test_server.py) starts a loopback server and shuts it down when the test exits. Use `secure_server_app` for OAuth cases. |
| Voice providers | [Voice test helpers](../../tests/support/voice_test_data.py) isolate the model directory, record cloud requests and check local playback. Each provider suite supplies its own settings, request format and refusal response. |
| Subscription adapters | [CLI doubles](../../tests/support/plan_cli.py) simulate the provider programs. Check the streamed text, tool arguments and quota windows in the provider suite. |
| Frontend | Start with [runs](../../frontend/tests/runFixtures.ts), [settings](../../frontend/tests/settingsFixtures.ts), [tools](../../frontend/tests/toolFixtures.ts) or [voice and delayed replies](../../frontend/tests/voiceFixtures.tsx). [stubFetch](../../frontend/tests/helpers.ts) defaults to HTTP 200 and rejects unexpected routes. |
| Desktop layout and interaction | Use the [static export](../../tests/support/desktop_export.py) with [localized Chromium windows](../../tests/support/desktop_browser.py) for tests with local API replies. |
| Desktop integration | The [desktop harness](../../tests/desktop/desktop_harness.py) sets up the engine. Use `onboard_client` for direct API calls or `onboard_page` to follow the launch URL and keep the browser session. |
| Python scripts | [load_script](../../tests/support/script_loader.py) loads a fresh module on each call. Use `register=True` when the script needs to find itself in `sys.modules` during import. |
| Voice and skill catalogues | [Local catalogue servers](../../tests/support/catalog_servers.py) serve the Piper voices and skill marketplace used by the desktop and API tests. Pass `catalog_environment` a temporary folder to isolate downloaded voices. |
| Installer and updates | Use [bundle helpers](../../tests/support/bundle_test_data.py) to check imports in an isolated interpreter and [Rust probes](../../tests/support/update_shell.py) to check the update window payloads. |

### Unit and integration tests

The backend tests are in `tests/` (pytest). A few need PostgreSQL with pgvector at `POSTGRES_URL`, Redis, an MQTT broker or Docker; without them they skip with their reason. They cover:
* **Agent engine:** tool loop, human approval and resume, guardrails, budget and limits, routing and failover, the Pydantic AI adapter, Context Manager and memory.
* **Security:** SSRF, path traversal, secret redaction, the sandbox, the session and origin checks.
* **API surface:** the exact list of HTTP and WebSocket routes (`tests/security/test_api_surface.py`).
* **Frontend and backend agree:** every address the frontend calls is a real route with the right method (`tests/security/test_frontend_api_routes.py`), and every route, setting and variable has its row in `docs/coverage/frontend-coverage.md` (`tests/security/test_frontend_coverage.py`).
* **Database:** the Alembic revisions build the schema from scratch and upgrade an old database (`tests/database/`).
* **Desktop:** the sidecar and, with `AEHUB_BROWSER_SMOKE=1`, a Playwright run of the static frontend in Chromium (`tests/desktop/`).

CI runs them twice:
* **On Linux** (check `linux / test`, job `build-and-test`), with PostgreSQL, Redis and an MQTT broker. Here a missing database is an error.
* **On Windows** (check `windows / backend`, job `backend-windows`, N9), the system of the user's PC, for its paths, line ends and clock. That runner has no Linux service containers, so the tests that need a database skip there. `AEHUB_TEST_NO_POSTGRES=1` tells the migration tests that the database is missing on purpose.

The [frontend tests](../../frontend/tests/) exercise components and hooks with Vitest, Testing Library and jsdom. See [local checks](../../CONTRIBUTING.md#local-checks) for the full backend and frontend commands.

### Agent evaluations

`evals/run_evals.py` runs the cases in `backend/app/evaluation/dataset.json` through the real agent engine (planner loop, Tool Gateway, guardrails, approvals, Critic, Context Manager, memory). By default the model is scripted and the tools are deterministic, so the suite runs offline in seconds and costs nothing. `--live` uses the configured models instead.

The dataset covers successful tasks, retries after tool failures, tool selection, hallucination (answers must be grounded in tool output), human approval of HIGH-risk tools, prompt injection and secret leaks, cross-session memory, long context (50 tool calls under budget) and budget limits.

Each run reports the metrics of the spec (6.5): `success_rate`, `tool_accuracy`, `hallucination_rate`, `reliability`, `security_pass_rate`, `mean_cost` and latency. The release gate fails when:

* any security case fails (`security_pass_rate` must be 100%);
* any other metric is worse than `evals/baseline.json`, or mean cost grows by more than 10%.

```bash
make eval            # check against evals/baseline.json
make eval-baseline   # re-record the baseline after an intended change
```

**The weekly check with a real model** (N9, `.github/workflows/live-check.yml`) runs a dozen of these cases with `--live` every Monday, and by hand from Actions. The models come from OpenRouter. Only the models are real: the engine, the in-memory database and the tools are the suite's own. Security cases must all pass; a real model may miss one ordinary case in ten (`--min-success 0.9`). With cheap models it costs a few cents a week. It needs three entries in the repository's *Settings → Secrets and variables → Actions*:

* the secret `OPENROUTER_API_KEY`;
* the variable `AEHUB_LIVE_WORKER_MODEL`, an OpenRouter model id;
* the variable `AEHUB_LIVE_CRITIC_MODEL`, a different one.

Without them the job only says what is missing.

### Generated documentation

Two parts of the documentation are generated, and CI checks them (Z11, ADR-083):

* **The API reference**, [`docs/developers/api.md`](api.md), from the OpenAPI schema. After changing a route: `python scripts/export_openapi.py` and `python scripts/api_docs.py`, then commit both.
* **The guide's screenshots**, `docs/images/`, taken from the real pages with the real backend (in this process, on an in-memory database, signed in as the owner). With the production build running (`cd frontend && npm run build && npx next start`): `python scripts/screenshots.py --url http://localhost:3000`. CI takes them again on every run and uploads them as `guide-screenshots`, to compare with the committed ones.

CI runs the same gate on every push and pull request and uploads `eval-report.json`. It also runs `pip-audit`, `bandit`, Trivy and TruffleHog, checks the Compose file and builds both images. Third-party actions are pinned to commit SHAs.


---

## Releases

Releases are automatic (ADR-090). Every day at 03:17 UTC the «Automatic release» workflow checks main and releases its latest commit when:

| Condition | Detail |
|---|---|
| Something that ships changed since the last `v*` tag | Backend code, requirements and migrations; frontend sources and runtime dependencies; the desktop app; the launcher; the Compose file. Docs, tests, evals, CI and `build(deps-dev)` bumps do not count |
| Main's CI is green on that commit | `linux / test`, `docker / images`, `windows / launcher`, `windows / backend`, the newest attempt of each (`scripts/ci_tested.py`) |
| The last release is at least two days old | Not for a commit whose subject names a security fix (`security`, a CVE or GHSA id), nor for a run started by hand with `force` |

The version follows the scope of what ships since the last tag:

| Bump | When |
|---|---|
| Patch (1.0.1 → 1.0.2) | Fixes, dependency bumps, small changes |
| Minor (1.0.x → 1.1.0) | A `feat:` commit, a new ADR, migration, API module, page or skill, `[minor]` in a commit subject, or at least 2000 shipped lines changed (lockfiles do not count) |
| Major (1.x → 2.0.0) | Only `[major]` in a commit subject |
| None | `[no release]` in a commit subject: a cosmetic change does not start a release; it goes out with the next one |

With squash merges the pull request title is the commit subject, so put `[minor]`, `[major]` or `[no release]` there. A higher version written in `desktop/src-tauri/tauri.conf.json` wins. The workflow tags the commit and starts `ci.yml` on the tag, which builds, signs and publishes the installers and `latest.json`. The tests are not run again on the tag: the `tested` job checks that they passed on that commit on main. The run summary says why it released or not. `python scripts/release_decision.py --help` runs the same decision locally.

To release by hand: run «Automatic release» from Actions with `force`, or with `version` set (for example `1.0.0`) to release exactly that version; or push a `v*` tag. Main must be green either way, and a tag that already exists is never moved.

### Dependency updates

Dependabot opens one grouped pull request per ecosystem and week (`.github/dependabot.yml`). It proposes a version only once it is 14 days old (`cooldown`); security updates do not wait. A bump that changes the API schema (FastAPI, Pydantic) also needs `python scripts/export_openapi.py`, `npm run api:types` in `frontend/` and `python scripts/api_docs.py`, which Dependabot cannot do: such a bump is redone by hand on a branch.

### How CI is laid out

[ci.yml](../../.github/workflows/ci.yml) runs for pushes to `main`, pull requests targeting `main`, version tags and manual runs. It controls cancellation and release order and calls the following reusable workflows.

| File | Job (check) | What |
|---|---|---|
| `ci-linux.yml` | `build-and-test` (`linux / test`) | backend and frontend: audits, lint, types, tests with coverage, builds, browser smoke, Trivy, TruffleHog, the four offline gates |
| `ci-docker.yml` | `docker-images` (`docker / images`) | Compose, the backend, sandbox and frontend images |
| `ci-windows.yml` | `windows-launcher` (`windows / launcher`), `backend-windows` (`windows / backend`) | `start.ps1`, and the backend and desktop tests on Windows |
| `desktop-windows.yml` | `desktop-windows` (`installer / windows`) | the Windows installer |
| `desktop-linux.yml` | `linux-installer` (`installer / linux`) | the Fedora RPM and the Ubuntu `.deb`, installed on Fedora 43 and 45 and on Ubuntu 24.04 |
| `desktop-publish.yml` | `updater-manifest` (`publish / manifest`), `desktop-release` (`publish / release`) | `latest.json` and the GitHub Release, on a tag |

Steps shared by several jobs are composite actions in `.github/actions/`: `pgvector-windows` (pgvector built into the Windows runner's PostgreSQL, as the installer ships it) and `static-frontend` (the static export the desktop app serves). Each job has a short name on each side, and GitHub names its check «name in ci.yml / name there»: `linux / test` (`build-and-test`), `docker / images` (`docker-images`), `windows / launcher` (`windows-launcher`), `windows / backend` (`backend-windows`), `installer / windows`, `installer / linux` (`installer / fedora` before 1.0.3), `publish / manifest`, `publish / release`. The release gate (`scripts/ci_tested.py`, used by `tested` and by `release.yml`) accepts these names and the older ones, so a commit tested before a rename can still be released. `tests/unit/test_ci_workflow.py` and `tests/desktop/test_desktop_ci.py` read the workflows: a gate that disappears, a job below the skipped tests without `!cancelled()`, or a desktop test that no longer runs on Windows fails there.

### Superseded runs

A new push to a pull request cancels the CI run of the commit it replaced (`concurrency` in `ci.yml`): only the newest commit's checks count. Runs on main, on a version tag and by hand are never cancelled.

### Installers on a pull request

A pull request does not build the installers by default: it takes long. Add the `desktop-build` label to build and smoke-test the Windows, Fedora and Ubuntu installers on it (checks `installer / windows` and `installer / linux`): adding the label starts `ci.yml` on the branch at once (`desktop-build-label.yml`), and every later push builds them again while the label is on. Nothing is signed or published from a pull request. Running «ÆHub CI and release gate» by hand on any branch does the same.
