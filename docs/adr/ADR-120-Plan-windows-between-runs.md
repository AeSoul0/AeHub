# ADR-120: The Claude and ChatGPT plans' windows, read between runs

## Status
**Accepted** (2026-12-23). Requested by the owner: show the five-hour and weekly limits of the ChatGPT and Claude plans, taking the Solomon project (github.com/SAPPHIR3-ROS3/Solomon) as the model. For ChatGPT the owner chose Solomon's way, knowing it is undocumented. This ADR extends ADR-092 and ADR-100.

## Context
- Until now both cards showed the windows only after a run: Claude Code reports them as `rate_limit_event` during a turn, and OpenAI's answers may carry `x-codex-*` headers.
- **Claude.** Solomon asks Claude Code through the Agent SDK's `get_usage` control request (`usage_EXPERIMENTAL_MAY_CHANGE_DO_NOT_RELY_ON_THIS_API_YET`). Claude Code reads claude.ai with its own sign-in and answers `rate_limits`: `five_hour`, `seven_day`, `seven_day_sonnet`, `seven_day_opus`, each with `utilization` (0-100) and `resets_at`. The app never sees a credential, so ADR-100's rule holds. Checked with Claude Code 2.1.357: `claude -p --verbose --input-format stream-json --output-format stream-json` answers `initialize` and `get_usage` control requests.
- **ChatGPT.** OpenAI documents no way for an app to read what is left (help article "Using your ChatGPT plan in other apps"). Solomon reads `GET https://chatgpt.com/backend-api/wham/usage`, the endpoint the Codex CLI uses. It sends the plan's bearer token, `ChatGPT-Account-Id`, and Codex's `Originator: codex_cli_rs`, `Version` and `User-Agent`. The answer's `rate_limit.primary_window` and `secondary_window` carry `used_percent`, `limit_window_seconds`, and `reset_after_seconds` or `reset_at`.
- Gemini already reads its windows with `agy usage --json` (ADR-102). Mistral offers no way to read them (ADR-101), and Solomon has no Mistral provider.

## Decision
- **Claude** (`claude_code.read_usage`): when Claude Code is signed in with a plan, the check asks `get_usage` with `skip_behaviors`, through the same program and environment as a turn. That means no built-in tool, no settings, nothing kept on disk, the fixed name `aehub-usage`, and a 30-second limit. The windows replace the last ones seen. The weekly windows per model are labelled with the model on the card.
- **ChatGPT** (`chatgpt_plan.read_usage`): with the plan's access token, refreshed first through Pydantic AI when it is about to expire, and the account id from the ID token. A sign-in without an account id is never sent. `AEHUB_CHATGPT_USAGE_URL`, read from the environment only, points elsewhere for the tests.
- **How often**: at most every 5 minutes for each plan. **Check again** and SETTINGS' refresh skip that wait. After a failure the next ask waits 5 minutes, doubling up to an hour. The last good windows stay, with the time they were read.
- **Failures** (refused, error page, other shape, offline, timeout, no plan limits) give no window, never a guess. The card keeps its usage-page link.
- The cards' help text says where the windows come from, and for ChatGPT that the source is undocumented.

## Consequences
- Both cards show the windows before any run, and SETTINGS → Limits lists them as "ok".
- Claude: one short `claude` process every 5 minutes while SETTINGS or USAGE is open. The control request is marked experimental by Anthropic. If it changes, the card falls back to the windows reported during runs.
- ChatGPT: ÆHub presents itself as the Codex CLI to an undocumented endpoint, which the owner accepted. OpenAI may change or block it. The windows then disappear and the plan itself keeps working.
