# ADR-118: A Critic that fails less, and never for the wrong reason

## Status
**Accepted** (2026-12-17). PR 8 of the architecture plan (`analisi-architettura-aurora.md`, "Perché il Critic fallisce spesso").

## Context
- The owner reported that runs often fail at the Critic. Reading the code, the likely causes were the Critic's own problems, not its verdicts:
  1. any detail of format (`PASS` instead of `ACCEPT`, issues as strings, no `severity`, the instruction as a list) was a FAIL, and a FAIL ends the run at once;
  2. a provider error or a reply with no JSON was a FAIL too, with no second try;
  3. the prompt pushed to reject ("When uncertain, do not return ACCEPT"; "Never approve when the evaluation itself is uncertain"), so after three RETRY the run failed;
  4. the task and the trace reached the Critic as Python `repr`, longer and harder to read than JSON.
- The security invariant stays: a Critic that could not judge never yields ACCEPT.

## Decision
- **Tolerant reading** (`checker.py`, a Pydantic model): `PASS`, `APPROVED`, `OK` are ACCEPT; `REVISE`, `REJECT` are RETRY; an issue written as a string, or with no or an unknown severity, is a MEDIUM issue; a list of instructions is joined. An issue with no code, or a decision it does not know (`MAYBE`), is still unreadable.
- **"Could not judge" is not a verdict.** `CheckerDecision.unavailable` marks a FAIL that comes from the Critic itself (provider error, empty, no JSON, schema). The Critic is asked once more, with a reminder of the format; both calls are counted in the run's cost.
- **An unverified answer** is delivered, with a note in the owner's language at the end, only when the run is low risk: nothing untrusted was read (no attachment, web page, recovery) and only read-only tools ran (`_low_risk`, the same test as the simple answer's). That holds when the Critic could not judge, and when it still asked for a retry on the last attempt (the note says why). The run is COMPLETED with `metadata.unverified` (the reason code), the timeline's `checker.accepted` carries `details.unverified`, and the answer is **not** indexed in the memory. A FAIL verdict, and every run that read untrusted content or changed something, stay closed as before.
- **Prompt**: task and trace as compact JSON; four checks in order (answers the request, facts supported, actions done, no rule broken); RETRY with a concrete instruction; FAIL only for security, policy or integrity. The spoken-block rule accepts a shorter wording of the same answer.

## Consequences
- `checker.py` 278 → 255 lines with more cases handled; the hand-written field checks are gone.
- Not done here: structured output through the provider (Pydantic AI `output_type`), which the CLI plans cannot give; a counter of the Critic's failure reasons on the SYSTEM page. The `metadata.unverified` code and the timeline already show which reason weighs.
- **Tests**: `tests/desktop/test_desktop_critic.py` (verdicts as models write them, fenced JSON, BOM and accents, tolerant issues, unreadable replies asked twice and never accepted, provider errors, usage of both calls, compact JSON prompt with a Windows path, the note in Italian and English, the cases that stay closed: untrusted, a file changed, an email sent, a FAIL verdict, not the last attempt; and through the runtime: delivered with the note and not remembered, accepted and remembered, an attachment that keeps the run closed, a FAIL verdict).
